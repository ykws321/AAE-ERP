"""Оплаты (T10, T32; D-167, D-168). Другие модули зовут только этот файл.

1. link — заказ или накладная каждой оплаты 1С: реализация 1С из расшифровки платежа; «CRM №N»
   в назначении, отгрузка того же клиента; клиент и сумма в тенге при 1 подходящей открытой
   отгрузке.
2. view — панель «Оплаты из 1С» в отчётах: оплаты за период и заказы, что ждут оплату.
3. Проверка оплат: у каждой отгрузки (заказ CRM или накладная 1С без заказа) есть отметка
   оплаты. sync строит строки и ставит «Оплачено» сама: оплата 1С найдена по реализации или
   номеру CRM и покрывает сумму. Совпадение только по сумме — подсказка человеку. Отсрочка
   клиента — «Ждём до срока». Человек меняет любую отметку (mark); журнал хранит всё.
"""

import re
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import BooleanField, Case, F, Min, Q, When
from django.utils import timezone

from apps.accounts.permissions import has_action
from apps.audit.service import named, record
from apps.jobs import service as jobs
from apps.ledger import service as ledger
from apps.onec import service as onec
from apps.orders import service as orders
from config.bases import Base
from config.errors import ApiProblem

from .models import Check, Setting

# Чем журнал действий называет записи модуля (D-238).
named(Check, "client__name", seen="payments", rows=lambda user: _visible(user))

# Оплаты 1С за PAY_DAYS дней до сегодня: оплата бывает раньше отгрузки (предоплата).
PAY_DAYS = 62
CRM_NUMBER = re.compile(r"(?:CRM|СРМ|ЦРМ)\s*№?\s*(\d{1,9})\b", re.IGNORECASE)
ZERO = Decimal("0.00")
SMALL = Decimal(1)  # меньше 1 ₸ — не долг: тиынами не платят (D-357)
# Сборка строк проверки: каждые 10 минут и после обмена с 1С. Отгрузки за 62 дня до сегодня.
SYNC_JOB = "payments.sync"
SYNC_EVERY = 600
SYNC_DAYS = 62
# Строка без оплаты ждёт её год: клиент с отсрочкой платит и через 3 месяца после отгрузки.
OPEN_DAYS = 365
START = "start"
# Вид оплаты 1С → способ оплаты строки.
METHOD_OF = {"bank": Check.Method.BANK, "cash": Check.Method.CASH, "card": Check.Method.CARD}
WAIT_MAX_DAYS = 60
NOTE_MAX = 255
SCOPES = ("day", "waiting", "unpaid")
MARKABLE = (Check.State.PAID, Check.State.WAITING, Check.State.UNPAID)
NEAR_DAYS = 3  # накладная файлом (A-025): день 1С и день отгрузки CRM расходятся не больше
# Поля отметки: переходят со строки накладной 1С к строке её заказа.
MARKS = ("state", "method", "source", "wait_until", "note", "seen", "checked_by_id",
         "checked_at")  # fmt: skip


