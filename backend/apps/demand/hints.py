"""Подсказки спроса (S80, D-194): пары товаров по продажам 1С и вопросы о товаре из переписки.

Подсказку находит правило, а не модель ИИ: правило видно, его проверяет тест, и текст клиента не
уходит из CRM. Ни одна подсказка не действует сама: пару подтверждает закуп, отказ пишет менеджер.
"""

import re
from collections import Counter, defaultdict
from datetime import timedelta
from itertools import permutations

from django.db import transaction
from django.utils import timezone

from apps.accounts.permissions import has_action
from apps.audit.service import record
from apps.catalog import service as catalog
from apps.channels import service as channels
from apps.jobs import service as jobs
from apps.ledger import service as ledger
from apps.orders import service as orders
from config.errors import ApiProblem
from config.undo import need_undo

from .models import Ask, Lost, Pair
from .service import add_waiting, log_lost, open_asks

PAIRS_JOB = "demand.pairs"
ASKS_JOB = "demand.asks"
PAIR_DAYS = 365  # продажи за год: сезон входит целиком
SWAP_CLIENTS = 2  # столько клиентов перешли с товара на товар
TOGETHER_CLIENTS = 3  # столько клиентов взяли 2 товара в 1 документе
TOGETHER_SHARE = 0.2  # из документов с товаром — доля, где есть и второй
PER_PRODUCT = 5  # больше пар на 1 товар человек не разбирает
BASKET_MAX = 60  # документ больше — перемещение или весь склад, не покупка
GROUP_MAX = 300  # больше товаров 1 группы — «розничный покупатель», общий на всех
ASK_DAYS = 3


# ---------- Пары товаров ----------


def _together(baskets: dict) -> dict[tuple[int, int], int]:
    """Берут вместе: пара в 1 документе у 3 клиентов и в каждом пятом документе с товаром."""
    docs, both, clients = Counter(), Counter(), defaultdict(set)
    for (party, _), products in baskets.items():
        if len(products) > BASKET_MAX:
            continue
        docs.update(products)
        for pair in permutations(sorted(products), 2):
            both[pair] += 1
            clients[pair].add(party)
    return {
        pair: len(clients[pair])
        for pair, count in both.items()
        if len(clients[pair]) >= TOGETHER_CLIENTS and count / docs[pair[0]] >= TOGETHER_SHARE
    }


def _swaps(rows: list[tuple], baskets: dict, groups: dict) -> dict[tuple[int, int], int]:
    """Замена: клиент брал товар 2 раза и больше, перестал и позже начал брать другой товар той же
    группы. Вместе он их не брал ни разу."""
    days: dict[tuple[int, int], set] = defaultdict(set)
    for party, _, day, product in rows:
        days[(party, product)].add(day)
    mates = defaultdict(set)
    for (party, _), products in baskets.items():
        for product in products:
            mates[(party, product)] |= products
    taken = defaultdict(list)
    for party, product in days:
        if groups.get(product):
            taken[(party, groups[product])].append(product)
    votes = defaultdict(set)
    for (party, _), products in taken.items():
        if len(products) > GROUP_MAX:
            continue
        for old, new in permutations(products, 2):
            was, now = days[(party, old)], days[(party, new)]
            if len(was) >= 2 and min(now) > max(was) and new not in mates[(party, old)]:
                votes[(old, new)].add(party)
    return {pair: len(parties) for pair, parties in votes.items() if len(parties) >= SWAP_CLIENTS}


def _best(found: dict[tuple[int, int], int]) -> dict[tuple[int, int], int]:
    """Лучшие пары каждого товара: больше клиентов — выше."""
    per, best = Counter(), {}
    for pair, clients in sorted(found.items(), key=lambda row: (-row[1], row[0])):
        if per[pair[0]] < PER_PRODUCT:
            per[pair[0]] += 1
            best[pair] = clients
    return best


