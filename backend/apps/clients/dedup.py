"""Наведение порядка в клиентах: поиск похожих клиентов и слияние.

Способ: правила и оценка сходства. Каждое решение можно объяснить человеку.
- Сильный признак (общий телефон, БИН или почта) — система сливает сама.
- Слабый признак (название и город) — система спрашивает человека и помнит ответ.
Модуль не шлёт данные клиентов наружу.
"""

import itertools
from collections import Counter, defaultdict
from collections.abc import Iterable

from django.apps import apps as project
from django.db import IntegrityError, connection, transaction
from django.db.models import Q
from django.forms.models import model_to_dict
from django.utils import timezone

from apps.accounts.permissions import has_action
from apps.audit.service import last_at, record
from config.errors import ApiProblem
from config.text import fold
from config.undo import need_undo

from . import importer, service
from .models import Client, ClientAlias, ClientPair, Contact, MergeRecord

# Название-род: «Пекарня», «ЧЛ». 2 таких клиента в 1 городе чаще разные.
GENERIC = {
    "пекарня", "кондитерская", "кондитерка", "кондитер", "столовая", "кафе", "кофейня",
    "магазин", "ресторан", "цех", "чл", "ип", "тоо", "рынок", "базар", "выпечка", "торты",
}  # fmt: skip
GENERIC_COUNT = 3  # столько клиентов с 1 названием делают название родовым
SIMILAR = 0.6  # доля общих слов, с которой названия считаются похожими
BIG_BLOCK = 40  # слово встречается чаще — по нему пары не ищем
SCAN_LOCK = 7302  # номер замка базы на время поиска похожих клиентов
FILL = (
    "city", "activity", "status", "status_text", "contact_person", "bin", "address", "email",
    "site", "manager_name", "next_step", "task_status", "channel_number", "onec_ref",
)  # fmt: skip
LABELS = {"activity": "деятельность", "status_text": "статус", "contact_person": "контакт",
          "address": "адрес", "email": "почта", "site": "сайт", "manager_name": "менеджер",
          "next_step": "задача", "bin": "БИН", "city": "город"}  # fmt: skip


def _words(key: str) -> frozenset[str]:
    return frozenset(word for word in key.split() if len(word) > 2)


def is_generic(key: str, counts: Counter) -> bool:
    words = key.split()
    return counts[key] >= GENERIC_COUNT or (bool(words) and all(w in GENERIC for w in words))


def score_pair(a: dict, b: dict, counts: Counter) -> tuple[float, list[str]] | None:
    """Оценка пары от 0 до 1 и причины. None — клиенты не похожи.

    a и b — словари: name_key, city, contact, phones, bin, email.
    """
    reasons = []
    if a["phones"] & b["phones"]:
        reasons.append("same_phone")
    if a["bin"] and a["bin"] == b["bin"]:
        reasons.append("same_bin")
    if a["email"] and a["email"] == b["email"]:
        reasons.append("same_email")
    if reasons:
        return 1.0, reasons
    if a["city"] != b["city"]:
        return None
    if a["name_key"] == b["name_key"]:
        score, reasons = 0.6, ["same_name"]
    else:
        left, right = _words(a["name_key"]), _words(b["name_key"])
        share = len(left & right) / len(left | right) if left and right else 0
        if share < SIMILAR:
            return None
        score, reasons = 0.3 + 0.2 * share, ["similar_name"]
    if a["contact"] and a["contact"] == b["contact"]:
        score += 0.2
        reasons.append("same_contact")
    if not a["phones"] or not b["phones"]:
        score += 0.1
        reasons.append("no_phone")
    if is_generic(a["name_key"], counts) or is_generic(b["name_key"], counts):
        score -= 0.3
        reasons.append("generic_name")
    return round(max(score, 0.05), 2), reasons