def link(pays: list[dict], targets: list[dict]) -> None:
    """Пишет в каждую оплату match и part — сумму оплаты на каждую цель (ключ цели → сумма).

    Цель: key, client_id, party (покупатель 1С без карточки), total, returned (возврат товара),
    day, open, sale_refs, order_id.
    1. sale — реализация 1С из расшифровки: сумма строк расшифровки по этой реализации.
    2. number — «CRM №N» в назначении: заказ N того же клиента. 1 номер — вся сумма оплаты,
       2 номера и больше — сумма на каждый неизвестна (0), и когда нашёлся только 1 из них.
    3. amount — клиент и сумма: ровно 1 открытая цель клиента, по которой он должен столько же
       тенге, не позже дня оплаты; другая оплата по сумме её не взяла. 2 такие цели — не найдена.
       Нет ни одной — долг по всем открытым целям клиента: он заплатил сразу за всё (T78)."""
    by_sale = {ref: target["key"] for target in targets for ref in target["sale_refs"]}
    by_order = {target["order_id"]: target for target in targets if target["order_id"]}
    taken: set = set()
    got: dict = defaultdict(lambda: ZERO)
    for pay in pays:
        part: dict = {}
        for ref in pay["sales"]:
            if ref in by_sale:
                key = by_sale[ref]
                part[key] = part.get(key, ZERO) + pay["sale_sums"].get(ref, ZERO)
        how = "sale" if part else ""
        # У заказа клиент есть всегда: оплата без клиента не находит заказ ни по номеру,
        # ни по сумме.
        if not part:
            named = sorted({int(n) for n in CRM_NUMBER.findall(pay["purpose"])})
            found = [by_order[n] for n in named
                     if n in by_order and by_order[n]["client_id"] == pay["client_id"]]  # fmt: skip
            part = {target["key"]: pay["total"] if len(named) == 1 else ZERO for target in found}
            how = "number" if part else ""
        pay["part"], pay["match"] = part, how
        for key, amount in part.items():
            if amount and pay["currency"] in ledger.TENGE:
                got[key] += amount
            else:
                taken.add(key)  # сколько пришло тенге, неизвестно: остаток не угадать
    # Открытые цели — по покупателю: за год их тысячи, а перебор всех на каждую оплату стоит минуты.
    open_of: dict = defaultdict(list)
    for target in targets:
        if target["open"]:
            open_of[target["client_id"] or target["party"]].append(target)
    for pay in pays:
        payer = pay["client_id"] or pay["client"]
        if pay["match"] or pay["currency"] not in ledger.TENGE or not payer:
            continue
        owes = {}
        for target in open_of.get(payer, ()):
            left = target["total"] - target["returned"] - got[target["key"]]
            if target["key"] not in taken and target["day"] <= pay["day"] and left >= SMALL:
                owes[target["key"]] = left
        fits = {key: left for key, left in owes.items() if left == pay["total"]}
        # Ровно такого долга нет — разница меньше 1 ₸: клиент заплатил без тиынов (D-357).
        fits = fits or {k: left for k, left in owes.items() if abs(left - pay["total"]) < SMALL}
        if len(owes) > 1 and abs(sum(owes.values()) - pay["total"]) < SMALL:
            fits = owes
        elif len(fits) != 1:
            continue
        pay["part"] = fits
        pay["match"] = "amount"
        taken |= set(pay["part"])


# ---------- Панель «Оплаты из 1С» (T10) ----------


def _order_targets(pays: list[dict]) -> tuple[list[dict], dict[int, dict], set[int]]:
    """Цели панели — заказы: ждут оплату (открытые) и названные оплатами, кроме отменённых.
    Отдаёт цели, заказы по номеру и номера заказов, что ждут оплату."""
    by_sale = onec.sale_orders(ref for pay in pays for ref in pay["sales"])
    named = {int(n) for pay in pays for n in CRM_NUMBER.findall(pay["purpose"])}
    waiting = {row["id"]: row for row in orders.waiting_payment()}
    found = {**orders.pay_rows(set(by_sale.values()) | named), **waiting}
    found = {key: row for key, row in found.items() if not row["cancelled"]}
    refs: dict[int, set] = defaultdict(set)
    for ref, order_id in by_sale.items():
        refs[order_id].add(ref)
    targets = [{"key": order_id, "client_id": row["client_id"], "party": "",
                "total": row["total"], "returned": _cut(row),
                "day": row["created_on"], "open": order_id in waiting,
                "sale_refs": refs[order_id], "order_id": order_id}
               for order_id, row in found.items()]  # fmt: skip
    return targets, found, set(waiting)


def _cut(row: dict) -> Decimal:
    """На сколько возврат и цена накладной 1С уменьшили долг заказа (T78)."""
    return ZERO if row["left_sum"] is None else row["total"] - row["paid_sum"] - row["left_sum"]