def find_pairs(since) -> dict[str, dict[tuple[int, int], int]]:
    rows = ledger.baskets_since(since)
    live = catalog.order_products({product for *_, product in rows})
    rows = [row for row in rows if row[3] in live]
    groups = {pk: product.group_name for pk, product in live.items()}
    baskets: dict[tuple, set] = defaultdict(set)
    for party, sale, _, product in rows:
        baskets[(party, sale)].add(product)
    together = _together(baskets)
    swaps = {pair: n for pair, n in _swaps(rows, baskets, groups).items() if pair not in together}
    known = catalog.substitutes({old for old, _ in swaps})
    swaps = {
        (old, new): n
        for (old, new), n in swaps.items()
        if new not in {product.pk for product in known.get(old, [])}
    }
    return {Pair.Kind.SWAP: _best(swaps), Pair.Kind.TOGETHER: _best(together)}


@jobs.handler(PAIRS_JOB, every=24 * 3600)
def _pairs_job(payload: dict) -> None:
    """Раз в сутки: новые пары и свежее число клиентов. Ответ человека не меняется. Пара без
    ответа, которой в продажах больше нет, уходит из списка."""
    found = find_pairs(timezone.localdate() - timedelta(days=PAIR_DAYS))
    with transaction.atomic():
        for kind, pairs in found.items():
            waiting = {
                (row.product_id, row.other_id): row for row in Pair.objects.filter(kind=kind)
            }
            for (product, other), clients in pairs.items():
                row = waiting.pop((product, other), None)
                if row is None:
                    Pair.objects.create(kind=kind, product_id=product, other_id=other,
                                        clients=clients)  # fmt: skip
                elif row.clients != clients:
                    row.clients = clients
                    row.save(update_fields=["clients", "found_at"])
            stale = [row.pk for row in waiting.values() if row.state == Pair.State.NEW]
            Pair.objects.filter(pk__in=stale, state=Pair.State.NEW).delete()


def _need_pairs(user) -> None:
    if not has_action(user, "catalog.substitutes"):
        raise ApiProblem(403, "forbidden")


def pairs(user, *, limit: int = 100) -> dict:
    """Пары, которые ждут ответа: больше клиентов — выше."""
    _need_pairs(user)
    rows = Pair.objects.filter(state=Pair.State.NEW).select_related("product", "other")
    return {"total": rows.count(), "items": list(rows[:limit])}


def decide_pair(user, pair_id: int, *, accept: bool, request=None) -> None:
    """Ответ человека на пару. Принятая замена сразу идёт в замены товара."""
    _need_pairs(user)
    with transaction.atomic():
        row = Pair.objects.select_for_update().filter(pk=pair_id).first()
        if row is None:
            raise ApiProblem(404, "not_found")
        if row.state != Pair.State.NEW:
            raise ApiProblem(409, "pair_decided")
        if accept and row.kind == Pair.Kind.SWAP:
            catalog.lock_products([row.product_id])
            known = [
                item.pk for item in catalog.substitutes([row.product_id]).get(row.product_id, [])
            ]
            catalog.set_substitutes(row.product_id, [*known, row.other_id], actor=user,
                                    request=request)  # fmt: skip
        row.state = Pair.State.ACCEPTED if accept else Pair.State.REJECTED
        row.decided_at, row.decided_by = timezone.now(), user
        row.save(update_fields=["state", "decided_at", "decided_by"])
    record("demand.pair_decided", actor=user, request=request, obj=row,
           data={"kind": row.kind, "product": row.product_id, "other": row.other_id,
                 "accept": accept})  # fmt: skip


def reopen_pair(user, pair_id: int, *, request=None) -> None:
    """«Вернуть»: пара снова ждёт ответа. Замена, которую добавил этот ответ, уходит (D-237)."""
    _need_pairs(user)
    with transaction.atomic():
        row = Pair.objects.select_for_update().filter(pk=pair_id).first()
        if row is None:
            raise ApiProblem(404, "not_found")
        if row.state == Pair.State.NEW:
            raise ApiProblem(409, "undo_gone")
        need_undo(user, row.decided_by_id, row.decided_at)
        if row.state == Pair.State.ACCEPTED and row.kind == Pair.Kind.SWAP:
            catalog.lock_products([row.product_id])
            known = catalog.substitutes([row.product_id]).get(row.product_id, [])
            left = [item.pk for item in known if item.pk != row.other_id]
            catalog.set_substitutes(row.product_id, left, actor=user, request=request)
        row.state, row.decided_at, row.decided_by = Pair.State.NEW, None, None
        row.save(update_fields=["state", "decided_at", "decided_by"])
    record("demand.pair_reopened", actor=user, request=request, obj=row,
           data={"kind": row.kind, "product": row.product_id, "other": row.other_id})  # fmt: skip