def _facts() -> list[dict]:
    phones = defaultdict(set)
    for client_id, phone in Contact.objects.values_list("client_id", "phone"):
        phones[client_id].add(phone)
    rows = Client.objects.values("id", "name_key", "city", "contact_person", "bin", "email")
    return [
        {
            "id": row["id"],
            # «Нан үйі» и «Нан уйи» — 1 имя: казахские буквы набирают русскими (D-222).
            "name_key": fold(row["name_key"]),
            "city": fold(importer.normalize_city(row["city"])),
            "contact": fold(importer.clean(row["contact_person"])),
            "bin": row["bin"],
            "email": row["email"].lower(),
            "phones": phones[row["id"]],
        }
        for row in rows
    ]


def candidates(facts: list[dict]) -> dict[tuple[int, int], tuple[float, list[str]]]:
    """Похожие пары. Ищем только внутри блоков: общий признак или общее слово в 1 городе."""
    counts = Counter(item["name_key"] for item in facts)
    blocks = defaultdict(list)
    for item in facts:
        for phone in item["phones"]:
            blocks[("phone", phone)].append(item)
        if item["bin"]:
            blocks[("bin", item["bin"])].append(item)
        if item["email"]:
            blocks[("email", item["email"])].append(item)
        blocks[("name", item["city"], item["name_key"])].append(item)
        for word in _words(item["name_key"]):
            blocks[("word", item["city"], word)].append(item)
    found = {}
    for key, items in blocks.items():
        if len(items) < 2 or (key[0] == "word" and len(items) > BIG_BLOCK):
            continue
        for a, b in itertools.combinations(items, 2):
            pair = (min(a["id"], b["id"]), max(a["id"], b["id"]))
            if pair in found or pair[0] == pair[1]:
                continue
            result = score_pair(a, b, counts)
            if result:
                found[pair] = result
    return found


def scan(*, actor=None, request=None) -> dict:
    """Ищет похожих клиентов. Сильные пары сливает, остальные ставит в вопросы.

    Ответ человека «разные» остаётся в силе: такую пару система больше не спрашивает.
    """
    merged = 0
    blocked: set[tuple[int, int]] = set()
    with transaction.atomic():
        # Замок: 2 поиска в 1 время не создают 2 одинаковых вопроса.
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [SCAN_LOCK])
        # Слияние меняет телефоны клиента. Поэтому после слияния ищем заново.
        for _ in range(50):
            strong = [pair for pair, (score, _) in candidates(_facts()).items() if score >= 1]
            decided = set(
                ClientPair.objects.filter(status=ClientPair.Status.DIFFERENT).values_list(
                    "low_id", "high_id"
                )
            )
            strong = [pair for pair in strong if pair not in decided and pair not in blocked]
            if not strong:
                break
            low, high = strong[0]
            reasons = candidates(_facts())[(low, high)][1]
            kept, absorbed = Client.objects.get(id=low), Client.objects.get(id=high)
            if _two_managers(kept, absorbed):
                # Общую почту вписывает и менеджер: чужого клиента система сама не сливает.
                blocked.add((low, high))
                continue
            try:
                merge(kept, absorbed, reasons=reasons, auto=True)
            except ApiProblem:
                # Слияние невозможно без человека: пара остаётся вопросом.
                blocked.add((low, high))
                continue
            merged += 1
        found = candidates(_facts())
        known = {(pair.low_id, pair.high_id): pair for pair in ClientPair.objects.all()}
        fresh = []
        for (low, high), (score, reasons) in found.items():
            pair = known.get((low, high))
            if pair is None:
                fresh.append(ClientPair(low_id=low, high_id=high, score=score, reasons=reasons))
            elif pair.status == ClientPair.Status.OPEN and (pair.score, pair.reasons) != (
                score,
                reasons,
            ):
                pair.score, pair.reasons = score, reasons
                pair.save(update_fields=["score", "reasons"])
        ClientPair.objects.bulk_create(fresh)
        # Открытый вопрос, которого больше нет среди похожих пар, снимаем.
        stale = [
            pair.id
            for key, pair in known.items()
            if pair.status == ClientPair.Status.OPEN and key not in found
        ]
        ClientPair.objects.filter(id__in=stale).delete()
        result = {
            "merged": merged,
            "new_questions": len(fresh),
            "open": ClientPair.objects.filter(status=ClientPair.Status.OPEN).count(),
        }
    if merged or fresh:
        record("clients.dedup_scan", actor=actor, request=request, data=result)
    return result