def view(start, end, *, owner_id: int | None = None) -> dict:
    """Оплаты 1С за период и заказы, которые ждут оплату (T10, D-167).

    owner_id — менеджер: свои заказы и оплаты клиентов, чей последний заказ — его."""
    today = timezone.localdate()
    pays = ledger.payments_between(min(start, today - timedelta(days=PAY_DAYS)), max(end, today))
    targets, found, waiting = _order_targets(pays)
    link(pays, targets)
    by_order: dict[int, dict] = {}
    for pay in pays:
        for order_id in sorted(pay["part"]):
            by_order.setdefault(order_id, pay)
    owners = orders.client_owners({pay["client_id"] for pay in pays if pay["client_id"]})

    def own_pay(pay) -> bool:
        if owner_id is None:
            return True
        if pay["part"]:
            return any(found[order_id]["owner_id"] == owner_id for order_id in pay["part"])
        return pay["client_id"] is not None and owners.get(pay["client_id"]) == owner_id

    # Свежая оплата стоит первой, как в других списках с датой: за «Показать ещё» она пряталась
    # от человека, который пришёл проверить сегодняшний день (T62, круг 143).
    rows = []
    for pay in reversed(pays):
        if not start <= pay["day"] <= end or not own_pay(pay):
            continue
        # Оплата за заказы 2 менеджеров: чужой номер менеджер не видит и не откроет.
        shown = [order_id for order_id in sorted(pay["part"])
                 if owner_id is None or found[order_id]["owner_id"] == owner_id]  # fmt: skip
        state = ""
        if pay["part"]:
            paid = all(found[order_id]["paid"] for order_id in pay["part"])
            state = "marked" if paid else "not_marked"
        rows.append({"day": pay["day"], "pay_kind": pay["kind"], "pay_doc": pay["number"],
                     "client_name": pay["client"], "client_id": pay["client_id"],
                     "pay_sum": pay["total"] if pay["currency"] in ledger.TENGE else None,
                     "pay_abroad": ledger.abroad_text(pay["total"], pay["currency"]),
                     "purpose": pay["purpose"],
                     "match": pay["match"],
                     "orders": ", ".join(str(order_id) for order_id in shown),
                     "pay_state": state})  # fmt: skip
    wait = []
    for order_id, row in sorted(found.items()):
        if order_id not in waiting:
            continue
        if owner_id is not None and row["owner_id"] != owner_id:
            continue
        pay = by_order.get(order_id)
        wait.append({"order": order_id, "client_name": row["client"],
                     "client_id": row["client_id"], "crm_sum": row["total"],
                     "left_sum": row["total"] if row["left_sum"] is None else row["left_sum"],
                     "due_on": row["due_on"], "pay_number": pay["number"] if pay else "",
                     "pay_day": pay["day"] if pay else None})  # fmt: skip
    return {"payments": rows, "waiting": wait}


# ---------- Проверка оплат (T32) ----------


def _start(today: date) -> date:
    """День первой сборки: отгрузки раньше в проверку не идут."""
    row, _ = Setting.objects.get_or_create(key=START, defaults={"value": today.isoformat()})
    return date.fromisoformat(row.value)


def _shipments(since: date) -> dict[str, dict]:
    """Отгрузки с дня since: заказ CRM (отгружен или его накладная 1С уже есть) и накладная 1С
    без заказа. Накладная, вложенная в заказ файлом (A-025), без связи с заказом: тот же клиент,
    та же сумма, не дальше NEAR_DAYS дней — ближайший по дню заказ (T44, _nearest_pairs).

    Накладные — из книги 1С (ledger.book). Официальная база ведёт только продажи с документами:
    её накладная к заказу без документов не относится. Вторая база ведёт все продажи (D-171,
    T38): её накладная подходит заказу любого режима документов."""
    sales = ledger.sales_since(since)
    shipped = orders.shipped_since(since)
    linked = onec.sale_orders(sale["ref"] for sale in sales)
    found: dict[str, dict] = {f"o:{row['id']}": {"order": row, "sale": None} for row in shipped}
    extra = orders.pay_rows(set(linked.values()) - {row["id"] for row in shipped})
    for row in extra.values():
        if not row["cancelled"]:
            found[f"o:{row['id']}"] = {"order": row, "sale": None}
    alone = []
    for sale in sales:
        key = f"o:{linked.get(sale['ref'])}"
        if key in found:
            found[key]["sale"] = sale
        else:
            alone.append(sale)
    bare = [key for key, item in found.items() if item["sale"] is None]
    for index, key in _nearest_pairs(alone, {key: found[key]["order"] for key in bare}):
        found[key]["sale"] = alone[index]
    for sale in alone:
        if not any(item["sale"] is sale for item in found.values()):
            found[f"s:{sale['ref']}"] = {"order": None, "sale": sale}
    return found