def companions(ids) -> list[dict]:
    """Что ещё берут с этими товарами заказа: принятые пары, которых в заказе нет."""
    inside = set(ids)
    rows = Pair.objects.filter(
        kind=Pair.Kind.TOGETHER, state=Pair.State.ACCEPTED, product_id__in=inside
    ).exclude(other_id__in=inside)
    votes = Counter()
    for other, clients in rows.values_list("other_id", "clients"):
        votes[other] = max(votes[other], clients)
    live = catalog.order_products(votes)
    best = sorted(live.values(), key=lambda product: (-votes[product.pk], product.name_key))
    return [
        {"id": product.pk, "name": product.name, "code": product.code}
        for product in best[:PER_PRODUCT]
    ]


# ---------- Вопросы о товаре из переписки ----------

# Вопрос или просьба о товаре. Граница слова — своя: \b в шаблоне не нужен, текст уже разбит.
CUE = re.compile(
    r"(есть ли(?: у вас)?|у вас есть|есть у вас|есть в наличии|в наличии(?: есть| имеется)?"
    r"|имеется(?: ли)?|нужн[аоы]?|ищу|ищем|продаёте|продаете)",
    re.IGNORECASE,
)
# Слова вокруг товара: без них остаётся название.
NOISE = {
    "а", "и", "или", "ли", "у", "вас", "нас", "мне", "нам", "есть", "в", "на", "с", "по", "для",
    "наличии", "наличие", "имеется", "нужен", "нужна", "нужно", "нужны", "ищу", "ищем", "продаёте",
    "продаете", "здравствуйте", "добрый", "день", "утро", "вечер", "привет", "салам", "подскажите",
    "скажите", "пожалуйста", "можно", "хотел", "хотела", "хотели", "узнать", "какой", "какая",
    "какие", "что", "это", "ещё", "еще", "сейчас", "сегодня", "завтра", "кг", "килограмм", "тонн",
    "тонна", "тонны", "мешок", "мешка", "мешков", "мешки", "коробка", "коробки", "коробок", "штук",
    "шт", "литр", "литров", "от", "до", "цена", "цену", "сколько", "стоит", "был", "была", "будет",
    "когда", "где", "вы", "я", "мы", "не", "нет", "то", "как", "так", "он", "она", "они", "хорошо",
    "брат", "братан", "друг", "алло",
}  # fmt: skip


# Просьба не о товаре: счёт, накладная, доставка.
OTHER = (
    "счет", "счёт", "накладн", "договор", "документ", "реквизит", "помощ", "доставк", "чек",
    "прайс", "каталог", "скидк", "номер", "адрес", "оплат", "акт", "звон", "водител",
)  # fmt: skip


# «Нужно запускаться срочно»: глагол — это просьба о деле, а не о товаре.
VERB = ("ться", "ать", "ять", "еть", "уть", "ить")


def asked_product(text: str) -> str:
    """Товар из вопроса клиента: слова предложения с вопросом без служебных слов и чисел.
    Нет вопроса или товара — пустая строка."""
    for sentence in re.split(r"[.!?\n;]+", text):
        if not CUE.search(sentence):
            continue
        words = [word for word in re.findall(r"[\w-]+", sentence.lower())
                 if word not in NOISE and len(word) > 2 and not word[0].isdigit()]  # fmt: skip
        if any(word.startswith(OTHER) or word.endswith(VERB) for word in words):
            continue
        if 0 < len(words) <= 4:  # длиннее — рассказ, не название
            return " ".join(words)[:255]
    return ""


def _missing(phrase: str):
    """(товар, спрос) по словам клиента. Похожий товар есть на складе — спроса нет. Совпали не
    все слова — товар не называем: «мука высшего сорта» — это не «мука рисовая»."""
    found, exact = catalog.match_ids(phrase)
    if not found:
        return None, True
    free = orders.free_by_docs(found)
    if not free or any(max(free[pk]) > 0 for pk in found if pk in free):
        return None, False  # остатков нет в CRM или что-то из найденного есть на складе
    return found[0] if exact else None, True