def _snapshot(client: Client) -> dict:
    data = {**model_to_dict(client), "created_at": client.created_at}
    # Дату и время JSON не хранит: карточку с согласием на рассылку слить было нельзя (T62).
    for name, value in data.items():
        data[name] = value.isoformat() if hasattr(value, "isoformat") else value
    data["contacts"] = list(client.contacts.values("phone", "kind", "name", "is_primary"))
    data["aliases"] = list(client.aliases.values_list("source_key", flat=True))
    return data


def merge(kept: Client, absorbed: Client, *, reasons=(), auto=False, actor=None, request=None):
    """Сливает клиента absorbed в клиента kept. Текст и телефоны не теряются.

    Заполненное поле kept не меняется. Значение absorbed, которое не вошло в поле,
    идёт в заметку. Снимок absorbed остаётся в MergeRecord.
    """
    if kept.pk == absorbed.pk:
        raise ApiProblem(422, "bad_request")
    with transaction.atomic():
        kept = Client.objects.select_for_update().get(pk=kept.pk)
        absorbed = Client.objects.select_for_update().get(pk=absorbed.pk)
        snapshot = _snapshot(absorbed)
        before = _snapshot(kept)
        extra = []
        if absorbed.name_key != kept.name_key:
            extra.append(f"название «{absorbed.name}»")
        for name in FILL:
            value, current = getattr(absorbed, name), getattr(kept, name)
            if not value or value == current:
                continue
            if not current:
                setattr(kept, name, value)
            elif name in LABELS and importer.clean(value) not in importer.clean(current):
                extra.append(f"{LABELS[name]} «{value}»")
        if absorbed.last_contact_on and (
            kept.last_contact_on is None or absorbed.last_contact_on > kept.last_contact_on
        ):
            kept.last_contact_on = absorbed.last_contact_on
        kept.next_contact_on = kept.next_contact_on or absorbed.next_contact_on
        lines = [absorbed.note] if absorbed.note else []
        if extra:
            lines.append("Из слитой карточки: " + "; ".join(extra))
        added = []
        for line in lines:
            if line not in kept.note:
                kept.note = (kept.note + "\n" + line).strip()
                added.append(line)
        kept.save()
        have = set(kept.contacts.values_list("phone", flat=True))
        for contact in absorbed.contacts.all():
            if contact.phone in have:
                continue
            contact.client, contact.is_primary = kept, contact.is_primary and not have
            contact.save(update_fields=["client", "is_primary"])
            have.add(contact.phone)
        keys = set(absorbed.aliases.values_list("source_key", flat=True))
        keys |= {absorbed.source_key} - {""}
        known = set(kept.aliases.values_list("source_key", flat=True)) | {kept.source_key}
        ClientAlias.objects.bulk_create(
            [ClientAlias(client=kept, source_key=key) for key in keys - known]
        )
        settled = _settle(absorbed, kept)
        moved = _move_related(absorbed, kept)
        apart = _move_answers(absorbed, kept)  # после переноса: у общей карточки все менеджеры
        consent = _settle_consent(kept, absorbed)
        MergeRecord.objects.create(
            kept=kept,
            absorbed_id=absorbed.pk,
            snapshot=snapshot,
            reasons=list(reasons),
            auto=auto,
            merged_by=actor if getattr(actor, "is_authenticated", False) else None,
            kept_before={
                **before,
                "added_lines": added,
                "moved": moved,
                "settled": settled,
                "apart": apart,
                "consent": consent,
            },
        )
        absorbed_id = absorbed.pk
        mark = {service.REPLACED: True} if service.replaced_managers([absorbed_id]) else {}
        absorbed.delete()  # пары и строки загрузок с этим клиентом база снимает сама
        _refresh(kept)
        record(
            "clients.merged",
            actor=actor,
            request=request,
            obj=kept,
            data={"absorbed": absorbed_id, "auto": auto, "reasons": list(reasons), **mark},
        )
    return kept