def _gap(order: dict, sale: dict) -> int:
    """Дней между отгрузкой заказа и днём накладной 1С. Не отгружен — 0."""
    return abs(((order["shipped_on"] or sale["day"]) - sale["day"]).days)


def _nearest_pairs(sales: list[dict], orders_: dict[str, dict]) -> list[tuple[int, str]]:
    """Накладная без связи — заказ (A-025, T44): тот же клиент, та же сумма, не дальше NEAR_DAYS
    дней; накладная официальной базы — только заказ с документами. Пары идут от ближних к
    дальним по дню. Ничья — 2 заказа одной накладной или 2 накладные одного заказа на одном
    расстоянии: CRM не угадывает, обе стороны остаются без пары."""
    pairs = sorted(
        (_gap(order, sale), index, key)
        for index, sale in enumerate(sales)
        for key, order in orders_.items()
        if (sale["base"] != Base.MAIN or order["docs"] == "with")
        and order["client_id"] == sale["client_id"]
        and order["total"] == sale["total"]
        and _gap(order, sale) <= NEAR_DAYS
    )
    used_sales, used_orders, chosen = set(), set(), []
    for gap, index, key in pairs:
        if index in used_sales or key in used_orders:
            continue
        rivals = [(i, k) for g, i, k in pairs if g == gap and (i == index) != (k == key)
                  and i not in used_sales and k not in used_orders]  # fmt: skip
        used_sales.add(index)
        used_orders.add(key)
        if any(i == index for i, _ in rivals):
            used_orders.discard(key)  # накладная не выбирает: заказ свободен для других
        elif any(k == key for _, k in rivals):
            used_sales.discard(index)  # заказ не выбирает: накладная свободна для других
        else:
            chosen.append((index, key))
    return chosen


def _fields(item: dict, owners: dict[int, int]) -> dict:
    order, sale = item["order"], item["sale"]
    client_id = order["client_id"] if order else sale["client_id"]
    return {
        # Заказ без отметки «Отгружен» стоит в списке только с накладной 1С: день накладной.
        "day": (order["shipped_on"] if order else None) or sale["day"],
        "order_id": order["id"] if order else None,
        "sale_ref": sale["ref"] if sale else "",
        "client_id": client_id,
        "party": sale["party"] if sale and not client_id else "",
        "number": sale["number"] if sale else "",
        # 1С — главная книга: сумма накладной, если она есть. Ноль — сумма неизвестна (D-353).
        "total": (sale["total"] if sale else ZERO) or (order["total"] if order else ZERO),
        "owner_id": order["owner_id"] if order else owners.get(client_id),
        "gone": False,
    }


def _target(row: Check, created: dict[int, date], returned: dict[str, Decimal]) -> dict:
    """Строка как цель поиска оплаты: день — создание заказа (предоплата раньше отгрузки)."""
    return {"key": row.key, "client_id": row.client_id, "party": row.party, "total": row.total,
            "returned": returned.get(row.sale_ref, ZERO),
            "day": created.get(row.order_id, row.day), "open": row.state != Check.State.PAID,
            "sale_refs": {row.sale_ref} if row.sale_ref else set(),
            "order_id": row.order_id}  # fmt: skip