@jobs.handler(ASKS_JOB, every=900)
def _asks_job(payload: dict) -> None:
    """Раз в 15 минут: сообщения за 3 дня с вопросом о товаре, которого нет."""
    since = timezone.now() - timedelta(days=ASK_DAYS)
    texts = channels.client_texts(since)
    known = set(Ask.objects.filter(message__in=texts).values_list("message_id", flat=True))
    for message in texts:
        if message.pk in known:
            continue
        phrase = asked_product(message.text or message.transcript)
        if not phrase:
            continue
        product_id, wanted = _missing(phrase)
        if not wanted:
            continue
        # Тот же вопрос того же клиента за 3 дня — 1 подсказка.
        same = Ask.objects.filter(
            message__dialog__client=message.dialog.client_id,
            message__sent_at__gte=since,
            name=phrase,
        )
        if not same.exists():
            defaults = {"product_id": product_id, "name": phrase}
            Ask.objects.get_or_create(message=message, defaults=defaults)


def asks(user, *, limit: int = 500) -> list[dict]:
    """Вопросы о товаре в диалогах сотрудника, свежие сверху. Экран показывает 3 и число остальных:
    предел стоит далеко, чтобы число было верным (T62)."""
    rows = open_asks(user).select_related("message__dialog__client", "product")
    return [
        {
            "id": row.pk,
            "dialog_id": row.message.dialog_id,
            "client_id": row.message.dialog.client_id,
            "client": row.message.dialog.client.name,
            "name": row.name,
            "product": row.product.name if row.product else "",
            "unit": row.product.unit if row.product else "",
            "text": (row.message.text or row.message.transcript)[:300],
            "sent_at": row.message.sent_at,
        }
        for row in rows[:limit]
    ]


def decide_ask(user, ask_id: int, data: dict, *, request=None) -> None:
    """«Записать отказ» — строка упущенного спроса. «Сообщить о поступлении» — клиент в листе
    ожидания (D-312). «Не спрос» — подсказка закрыта."""
    with transaction.atomic():
        row = open_asks(user).select_for_update(of=("self",)).filter(pk=ask_id).first()
        if row is None:
            raise ApiProblem(404, "not_found")
        if data.get("wait"):
            # Ждать можно только товар каталога: без товара add_waiting откажет.
            body = {"client_id": row.message.dialog.client_id, "product_id": row.product_id,
                    "docs": data.get("docs"), "quantity": data.get("quantity")}  # fmt: skip
            add_waiting(user, body, request=request)
            row.state = Ask.State.WAITS
        elif data.get("log"):
            reason = Lost.Reason.NO_STOCK if row.product_id else Lost.Reason.NOT_IN_RANGE
            body = {"client_id": row.message.dialog.client_id, "product_id": row.product_id,
                    "name": row.name, "reason": reason, "docs": data.get("docs"),
                    "quantity": data.get("quantity")}  # fmt: skip
            row.lost, row.state = log_lost(user, body, request=request), Ask.State.LOGGED
        else:
            row.state = Ask.State.DISMISSED
        row.decided_at, row.decided_by = timezone.now(), user
        row.save(update_fields=["lost", "state", "decided_at", "decided_by"])
    if row.state == Ask.State.DISMISSED:
        record("demand.ask_dismissed", actor=user, request=request, obj=row)


def reopen_ask(user, ask_id: int, *, request=None) -> None:
    """«Вернуть» после «Не спрос»: вопрос снова в списке дня (D-237).

    Чужой диалог — «не найдено»: свои диалоги знает open_asks."""
    with transaction.atomic():
        row = Ask.objects.select_for_update().filter(pk=ask_id, state=Ask.State.DISMISSED).first()
        if row is None:
            raise ApiProblem(404, "not_found")
        need_undo(user, row.decided_by_id, row.decided_at)
        row.state, row.decided_at, row.decided_by = Ask.State.NEW, None, None
        row.save(update_fields=["state", "decided_at", "decided_by"])
        if not open_asks(user).filter(pk=ask_id).exists():
            raise ApiProblem(404, "not_found")
    record("demand.ask_reopened", actor=user, request=request, obj=row)