def _hosts() -> dict:
    """Модули, у которых есть строки «1 на клиента». Они зовут клиентов: импорт при вызове."""
    from apps.agent import profiles
    from apps.campaigns import service as campaigns
    from apps.deals import service as deals
    from apps.demand import service as demand
    from apps.onec import service as onec
    from apps.orders import service as orders

    return {"orders": orders, "deals": deals, "campaigns": campaigns, "demand": demand,
            "profiles": profiles, "onec": onec}  # fmt: skip


def _settle(source: Client, target: Client) -> dict:
    """Строки, которых у клиента только 1 (ритм, условия, профиль, 1 рассылка, 1 ожидание).

    Есть у обеих карточек — модуль-хозяин решает, что остаётся (T62). Ответ: что модуль вернёт
    карточке при отмене слияния (split_clients)."""
    answers = {name: host.join_clients(source.pk, target.pk) for name, host in _hosts().items()}
    return {name: data for name, data in answers.items() if data}


# Отказ от рассылок: слово «стоп» клиента и отметка сотрудника в карточке.
REFUSED = (("clients.consent_dropped", {}), ("clients.consent_changed", {"consent": False}))
NO_CONSENT = {"mailing_consent": False, "mailing_consent_at": None, "mailing_consent_by": None}


def _refused_at(card: Client, *others: int) -> list:
    """Когда клиент отказался от рассылок: «стоп» в диалогах карточки, отметка в ней самой, в
    карточках others и в тех, что слиты в неё раньше: их записи журнала стоят на их номерах."""
    from apps.channels import service as channels  # каналы зовут клиентов: импорт при вызове

    older = MergeRecord.objects.filter(kept_id=card.pk, undone_at=None)
    ids = [card.pk, *others, *older.values_list("absorbed_id", flat=True)]
    said = [channels.stopped_at(card.pk), last_at(Client, ids, REFUSED)]
    return [when for when in said if when]


def _settle_consent(kept: Client, absorbed: Client) -> list:
    """Согласие на рассылку: верно последнее слово клиента, на какой бы карточке оно ни стояло.

    Раньше согласие убранной карточки пропадало, а «стоп» на её номере общую не останавливал.
    Ответ: согласие после слияния — отмена вернёт прежнее, если его никто не менял."""
    given = [card for card in (kept, absorbed) if card.mailing_consent]
    if given:
        last = max(given, key=_agreed_at)
        # Диалоги обеих карточек уже у общей.
        refused = any(when > _agreed_at(last) for when in _refused_at(kept, absorbed.pk))
        values = NO_CONSENT if refused else {name: getattr(last, name) for name in NO_CONSENT}
        _write_consent(kept, values)
    return _consent_of(kept)


def _split_consent(kept: Client, restored: Client, entry: MergeRecord, **who) -> None:
    """Отмена слияния: у каждой карточки своё прежнее согласие. Клиент отказался, пока карточка
    была общей, — отказ верен для обеих; согласие, которое дали позже, остаётся у общей."""
    before = entry.kept_before
    now = _consent_of(kept)
    if now == before["consent"]:
        _write_consent(kept, {"mailing_consent": before["mailing_consent"],
                              "mailing_consent_at": before["mailing_consent_at"],
                              "mailing_consent_by": before["mailing_consent_by"]})  # fmt: skip
    elif not now[0]:  # отказ мог прийти и с другой общей карточкой: её запись — не здесь
        _write_consent(restored, NO_CONSENT)
    common = last_at(Client, [kept.pk], REFUSED)
    since = [common] if common and common >= entry.created_at else []
    for card in (kept, restored):
        card.refresh_from_db()
        if card.mailing_consent:
            if any(when > _agreed_at(card) for when in (*since, *_refused_at(card))):
                _write_consent(card, NO_CONSENT)
    if since:
        # Отказ записан на общей карточке. Вернувшаяся его помнит: её прежнее слияние тоже отменят.
        record("clients.consent_changed", obj=restored, data={"consent": False}, **who)