def sync(today: date | None = None) -> dict:
    """Строит строки проверки оплат за SYNC_DAYS дней и ставит отметки сама.

    «Оплачено» (источник «оплата 1С»): найденная по реализации или номеру CRM оплата 1С, которую
    CRM ещё не применяла, вместе с прежними покрывает сумму. Отменённую человеком оплату CRM не
    ставит снова: её ссылка в seen. Отметка в заказе — «Оплачено» (источник «заказ»). Отсрочка
    клиента у непроверенной строки — «Ждём до срока»."""
    today = today or timezone.localdate()
    since = max(_start(today), today - timedelta(days=SYNC_DAYS))
    found = _shipments(since)
    items = list(found.values())
    owners = orders.client_owners(
        {item["sale"]["client_id"] for item in items if item["sale"] and not item["order"]} - {None}
    )
    orders_of = {item["order"]["id"]: item["order"] for item in items if item["order"]}
    # Отгрузки старше SYNC_DAYS без оплаты: сама строка прежняя, а оплата 1С пришла поздно (T78).
    late = Check.objects.filter(
        day__lt=since, day__gte=today - timedelta(days=OPEN_DAYS), gone=False
    )
    first = late.exclude(state=Check.State.PAID).aggregate(day=Min("day"))["day"] or since
    pays = ledger.payments_between(first - timedelta(days=PAY_DAYS), today)
    stats = {"rows": len(found), "new": 0, "auto_paid": 0, "gone": 0}
    with transaction.atomic():
        known = {row.key: row for row in Check.objects.select_for_update().filter(
            Q(key__in=list(found)) | Q(day__gte=since, gone=False))}  # fmt: skip
        for key, item in found.items():
            fields = _fields(item, owners)
            row = known.get(key)
            if row is None:
                known[key] = Check.objects.create(key=key, **fields)
                stats["new"] += 1
            elif any(getattr(row, name) != value for name, value in fields.items()):
                Check.objects.filter(pk=row.pk).update(**fields)
                for name, value in fields.items():
                    setattr(row, name, value)
        gone = [row for key, row in known.items() if key not in found and not row.gone]
        stats["gone"] = Check.objects.filter(pk__in=[row.pk for row in gone]).update(gone=True)
        live = [row for key, row in known.items() if key in found]
        # Накладная 1С стала строкой заказа (файл A-025, отметка «Отгружен» позже 1С): отметка
        # человека переходит к строке заказа, если та ещё не проверена.
        left = {row.sale_ref: row for row in gone if row.sale_ref and row.state != Check.State.NEW}
        for row in live:
            old = left.get(row.sale_ref)
            if old is not None and row.state == Check.State.NEW:
                for name in MARKS:
                    setattr(row, name, getattr(old, name))
                row.save()
                if row.order_id:
                    orders.set_paid(row.order_id, paid=row.state == Check.State.PAID,
                                    actor=old.checked_by, source="person")  # fmt: skip
        old = [row for row in late.select_for_update() if row.key not in found]
        orders_of |= orders.pay_rows(row.order_id for row in old if row.order_id)
        created = {order_id: row["created_on"] for order_id, row in orders_of.items()}
        # Оплаченная и отменённая старая отгрузка держит свою оплату: та не уйдёт к чужой строке.
        still = [row for row in old if row.state != Check.State.PAID
                 and not (row.order_id and orders_of[row.order_id]["cancelled"])]  # fmt: skip
        closed = {row.key for row in old} - {row.key for row in still}
        returned = ledger.returned_totals(row.sale_ref for row in [*live, *old])
        targets = [_target(row, created, returned) for row in [*live, *old]]
        link(pays, [{**row, "open": row["open"] and row["key"] not in closed} for row in targets])
        live += still
        paid: dict[str, Decimal] = defaultdict(lambda: ZERO)
        strong: dict[str, list[dict]] = defaultdict(list)
        hints: dict[str, str] = {}
        for pay in pays:
            for key, amount in pay["part"].items():
                if pay["match"] == "amount":
                    hints[key] = pay["number"]
                else:
                    # Сумма в другой валюте тенге не закрывает: заказ отмечает человек.
                    paid[key] += amount if pay["currency"] in ledger.TENGE else ZERO
                    strong[key].append(pay)
        for row in live:
            stats["auto_paid"] += _apply(row, orders_of.get(row.order_id), paid[row.key],
                                         strong[row.key], hints.get(row.key, ""),
                                         returned.get(row.sale_ref, ZERO))  # fmt: skip
    return stats