def _agreed_at(card: Client):
    return card.mailing_consent_at or card.created_at


def _write_consent(card: Client, values: dict) -> None:
    Client.objects.filter(pk=card.pk).update(**values)
    card.refresh_from_db(fields=list(NO_CONSENT))


def _consent_of(client: Client) -> list:
    moment = client.mailing_consent_at
    return [client.mailing_consent, moment.isoformat() if moment else None,
            client.mailing_consent_by_id]  # fmt: skip


def _spread(client_id: int, other_id: int, like: ClientPair) -> None:
    """Ответ «разные» с другой карточки того же клиента. У новой пары 2 менеджера, а отвечал не
    руководитель — ответ не переносим: такой вопрос решает руководитель (D-204)."""
    pair = [Client.objects.filter(pk=pk).first() for pk in (client_id, other_id)]
    if None in pair:
        return
    head = like.decided_by is not None and has_action(like.decided_by, "clients.merge")
    if head or not _two_managers(*pair):
        _set_apart(client_id, other_id, like)


def _set_apart(client_id: int, other_id: int, like: ClientPair) -> None:
    """Ответ «разные клиенты» о 2 карточках: кто и когда ответил — как в like."""
    low, high = sorted([client_id, other_id])
    ClientPair.objects.update_or_create(
        low_id=low, high_id=high,
        defaults={"score": like.score, "reasons": like.reasons,
                  "status": ClientPair.Status.DIFFERENT, "decided_by_id": like.decided_by_id,
                  "decided_at": like.decided_at},
    )  # fmt: skip


def _answers(client: Client) -> dict[int, ClientPair]:
    """Карточки, о которых человек сказал «это другой клиент», чем client."""
    rows = ClientPair.objects.filter(
        Q(low=client) | Q(high=client), status=ClientPair.Status.DIFFERENT
    )
    return {row.high_id if row.low_id == client.pk else row.low_id: row for row in rows}


def _move_answers(source: Client, target: Client) -> list[list]:
    """Ответ «разные» об убранной карточке верен и для общей. База снимала его вместе с карточкой,
    и CRM потом сама сливала тех, кого человек развёл (T62). Сами ответы хранит запись слияния."""
    found = {pk: row for pk, row in _answers(source).items() if pk != target.pk}
    for pk, row in found.items():
        _spread(target.pk, pk, row)
    return [
        [pk, row.decided_by_id, row.decided_at.isoformat() if row.decided_at else None]
        for pk, row in sorted(found.items())
    ]


def _return_answers(kept: Client, restored: Client, entry: MergeRecord) -> None:
    """Отмена слияния. Карточка получает свои ответы «разные» и те, что дали общей карточке."""
    for pk, who, when in (entry.kept_before or {}).get("apart") or []:
        row = ClientPair(score=1.0, reasons=[], decided_by_id=who, decided_at=when)
        other = service.joined_to(pk)
        if other != pk:  # другую карточку слили: пара новая, правило о 2 менеджерах — тоже
            if other not in (kept.pk, restored.pk):
                _spread(restored.pk, other, row)
        elif Client.objects.filter(pk=pk).exists():
            _set_apart(restored.pk, pk, row)
    for pk, row in _answers(kept).items():
        if pk != restored.pk and row.decided_at and row.decided_at >= entry.created_at:
            _spread(restored.pk, pk, row)


def _refresh(*cards: Client) -> None:
    """Ритм заказов считается заново: у карточки другая история отгрузок."""
    from apps.deals import service as deals

    for card in cards:
        deals.refresh_rhythm(card.pk)


def _relations():
    """Таблицы других модулей со ссылкой на клиента. Скрытые связи (related_name="+") тоже:
    без них слияние теряло рассылки, ожидания, оплаты и профиль клиента (T62)."""
    for relation in Client._meta.get_fields(include_hidden=True):
        if not relation.auto_created or relation.concrete:
            continue
        if relation.related_model._meta.app_label != "clients":  # свои таблицы ведёт само слияние
            yield relation.related_model, relation.field.name
    # Акт сверки хранит номер клиента без внешнего ключа: слияние его не видело, и готовый акт
    # пропадал из карточки и с экрана дня (T62).
    yield project.get_model("onec", "ActTask"), "client_id"
    # Прежние слияния убранной карточки: без них их уже не отменить.
    yield MergeRecord, "kept"


def _move_related(source: Client, target: Client, only: dict | None = None) -> dict:
    """Переносит записи других модулей (сделки и подобные) от клиента source к клиенту target.

    only — словарь «таблица.поле -> id записей»: тогда идут только эти записи.
    Отдаёт такой же словарь о том, что перенесено.
    """
    moved = {}
    for model, name in _relations():
        key = f"{model._meta.label_lower}.{name}"
        rows = model.objects.filter(**{name: source.pk})
        if only is not None:
            rows = rows.filter(pk__in=only.get(key, []))
        ids = list(rows.values_list("pk", flat=True))
        if not ids:
            continue
        try:
            with transaction.atomic():
                model.objects.filter(pk__in=ids).update(**{name: target.pk})
        except IntegrityError:
            # Пример: у обеих карточек открытая сделка в 1 воронке.
            raise ApiProblem(409, "merge_conflict") from None
        moved[key] = ids
    return moved


def list_merges(client_id: int) -> list[MergeRecord]:
    """Слияния карточки. У записи first — слияние, которое надо отменить раньше неё, back — номер
    карточки, которую отмена вернула."""
    rows = list(MergeRecord.objects.filter(kept_id=client_id).select_related("merged_by"))
    ids = [row.absorbed_id for row in rows if row.undone_at]
    alive = set(Client.objects.filter(pk__in=ids).values_list("pk", flat=True))
    for row in rows:
        row.first = _carrier(row, rows)
        row.back = row.absorbed_id if row.undone_at and row.absorbed_id in alive else None
    return rows


def _carrier(entry: MergeRecord, rows: Iterable[MergeRecord]) -> MergeRecord | None:
    """Слияние, с которым запись entry пришла в эту карточку: её приняла прежняя карточка.

    Отменить entry раньше нельзя: телефоны и поля ушли бы не той карточке."""
    for row in rows:
        moved = (row.kept_before or {}).get("moved") or {}
        if entry.pk in moved.get("clients.mergerecord.kept", []):
            return row
    return None