def _apply(row: Check, order: dict | None, paid: Decimal, strong: list[dict], hint: str,
           returned: Decimal) -> int:  # fmt: skip
    """Отметка CRM у 1 строки. Отдаёт 1, если CRM поставила «Оплачено» по оплате 1С."""
    now = timezone.now()
    due = max(row.total - returned, ZERO)
    new = [pay for pay in strong if pay["ref"] not in row.seen]
    # Раньше эти же оплаты были частью: возврат или новая сумма накладной сделали их полными.
    # Полную оплату, которую снял человек, CRM так не вернёт.
    part = max(row.total - row.returned, ZERO) - row.onec_paid >= SMALL or bool(
        order and order["paid_sum"]
    )
    # Подсказка по сумме приходит только к открытой строке: её остаток равен оплате (link).
    changed = {"onec_paid": paid, "returned": returned, "hint": hint,
               "seen": sorted(set(row.seen) | {pay["ref"] for pay in strong})}  # fmt: skip
    auto = 0
    known = row.total > ZERO  # суммы накладной нет: оплату отмечает человек
    if row.state != Check.State.PAID and strong and (new or part) and known and paid > due - SMALL:
        changed.update(state=Check.State.PAID, method=METHOD_OF[(new or strong)[0]["kind"]],
                       source=Check.Source.ONEC, wait_until=None, checked_by=None,
                       checked_at=now)  # fmt: skip
        auto = 1
    elif row.state != Check.State.PAID and order and order["paid"]:
        changed.update(state=Check.State.PAID, method="", hint="", wait_until=None,
                       source=Check.Source.ORDER, checked_by_id=order["paid_by_id"],
                       checked_at=now)  # fmt: skip
    elif row.state == Check.State.NEW and order and order["deferral_days"] and order["due_on"]:
        changed.update(state=Check.State.WAITING, wait_until=order["due_on"],
                       source=Check.Source.TERMS)  # fmt: skip
    same = all(getattr(row, name) == value for name, value in changed.items())
    for name, value in changed.items():
        setattr(row, name, value)
    if not same:
        row.save()
    if order:
        _tell_left(row, order, due)
        whole = returned > ZERO and due < SMALL
        if not auto and not order["paid"] and order["goods_back"] != whole:
            orders.set_goods_back(row.order_id, whole=whole)
    if auto:
        refs = [pay["ref"] for pay in new or strong]
        record("payments.auto_paid", obj=row, data={"payments": refs, "sum": str(paid)})
        if row.order_id:
            orders.set_paid(row.order_id, paid=True, source="onec")
    return auto


def _tell_left(row: Check, order: dict, due: Decimal) -> None:
    """Остаток долга — в заказ (T78): часть оплаты, возврат и цена накладной 1С меньше заказа.
    Клиенту не называют больше суммы заказа. Оплата на всю сумму, которую человек снял, — не часть.
    """
    part = row.onec_paid if row.onec_paid <= due - SMALL else ZERO
    left = max(min(due, order["total"]) - part, ZERO)
    left = None if left == order["total"] else left
    if (order["paid_sum"], order["left_sum"]) != (part, left):
        orders.set_left(row.order_id, paid=part, left=left)


def order_unpaid(order_id: int, user) -> None:
    """Оплату сняли в самом заказе (D-305): строка проверки оплат говорит то же."""
    rows = Check.objects.filter(order_id=order_id, state=Check.State.PAID)
    rows.update(state=Check.State.UNPAID, method="", source=Check.Source.PERSON, checked_by=user,
                checked_at=timezone.now())  # fmt: skip