def undo(record_id: int, *, actor=None, request=None) -> Client:
    """Отменяет слияние: возвращает убранную карточку, её телефоны и отпечатки.

    Поле, которое слияние заполнило и человек потом не менял, снова пустое.
    Поле, которое человек изменил после слияния, функция не трогает.
    Пара получает ответ «разные»: система не сольёт эти карточки снова.
    """
    with transaction.atomic():
        entry = MergeRecord.objects.select_for_update().filter(pk=record_id).first()
        if entry is None:
            raise ApiProblem(404, "not_found")
        if entry.undone_at is not None:
            raise ApiProblem(409, "merge_undone")
        if _carrier(entry, MergeRecord.objects.filter(kept_id=entry.kept_id)):
            raise ApiProblem(409, "merge_order")
        kept = Client.objects.select_for_update().get(pk=entry.kept_id)
        snapshot = dict(entry.snapshot)
        before = entry.kept_before
        names = {field.name: field.attname for field in Client._meta.concrete_fields
                 if field.name not in ("id", "created_at")}  # fmt: skip
        free = not Client.objects.filter(pk=entry.absorbed_id).exists()
        restored = Client(
            id=entry.absorbed_id if free else None,
            **{names[name]: value for name, value in snapshot.items() if name in names},
        )
        restored.save(force_insert=True)
        Client.objects.filter(pk=restored.pk).update(created_at=snapshot["created_at"])

        # Телефоны. Номер, который до слияния был у обеих карточек, остаётся у обеих.
        had = {item["phone"] for item in before["contacts"]} if before else set()
        for item in snapshot.get("contacts", []):
            moved = 0
            if item["phone"] not in had:
                moved = kept.contacts.filter(phone=item["phone"]).update(
                    client=restored, is_primary=item["is_primary"]
                )
            if not moved:
                Contact.objects.create(client=restored, **item)
        if not kept.contacts.filter(is_primary=True).exists():
            first = kept.contacts.order_by("id").first()
            if first is not None:
                first.is_primary = True
                first.save(update_fields=["is_primary"])

        # Отпечатки строк файла возвращаются к своей карточке.
        keys = set(snapshot.get("aliases", [])) | ({snapshot.get("source_key", "")} - {""})
        own = (set(before["aliases"]) | {before["source_key"]}) if before else set()
        kept.aliases.filter(source_key__in=keys - own).delete()
        ClientAlias.objects.bulk_create(
            [ClientAlias(client=restored, source_key=key) for key in snapshot.get("aliases", [])]
        )

        if before:
            changed = []
            for name in (*FILL, "last_contact_on", "next_contact_on"):
                now = getattr(kept, name)
                now = now.isoformat() if hasattr(now, "isoformat") else now
                if now != before[name] and now == snapshot.get(name):
                    setattr(kept, name, before[name])
                    changed.append(name)
            for line in before.get("added_lines", []):
                if kept.note == line:
                    kept.note = ""
                elif ("\n" + line) in kept.note:
                    kept.note = kept.note.replace("\n" + line, "", 1)
                changed.append("note")
            if changed:
                kept.save(update_fields=[*set(changed), "updated_at"])

        if before and before.get("moved"):
            _move_related(kept, restored, only=before["moved"])
        for name, data in ((before or {}).get("settled") or {}).items():
            _hosts()[name].split_clients(restored.pk, data)
        # С этой строки карточки — разные клиенты: отказ одной на другую уже не действует.
        who = actor if getattr(actor, "is_authenticated", False) else None
        entry.undone_at, entry.undone_by = timezone.now(), who
        entry.save(update_fields=["undone_at", "undone_by"])
        if before and before.get("consent"):
            _split_consent(kept, restored, entry, actor=actor, request=request)
        _refresh(kept, restored)

        _return_answers(kept, restored, entry)
        _set_apart(
            restored.pk,
            kept.pk,
            ClientPair(score=1.0, reasons=entry.reasons, decided_by=who, decided_at=timezone.now()),
        )
    record(
        "clients.merge_undone",
        actor=actor,
        request=request,
        obj=kept,
        data={"restored": restored.pk, "merge": entry.pk},
    )
    return Client.objects.prefetch_related("contacts").get(pk=restored.pk)


def list_pairs(*, limit: int = 20, offset: int = 0) -> tuple[list[ClientPair], int]:
    rows = ClientPair.objects.filter(status=ClientPair.Status.OPEN)
    page = rows.select_related("low", "high").prefetch_related("low__contacts", "high__contacts")
    return list(page[offset : offset + limit]), rows.count()


def needs_head(pair: ClientPair, managers: dict[int, set] | None = None) -> bool:
    """У карточек 2 разных менеджера: вопрос решает руководитель.

    managers — менеджеры карточек для всей страницы (service.card_managers)."""
    return _two_managers(pair.low, pair.high, managers)


def _two_managers(low: Client, high: Client, managers: dict[int, set] | None = None) -> bool:
    """Запрет не снимается действием менеджера (T62, D-204): поле карточки и новый заказ он
    пишет сам. Поэтому в счёт идут все менеджеры обеих карточек."""
    if managers is None:
        managers = service.card_managers([low, high])
    return len(managers[low.pk] | managers[high.pk]) > 1


def decide(
    pair_id: int, *, verdict: str, keep: int | None = None, head=True, actor=None, request=None
):
    """Ответ человека: «same» сливает клиентов, «different» закрывает вопрос навсегда.

    head — у человека есть право руководителя. Без него пара с 2 разными
    менеджерами закрыта: менеджер не решает судьбу клиента другого менеджера.
    """
    with transaction.atomic():
        pair = ClientPair.objects.select_for_update().filter(pk=pair_id).first()
        if pair is None:
            raise ApiProblem(404, "not_found")
        if pair.status != ClientPair.Status.OPEN:
            raise ApiProblem(409, "pair_closed")
        # Карточки закрыты до проверки: правка менеджера в ту же секунду ждёт ответа на пару.
        list(Client.objects.select_for_update().filter(pk__in=[pair.low_id, pair.high_id]))
        if not head and needs_head(pair):
            raise ApiProblem(403, "needs_head")
        if verdict == "different":
            pair.status = ClientPair.Status.DIFFERENT
            pair.decided_by, pair.decided_at = actor, timezone.now()
            pair.save()
            record("clients.pair_different", actor=actor, request=request, obj=pair,
                   data={"low": pair.low_id, "high": pair.high_id})  # fmt: skip
            return None
        if verdict != "same" or keep not in (pair.low_id, pair.high_id):
            raise ApiProblem(422, "bad_request")
        kept = pair.low if keep == pair.low_id else pair.high
        absorbed = pair.high if keep == pair.low_id else pair.low
        return merge(kept, absorbed, reasons=pair.reasons, actor=actor, request=request)


def reopen(pair_id: int, *, head=True, actor, request=None) -> None:
    """«Вернуть» после «Разные клиенты»: вопрос снова в списке (D-237). Слияние отменяет undo."""
    with transaction.atomic():
        pair = ClientPair.objects.select_for_update().filter(pk=pair_id).first()
        if pair is None:
            raise ApiProblem(404, "not_found")
        if pair.status != ClientPair.Status.DIFFERENT:
            raise ApiProblem(409, "undo_gone")
        need_undo(actor, pair.decided_by_id, pair.decided_at)
        if not head and needs_head(pair):
            raise ApiProblem(403, "needs_head")
        pair.status, pair.decided_by, pair.decided_at = ClientPair.Status.OPEN, None, None
        pair.save()
    record("clients.pair_reopened", actor=actor, request=request, obj=pair,
           data={"low": pair.low_id, "high": pair.high_id})  # fmt: skip


def cards_like(names: Iterable[str], *, limit: int = 3) -> dict[str, list[tuple[Client, str]]]:
    """Карточки, похожие на название из 1С (T72): то же имя, потом общие слова. Города в 1С нет.
    Название-род («Пекарня») ничего не говорит: подсказки нет."""
    cards = [
        (pk, fold(key), _words(fold(key)))
        for pk, key in Client.objects.values_list("id", "name_key")
    ]
    counts = Counter(key for _, key, _ in cards)
    picked = {}
    for name in names:
        key = fold(importer.name_key(name))
        words, found = _words(key), []
        if not key or is_generic(key, counts):
            continue
        for pk, other, own in cards:
            share = len(words & own) / len(words | own) if words and own else 0
            if key == other:
                found.append((1.0, pk, "same_name"))
            elif share >= SIMILAR and not is_generic(other, counts):
                found.append((share, pk, "similar_name"))
        picked[name] = sorted(found, key=lambda item: (-item[0], item[1]))[:limit]
    ids = {pk for rows in picked.values() for _, pk, _ in rows}
    by_id = Client.objects.prefetch_related("contacts").in_bulk(ids)
    return {name: [(by_id[pk], why) for _, pk, why in rows] for name, rows in picked.items()}