@jobs.handler(SYNC_JOB, every=SYNC_EVERY)
def _sync_job(payload: dict) -> None:
    sync()


def soon() -> None:
    """Сборка проверки оплат сразу после обмена с 1С: заданием, вне сборки таблиц 1С."""
    jobs.enqueue(SYNC_JOB, key=f"{SYNC_JOB}:after_onec")


def _visible(user):
    rows = Check.objects.all()
    return rows if has_action(user, "payments.all") else rows.filter(owner=user)


def _scoped(user):
    return _visible(user).filter(gone=False)


def _nothing_due() -> Q:
    """Товар вернули весь, а денег не было (D-317): отмечать нечего. Отметка человека остаётся
    в строке: отменят возврат — строка вернётся с ней."""
    whole = Q(returned__gt=ZERO) & Q(returned__gt=F("total") - SMALL)
    return whole & Q(onec_paid__lt=SMALL) & ~Q(state=Check.State.PAID)


def _need_check(user) -> None:
    if not has_action(user, "payments.check"):
        raise ApiProblem(403, "forbidden")


def counts(user, day: date | None = None) -> dict:
    """Счётчики проверки на день: без отметки (до дня включительно), ждём на этот день и раньше,
    не оплачено, оплачено за день."""
    day = day or timezone.localdate()
    rows = _scoped(user).exclude(_nothing_due())
    return {
        "new": rows.filter(state=Check.State.NEW, day__lte=day).count(),
        "due": rows.filter(state=Check.State.WAITING, wait_until__lte=day).count(),
        "waiting": rows.filter(state=Check.State.WAITING).count(),
        "unpaid": rows.filter(state=Check.State.UNPAID).count(),
        "paid": rows.filter(state=Check.State.PAID, day=day).count(),
    }


def attention(user) -> int:
    """Экран дня (T32): строк без отметки и обещаний на сегодня и раньше."""
    found = counts(user)
    return found["new"] + found["due"]


def _rows(rows):
    """Строки проверки для экрана: люди, клиент и «платить нечего»."""
    flag = Case(When(_nothing_due(), then=True), default=False, output_field=BooleanField())
    return rows.select_related("client", "owner", "checked_by").annotate(nothing_due=flag)


def order_payment(user, order_id: int) -> dict:
    """Окно заказа (T35): отметка проверки оплат и оплаты 1С, которые CRM нашла для заказа, —
    рядом с «Отметить оплату». Право на заказ — как в разделе «Заказы»: чужой заказ — 404."""
    _need_check(user)
    orders.get_order(user, order_id)
    row = _rows(Check.objects.filter(key=f"o:{order_id}", gone=False)).first()
    if row is None:
        return {"check": None, "payments": []}
    return {"check": _out(row, {order_id}), "payments": ledger.payments_by_refs(row.seen)}


def _late_order(row: Check) -> tuple:
    """Перенесённые: сначала обещания по сроку, затем непроверенные — старые выше."""
    return (row.state != Check.State.WAITING, row.wait_until or row.day, row.day, row.pk)


def _day_order(row: Check) -> tuple:
    """Отгрузки дня: сначала без отметки, среди них — с подсказкой по сумме."""
    return (row.nothing_due or row.state != Check.State.NEW, not row.hint, row.pk)


def checks(user, *, day: date | None = None, scope: str = "day") -> dict:
    """Строки проверки. day: сначала перенесённые (обещали на этот день и раньше, не проверили
    раньше), затем отгрузки дня. waiting — все обещания. unpaid — все «Не оплачено»."""
    if scope not in SCOPES:
        raise ApiProblem(422, "bad_view")
    day = day or timezone.localdate()
    rows = _rows(_scoped(user))
    owed = rows.filter(nothing_due=False)
    if scope == "day":
        late = owed.filter(day__lt=day).filter(
            Q(state=Check.State.NEW) | Q(state=Check.State.WAITING, wait_until__lte=day)
        )
        first = sorted(late, key=_late_order)
        rest = sorted(rows.filter(day=day), key=_day_order)
        shown = [(row, True) for row in first] + [(row, False) for row in rest]
    else:
        state = Check.State.WAITING if scope == "waiting" else Check.State.UNPAID
        listed = owed.filter(state=state).order_by("wait_until", "day", "pk")
        shown = [(row, False) for row in listed]
    known = _openable(user, [row for row, _ in shown])
    return {
        "day": day,
        "scope": scope,
        "counts": counts(user, day),
        "rows": [_out(row, known, carried=carried) for row, carried in shown],
    }


def _person(user) -> str:
    if user is None:
        return ""
    return user.get_full_name() or user.email


def _openable(user, rows) -> set[int]:
    """Заказы строк, которые сотрудник откроет: ссылка на чужой заказ вела бы в ошибку (T62)."""
    return orders.openable(user, {row.order_id for row in rows if row.order_id})


def _out(row: Check, known: set[int], *, carried: bool = False) -> dict:
    return {
        "id": row.pk, "day": row.day, "order_id": row.order_id,
        "order_open": row.order_id in known, "number": row.number,
        "client_id": row.client_id, "client": row.client.name if row.client else row.party,
        "total": row.total, "state": row.state, "method": row.method, "source": row.source,
        "wait_until": row.wait_until, "note": row.note, "onec_paid": row.onec_paid,
        "returned": row.returned,
        "hint": row.hint, "owner": _person(row.owner), "checked_by": _person(row.checked_by),
        "checked_at": row.checked_at, "carried": carried, "nothing_due": row.nothing_due,
    }  # fmt: skip


def mark(user, check_id: int, *, state: str, method: str = "", wait_until: date | None = None,
         note: str | None = None, request=None) -> dict:  # fmt: skip
    """Отметка человека. «Оплачено» — со способом; «Ждём» — до дня от сегодня до 60 дней.
    note None — заметка прежняя. Строка заказа меняет оплату заказа: «Оплачено» ставит её,
    другая отметка снимает."""
    _need_check(user)
    # «Не проверено» ставит только CRM: человек выбирает 1 из 3 отметок.
    if state not in MARKABLE:
        raise ApiProblem(422, "bad_status")
    if state == Check.State.PAID and method not in Check.Method.values:
        raise ApiProblem(422, "bad_method")
    today = timezone.localdate()
    if state == Check.State.WAITING and not (
        wait_until and today <= wait_until <= today + timedelta(days=WAIT_MAX_DAYS)
    ):
        raise ApiProblem(422, "bad_date")
    if note is not None:
        note = " ".join(str(note).split())
        if len(note) > NOTE_MAX:
            raise ApiProblem(422, "too_long")
    with transaction.atomic():
        row = _scoped(user).select_for_update().filter(pk=check_id).first()
        if row is None:
            raise ApiProblem(404, "not_found")
        if Check.objects.filter(_nothing_due(), pk=row.pk).exists():
            raise ApiProblem(409, "goods_back")  # старая вкладка: товар вернули весь (D-317)
        if state != Check.State.PAID and row.order_id:
            # Оплата 1С, а не её сумма: оплата в валюте и доля 0 тенге тоже не ошибка сотрудника.
            block = orders.unpay_block(user, row.order_id, confirmed=bool(row.seen))
            if block:
                raise ApiProblem(409, block)
        before = row.state
        row.state = state
        if note is not None:
            row.note = note
        row.method = method if state == Check.State.PAID else ""
        row.wait_until = wait_until if state == Check.State.WAITING else None
        row.source = Check.Source.PERSON
        row.checked_by, row.checked_at = user, timezone.now()
        row.save()
        if row.order_id:
            orders.set_paid(row.order_id, paid=state == Check.State.PAID, actor=user,
                            source="person", request=request)  # fmt: skip
    record("payments.checked", actor=user, request=request, obj=row,
           data={"state": state, "before": before, "method": row.method,
                 "wait_until": str(row.wait_until or "")})  # fmt: skip
    row = _rows(Check.objects.filter(pk=row.pk)).get()
    return _out(row, _openable(user, [row]))
