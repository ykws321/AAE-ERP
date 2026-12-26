"""Заказы (S09, D-072): форма заказа, проверка, согласование РОП, документы, оплата, отгрузка.

Воронка 2 «Заказ» из документа проекта:
1. Черновик: менеджер собирает заказ — повтор прошлого заказа, частые товары или поиск.
2. Проверка: система проверяет цену, условия, отсрочку, лимит и просрочку.
   Нарушение правила отправляет заказ на согласование РОП (limits.md, пункт 6).
3. Резерв: система держит товар 3 дня без оплаты или отгрузки.
4. Документы: 1С по кнопке заказа создаёт счёт (T88) и накладную (S10), файл ложится в заказ сам.
   Накладную проводит бухгалтерия.
5–6. Оплата и отгрузка: порядок зависит от условий. Предоплата: оплата, потом отгрузка.
   Отсрочка: отгрузка, потом оплата в срок.
7. Закрыт: заказ отгружен и оплачен.

Все заказы видны бухгалтерии и директору в обоих режимах документов (limits.md, пункт 1).
Остаток склада заказ сверяет с 1С (S35). Долг из 1С не читает: видит только заказы CRM (T71).
Другие модули зовут только этот файл.
"""

import hashlib
from collections import Counter
from collections.abc import Iterable
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from functools import partial
from pathlib import Path
from types import SimpleNamespace

from django.db import transaction
from django.db.models import Count, Exists, F, Max, Min, OuterRef, Q, Subquery, Sum
from django.db.models.functions import Coalesce, Least
from django.utils import timezone

from apps.accounts.permissions import has_action, sections_of
from apps.accounts.service import staff_named
from apps.audit.service import history, named, record
from apps.catalog import service as catalog
from apps.channels import service as channels
from apps.clients import service as clients
from apps.deals import service as deals
from apps.jobs import service as jobs
from apps.ledger import service as ledger
from apps.library import service as library
from apps.onec import service as onec
from config import files
from config.bases import Base
from config.edits import need_seen, stamp
from config.errors import ApiProblem
from config.text import all_words, cents, either, money_text, note_text, one_line, record_number

from . import render
from .models import File, Line, Order, OrderSetting, Terms

# Чем журнал действий называет записи модуля (D-238).
named(Order, "client__name", seen=("orders", "stock"), rows=lambda user: visible(user))
named(Terms, "client__name", seen="clients")
named(
    File,
    "name",
    seen=("orders", "stock"),
    rows=lambda user: File.objects.filter(order__in=visible(user)),
)

Stage = Order.Stage
# Открытые этапы: заказ ещё в работе.
OPEN = (Stage.DRAFT, Stage.CHECK, Stage.RESERVE, Stage.DOCUMENTS, Stage.PAYMENT, Stage.SHIPMENT)
# Этапы с резервом товара: заказ подтверждён и не отгружен.
# До отгрузки: документы или оплата ещё не готовы.
EARLY = (Stage.RESERVE, Stage.DOCUMENTS, Stage.PAYMENT)
HELD = (*EARLY, Stage.SHIPMENT)
# Склад видит подтверждённые заказы: черновик и проверка ему не нужны.
SHIP_VIEW = (*HELD, Stage.CLOSED)
RESERVE_DAYS = 3
RESERVE_JOB = "orders.reserve"
MAX_LINES = 200
MAX_NOTE = 500
MAX_CANCEL_NOTE = 255
MAX_PLACE = 300
SHIP_AHEAD_DAYS = 180  # отгрузку обещают не дальше чем на полгода
PLACES = 8  # сколько прежних адресов клиента подсказывает форма
MAX_MISSING_NOTE = 200
# Раздел «Склад»: очереди и срок списка «Отгружено».
STOCK_VIEWS = ("pick", "packed", "ship", "apart", "done")
DONE_DAYS = 30
MAX_DEFERRAL = 180
MAX_QUANTITY = Decimal("1000000")
MAX_PRICE = Decimal("1000000000")
MAX_LIMIT = Decimal("1000000000000")
CENT = Decimal("0.01")
GRAM = Decimal("0.001")
LIST_LIMIT = 50
ATTENTION_LIMIT = 500  # «Ждут вас»: число раздела — длина списка, поэтому предел далеко (T62)
FREQUENT = 12
LAST_ORDERS = 5  # последние заказы в карточке клиента
# Упаковка в другой единице: 500 г при базовой единице кг дают 0,5 кг.
UNIT_FACTORS = {("г", "кг"): Decimal("0.001"), ("мл", "л"): Decimal("0.001")}
# Проверки заказа. block — заказ не уходит. approval — заказ ждёт решения РОП.
# info — сотрудник видит факт, заказ идёт дальше.
CHECKS = {
    "empty": "block",
    "no_price": "block",
    # Цен нет, потому что в заказе не выбран тип цены (T62, круг 73).
    "no_price_type": "block",
    # Товара больше нет в каталоге: такую строку не принимает и правка (_set_lines).
    "product_gone": "block",
    # Единица товара в 1С уже другая: в накладную ушло бы «100 шт» вместо «100 кг» (T62).
    "unit_changed": "block",
    # Штучный товар заказан дробно: 1,5 шт (T62).
    "whole_pieces": "block",
    # Цена в 1С изменилась, пока черновик лежал: какую брать, решает человек (T62). У заказа на
    # решении РОП это повод, а не запрет: run_checks.
    "price_changed": "block",
    "no_terms": "approval",
    "price_type": "approval",
    "manual_price": "approval",
    "deferral": "approval",
    "credit_limit": "approval",
    "overdue": "approval",
    "docs_always": "approval",
    "stock_unknown": "info",
    # Товара не хватает: остаток 1С минус резерв других заказов меньше строки (S35, D-113).
    "stock_short": "approval",
    # Складам 1С не задан режим документов: остаток не считается (S35, D-113).
    "stock_no_modes": "info",
    # По 1С клиент должен больше, чем по заказам CRM: старый долг или продажа мимо CRM (T71).
    # Заказ он не держит: держать ли, решает владелец (D-316).
    "onec_debt": "info",
}
CANCEL_REASONS = ("client_refused", "no_product", "price", "duplicate", "mistake", "other")
DOC_KINDS = (File.Kind.INVOICE, File.Kind.WAYBILL, File.Kind.OTHER)
# Повод заказа в списке «Ждут вас».
ATTENTION = (
    "returned",
    "refund",
    "missing",
    "onec_failed",
    "drop_waybill",
    "fix_waybill",
    "draft",
    "approve",
    "make_documents",
    "send_documents",
    "reserve_released",
    "box_waits",
    "mark_paid",
    "overdue",
    "ship_late",
    "take_apart",
    "pack",
    "ship",
)
ACTIONS = (
    "edit",
    "submit",
    "approve",
    "draft",
    "cancel",
    "ask_cancel",
    "keep",
    "extend",
    "reduce",
    "upload",
    "onec_bill",
    "onec_sale",
    "onec_buyer",
    "send",
    "handed",
    "pay",
    "unpay",
    "unpack",
    "pack",
    "apart",
    "apart_back",
    "missing",
    "ship",
    "picking",
    "repeat",
    "shipping",
)


# ---------- Доступ ----------

# «Склад работает в CRM» (S65, D-148). Выключено: склад работает по-старому, вне CRM, и отдел
# продаж сам отмечает «Отгружен» и «Товара нет» по своим заказам. Функции склада остаются.
WAREHOUSE_KEY = "warehouse_active"
# Режим накладной в 1С (A-022): False — черновик, проводит бухгалтер; True — CRM проводит.
ONEC_POST_KEY = "onec_post"


def warehouse_active() -> bool:
    row = OrderSetting.objects.filter(key=WAREHOUSE_KEY).first()
    return bool(row and row.value)


def set_warehouse(user, active, *, request=None) -> bool:
    if not has_action(user, "orders.settings"):
        raise ApiProblem(403, "forbidden")
    if not isinstance(active, bool):
        raise ApiProblem(422, "bad_setting")
    before = warehouse_active()
    values = {"value": active, "updated_by": user}
    OrderSetting.objects.update_or_create(key=WAREHOUSE_KEY, defaults=values)
    if before != active:
        record("orders.warehouse_set", actor=user, request=request,
               data={"before": before, "after": active})  # fmt: skip
    return active


def onec_post() -> bool:
    row = OrderSetting.objects.filter(key=ONEC_POST_KEY).first()
    return bool(row and row.value)


def set_onec_post(user, post, *, request=None) -> bool:
    """Режим накладной в 1С: черновик или проведение. Меняет бухгалтерия (A-022)."""
    if not has_action(user, "orders.onec_post"):
        raise ApiProblem(403, "forbidden")
    if not isinstance(post, bool):
        raise ApiProblem(422, "bad_setting")
    before = onec_post()
    OrderSetting.objects.update_or_create(key=ONEC_POST_KEY,
                                          defaults={"value": post, "updated_by": user})  # fmt: skip
    if before != post:
        record("orders.onec_post_set", actor=user, request=request,
               data={"before": before, "after": post})  # fmt: skip
    return post


def can_ship(user) -> bool:
    """«Отгружен» и «Товара нет»: склад, а пока склад не работает в CRM — отдел продаж."""
    if has_action(user, "orders.ship"):
        return True
    return has_action(user, "orders.work") and not warehouse_active()


def _need_ship(user) -> None:
    if not can_ship(user):
        # Склад работает в CRM: эти отметки делает он.
        raise ApiProblem(403, "warehouse_marks")


def visible(user):
    """Заказы, которые видит сотрудник. Менеджер видит свои заказы, склад — подтверждённые."""
    rows = Order.objects.all()
    if has_action(user, "orders.all"):
        return rows
    if has_action(user, "orders.ship"):
        # И заказ, чью коробку склад уже собрал: его отменили или меняют (D-307).
        return rows.filter(Q(stage__in=SHIP_VIEW) | Q(old_box__isnull=False))
    return rows.filter(owner=user)


def get_order(user, order_id: int, *, lock=False) -> Order:
    rows = visible(user).select_related("client", "owner", "price_type")
    if lock:
        rows = rows.select_for_update(of=("self",))
    order = rows.filter(pk=order_id).first()
    if order is None:
        raise ApiProblem(404, "not_found")
    return order


def openable(user, ids) -> set[int]:
    """Какие из заказов ids сотрудник откроет. Ссылку на чужой заказ экран не показывает."""
    return set(visible(user).filter(pk__in=ids).values_list("pk", flat=True)) if ids else set()


def _may_work(user, order: Order) -> bool:
    """Заказ ведёт его менеджер или руководитель, который видит все заказы."""
    if not has_action(user, "orders.work"):
        return False
    return order.owner_id == user.pk or has_action(user, "orders.all")


def _need_work(user, order: Order):
    if not _may_work(user, order):
        raise ApiProblem(403, "forbidden")


def _stage(order: Order, *stages):
    if order.stage not in stages:
        raise ApiProblem(409, "bad_stage")


def _moving(order: Order):
    """Клиент отказался от оплаченного заказа (D-305): собирать, менять и отгружать его не надо."""
    if order.refund_asked_at:
        raise ApiProblem(409, "refund_asked")


def _enter(order: Order, stage: str):
    order.stage, order.stage_at = stage, timezone.now()


# ---------- Условия клиента ----------


def terms_of(client_id: int) -> Terms | None:
    rows = Terms.objects.select_related("price_type", "updated_by")
    return rows.filter(client_id=client_id).first()


def price_types_of(client_ids: list[int]) -> dict[int, dict]:
    """Тип цен из условий клиентов: по нему заказ берёт цены. Тип убрали из 1С — клиента тут нет."""
    live = {kind.pk: kind for kind in catalog.price_types()}
    rows = Terms.objects.filter(client_id__in=client_ids, price_type_id__in=live)
    return {
        client: {"id": kind, "name": live[kind].label}
        for client, kind in rows.values_list("client_id", "price_type_id")
    }


def clients_with_terms():
    """Клиенты, которым РОП утвердил условия: подзапрос номеров."""
    return Terms.objects.values("client_id")


def _decimal(value, *, places: Decimal, low: Decimal, high: Decimal, code: str) -> Decimal:
    try:
        number = Decimal(str(value).replace(" ", "").replace(",", "."))
    except InvalidOperation, ValueError:
        raise ApiProblem(422, code) from None
    if not number.is_finite() or number < low or number > high:
        raise ApiProblem(422, code)
    if number != number.quantize(places, ROUND_HALF_UP) or (places == CENT and not cents(number)):
        raise ApiProblem(422, code)
    return number.quantize(places, ROUND_HALF_UP)


def parse_quantity(value) -> Decimal:
    """Количество в базовой единице: от 1 г до предела строки заказа, 3 знака после запятой."""
    return _decimal(value, places=GRAM, low=GRAM, high=MAX_QUANTITY, code="bad_quantity")


def _deferral(value) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_DEFERRAL:
        raise ApiProblem(422, "bad_deferral")
    return value


def _price_type(value):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ApiProblem(422, "bad_price_type")
    kind = catalog.get_price_type(value)
    if kind is None:
        raise ApiProblem(422, "bad_price_type")
    return kind


def set_terms(user, client_id: int, data: dict, *, request=None) -> Terms:
    """Условия клиента для заказа. Их задаёт РОП или директор: это деньги (limits.md, пункт 6)."""
    client = clients.get_client(client_id)
    kind = _price_type(data.get("price_type_id"))
    deferral = _deferral(data.get("deferral_days", 0))
    limit = _decimal(data.get("credit_limit", "0"), places=CENT, low=Decimal(0), high=MAX_LIMIT,
                     code="bad_credit_limit")  # fmt: skip
    docs = data.get("docs", Terms.Docs.ON_REQUEST)
    if docs not in Terms.Docs.values:
        raise ApiProblem(422, "bad_docs")
    with transaction.atomic():
        terms, made = Terms.objects.select_for_update().get_or_create(client=client)
        need_seen(request, None if made else terms.updated_at)
        before = _terms_out(terms) if terms.updated_by_id else None
        terms.price_type, terms.deferral_days = kind, deferral
        terms.credit_limit, terms.docs, terms.updated_by = limit, docs, user
        terms.save()
        deals.terms_approved(client.pk, actor=user, request=request)
    record("orders.terms_changed", actor=user, request=request, obj=terms,
           data={"client": client.pk, "before": before, "after": _terms_out(terms)})  # fmt: skip
    return terms_of(client.pk)


def join_clients(source_id: int, target_id: int) -> dict | None:
    """Слияние карточек: условия есть у обеих. Одинаковые — остаются 1. Разные решает человек:
    это деньги. Ответ: условия убранной карточки для split_clients."""
    found = Terms.objects.select_for_update().filter(client_id__in=[source_id, target_id])
    rows = {row.client_id: row for row in found}
    if len(rows) < 2:
        return None
    same = _terms_out(rows[source_id])
    if same != _terms_out(rows[target_id]):
        raise ApiProblem(409, "merge_terms")
    rows[source_id].delete()
    return same


def split_clients(client_id: int, data: dict) -> None:
    """Отмена слияния: карточка возвращается со своими условиями, а не с предоплатой."""
    Terms.objects.get_or_create(client_id=client_id, defaults=data)


def _terms_out(terms: Terms) -> dict:
    return {
        "price_type_id": terms.price_type_id,
        "deferral_days": terms.deferral_days,
        "credit_limit": str(terms.credit_limit),
        "docs": terms.docs,
    }


# ---------- Долг по заказам системы ----------


# Клиент ещё должен: возврат на всю сумму закрыл долг, хотя заказ не оплачен (T78).
OWES = ~Q(left_sum=0)


def _unpaid(client_id: int, *, exclude: int | None = None):
    """Отгружено и не оплачено: долг клиента по заказам системы."""
    rows = Order.objects.filter(OWES, client_id=client_id, shipped_at__isnull=False, paid_at=None)
    rows = rows.exclude(stage=Stage.CANCELLED)
    return rows.exclude(pk=exclude) if exclude else rows


def left_of(order: Order) -> Decimal:
    """Сколько клиент ещё должен по заказу: оплату частью, возврат и скидку 1С вычли (T78)."""
    return order.total if order.left_sum is None else order.left_sum


def debt(client_id: int, *, exclude: int | None = None) -> dict:
    """Долг и просрочка клиента по заказам CRM. Долг по 1С — onec_debt (T71)."""
    rows = _unpaid(client_id, exclude=exclude)
    late = rows.filter(due_on__lt=timezone.localdate())
    total = sum(map(left_of, rows), Decimal(0))
    late_sum = sum(map(left_of, late), Decimal(0))
    return {"debt": total, "overdue": late_sum, "overdue_orders": late.count()}


def onec_debt(client_id: int) -> dict:
    """Долг клиента по 1С (T71, D-316): сальдо каждой базы и время, на которое оно верно.
    Минус — аванс клиента. 1С о долге молчит — пусто."""
    found = ledger.debts([client_id]).get(client_id, {})
    return {"onec_debt": found.get(Base.MAIN), "onec_debt_second": found.get(Base.SECOND),
            "onec_debt_at": onec.last_read_at() if found else None}  # fmt: skip


# ---------- Строки и цены ----------


def pack_base(product) -> Decimal | None:
    """Упаковка товара в базовых единицах: «Глазурь (25кг)» при единице кг даёт 25.

    Упаковка в другой единице, которую система не переводит, не даёт упаковки:
    менеджер вводит количество в базовой единице.
    """
    if not product.pack_size:
        return None
    unit = catalog.unit_key(product.unit)
    if product.pack_unit == unit:
        return product.pack_size
    factor = UNIT_FACTORS.get((product.pack_unit, unit))
    if factor is None:
        return None
    base = (product.pack_size * factor).quantize(GRAM, rounding=ROUND_HALF_UP)
    return base if base >= GRAM else None  # упаковка меньше 1 г не считается


def line_amount(quantity: Decimal, price: Decimal | None) -> Decimal:
    """Сумма строки: количество × цена, половина тиына — вверх. 1 правило на всю CRM."""
    if price is None:
        return Decimal(0)
    return (quantity * price).quantize(CENT, rounding=ROUND_HALF_UP)


def _quantity(item: dict, base: Decimal | None) -> tuple[Decimal | None, Decimal]:
    """Количество строки: в упаковках или в базовой единице. Экран показывает оба числа.

    Окно шлёт с упаковками и количество, которое видел человек. Фасовку сменили, пока черновик
    лежал, — верно увиденное число, а не «4 упаковки» нового веса (T62)."""
    if item.get("packs") is not None:
        shown = item.get("quantity")
        if base is None and shown is None:
            raise ApiProblem(422, "bad_quantity")
        packs = _decimal(item["packs"], places=GRAM, low=GRAM, high=MAX_QUANTITY,
                         code="bad_quantity")  # fmt: skip
        quantity = (packs * base).quantize(GRAM, rounding=ROUND_HALF_UP) if base else None
        if shown is not None and parse_quantity(shown) != quantity:
            return None, parse_quantity(shown)
        if quantity < GRAM or quantity > MAX_QUANTITY:
            raise ApiProblem(422, "bad_quantity")
        return packs, quantity
    if item.get("quantity") is None:
        raise ApiProblem(422, "bad_quantity")
    quantity = parse_quantity(item["quantity"])
    return None, quantity


def _set_lines(order: Order, items, *, skip_missing=False, kept=None, units=None) -> int:
    """Строки заказа заново. Цена строки — цена прайса для типа цен заказа или цена человека.

    kept: товар → цена прайса, с которой строка уже стояла. Она остаётся: иначе правка 1 строки
    меняла цену всех остальных, и никто этого не видел (T62). Цену человека сравнивают с новой.

    units: товар → единица, в которой строка уже стояла. Человек вводил количество в ней: пока он
    не увидел новую единицу 1С, строка держит прежнюю, и проверка заказа её останавливает (T62).

    skip_missing: товар пропал из каталога — строку пропустить (повтор заказа).
    Отдаёт число пропущенных строк.
    """
    if not isinstance(items, list) or len(items) > MAX_LINES:
        raise ApiProblem(422, "too_many_lines")
    ids = []
    for item in items:
        if not isinstance(item, dict) or isinstance(item.get("product_id"), bool):
            raise ApiProblem(422, "bad_product")
        if not isinstance(item.get("product_id"), int):
            raise ApiProblem(422, "bad_product")
        ids.append(item["product_id"])
    if len(set(ids)) != len(ids):
        raise ApiProblem(422, "duplicate_line")
    products = catalog.order_products(ids)
    rows, skipped = [], 0
    for item in items:
        product = products.get(item["product_id"])
        if product is None:
            if skip_missing:
                skipped += 1
                continue
            raise ApiProblem(422, "bad_product")
        base = pack_base(product)
        packs, quantity = _quantity(item, base)
        list_price, _ = catalog.price_of(product, order.price_type_id)
        price, manual = list_price, False
        if item.get("price") is not None:
            price = _decimal(item["price"], places=CENT, low=CENT, high=MAX_PRICE,
                             code="bad_price")  # fmt: skip
            manual = price != list_price
        elif list_price is not None and (kept or {}).get(product.pk) is not None:
            price = list_price = kept[product.pk]
        shown = item.get("unit")
        rows.append(
            Line(
                order=order,
                position=len(rows) + 1,
                product=product,
                code=product.code,
                name=product.name,
                unit=shown if shown and shown == (units or {}).get(product.pk) else product.unit,
                pack_base=base,
                pack_label=render.pack_label(product.pack_size, product.pack_unit) if base else "",
                packs=packs,
                quantity=quantity,
                list_price=list_price,
                price=price,
                manual=manual,
                amount=line_amount(quantity, price),
            )
        )
    order.lines.all().delete()
    Line.objects.bulk_create(rows)
    if order.pk:
        library.drop_asks(order.pk, keep=[row.product_id for row in rows])
    return skipped


def _reprice(order: Order):
    """Новый тип цен заказа: строки без ручной цены берут цену прайса этого типа."""
    lines = list(order.lines.all())
    products = catalog.order_products([line.product_id for line in lines])
    for line in lines:
        product = products.get(line.product_id)
        list_price = catalog.price_of(product, order.price_type_id)[0] if product else None
        line.list_price = list_price
        if not line.manual:
            line.price = list_price
        line.manual = line.price is not None and line.price != list_price
        line.amount = line_amount(line.quantity, line.price)
    Line.objects.bulk_update(lines, ["list_price", "price", "manual", "amount"])


def _total(order: Order):
    order.total = order.lines.aggregate(sum=Sum("amount"))["sum"] or Decimal(0)


# ---------- Проверка ----------


def join_products(moves: dict[int, int]) -> None:
    """Строки открытых заказов переходят на главный код товара: {прежний: главный} (T62).

    Код в строке тоже новый: по прежнему склад в 1С товар не найдёт. Закрытый заказ хранит код,
    с которым его отгрузили."""
    rows = Line.objects.filter(
        product_id__in=list(moves), order__stage__in=OPEN, order__shipped_at=None
    )
    rows = list(rows.values_list("pk", "product_id"))
    mains = catalog.order_products({moves[old] for _, old in rows})
    for pk, old in rows:
        main = mains.get(moves[old])
        if main is not None:
            Line.objects.filter(pk=pk).update(product=main, code=main.code)


def gone_products(lines) -> set[int]:
    """Товары строк, которых в каталоге больше нет: сняты в 1С, и записи с тем же названием нет."""
    ids = {line.product_id for line in lines}
    return ids - set(catalog.order_products(ids))


def new_prices(order: Order, lines) -> dict[int, Decimal | None]:
    """Товар → цена 1С, если она уже не та, с которой стоит строка (T62). Нет в прайсе — None.
    Цену человека не трогаем: её и так решает РОП."""
    products = catalog.order_products({line.product_id for line in lines})
    found = {}
    for line in lines:
        product = products.get(line.product_id)
        if product is None or line.manual or line.price is None:
            continue
        now = catalog.price_of(product, order.price_type_id)[0]
        if now != line.price:
            found[line.product_id] = now
    return found


def new_units(lines) -> dict[int, str]:
    """Товар → единица 1С, если она уже не та, в которой стоит количество строки (T62)."""
    now = catalog.units_of({line.product_id for line in lines})
    return {line.product_id: now[line.product_id] for line in lines
            if catalog.other_unit(line.unit, now.get(line.product_id, ""))}  # fmt: skip


def run_checks(order: Order) -> list[dict]:
    """Проверка заказа перед отправкой: что блокирует заказ и что ждёт решения РОП."""
    lines = list(order.lines.all())
    terms = terms_of(order.client_id)
    found: list[dict] = []
    if not lines:
        found.append({"code": "empty"})
    lost = len(gone_products(lines))
    if lost:
        found.append({"code": "product_gone", "lines": lost})
    other = len(new_units(lines))
    if other:
        found.append({"code": "unit_changed", "lines": other})
    parts = sum(1 for line in lines if catalog.by_piece(line.unit) and line.quantity % 1)
    if parts:
        found.append({"code": "whole_pieces", "lines": parts})
    fresh = new_prices(order, lines)
    moved = sum(1 for price in fresh.values() if price is not None)
    if moved:
        found.append({"code": "price_changed", "lines": moved})
    no_price = sum(1 for line in lines if line.price is None)
    if no_price:
        why = "no_price" if order.price_type_id else "no_price_type"
        found.append({"code": why, "lines": no_price})
    if terms is None:
        found.append({"code": "no_terms"})
    else:
        if order.price_type_id != terms.price_type_id:
            found.append({"code": "price_type"})
        if order.deferral_days > terms.deferral_days:
            found.append({"code": "deferral", "days": order.deferral_days,
                          "allowed": terms.deferral_days})  # fmt: skip
        if order.docs == Order.Docs.WITHOUT and terms.docs == Terms.Docs.ALWAYS:
            found.append({"code": "docs_always"})
    manual = sum(1 for line in lines if line.manual and line.price is not None)
    manual += len(fresh) - moved  # цену убрали из прайса: заказ стоит по цене вне прайса
    if manual:
        found.append({"code": "manual_price", "lines": manual})
    owed = debt(order.client_id, exclude=order.pk)
    if order.deferral_days > 0:
        limit = terms.credit_limit if terms else Decimal(0)
        if owed["debt"] + order.total > limit:
            found.append({"code": "credit_limit", "debt": str(owed["debt"]),
                          "limit": str(limit)})  # fmt: skip
    if owed["overdue_orders"]:
        found.append({"code": "overdue", "orders": owed["overdue_orders"],
                      "sum": str(owed["overdue"])})  # fmt: skip
    book = onec_debt(order.client_id)
    sums = [value for value in (book["onec_debt"], book["onec_debt_second"]) if value is not None]
    if sums and max(sums) > owed["debt"]:
        read_at = book["onec_debt_at"]
        found.append({"code": "onec_debt", "sum": str(max(sums)),
                      "at": read_at.isoformat() if read_at else None})  # fmt: skip
    if lines:
        # Остаток 1С (S03) минус резерв других заказов (S35). Среза нет — склад подтвердит сборку.
        state = catalog.stock_state()
        view = stock_view(lines, order.docs, exclude=order.pk) if state == "ready" else {}
        need: dict[int, Decimal] = {}
        for line in lines:
            need[line.product_id] = need.get(line.product_id, Decimal(0)) + line.quantity
        short = sum(1 for product_id, quantity in need.items()
                    if view and quantity > view[product_id][1])  # fmt: skip
        if state == "none":
            found.append({"code": "stock_unknown"})
        elif state == "no_modes":
            found.append({"code": "stock_no_modes"})
        elif short:
            found.append({"code": "stock_short", "lines": short})
    for item in found:
        item["level"] = CHECKS[item["code"]]
        if item["code"] == "price_changed" and order.stage == Stage.CHECK:
            item["level"] = "approval"  # клиенту уже назвали цену: решает РОП
    return found


def _reserved(product_ids, docs: str, *, exclude: int | None = None,
              every_mode: bool = False) -> dict[int, Decimal]:  # fmt: skip
    """Резерв CRM по товарам: строки заказов в резерве и дальше, ещё не отгруженных (S35).

    Склады режимов раздельны — считаются заказы режима docs. Есть общий склад — заказы обоих
    режимов: их резерв уменьшает общий остаток (оценка с запасом при смешанных складах).

    Накладная 1С в заказе списывает товар в 1С (A-025). Срез 1С после накладной уже без этого
    товара: резерв такого заказа не считается, иначе товар списан дважды. Срез до накладной
    товар ещё держит: резерв остаётся. Форма черновика от коннектора (S90) товар не списывает,
    пока срез 1С не знает документ проведённым.

    every_mode: заказы обоих режимов — товар на складе второй базы 1С один на всех (D-169). При
    2 базах резерв «с документами» — только заказы с документами: общий склад не в счёт.

    Резерв снят (D-306) — товар свободен. Оплаченный заказ и собранная коробка держат его всегда."""
    rows = _holding().filter(product_id__in=list(product_ids))
    if not every_mode and (catalog.two_bases() or not catalog.shared_stock()):
        rows = rows.filter(order__docs=docs)
    rows = rows.exclude(order_id=exclude).values("product_id").annotate(total=Sum("quantity"))
    return {row["product_id"]: row["total"] for row in rows}


def own_reserve(order_ids) -> dict[tuple[int, int], Decimal]:
    """Сколько товара держат сами эти заказы: {(заказ, товар): количество}."""
    if not order_ids:
        return {}
    rows = _holding().filter(order_id__in=list(order_ids)).values("order_id", "product_id")
    rows = rows.annotate(total=Sum("quantity"))
    return {(row["order_id"], row["product_id"]): row["total"] for row in rows}


def _holding():
    """Строки заказов, которые сейчас держат товар. Правила — в _reserved."""
    rows = Line.objects.filter(
        Q(order__reserve_released_at=None) | Q(order__paid_at__isnull=False)
        | Q(order__packed_at__isnull=False),
        order__stage__in=HELD, order__shipped_at=None,
    )  # fmt: skip
    read_at = onec.last_read_at()
    if read_at is not None:
        posted = File.objects.filter(kind=File.Kind.WAYBILL, added_at__lte=read_at)
        drafts = onec.draft_files()
        done = ledger.sale_totals(drafts.values())
        posted = posted.exclude(pk__in=[pk for pk, ref in drafts.items() if ref not in done])
        rows = rows.exclude(order_id__in=posted.values("order_id"))
    return rows


# Сверка CRM и 1С (A-033): заказы за столько дней; документ без проведения дольше суток — сигнал.
RECONCILE_DAYS = 90
POST_WAIT = timedelta(days=1)


def onec_reconcile() -> dict:
    """Сверка CRM и 1С после обмена (A-033): документы, суммы, остатки.

    Документы: заказ «с документами» отгружен без накладной (ни из CRM, ни файлом A-025);
    накладная из CRM не проведена в 1С дольше суток. Суммы: сумма проведённой накладной
    не равна сумме заказа.
    Остатки: резерв CRM больше остатка 1С по товару. Данные 1С — из последнего обмена."""
    now = timezone.now()
    orders = list(
        Order.objects.filter(
            docs=Order.Docs.WITH, created_at__gte=now - timedelta(days=RECONCILE_DAYS)
        )
        .exclude(stage__in=[Stage.DRAFT, Stage.CHECK, Stage.CANCELLED])
        .select_related("client")
        .order_by("id")
    )
    tasks = onec.done_sales(order.pk for order in orders)
    totals = ledger.sale_totals(task.onec_ref for task in tasks.values())
    filed = set(
        File.objects.filter(
            kind=File.Kind.WAYBILL, order_id__in=[order.pk for order in orders]
        ).values_list("order_id", flat=True)
    )
    docs = []
    for order in orders:
        task = tasks.get(order.pk)
        row = {"order": order.pk, "client_name": order.client.name, "client_id": order.client_id,
               "crm_sum": order.total, "onec_sum": None,
               "number": task.onec_number if task else ""}  # fmt: skip
        if task is None:
            if order.shipped_at is not None and order.pk not in filed:
                docs.append({**row, "issue": "no_waybill"})
            continue
        posted = totals.get(task.onec_ref)
        if posted is None:
            if task.done_at and now - task.done_at > POST_WAIT:
                docs.append({**row, "issue": "not_posted"})
        elif abs(posted - order.total) > Decimal("0.01"):
            docs.append({**row, "onec_sum": posted, "issue": "sum_differs"})
    stock = []
    if catalog.stock_state() == "ready":
        for docs_mode in (Order.Docs.WITH, Order.Docs.WITHOUT):
            open_lines = Line.objects.filter(order__stage__in=HELD, order__shipped_at=None)
            # 2 базы 1С: склад второй базы держит товар заказов обоих режимов (D-169).
            if not (catalog.two_bases() and docs_mode == Order.Docs.WITHOUT):
                open_lines = open_lines.filter(order__docs=docs_mode)
            names = dict(open_lines.values_list("product_id", "product__name"))
            have, held = _supply(names, docs_mode)
            stock += [
                {"product": names.get(pid, ""), "docs_mode": docs_mode, "reserved": qty,
                 "onec_stock": have.get(pid, Decimal(0))}
                for pid, qty in sorted(held.items()) if qty > have.get(pid, Decimal(0))
            ]  # fmt: skip
    return {"docs": docs, "stock": stock, "apart": _sales_apart(timezone.localdate(now))}


def _sales_apart(today: date) -> list[dict]:
    """Продажи 1С мимо CRM за 90 дней: клиент уже покупает через CRM или у покупателя нет карточки,
    а заказа к реализации нет. В отчёты такая продажа не входит (_before_crm).

    Заказ находим по накладной из CRM, иначе по клиенту и сумме: накладную бухгалтерия провела сама.
    У покупателя без карточки — только по сумме."""
    since = today - timedelta(days=RECONCILE_DAYS)
    rows = ledger.sales_between(since, today)
    before = {row["sale_id"] for row in _before_crm(rows)}
    rows = [row for row in rows if row["sale_id"] not in before]
    linked = onec.sale_orders(row["ref"] for row in rows)
    free = Counter(
        Order.objects.filter(created_at__date__gte=since - timedelta(days=30))
        .exclude(stage__in=[Stage.DRAFT, Stage.CHECK, Stage.CANCELLED])
        .exclude(pk__in=set(linked.values())).values_list("client_id", "total")
    )  # fmt: skip
    found = []
    for row in rows:
        if row["ref"] in linked:
            continue
        keys = (key for key, count in free.items() if count and key[1] == row["total"]
                and row["client_id"] in (None, key[0]))  # fmt: skip
        order = next(keys, None)
        if order is not None:
            free[order] -= 1
            continue
        found.append({"client_name": row["client"], "client_id": row["client_id"],
                      "day": row["day"], "number": row["number"],
                      "onec_sum": row["total"]})  # fmt: skip
    return found[::-1]  # свежие сверху: их ещё помнят


# ---------- Оплаты (T10, T32): чтение заказов и отметка оплаты для модуля payments ----------


def _pay_row(order: Order) -> dict:
    return {
        "id": order.pk,
        "client_id": order.client_id,
        "client": order.client.name,
        "owner_id": order.owner_id,
        "total": order.total,
        "docs": order.docs,
        "created_on": timezone.localtime(order.created_at).date(),
        "shipped_on": timezone.localtime(order.shipped_at).date() if order.shipped_at else None,
        "due_on": order.due_on,
        "deferral_days": order.deferral_days,
        "paid": order.paid_at is not None,
        "paid_sum": order.paid_sum,
        "left_sum": order.left_sum,
        "paid_by_id": order.paid_by_id,
        "cancelled": order.stage == Stage.CANCELLED,
        "goods_back": order.stage == Stage.CLOSED and order.paid_at is None,
    }


def waiting_payment() -> list[dict]:
    """Заказы ждут оплату (T10): предоплата — с резерва, отсрочка — после отгрузки."""
    rows = Order.objects.filter(paid_at=None, stage__in=HELD).filter(
        Q(stage=Stage.PAYMENT) | Q(deferral_days=0)
    )
    return [_pay_row(order) for order in rows.select_related("client").order_by("id")]


def pay_rows(ids) -> dict[int, dict]:
    """Заказы по номерам для оплат (T10): клиент, менеджер, сумма, оплачен ли, отменён ли."""
    rows = Order.objects.filter(pk__in=list(ids)).select_related("client")
    return {order.pk: _pay_row(order) for order in rows}


def shipped_since(day) -> list[dict]:
    """Отгрузки CRM с дня day (T32): заказы с отметкой «Отгружен», кроме отменённых."""
    rows = Order.objects.filter(shipped_at__date__gte=day).exclude(stage=Stage.CANCELLED)
    return [_pay_row(order) for order in rows.select_related("client").order_by("id")]


def stock_view(
    lines, docs: str, *, exclude: int | None = None
) -> dict[int, tuple[Decimal, Decimal]]:
    """Остаток 1С и свободный остаток по товарам строк: {товар: (остаток, свободно)}.

    Остаток — только склады режима документов заказа. Свободно = остаток минус резерв других
    заказов того же режима. Остатки не готовы (catalog.stock_state) — пустой словарь.
    2 базы 1С (D-169): заказ с документами берёт меньшее из «с документами» и «на складе»."""
    if catalog.stock_state() != "ready":
        return {}
    ids = {line.product_id for line in lines}
    stock, held = _supply(ids, docs, exclude=exclude)
    out = {pid: (stock[pid], stock[pid] - held.get(pid, Decimal(0))) for pid in ids}
    if docs == Order.Docs.WITH and catalog.two_bases():
        shelf, every = _supply(ids, Order.Docs.WITHOUT, exclude=exclude)
        out = {
            pid: (min(have, shelf[pid]), min(free, shelf[pid] - every.get(pid, Decimal(0))))
            for pid, (have, free) in out.items()
        }
    return out


def _supply(ids, docs: str, *, exclude: int | None = None) -> tuple[dict, dict]:
    """Остаток 1С и резерв CRM режима документов (S35).

    2 базы 1С (S69, D-169): «без документов» — весь товар второй базы и резерв заказов обоих
    режимов (товар на складе один); «с документами» — официальная база и резерв заказов
    с документами. 1 база — склады режима по выбору владельца платформы (D-113)."""
    if catalog.two_bases():
        if docs == Order.Docs.WITHOUT:
            stock = catalog.base_stock(ids, Base.SECOND)
            return stock, _reserved(ids, docs, exclude=exclude, every_mode=True)
        return catalog.base_stock(ids, Base.MAIN), _reserved(ids, docs, exclude=exclude)
    return catalog.stock_of(ids, docs), _reserved(ids, docs, exclude=exclude)


def stock_both(ids, *, exclude: int | None = None) -> dict[int, tuple[Decimal, Decimal]]:
    """2 базы 1С (S69, D-169): свободно на складе и свободно с документами — оба числа для
    менеджера, чтобы не спрашивать бухгалтерию о документах. «С документами» не больше склада.
    1 база или остатки не готовы — пустой словарь."""
    if catalog.stock_state() != "ready" or not catalog.two_bases():
        return {}
    ids = set(ids)
    shelf, every = _supply(ids, Order.Docs.WITHOUT, exclude=exclude)
    papers, held = _supply(ids, Order.Docs.WITH, exclude=exclude)
    out = {}
    for pid in ids:
        on_shelf = shelf[pid] - every.get(pid, Decimal(0))
        out[pid] = (on_shelf, min(papers[pid] - held.get(pid, Decimal(0)), on_shelf))
    return out


def free_by_docs(ids) -> dict[int, tuple[Decimal, Decimal]]:
    """Свободный остаток для раздела «Товары» (S04): {товар: (без документов, с документами)}.

    Те же правила, что у строки заказа (stock_view): 2 базы — «без документов» это склад второй
    базы минус резерв всех заказов, «с документами» не больше склада; 1 база — склады режима.
    Остатки не готовы — пустой словарь."""
    if catalog.stock_state() != "ready":
        return {}
    rows = [SimpleNamespace(product_id=pid) for pid in ids]
    without = stock_view(rows, Order.Docs.WITHOUT)
    papers = stock_view(rows, Order.Docs.WITH)
    return {row.product_id: (without[row.product_id][1], papers[row.product_id][1]) for row in rows}


def stock_info() -> dict:
    """Состояние остатков 1С для экранов: готовность, 2 базы, время последнего чтения."""
    state = catalog.stock_state()
    return {
        "stock_state": state,
        "two_bases": catalog.two_bases(),
        "stock_at": onec.last_read_at() if state == "ready" else None,
    }


def _levels(found: list[dict]) -> set[str]:
    return {item["level"] for item in found}


# ---------- Черновик ----------


def create(user, client_id: int, *, repeat_of: int | None = None,
           request=None) -> tuple[Order, int]:  # fmt: skip
    """Новый черновик заказа. Тип цен и отсрочку черновик берёт из условий клиента.

    repeat_of: повтор заказа клиента — те же товары и количество по текущим ценам.
    Отдаёт заказ и число строк, которые повтор пропустил: товара больше нет в каталоге.
    """
    client = clients.get_client(client_id)
    source = get_order(user, repeat_of) if repeat_of is not None else None
    if source is not None and source.client_id != client.pk:
        raise ApiProblem(422, "bad_order")
    terms = terms_of(client.pk)
    with transaction.atomic():
        order = Order.objects.create(
            client=client,
            owner=user,
            stage=Stage.DRAFT,
            stage_at=timezone.now(),
            docs=source.docs if source else Order.Docs.WITH,
            price_type=terms.price_type if terms else None,
            deferral_days=terms.deferral_days if terms else 0,
            repeat_of=source,
            created_by=user,
            **_shipping_before(user, client.pk, source),
        )
        skipped = 0
        if source is not None:
            old = list(source.lines.all())
            units = {line.product_id: line.unit for line in old}
            skipped = _set_lines(order, _repeatable(old), skip_missing=True, units=units)
            _total(order)
            order.save(update_fields=["total"])
    record("orders.created", actor=user, request=request, obj=order,
           data={"client": client.pk, "repeat_of": repeat_of, "skipped": skipped})  # fmt: skip
    return order, skipped


def _shipping_before(user, client_id: int, source: Order | None) -> dict:
    """Способ и адрес нового заказа — как в повторяемом или в прошлом заказе клиента (T75).

    Дату не берём: её каждый раз называет клиент. Чужой заказ места не выдаёт: менеджер видит
    только свои, а новый заказ может завести на любого клиента."""
    if source is None or not source.ship_way:
        source = (
            visible(user)
            .filter(client_id=client_id)
            .exclude(Q(stage=Stage.CANCELLED) | Q(ship_way=""))
            .order_by("-id")
            .first()
        )
    return {"ship_way": source.ship_way, "ship_to": source.ship_to} if source else {}


def set_shipping(user, order_id: int, *, ship_on: date | None, way: str, place: str = "",
                 request=None) -> Order:  # fmt: skip
    """Когда и куда везти заказ (T75). Меняет тот, кто ведёт заказ, пока товар не отгружен."""
    if way not in Order.Way.values:
        raise ApiProblem(422, "bad_way")
    place = one_line(place) if way == Order.Way.DELIVERY else ""
    if way == Order.Way.DELIVERY and not place:
        raise ApiProblem(422, "no_place")
    if len(place) > MAX_PLACE:
        raise ApiProblem(422, "too_long")
    with transaction.atomic():
        order = get_order(user, order_id, lock=True)
        _need_work(user, order)
        _stage(order, *OPEN)
        _moving(order)
        if order.shipped_at:
            raise ApiProblem(409, "bad_stage")
        today = timezone.localdate()
        # Прежняя дата могла пройти: правка адреса её не проверяет.
        if ship_on and ship_on != order.ship_on and not (
            today <= ship_on <= today + timedelta(days=SHIP_AHEAD_DAYS)
        ):  # fmt: skip
            raise ApiProblem(422, "bad_ship_date")
        order.ship_on, order.ship_way, order.ship_to = ship_on, way, place
        if order.reserved_until:  # обещали другой день — резерв держится до него
            _hold(order)
        order.save(update_fields=["ship_on", "ship_way", "ship_to", "reserved_until",
                                  "updated_at"])  # fmt: skip
    record("orders.shipping_set", actor=user, request=request, obj=order,
           data={"on": ship_on.isoformat() if ship_on else "", "way": way})  # fmt: skip
    return order


def _places(user, order: Order) -> list[str]:
    """Адреса для подсказки: заказы клиента, которые видит человек, затем адрес из карточки."""
    rows = (
        visible(user)
        .filter(client_id=order.client_id)
        .exclude(ship_to="")
        .order_by("-id")
        .values_list("ship_to", flat=True)[:50]
    )
    found = list(dict.fromkeys(rows))
    card = one_line(order.client.address)
    if card:
        city = order.client.city
        # Склад не знает города клиента: «Абая 5» есть в каждом.
        found.append(card if city.lower() in card.lower() else f"{city}, {card}")
    return list(dict.fromkeys(found))[:PLACES]


def _repeatable(lines: list[Line]) -> list[dict]:
    """Строки повтора: те же упаковки. Упаковки у товара больше нет — то же количество."""
    products = catalog.order_products([line.product_id for line in lines])
    result = []
    for line in lines:
        product = products.get(line.product_id)
        if line.packs is not None and product is not None and pack_base(product) is not None:
            row = {"packs": line.packs}
        else:
            row = {"quantity": line.quantity}
        result.append({"product_id": line.product_id, "unit": line.unit, **row})
    return result


def update(user, order_id: int, data: dict, *, request=None) -> Order:
    """Правка черновика: режим документов, тип цен, отсрочка, заметка, строки."""
    with transaction.atomic():
        order = get_order(user, order_id, lock=True)
        _need_work(user, order)
        _stage(order, Stage.DRAFT)
        need_seen(request, order.updated_at)
        # «Взять новые цены»: строки берут цену 1С на сейчас.
        reprice = bool(data.get("fresh_prices"))
        if "docs" in data:
            if data["docs"] not in Order.Docs.values:
                raise ApiProblem(422, "bad_docs")
            order.docs = data["docs"]
        if "price_type_id" in data:
            kind = _price_type(data["price_type_id"])
            reprice = reprice or (kind.pk if kind else None) != order.price_type_id
            order.price_type = kind
        if "deferral_days" in data:
            order.deferral_days = _deferral(data["deferral_days"])
        if "note" in data:
            order.note = note_text(data["note"], MAX_NOTE)
        if "lines" in data:
            kept = {} if reprice else dict(order.lines.values_list("product_id", "list_price"))
            units = dict(order.lines.values_list("product_id", "unit"))
            _set_lines(order, data["lines"], kept=kept, units=units)
        elif reprice:
            _reprice(order)
        if not _has_quality(order):
            library.drop_asks(order.pk)  # товар без документов: технолог ждал бы зря
        _total(order)
        order.save()
    record("orders.changed", actor=user, request=request, obj=order,
           data={"lines": order.lines.count(), "total": str(order.total)})  # fmt: skip
    return order


def _hold_until(order: Order) -> datetime:
    """Резерв на 3 дня. Клиенту назвали день отгрузки позже — до конца этого дня (D-306): иначе
    обещанный товар ушёл бы другому клиенту."""
    until = timezone.now() + timedelta(days=RESERVE_DAYS)
    if order.ship_on:
        until = max(until, timezone.make_aware(datetime.combine(order.ship_on, time(23, 59))))
    return until


def _hold(order: Order) -> None:
    order.reserved_until, order.reserve_released_at = _hold_until(order), None


def _regain(order: Order) -> bool:
    """Снятый резерв встаёт заново, если товар никто не взял. Замок товара: 2 заказа не получат
    1 остаток одновременно."""
    catalog.lock_products(order.lines.values_list("product_id", flat=True))
    if _taken(order):
        return False
    _hold(order)
    return True


def _awaits_goods(order: Order) -> bool:
    """Товар заказа ещё на складе: о резерве говорят только здесь. Отгрузили, закрыли, отменили —
    «Резерв снят» ничего не просит."""
    return order.stage in HELD and order.shipped_at is None


def _released(order: Order) -> bool:
    """Резерв снят, и товар заказа ничто не держит. Коробка держит: у неё снова есть срок."""
    freed = order.reserve_released_at is not None and order.reserved_until is None
    return freed and _awaits_goods(order)


def _taken(order: Order) -> int:
    """Сколько товаров заказа уже держат другие заказы. Резерв сняли — их мог взять любой.
    Нехватку при отправке решил РОП — её не считаем: он о ней знал."""
    if any(item["code"] == "stock_short" for item in order.checks or []):
        return 0
    lines = list(order.lines.all())
    free = stock_view(lines, order.docs, exclude=order.pk)
    need = Counter()
    for line in lines:
        need[line.product_id] += line.quantity
    return sum(1 for pid, quantity in need.items() if pid in free and quantity > free[pid][1])


def _confirm(order: Order):
    """Заказ подтверждён: система резервирует товар."""
    from apps.demand import service as demand  # спрос зовёт заказы: импорт при вызове

    _enter(order, Stage.RESERVE)
    _hold(order)
    demand.order_took(order, list(order.lines.all()))


def submit(user, order_id: int, *, request=None) -> Order:
    """Отправить заказ: проверка решает, идёт заказ в резерв или ждёт решения РОП."""
    with transaction.atomic():
        order = get_order(user, order_id, lock=True)
        _need_work(user, order)
        _stage(order, Stage.DRAFT)
        need_seen(request, order.updated_at)
        # Замок товаров заказа до конца транзакции: 2 заказа не берут 1 остаток дважды (S35).
        catalog.lock_products(order.lines.values_list("product_id", flat=True))
        found = run_checks(order)
        levels = _levels(found)
        if "block" in levels:
            raise ApiProblem(422, "order_blocked")
        order.checks = found
        order.submitted_at = timezone.now()
        order.approval_note = ""
        order.approved_by, order.approved_at = None, None
        if "approval" in levels:
            _enter(order, Stage.CHECK)
        else:
            _confirm(order)
        order.save()
    record("orders.submitted", actor=user, request=request, obj=order,
           data={"stage": order.stage, "checks": [item["code"] for item in found],
                 "total": str(order.total)})  # fmt: skip
    if order.stage == Stage.RESERVE:
        deals.order_placed(order.client_id)
    return order


def decide(user, order_id: int, *, approve: bool, note: str = "", request=None) -> Order:
    """Решение РОП по заказу на проверке. Возврат в черновик требует причину."""
    note = note_text(note, MAX_NOTE)
    if not approve and not note:
        raise ApiProblem(422, "note_required")
    with transaction.atomic():
        order = get_order(user, order_id, lock=True)
        _stage(order, Stage.CHECK)
        order.approval_note = note
        if approve:
            # Заказ ждал решения: долг, остаток и цены — на сейчас, а не на день отправки (T62).
            catalog.lock_products(order.lines.values_list("product_id", flat=True))
            now = run_checks(order)
            if "block" in _levels(now):
                raise ApiProblem(422, "approve_blocked")
            if "approval" in _levels(now):
                order.checks = now  # поводов не осталось — в записи стоят поводы отправки
            order.approved_by, order.approved_at = user, timezone.now()
            _confirm(order)
        else:
            _enter(order, Stage.DRAFT)
        order.save()
    action = "orders.approved" if approve else "orders.rejected"
    record(action, actor=user, request=request, obj=order,
           data={"checks": [item["code"] for item in order.checks]})  # fmt: skip
    if approve:
        deals.order_placed(order.client_id)
    return order


def _leave_box(order: Order, *, without: int | None = None) -> None:
    """Коробку собрали, а состав сменился или заказ отменили: заказ помнит, что в ней (D-307).

    Звать до правки строк. without — строка, которой в коробке нет: «Товара нет». Прежняя коробка
    ещё не разобрана — в ней лежит то же, что и лежало."""
    if order.packed_at:
        lines = order.lines.exclude(pk=without).order_by("position")
        order.old_box = {
            "at": order.packed_at.isoformat(),
            "lines": [{"code": line.code, "name": line.name, "unit": line.unit,
                       "quantity": str(line.quantity), "pack": _pack_of(line)} for line in lines],
        }  # fmt: skip
        order.apart_at = None
    order.packed_at, order.packed_by = None, None


def _pack_of(line: Line) -> str:
    """Размер упаковки строки. Пусто — товар без упаковки."""
    return str(line.pack_base) if line.pack_base else ""


def _box_out(order: Order, lines: list[Line]) -> dict | None:
    """Прежняя коробка для кладовщика: что выложить и что доложить. Меняют или отменили заказ —
    списка нет: коробку не отдают или разбирают целиком."""
    if not order.old_box:
        return None
    moves = []
    if order.stage in HELD:
        goods, was, now = {}, Counter(), Counter()
        for row in order.old_box["lines"]:
            key = (row["code"], row["unit"])
            goods[key] = {"name": row["name"], "pack": row.get("pack", "")}
            was[key] += Decimal(row["quantity"])
        for line in lines:
            key = (line.code, line.unit)
            goods[key] = {"name": line.name, "pack": _pack_of(line)}
            now[key] += line.quantity
        moves = [{**item, "code": key[0], "unit": key[1], "quantity": now[key] - was[key]}
                 for key, item in goods.items() if now[key] != was[key]]  # fmt: skip
    return {"at": order.old_box["at"], "apart_at": order.apart_at, "moves": moves}


def take_apart(user, order_id: int, *, done: bool = True, request=None) -> Order:
    """Кладовщик разложил коробку отменённого заказа по полкам (D-307). done=False — ошибся."""
    with transaction.atomic():
        order = get_order(user, order_id, lock=True)
        _stage(order, Stage.CANCELLED)
        if not order.old_box:
            raise ApiProblem(409, "bad_stage")
        if bool(order.apart_at) == done:
            return order
        order.apart_at = timezone.now() if done else None
        order.save(update_fields=["apart_at"])
    record("orders.box_apart" if done else "orders.box_back", actor=user, request=request,
           obj=order)  # fmt: skip
    return order


def to_draft(user, order_id: int, *, request=None) -> Order:
    """Менеджер возвращает заказ в черновик до документов 1С. Резерв снимается."""
    with transaction.atomic():
        order = get_order(user, order_id, lock=True)
        _need_work(user, order)
        _stage(order, Stage.CHECK, Stage.RESERVE)
        if order.paid_at:
            raise ApiProblem(409, "bad_stage")
        before = order.stage
        _enter(order, Stage.DRAFT)
        order.reserved_until = None
        order.approved_by, order.approved_at = None, None
        order.approval_note = ""  # заметка к согласию: заказ забрал менеджер, РОП его не возвращал
        _leave_box(order)  # состав изменится: сборка заново
        order.changed_at = timezone.now()  # и документы: прежние — на прежний состав (D-304)
        order.save()
        onec.drop_sales(order.pk, "order_changed")
        onec.stop_print(order.pk)
    record("orders.returned", actor=user, request=request, obj=order, data={"from": before})
    return order


def cancel(user, order_id: int, reason: str, note: str = "", *, drop_waits: bool = False,
           request=None) -> Order:  # fmt: skip
    """Отмена до оплаты и отгрузки. Возврат после отгрузки идёт через рекламацию.
    drop_waits — клиент и товара больше не ждёт (D-327): без этого CRM звала бы его к приходу."""
    from apps.demand import service as demand  # спрос зовёт заказы: импорт при вызове

    if reason not in CANCEL_REASONS:
        raise ApiProblem(422, "bad_reason")
    note = note_text(note, MAX_CANCEL_NOTE)
    with transaction.atomic():
        order = get_order(user, order_id, lock=True)
        _need_work(user, order)
        _stage(order, *OPEN)
        if order.paid_at or order.shipped_at:
            raise ApiProblem(409, "bad_stage")
        order.cancel_reason, order.cancel_note = reason, note
        before = _drop(order)
        if drop_waits:
            demand.refused(user, at=timezone.now(), request=request, order_id=order.pk)
    record("orders.cancelled", actor=user, request=request, obj=order,
           data={"from": before, "reason": reason})  # fmt: skip
    return order


def _drop(order: Order) -> str:
    """Заказ отменён: резерв и накладная, которую 1С ещё не создала, не нужны. Прежний этап."""
    before = order.stage
    _enter(order, Stage.CANCELLED)
    # Просьба исполнена. Иначе заказ пропал бы и из дел: «Удалите накладную в 1С».
    order.reserved_until, order.refund_asked_at = None, None
    _leave_box(order)
    order.save()
    library.drop_asks(order.pk)
    onec.drop_sales(order.pk, "order_cancelled")
    return before


def ask_cancel(user, order_id: int, *, asked: bool = True, reason: str = "", note: str = "",
               drop_waits: bool = False, request=None) -> Order:  # fmt: skip
    """Клиент отказался от оплаченного заказа (D-305).

    Деньги клиента у компании, и сразу отменить такой заказ нельзя. Менеджер просит отмену, заказ
    встаёт у бухгалтерии: «Верните деньги клиенту». Снятая оплата отменяет заказ сама (set_paid).
    asked=False — клиент передумал: заказ идёт дальше с того же места. drop_waits — как в cancel."""
    from apps.demand import service as demand  # спрос зовёт заказы: импорт при вызове

    if asked and reason not in CANCEL_REASONS:
        raise ApiProblem(422, "bad_reason")
    note = note_text(note, MAX_CANCEL_NOTE)
    with transaction.atomic():
        order = get_order(user, order_id, lock=True)
        _need_work(user, order)
        _stage(order, *HELD)
        if not order.paid_at or order.shipped_at:
            raise ApiProblem(409, "bad_stage")
        if asked:
            _moving(order)
        elif not order.refund_asked_at:
            return order  # просьбы уже нет: менять нечего
        before, order.refund_asked_at = order.refund_asked_at, timezone.now() if asked else None
        if not asked:
            demand.refusal_undone(user, at=before, request=request, order_id=order.pk)
        elif drop_waits:
            demand.refused(user, at=order.refund_asked_at, request=request, order_id=order.pk)
        order.cancel_reason, order.cancel_note = (reason, note) if asked else ("", "")
        order.save()
    data = {"reason": reason, "total": str(order.total)} if asked else {}
    record("orders.refund_asked" if asked else "orders.refund_dropped", actor=user,
           request=request, obj=order, data=data)  # fmt: skip
    return order


# Этапы после первого документа: новый состав ведёт заказ за новыми документами.
AFTER_DOCUMENTS = (Stage.DOCUMENTS, Stage.PAYMENT, Stage.SHIPMENT)


def reduce_line(user, order_id: int, line_id: int, quantity, *, wait: bool = False,
                request=None) -> Order:  # fmt: skip
    """Отгрузить меньше, чем заказали (D-304): товара не хватило или клиент берёт меньше.

    Заказ с документами нельзя было ни изменить, ни отгрузить без строки «Товара нет»: оставалось
    отменить его, а оплаченный не отменить. Уменьшение не требует решения РОП: сумма только падает.
    Ноль убирает строку. Документы на прежний состав не годятся: заказ снова в «Резерве», а
    бухгалтерия делает новые. wait — остальное клиент ждёт, иначе нехватка идёт в упущенный спрос.
    """
    from apps.demand import service as demand  # спрос и оплаты зовут заказы: импорт при вызове
    from apps.payments import service as payments

    left = _decimal(quantity, places=GRAM, low=Decimal(0), high=MAX_QUANTITY, code="bad_quantity")
    with transaction.atomic():
        order = get_order(user, order_id, lock=True)
        _need_work(user, order)
        _stage(order, *HELD)
        _moving(order)
        if order.shipped_at:
            raise ApiProblem(409, "bad_stage")
        line = order.lines.filter(pk=line_id).first()
        if line is None:
            raise ApiProblem(404, "not_found")
        was, short = line.quantity, line.missing
        if left >= was:
            raise ApiProblem(422, "not_less")
        if catalog.by_piece(line.unit) and left % 1:
            raise ApiProblem(422, "whole_pieces")
        if not left and order.lines.count() == 1:
            raise ApiProblem(422, "last_line")
        rest = {"order_id": order.pk, "product_id": line.product_id, "quantity": was - left}
        # 1С сменила единицу: число строки введено в прежней, и ждать «20 шт» вместо кг нельзя.
        same = not new_units([line])
        if wait and not same:
            raise ApiProblem(422, "unit_changed")
        if wait:
            demand.add_waiting(user, rest, more=True, request=request)
        elif short and same:
            demand.log_lost(user, {**rest, "reason": "no_stock"}, request=request)
        _leave_box(order)  # лишнее надо выложить: сборка заново
        _less(line, left)
        _total(order)
        order.changed_at = timezone.now()
        if order.paid_sum:  # клиент оплатил часть: остаток долга — от новой суммы
            order.left_sum = max(order.total - order.paid_sum, Decimal(0))
        if order.stage in AFTER_DOCUMENTS:
            _enter(order, Stage.RESERVE)
            order.docs_ready_at, order.docs_handed_at = None, None
        order.save()
        lines = list(order.lines.select_related("product").order_by("position"))
        library.drop_asks(order.pk, keep=[row.product_id for row in lines])
        # Задание коннектор ещё не взял: накладная и счёт создадутся сразу на новый состав.
        for base, _ in _sale_bases(order):
            onec.change_lines(order.pk, base, partial(_doc_lines, lines, base))
        onec.stop_print(order.pk)
    record("orders.line_reduced", actor=user, request=request, obj=order,
           data={"code": line.code, "product": line.name, "was": str(was), "now": str(left),
                 "unit": line.unit, "wait": wait, "total": str(order.total)})  # fmt: skip
    payments.soon()  # остаток долга или переплата — от новой суммы
    return order


def _less(line: Line, left: Decimal) -> None:
    """Новое количество строки. Ноль убирает её, номера остальных идут подряд."""
    if not left:
        order_id = line.order_id
        line.delete()
        rows = list(Line.objects.filter(order_id=order_id).order_by("position", "id"))
        for number, row in enumerate(rows, start=1):
            row.position = number
        Line.objects.bulk_update(rows, ["position"])
        return
    # Целых упаковок не осталось — строка стоит в базовой единице.
    whole = line.packs is not None and line.pack_base and not left % line.pack_base
    line.packs = left / line.pack_base if whole else None
    line.quantity, line.amount = left, line_amount(left, line.price)
    line.missing, line.missing_note = False, ""
    line.missing_at, line.missing_by = None, None
    line.purchase_ordered_at, line.purchase_ordered_by, line.purchase_note = None, None, ""
    line.save()


def _outdated(order: Order, item: File) -> bool:
    """Документ 1С на прежний состав: по такому счёту клиент заплатит не ту сумму (D-304). Счёт на
    другого покупателя клиента (D-331) — тоже прежний."""
    if item.kind == File.Kind.INVOICE and _other_buyer(order, onec.bill_client(item.pk)):
        return True
    return (order.changed_at is not None and item.kind in (File.Kind.INVOICE, File.Kind.WAYBILL)
            and item.added_at < order.changed_at)  # fmt: skip


def _old_waybill(order: Order, task) -> bool:
    """Накладная 1С создана на прежний состав, и новой формы в заказе ещё нет."""
    if order.changed_at is None or order.stage == Stage.CANCELLED or task.status != "done":
        return False
    fresh = order.files.filter(kind=File.Kind.WAYBILL, added_at__gte=order.changed_at)
    if task.base != _own_base(order):  # форму своей базы положила CRM: о второй она не говорит
        fresh = fresh.exclude(added_by=None)
    if fresh.exists():
        return False
    lines = list(order.lines.select_related("product").order_by("position"))
    try:
        now = _doc_lines(lines, task.base)
    except ApiProblem:  # связь с 1С пропала: сверить не с чем
        return True
    return _composition(now) != _composition(task.payload.get("lines", []))


def _composition(lines: list[dict]) -> list[tuple]:
    return sorted((row["product"], Decimal(row["quantity"]), Decimal(row["price"]))
                  for row in lines)  # fmt: skip


def _sale_out(order: Order, base: str) -> dict | None:
    """Накладная 1С в карточке заказа: old — на прежний состав, left — заказ отменён, а она жива,
    gone — её удалили в 1С."""
    task = onec.sale_task(order.pk, base)
    row = onec.sale_view(task)
    if row is None:
        return None
    dead = order.stage == Stage.CANCELLED
    left = dead and any(
        item.pk == task.pk for item in onec.alive_sales([order.pk]).get(order.pk, [])
    )
    gone = task.status == "done" and onec.is_deleted(task)
    return {**row, "old": not gone and _old_waybill(order, task), "left": left, "gone": gone}


def _other_buyer(order: Order, client_ref: str) -> bool:
    """Документ выписан не на того покупателя, которого в заказе выбрал человек (D-331)."""
    now = _buyer_now(order) if order.onec_buyer and client_ref else None
    return now is not None and now.onec_ref != client_ref


def _old_bill(order: Order, task) -> bool:
    """Счёт создан на прежний состав (T88) или на другого покупателя (D-331): клиенту нужен новый,
    а этот остаётся в 1С."""
    if task.file_id is None:  # заказ сменили, пока 1С печатала: форму прежнего счёта не ждём
        return not task.print_form
    item = order.files.filter(pk=task.file_id).first()
    return item is None or _outdated(order, item)


def _bill_out(order: Order) -> dict | None:
    """Счёт на оплату 1С в карточке заказа (T88): old — на прежний состав заказа."""
    task = onec.bill_task(order.pk, _own_base(order))
    row = onec.sale_view(task)
    if row is None:
        return None
    return {**row, "old": task.status == "done" and _old_bill(order, task)}


def extend_reserve(user, order_id: int, *, request=None) -> Order:
    """Резерв ещё на 3 дня: клиент подтвердил заказ, оплата идёт.

    Резерв уже снят — товар мог взять другой заказ: тогда отказ, 1 товар не держат двое (D-306)."""
    with transaction.atomic():
        order = get_order(user, order_id, lock=True)
        _need_work(user, order)
        _stage(order, *HELD)
        _moving(order)
        if order.shipped_at:
            raise ApiProblem(409, "bad_stage")
        # Собранная коробка держит свой товар сама: его никто не взял.
        if order.reserve_released_at and not order.packed_at:
            if not _regain(order):
                raise ApiProblem(409, "stock_taken")
        else:
            _hold(order)
        order.save(update_fields=["reserved_until", "reserve_released_at", "updated_at"])
    record("orders.reserve_extended", actor=user, request=request, obj=order)
    return order


@jobs.handler(RESERVE_JOB, every=3600)
def _reserve_job(payload: dict) -> None:
    """Резерв истёк: система снимает резерв и показывает это менеджеру в списке «Ждут вас».

    Собранная коробка и часть оплаты держат товар (D-306): о коробке менеджеру говорит повод
    «Собран, а срок резерва прошёл»."""
    now = timezone.now()
    due = Order.objects.filter(
        stage__in=HELD, reserved_until__lt=now, paid_at=None, shipped_at=None, packed_at=None,
        paid_sum=0,
    ).values_list("pk", flat=True)  # fmt: skip
    for order_id in list(due):
        with transaction.atomic():
            order = Order.objects.select_for_update().filter(pk=order_id).first()
            # Заказ могли оплатить, отгрузить или продлить между выборкой и замком.
            if order is None or order.stage not in HELD or order.paid_at or order.shipped_at:
                continue
            if order.packed_at or order.paid_sum:
                continue
            if order.reserved_until is None or order.reserved_until >= now:
                continue
            order.reserved_until, order.reserve_released_at = None, now
            order.save(update_fields=["reserved_until", "reserve_released_at", "updated_at"])
        record("orders.reserve_released", obj=order)


# ---------- Документы, оплата, отгрузка ----------


def _after_documents(order: Order):
    """Документы у клиента. Предоплата: заказ ждёт оплату. Отсрочка или оплачено: отгрузка."""
    order.docs_handed_at = timezone.now()
    if order.deferral_days == 0 and order.paid_at is None:
        _enter(order, Stage.PAYMENT)
    else:
        _enter(order, Stage.SHIPMENT)


def _close(order: Order):
    _enter(order, Stage.CLOSED)
    order.closed_at = timezone.now()
    order.reserved_until = None


def _closed(order: Order, user, request):
    """После закрытия заказа: сделка «Новый клиент» на этапе «Первый заказ» получает успех."""
    record("orders.closed", actor=user, request=request, obj=order,
           data={"total": str(order.total)})  # fmt: skip
    deals.first_order_closed(order.client_id)


def add_document(user, order_id: int, *, kind: str, name: str, data: bytes, request=None) -> File:
    """Документ 1С в заказе: счёт, накладная. Первый документ переводит заказ к документам."""
    if kind not in DOC_KINDS:
        raise ApiProblem(422, "bad_file_kind")
    name, mime = channels.check_upload(name, data)
    path = files.save("orders", name, data)
    try:
        with transaction.atomic():
            order = get_order(user, order_id, lock=True)
            item = _attach(order, kind=kind, name=name, path=path, mime=mime, data=data, user=user)
    except Exception:
        files.remove(path)
        raise
    # Имя файла в журнал не идёт: в нём бывает имя клиента.
    record("orders.document_added", actor=user, request=request, obj=order,
           data={"file": item.pk, "kind": kind, "size": len(data)})  # fmt: skip
    return item


def _attach(order: Order, *, kind: str, name: str, path: str, mime: str, data: bytes,
            user) -> File:  # fmt: skip
    """Файл документа в заказе под замком заказа. Первый документ ведёт заказ к документам."""
    _stage(order, *HELD, Stage.CLOSED)
    item = File.objects.create(order=order, kind=kind, name=name, path=path, size=len(data),
                               mime=mime, digest=hashlib.sha256(data).hexdigest(),
                               added_by=user)  # fmt: skip
    if order.stage == Stage.RESERVE:
        _enter(order, Stage.DOCUMENTS)
        order.docs_ready_at = timezone.now()
        order.save()
    return item


def onec_file(token, task_id: int, *, name: str, data: bytes) -> File:
    """Печатная форма документа 1С в заказ (S90, A-043): накладная или счёт от коннектора.

    Повтор задания печати отдаёт уже записанный файл, исправленная накладная кладёт новый.
    Только PDF."""
    if not data.startswith(b"%PDF-"):
        raise ApiProblem(422, "attachment_type")
    name, mime = channels.check_upload(name, data)
    path = files.save("orders", name, data)
    try:
        with transaction.atomic():
            rows = Order.objects.select_for_update()
            order = rows.filter(pk=onec.print_order(task_id)).first()
            task = onec.print_task(task_id, token)
            if task.file_id and task.reprint_at is None:
                files.remove(path)
                return File.objects.get(pk=task.file_id)
            kind = File.Kind.INVOICE if task.doc == "bill" else File.Kind.WAYBILL
            item = _attach(order, kind=kind, name=name, path=path, mime=mime, data=data,
                           user=None)  # fmt: skip
            onec.set_print_file(task, item.pk)
    except Exception:
        files.remove(path)
        raise
    record("orders.onec_file_added", obj=order, data={
        "file": item.pk, "kind": item.kind, "task": task.pk, "token": token.name,
        "size": len(data)})  # fmt: skip
    return item


# Столько накладных коннектор смотрит в 1С за 1 запуск: каждая — 1 запрос.
LOOKS = 20


def onec_looks(base: str) -> list[dict]:
    """Накладные базы, которые бухгалтерия исправляет или удаляет (T82): коннектор смотрит их
    каждый запуск, пока состав не совпадёт с заказом или документ не удалят."""
    since = timezone.now() - timedelta(days=RECONCILE_DAYS)
    dead = Order.objects.filter(stage=Stage.CANCELLED, stage_at__gte=since)
    rows = {order.pk: order for order in Order.objects.filter(stage__in=HELD).exclude(
        changed_at=None)}  # fmt: skip
    found = onec.alive_sales([*rows, *dead.values_list("pk", flat=True)])
    wanted = [
        task
        for pk, tasks in found.items()
        for task in tasks
        if task.base == base and (pk not in rows or _old_waybill(rows[pk], task))
    ]
    wanted.sort(key=lambda task: -task.pk)
    return [{"id": task.pk, "kind": "look", "ref": task.onec_ref} for task in wanted[:LOOKS]]


def onec_looked(token, task_id: int, *, gone: bool, lines: list[dict]) -> bool:
    """Что стоит в накладной 1С сейчас (T82). True — её исправили под нынешний состав заказа:
    в «Нужен документ» её больше нет, а новую форму коннектор напечатает следующим запуском."""
    with transaction.atomic():
        rows = Order.objects.select_for_update()
        order = rows.filter(pk=onec.print_order(task_id)).first()
        task = onec.look_task(task_id, token)
        if gone:
            onec.sale_deleted(task)
            return False
        if order is None or not _old_waybill(order, task):
            return False
        try:
            now = _doc_lines(list(order.lines.order_by("position")), task.base)
        except ApiProblem:  # связь с 1С пропала: сверить не с чем
            return False
        if _composition(now) != _composition(lines):
            return False
        onec.sale_fixed(task, now, print_form=task.base == _own_base(order))
    record("orders.onec_sale_fixed", obj=order, data={
        "task": task.pk, "number": task.onec_number, "base": task.base,
        "token": token.name})  # fmt: skip
    return True


def _own_base(order: Order) -> str:
    """Своя база 1С заказа: с документами — официальная, без документов — вторая (D-171)."""
    return Base.MAIN if order.docs == Order.Docs.WITH else Base.SECOND


def _sale_bases(order: Order) -> list[tuple[str, bool]]:
    """Базы 1С накладной заказа и печать формы (T43, D-171): с документами — официальная и,
    если подключена, вторая; без документов — только вторая. Первая в списке — своя база заказа:
    её форма ложится в заказ. Вторая база не подключена — заказ без документов накладной не
    получает."""
    second = catalog.two_bases()
    if order.docs == Order.Docs.WITH:
        return [(Base.MAIN, True)] + ([(Base.SECOND, False)] if second else [])
    return [(Base.SECOND, True)] if second else []


def _sales_to_queue(order: Order) -> list[tuple[str, bool]]:
    """Базы, где документа заказа нет: задания не было, 1С отказала или документ там удалили."""
    return [
        (base, print_form)
        for base, print_form in _sale_bases(order)
        if (task := onec.sale_task(order.pk, base)) is None
        or task.status == "failed"
        or (task.status == "done" and onec.is_deleted(task))
    ]


def _may_onec(user, order: Order, work: bool) -> bool:
    """Документ 1С по подтверждённому заказу: менеджер — по своему, бухгалтерия — по любому."""
    if not has_action(user, "orders.onec_sale"):
        return False
    if order.stage not in HELD or order.refund_asked_at:
        return False
    return work or has_action(user, "orders.documents")


def _may_onec_sale(user, order: Order, work: bool) -> bool:
    """Кнопка «Создать накладную в 1С» (S10, T43): товар ещё не отгружен.

    1 документ на заказ в каждой базе: кнопка есть, пока в одной из баз заказа документа нет
    (задания не было или 1С отказала)."""
    if order.shipped_at or not _may_onec(user, order, work):
        return False
    return bool(_sales_to_queue(order))


def _may_onec_bill(user, order: Order, work: bool) -> bool:
    """Кнопка «Создать счёт в 1С» (T88): клиент ещё не заплатил. Счёт — в своей базе заказа.

    Новый счёт — когда прежнего нет, 1С отказала или состав заказа с тех пор сменился."""
    if order.paid_at or not _may_onec(user, order, work) or not _sale_bases(order):
        return False
    task = onec.bill_task(order.pk, _own_base(order))
    if task is None or task.status == "failed":
        return True
    return task.status == "done" and _old_bill(order, task)


def _sale_payload(order: Order, lines: list[Line], base: str) -> dict:
    """Задание коннектору базы base: контрагент и строки со ссылками этой базы (T43).

    Контрагент: ссылка клиента, иначе связь по БИН из обмена; во второй базе — её контрагент
    клиента или с той же ссылкой (копия базы). Нет — коннектор найдёт контрагента по
    проверенному БИН или создаст его (S92, A-027)."""
    client = order.client
    main_ref = ledger.buyer_ref(client)
    ref = main_ref if base == Base.MAIN else ledger.client_onec_ref(client.pk, base, main_ref)
    new = {"id": client.pk, "bin": client.bin, "name": client.name}
    if picked := _picked_buyer(order):
        there = ledger.picked_buyer(client.pk, base, picked.pk)
        ref = there.onec_ref if there else ""
        # Во второй базе его ещё нет: коннектор найдёт или создаст его по БИН, как карточку.
        new = {"bin": picked.bin, "name": picked.name}
        if not there and not clients.bin_checked(picked.bin):
            raise ApiProblem(422, "buyer_not_in_second_base")
    if not ref and not new["bin"]:
        raise ApiProblem(422, "client_not_in_onec")
    if not ref and not clients.bin_checked(new["bin"]):
        raise ApiProblem(422, "bad_bin")
    payload = {
        "order": order.pk,
        "client": ref,
        "comment": f"CRM заказ №{order.pk}",
        # Счёт и З-2 печатают это имя: исполнитель, ответственный (T87). Почта вместо имени не идёт.
        "manager": order.owner.get_full_name() if order.owner else "",
        # Режим на момент нажатия (A-022): True — коннектор проводит документ.
        "post": onec_post(),
        "lines": _doc_lines(lines, base),
    }
    if not ref:
        payload["client_new"] = new
    return payload


def _doc_lines(lines: list[Line], base: str) -> list[dict]:
    """Строки документа 1С: товар — ссылкой базы base."""
    refs = catalog.base_refs([line.product_id for line in lines], base)
    if any(line.product_id not in refs for line in lines):
        # Товара нет в базе: в официальной — товар только второй базы (D-169); во второй —
        # обмен ещё не принёс его копию.
        if base == Base.MAIN:
            raise ApiProblem(422, "product_not_in_onec")
        raise ApiProblem(422, "product_not_in_second_base")
    return [{"product": refs[line.product_id], "quantity": str(line.quantity),
             "price": str(line.price)} for line in lines]  # fmt: skip


def _buyers(order: Order) -> list:
    """Из кого выбирать покупателя документов: пусто, когда он 1 (D-331)."""
    found = ledger.buyers_of(order.client_id, _own_base(order))
    return found if len(found) > 1 else []


def _picked_buyer(order: Order):
    """Покупатель документов заказа. У клиента их 2, а человек не выбрал — отказ: счёт на чужое ИП
    клиент не оплатит."""
    now = _buyer_now(order)
    if now is None and _buyers(order):
        raise ApiProblem(422, "choose_buyer")
    return now


def _buyer_now(order: Order):
    """Выбранный покупатель в своей базе заказа."""
    return ledger.picked_buyer(order.client_id, _own_base(order), order.onec_buyer)


def _may_onec_buyer(user, order: Order, work: bool) -> bool:
    """Сменить покупателя можно, пока накладной нет и 1С не готовит счёт."""
    if order.shipped_at or not _may_onec(user, order, work) or not _sale_bases(order):
        return False
    if onec.alive_sales([order.pk]) or onec.papers_in_work(order.pk):
        return False
    return bool(_buyers(order))


def onec_buyer(user, order_id: int, buyer_id: int, request=None) -> Order:
    """На кого 1С выписывает документы заказа (D-331): ТОО или ИП клиента."""
    with transaction.atomic():
        order = get_order(user, order_id, lock=True)
        _set_buyer(user, order, buyer_id, request)
    return order


def _set_buyer(user, order: Order, buyer_id: int | None, request) -> None:
    """Ответ «на кого» приходит и вместе с самим документом: 1 нажатие — 1 запрос."""
    now = _buyer_now(order)
    if buyer_id is None or (now and now.pk == buyer_id):
        return
    if not _may_onec_buyer(user, order, _may_work(user, order)):
        raise ApiProblem(409, "onec_buyer_not_allowed")
    buyer = next((row for row in _buyers(order) if row.pk == buyer_id), None)
    if buyer is None:
        raise ApiProblem(422, "bad_buyer")
    order.onec_buyer = buyer.pk
    onec.stop_print(order.pk)
    papers = order.files.filter(kind__in=(File.Kind.INVOICE, File.Kind.WAYBILL))
    # Документы были на прежнего покупателя: заказ снова ждёт новые, как после уменьшения (D-304).
    gone = [_outdated(order, item) for item in papers]
    if order.stage in AFTER_DOCUMENTS and gone and all(gone):
        _enter(order, Stage.RESERVE)
        order.docs_ready_at, order.docs_handed_at = None, None
    order.save()
    record("orders.onec_buyer_set", actor=user, request=request, obj=order,
           data={"buyer": buyer.name})  # fmt: skip


def _buyers_out(order: Order) -> list[dict]:
    """Покупатели на выбор. last — на него выписали прошлый заказ клиента."""
    rows = _buyers(order)
    if not rows:
        return []
    now = _buyer_now(order)
    before = (
        Order.objects.filter(client_id=order.client_id, onec_buyer__isnull=False)
        .exclude(pk=order.pk)
        .order_by("-pk")
        .first()
    )
    last = before and ledger.picked_buyer(order.client_id, _own_base(order), before.onec_buyer)
    return [{"id": row.pk, "name": row.name, "bin": row.bin, "picked": row == now,
             "last": row == last} for row in rows]  # fmt: skip


def _paper_lines(order: Order) -> list[Line]:
    """Строки заказа, с которыми 1С создаст документ: они есть, с ценой и в единице 1С."""
    lines = list(order.lines.select_related("product").order_by("position"))
    if not lines:
        raise ApiProblem(422, "empty_order")
    if any(line.price is None for line in lines):
        raise ApiProblem(422, "line_without_price")
    # Документ 1С берёт её нынешнюю единицу: «100 кг» стало бы «100 шт» (T62).
    if new_units(lines):
        raise ApiProblem(422, "unit_changed")
    return lines


def onec_bill(user, order_id: int, buyer_id: int | None = None, request=None) -> Order:
    """Задание коннектору: счёт на оплату в своей базе заказа (T88). 1С создаёт документ и
    печатает его, готовый файл ложится в заказ. Проводок у счёта нет."""
    with transaction.atomic():
        order = get_order(user, order_id, lock=True)
        if not _may_onec_bill(user, order, _may_work(user, order)):
            raise ApiProblem(409, "onec_bill_not_allowed")
        _set_buyer(user, order, buyer_id, request)
        base = _own_base(order)
        payload = {**_sale_payload(order, _paper_lines(order), base), "post": False}
        onec.queue_bill(order_id=order.pk, payload=payload, user=user, request=request, base=base)
    return order


def onec_sale(user, order_id: int, buyer_id: int | None = None, request=None) -> Order:
    """Задания коннекторам: непроведённая реализация в 1С по строкам заказа (S10, D-121) — в
    каждой базе заказа, где документа ещё нет (T43). Все задания или ни одного."""
    with transaction.atomic():
        # Замок заказа: правка и отмена в ту же секунду не дают накладной на прежний состав.
        order = get_order(user, order_id, lock=True)
        if not _may_onec_sale(user, order, _may_work(user, order)):
            raise ApiProblem(409, "onec_sale_not_allowed")
        _set_buyer(user, order, buyer_id, request)
        lines = _paper_lines(order)
        wanted = [(base, print_form, _sale_payload(order, lines, base))
                  for base, print_form in _sales_to_queue(order)]  # fmt: skip
        for base, print_form, payload in wanted:
            onec.queue_sale(order_id=order.pk, payload=payload, user=user, request=request,
                            base=base, print_form=print_form)  # fmt: skip
    return order


def send(user, order_id: int, *, file_id: int | None = None, caption: str = "",
         contact_id: int | None = None, channel_id: int | None = None,
         request=None) -> File:  # fmt: skip
    """Файл заказа клиенту в его диалог: копия заказа или документ 1С.

    contact_id — кому из людей клиента. Пусто — на основной телефон карточки. channel_id — с
    какого номера, если с человеком ещё не писали.

    Документ 1С на этапе «Документы» переводит заказ дальше: документы у клиента.
    """
    caption = channels.caption_text(caption)
    with transaction.atomic():
        order = get_order(user, order_id, lock=True)
        _need_work(user, order)
        if order.stage == Stage.CANCELLED:
            raise ApiProblem(409, "bad_stage")
        if file_id is None:
            data = render.order_pdf(_paper(order))
            name = f"Заказ {order.pk}.pdf"
            path = files.save("orders", name, data)
            item = File(order=order, kind=File.Kind.ORDER, name=name, path=path,
                        size=len(data), mime=render.MIME, digest=hashlib.sha256(data).hexdigest(),
                        added_by=user)  # fmt: skip
        else:
            item = order.files.filter(pk=file_id).first()
            if item is None:
                raise ApiProblem(404, "not_found")
            if _outdated(order, item):
                raise ApiProblem(422, "file_outdated")
            data = _read(item)
        try:
            dialog, _ = channels.reach(user, order.client_id, contact_id=contact_id,
                                       channel_id=channel_id, request=request)  # fmt: skip
            message = channels.send_file(user, dialog.pk, name=item.name, data=data,
                                         caption=caption, request=request)  # fmt: skip
        except Exception:
            if item.pk is None:
                files.remove(item.path)
            raise
        item.message_id, item.sent_by, item.sent_at = message.pk, user, timezone.now()
        item.save()
        if item.kind != File.Kind.ORDER and order.stage == Stage.DOCUMENTS:
            _after_documents(order)
            order.save()
    record("orders.sent", actor=user, request=request, obj=order,
           data={"file": item.pk, "kind": item.kind, "dialog": dialog.pk,
                 "digest": item.digest[:16]})  # fmt: skip
    return item


def _quality(user, order: Order, lines) -> dict | None:
    """Документы о качестве товаров заказа (D-310): какие есть, когда ушли клиенту и чего нет.

    «Без документов» — товар без официальных документов (D-119): таких бумаг у него нет."""
    if not lines or not _has_quality(order) or not sees_prices(user):
        return None
    names = {line.product_id: line.name for line in lines}
    papers = library.quality(names)
    sent = channels.library_sent(order.client_id, [item.pk for item in papers]) if papers else {}
    asks = library.asks_of(order.pk)
    theirs = {
        item.pk: [row.pk for row in item.products.all() if row.pk in names] for item in papers
    }
    good = [item for item in papers if not library.expired(item)]
    ready = {pk for item in good for pk in theirs[item.pk]}
    # Документ с истёкшим сроком виден, пока его не сменил новый.
    shown = [item for item in papers if item in good or set(theirs[item.pk]) - ready]
    files_out = [
        {
            "id": item.pk, "title": item.title, "valid_until": item.valid_until,
            "expired": item not in good, "sent_at": sent.get(item.pk),
            "products": [names[pk] for pk in names if pk in theirs[item.pk]],
        }
        for item in shown
    ]  # fmt: skip
    none = []
    for pk, name in names.items():
        if pk in ready:
            continue
        ask = asks.get(pk)
        # Документ был, но его срок вышел или файл убрали: просьба о нём нужна снова.
        state = "" if ask is None or ask.state == "ready" else ask.state
        none.append({"product_id": pk, "name": name, "state": state,
                     "asked_at": ask.asked_at if state else None,
                     "note": ask.note if state else ""})  # fmt: skip
    mine = order.owner_id == user.pk
    fresh = mine and any(row.state != "new" and row.seen_at is None for row in asks.values())
    return {"files": files_out, "none": none, "fresh": fresh}


def _has_quality(order: Order) -> bool:
    return order.docs == Order.Docs.WITH and order.stage != Stage.CANCELLED


def _quality_order(user, order_id: int) -> Order:
    order = get_order(user, order_id, lock=True)
    _need_work(user, order)
    if not _has_quality(order):
        raise ApiProblem(409, "bad_stage")
    return order


def ask_quality(user, order_id: int, product_ids: list[int], *, request=None) -> Order:
    """Клиент ждёт документ о качестве, а в базе его нет: просьба встаёт в «Документах»."""
    with transaction.atomic():
        order = _quality_order(user, order_id)
        mine = set(order.lines.values_list("product_id", flat=True))
        if not product_ids or not set(product_ids) <= mine:
            raise ApiProblem(404, "not_found")
        fresh = library.ask(order.pk, product_ids, actor=user)
    if fresh:
        record("orders.quality_asked", actor=user, request=request, obj=order,
               data={"count": len(fresh)})  # fmt: skip
    return order


def drop_quality(user, order_id: int, *, request=None) -> Order:
    """Документ клиенту больше не нужен: просьба уходит из «Документов»."""
    with transaction.atomic():
        order = _quality_order(user, order_id)
        gone = library.drop_asks(order.pk, answered=False)
    if gone:
        record("orders.quality_dropped", actor=user, request=request, obj=order,
               data={"count": gone})  # fmt: skip
    return order


def see_quality(user, order_id: int) -> None:
    """Менеджер открыл свой заказ: ответы о документах он видит."""
    order = get_order(user, order_id)
    if order.owner_id == user.pk:
        library.see_answers(order.pk)


def quality_news(user) -> list[dict]:
    """Ответы о документах о качестве по заказам этого менеджера: дело экрана дня (D-310)."""
    rows = library.answers(visible(user).filter(owner=user).exclude(stage=Stage.CANCELLED))
    found: dict[int, dict] = {}
    for row in rows:
        entry = found.setdefault(row.order_id, {
            "order_id": row.order_id, "client": row.order.client.name, "ready": 0, "refused": 0,
        })  # fmt: skip
        entry[row.state] += 1
    return list(found.values())


def quality_file(user, order_id: int, file_id: int):
    """Документ о качестве из окна заказа: только документ товара этого заказа."""
    order = get_order(user, order_id)
    lines = list(order.lines.all())
    seen = _quality(user, order, lines)
    if seen is None or file_id not in {item["id"] for item in seen["files"]}:
        raise ApiProblem(404, "not_found")
    item = library.get_file(file_id)
    return library.file_path(item), item.name, item.mime


def send_quality(user, order_id: int, *, file_ids: list[int], caption: str = "",
                 contact_id: int | None = None, channel_id: int | None = None,
                 request=None) -> Order:  # fmt: skip
    """Документы о качестве клиенту в его диалог. Заказ стоит на том же этапе."""
    caption = channels.caption_text(caption)
    with transaction.atomic():
        order = _quality_order(user, order_id)
        papers = library.quality(order.lines.values_list("product_id", flat=True))
        known = {item.pk: item for item in papers}
        wanted = list(dict.fromkeys(file_ids))
        if not wanted or not set(wanted) <= set(known):
            raise ApiProblem(404, "not_found")
        if any(library.expired(known[pk]) for pk in wanted):
            raise ApiProblem(409, "file_expired")
        # Все файлы читаем до первой отправки: потерянный файл не оставит клиента с половиной.
        ready = [library.for_send(pk) for pk in wanted]
        dialog, _ = channels.reach(user, order.client_id, contact_id=contact_id,
                                   channel_id=channel_id, request=request)  # fmt: skip
        for item, data in ready:
            channels.send_file(user, dialog.pk, name=item.name, data=data, caption=caption,
                               library_id=item.pk, request=request)  # fmt: skip
            library.note_sent(item.pk)
            caption = ""  # подпись идёт к первому файлу
    record("orders.quality_sent", actor=user, request=request, obj=order,
           data={"count": len(wanted), "dialog": dialog.pk})  # fmt: skip
    return order


def handed(user, order_id: int, *, request=None) -> Order:
    """Документы клиент получил без системы: на бумаге с водителем или по почте."""
    with transaction.atomic():
        order = get_order(user, order_id, lock=True)
        _need_work(user, order)
        _stage(order, Stage.DOCUMENTS)
        _after_documents(order)
        order.save()
    record("orders.docs_handed", actor=user, request=request, obj=order)
    return order


def _pay(order: Order, user) -> None:
    """Оплата заказа: отгруженный закрывается, предоплата идёт к отгрузке."""
    order.paid_at, order.paid_by = timezone.now(), user
    # Деньги держат товар. Его уже взял другой заказ — «Резерв снят» остаётся у менеджера делом.
    if order.reserve_released_at and not order.shipped_at:
        _regain(order)
    if order.shipped_at:
        _close(order)
    elif order.stage == Stage.PAYMENT:
        _enter(order, Stage.SHIPMENT)
    order.save()


def unpay(user, order_id: int, *, request=None) -> Order:
    """Снять оплату неотгруженного заказа (D-305): отметили по ошибке или деньги вернули клиенту.

    «Проверка оплат» показывает отгрузки и накладные 1С. Предоплаты там ещё нет, и ошибочную
    отметку было негде снять. Отгруженный заказ правят в «Проверке оплат»."""
    from apps.payments import service as payments  # оплаты зовут заказы: импорт при вызове

    with transaction.atomic():
        order = get_order(user, order_id, lock=True)
        _stage(order, *HELD)
        if not order.paid_at or order.shipped_at:
            raise ApiProblem(409, "bad_stage")
        set_paid(order.pk, paid=False, actor=user, source="person", refunded=True,
                 request=request)  # fmt: skip
        payments.order_unpaid(order.pk, user)
    return get_order(user, order_id)


def mark_paid(user, order_id: int, *, request=None) -> Order:
    """Бухгалтерия отмечает оплату в заказе. Оплату из 1С ставит проверка оплат (T32)."""
    with transaction.atomic():
        order = get_order(user, order_id, lock=True)
        _stage(order, *HELD)
        if order.paid_at:
            raise ApiProblem(409, "bad_stage")
        _pay(order, user)
    record("orders.paid", actor=user, request=request, obj=order,
           data={"total": str(order.total), "stage": order.stage})  # fmt: skip
    if order.stage == Stage.CLOSED:
        _closed(order, user, request)
    return order


def unpay_block(user, order_id: int, *, confirmed: bool = False) -> str:
    """Почему этот сотрудник не может снять оплату в «Проверке оплат» (D-305). Пусто — может.

    Зовут внутри транзакции: замок заказа держится, пока отметку не запишут. confirmed — деньги
    уже видны в 1С: это не ошибка сотрудника."""
    order = Order.objects.select_for_update().filter(pk=order_id).first()
    return _unpay_block(user, order, confirmed=confirmed) if order else ""


def _unpay_block(user, order: Order, *, confirmed: bool = False) -> str:
    """Товар ещё на складе: без оплаты такой заказ менеджер отменяет сам, а деньги клиента остались
    бы у компании. Оплату бухгалтерии и 1С снимает бухгалтерия, свою ошибку — кто отметил."""
    if not order.paid_at or order.shipped_at:
        return ""
    if order.refund_asked_at:
        return "refund_in_order"
    if user is None:  # отметку переносит сама CRM
        return "not_your_payment"
    own = order.paid_by_id == user.pk and not confirmed
    return "" if own or has_action(user, "orders.pay") else "not_your_payment"


def set_paid(order_id: int, *, paid: bool, actor=None, source: str = "", refunded: bool = False,
             request=None) -> bool:  # fmt: skip
    """Отметка оплаты из проверки оплат (T32, D-168). Право на строку проверил модуль payments.

    paid=True — как «Отметить оплату» в заказе. paid=False снимает оплату: закрытый заказ и
    предоплата, что ждёт отгрузку, возвращаются на этап «Оплата». Заказ, который просили отменить,
    отменяет только бухгалтерия в самом заказе: refunded (unpay, D-305). actor=None — отметку
    поставила CRM по оплате 1С. Отдаёт True, если заказ изменился."""
    before = ""
    with transaction.atomic():
        order = Order.objects.select_for_update().filter(pk=order_id).first()
        if order is None or (order.paid_at is not None) == paid:
            return False
        if paid:
            if order.stage not in HELD:
                return False
            _pay(order, actor)
        else:
            # Правило стоит здесь, под замком заказа: снять оплату просят и человек, и сборка.
            if order.stage == Stage.CANCELLED or (not refunded and _unpay_block(actor, order)):
                return False
            order.paid_at, order.paid_by, order.closed_at = None, None, None
            if order.refund_asked_at:
                before = _drop(order)
            else:
                # До документов заказ ждёт не оплату: этап остаётся (D-304).
                if order.stage in (Stage.CLOSED, Stage.SHIPMENT):
                    _enter(order, Stage.PAYMENT)
                order.save()
    data = {"total": str(order.total), "stage": order.stage, "source": source}
    record("orders.paid" if paid else "orders.unpaid", actor=actor, request=request, obj=order,
           data=data)  # fmt: skip
    if before:
        record("orders.cancelled", actor=actor, request=request, obj=order,
               data={"from": before, "reason": order.cancel_reason})  # fmt: skip
    if paid and order.stage == Stage.CLOSED:
        _closed(order, actor, request)
    return True


def set_left(order_id: int, *, paid: Decimal, left: Decimal | None) -> None:
    """Часть оплаты и остаток долга из 1С (T78): их считают долг, лимит и напоминание клиенту.
    Время правки заказа не меняется: открытую форму менеджера часть оплаты не закрывает.
    Часть оплаты держит товар, как и вся (D-306): снятый резерв встаёт заново."""
    with transaction.atomic():
        order = Order.objects.select_for_update().get(pk=order_id)
        order.paid_sum, order.left_sum = paid, left
        if paid and order.reserve_released_at and _awaits_goods(order):
            _regain(order)
        order.save(update_fields=["paid_sum", "left_sum", "reserved_until", "reserve_released_at"])


def set_goods_back(order_id: int, *, whole: bool) -> bool:
    """Товар вернули весь (D-317): платить нечего, CRM закрывает отгруженный заказ без отметки
    оплаты. Возврат в 1С отменили или уменьшили — заказ снова ждёт оплату. Отдаёт True, если
    заказ изменился. Сделку «Первый заказ» такое закрытие не выигрывает: продажи не осталось."""
    with transaction.atomic():
        order = Order.objects.select_for_update().filter(pk=order_id).first()
        if order is None or order.paid_at is not None:
            return False
        if whole and order.stage == Stage.PAYMENT and order.shipped_at is not None:
            _close(order)
        elif not whole and order.stage == Stage.CLOSED:
            _enter(order, Stage.PAYMENT)
            order.closed_at = None
        else:
            return False
        order.save()
    record("orders.goods_back" if whole else "orders.goods_kept", obj=order,
           data={"total": str(order.total)})  # fmt: skip
    return True


def mark_shipped(user, order_id: int, *, note: str = "", request=None) -> Order:
    """Кладовщик отмечает отгрузку. Отсрочка: срок оплаты = сегодня + дни отсрочки.

    Склад не работает в CRM (D-148) — отгрузку отмечает отдел продаж по своему заказу."""
    from apps.demand import service as demand  # спрос зовёт заказы: импорт при вызове

    _need_ship(user)
    note = note_text(note, MAX_NOTE)
    with transaction.atomic():
        order = get_order(user, order_id, lock=True)
        _stage(order, Stage.SHIPMENT)
        _moving(order)
        if order.lines.filter(missing=True).exists():
            raise ApiProblem(409, "missing_lines")
        order.shipped_at, order.shipped_by, order.ship_note = timezone.now(), user, note
        if order.packed_at is None:  # отгрузка — заказ собран
            order.packed_at, order.packed_by = order.shipped_at, user
        order.old_box, order.apart_at = None, None
        order.reserved_until = None
        if order.paid_at:
            _close(order)
        else:
            order.due_on = timezone.localdate() + timedelta(days=order.deferral_days)
            _enter(order, Stage.PAYMENT)
        order.save()
        demand.order_took(order, list(order.lines.all()), shipped=True)
    record("orders.shipped", actor=user, request=request, obj=order,
           data={"stage": order.stage, "due_on": str(order.due_on or "")})  # fmt: skip
    if order.stage == Stage.CLOSED:
        _closed(order, user, request)
    deals.refresh_rhythm(order.client_id)  # отгрузка — покупка: ритм клиента новый
    return order


def pack(user, order_id: int, *, packed: bool = True, seen: str | None = None,
         request=None) -> Order:  # fmt: skip
    """Кладовщик отмечает: заказ собран. «Не собран» возвращает заказ в сборку.

    seen — время состава, который он видел (D-307). Пока он собирал или ждал связи, состав могли
    сменить: в коробке лежит прежнее количество. Без seen пишет старая вкладка."""
    with transaction.atomic():
        order = get_order(user, order_id, lock=True)
        _stage(order, *HELD)
        if order.shipped_at:
            raise ApiProblem(409, "bad_stage")
        if packed:
            _moving(order)
            if order.packed_at:
                raise ApiProblem(409, "already_packed")
            if seen is not None and seen != stamp(order.changed_at):
                raise ApiProblem(409, "lines_changed")
            if order.lines.filter(missing=True).exists():
                raise ApiProblem(409, "missing_lines")
            order.packed_at, order.packed_by = timezone.now(), user
            order.old_box, order.apart_at = None, None
            if order.reserve_released_at:  # товар в коробке занят, срок ждёт менеджер (D-306)
                order.reserved_until = _hold_until(order)
        elif order.packed_at is None:
            return order  # уже в сборке: менять нечего
        else:
            order.packed_at, order.packed_by = None, None
            if order.reserve_released_at:  # держала только коробка: товар снова свободен
                order.reserved_until = None
        order.save(update_fields=["packed_at", "packed_by", "old_box", "apart_at",
                                  "reserved_until"])  # fmt: skip
    record("orders.packed" if packed else "orders.unpacked", actor=user, request=request,
           obj=order)  # fmt: skip
    return order


def mark_missing(user, order_id: int, line_id: int, *, missing: bool = True, note: str = "",
                 request=None) -> Order:  # fmt: skip
    """Склад отмечает строку: товара нет. Сборка снимается, менеджер видит повод.

    Склад не работает в CRM (D-148) — отметку делает отдел продаж по своему заказу."""
    _need_ship(user)
    note = note_text(note, MAX_MISSING_NOTE)
    with transaction.atomic():
        order = get_order(user, order_id, lock=True)
        _stage(order, *HELD)
        _moving(order)
        if order.shipped_at:
            raise ApiProblem(409, "bad_stage")
        line = order.lines.filter(pk=line_id).first()
        if line is None:
            raise ApiProblem(404, "not_found")
        line.missing = missing
        line.missing_note = note if missing else ""
        line.missing_at = timezone.now() if missing else None
        line.missing_by = user if missing else None
        # Новая отметка «товара нет» — новая задача закупа (S65, D-147).
        line.purchase_ordered_at, line.purchase_ordered_by, line.purchase_note = None, None, ""
        line.save(
            update_fields=["missing", "missing_note", "missing_at", "missing_by",
                           "purchase_ordered_at", "purchase_ordered_by", "purchase_note"]
        )  # fmt: skip
        if missing and order.packed_at:
            _leave_box(order, without=line.pk)
            order.save(update_fields=["packed_at", "packed_by", "old_box", "apart_at"])
    record("orders.line_missing" if missing else "orders.line_found", actor=user, request=request,
           obj=order, data={"line": line.position, "code": line.code})  # fmt: skip
    return order


# ---------- Закуп по отметке «Товара нет» (S65, D-147) ----------
# Закуп ведут РОП и менеджеры по закупу. Состояния задачи: «ждёт закупа» → «заказан у поставщика»
# (отметка закупщика) → «пришло в 1С» (бухгалтер оприходовал товар; CRM видит поступление сама).


def _receipts(lines) -> dict[int, dict]:
    """Поступления 1С по строкам с отметкой «Заказали»: {строка: {"day", "number"}}."""
    since = {}
    for line in lines:
        if line.missing and line.purchase_ordered_at is not None:
            day = timezone.localtime(line.purchase_ordered_at).date()
            since[line.product_id] = min(day, since.get(line.product_id, day))
    found = ledger.receipts_after(since)
    out = {}
    for line in lines:
        if not line.missing or line.purchase_ordered_at is None:
            continue
        day = timezone.localtime(line.purchase_ordered_at).date()
        # Первое поступление не раньше дня отметки этой строки.
        got = next((row for row in found.get(line.product_id, []) if row["day"] >= day), None)
        if got:
            out[line.pk] = got
    return out


# Что с товаром, которого нет: закупщик не заказал, едет от поставщика, пришёл в 1С.
SUPPLY = ("wait", "ordered", "came")


def _mark_supply(orders: Iterable[Order]) -> None:
    """Ставит заказам supply: худшее состояние их строк «товара нет». Таких строк нет — пусто.

    Товар приходил, а заказ и дальше писал «Товара нет на складе»: менеджер не знал, что пора
    собирать (T62, круг 74)."""
    short = {order.pk: order for order in orders if getattr(order, "missing_count", 0)}
    lines = list(Line.objects.filter(order__in=short, missing=True)) if short else []
    received = _receipts(lines)
    for line in lines:
        state = 2 if line.pk in received else 1 if line.purchase_ordered_at else 0
        order = short[line.order_id]
        order.supply = min(getattr(order, "supply", state), state)


def _purchase_lines() -> list[Line]:
    """Строки «товара нет», закуп по которым не пришёл в 1С. Старые отметки — выше.

    Заказ отменили или просят отменить: закупать для него нечего (T62, круг 89)."""
    live = Q(order__stage__in=HELD, order__refund_asked_at=None)
    rows = list(
        Line.objects.filter(live, missing=True)
        .select_related("order", "order__client", "missing_by", "purchase_ordered_by")
        .order_by("missing_at", "id")
    )
    received = _receipts(rows)
    return [line for line in rows if line.pk not in received]


def purchase_task_count() -> int:
    return len(_purchase_lines())


def purchase_products() -> set[tuple[int, int]]:
    """Что уже стоит в задачах закупа: {(заказ, товар)}."""
    return {(line.order_id, line.product_id) for line in _purchase_lines()}


def purchase_tasks(user) -> list[dict]:
    """Список закупа: товар, количество, заказ, клиент, отметка склада, отметка «Заказали»."""
    if not has_action(user, "orders.purchase"):
        raise ApiProblem(403, "forbidden")
    return [
        {
            "order_id": line.order_id,
            "line_id": line.pk,
            "client": line.order.client.name,
            "docs": line.order.docs,
            "product_id": line.product_id,
            "product": line.name,
            "code": line.code,
            "unit": line.unit,
            "quantity": line.quantity,
            "missing_at": line.missing_at,
            "missing_by": person(line.missing_by),
            "missing_note": line.missing_note,
            "ordered_at": line.purchase_ordered_at,
            "ordered_by": person(line.purchase_ordered_by),
            "note": line.purchase_note,
        }
        for line in _purchase_lines()
    ]


def purchase_ordered(user, order_id: int, line_id: int, *, note: str = "", request=None) -> Order:
    """Закупщик: «Заказали у поставщика». Менеджер видит это в строке заказа."""
    if not has_action(user, "orders.purchase"):
        raise ApiProblem(403, "forbidden")
    note = note_text(note, MAX_MISSING_NOTE)
    with transaction.atomic():
        order = get_order(user, order_id, lock=True)
        line = order.lines.filter(pk=line_id, missing=True).first()
        if line is None:
            raise ApiProblem(404, "not_found")
        if line.purchase_ordered_at is not None:
            raise ApiProblem(409, "purchase_closed")
        line.purchase_ordered_at, line.purchase_ordered_by = timezone.now(), user
        line.purchase_note = note
        line.save(update_fields=["purchase_ordered_at", "purchase_ordered_by", "purchase_note"])
    record("orders.purchase_ordered", actor=user, request=request, obj=order,
           data={"line": line.position, "code": line.code})  # fmt: skip
    return order


def change_purchase(user, order_id: int, line_id: int, *, note: str = "", ordered: bool = True,
                    request=None) -> Order:  # fmt: skip
    """Закупщик меняет заметку (поставщик перенёс срок) или снимает отметку «Заказали»: ошибся
    строкой. Менеджер читает то и другое в строке заказа."""
    if not has_action(user, "orders.purchase"):
        raise ApiProblem(403, "forbidden")
    note = note_text(note, MAX_MISSING_NOTE) if ordered else ""
    with transaction.atomic():
        order = get_order(user, order_id, lock=True)
        line = order.lines.filter(pk=line_id, missing=True).first()
        if line is None or line.purchase_ordered_at is None:
            raise ApiProblem(404, "not_found")
        if ordered and line.purchase_note == note:
            return order
        line.purchase_note = note
        if not ordered:
            line.purchase_ordered_at, line.purchase_ordered_by = None, None
        line.save(update_fields=["purchase_ordered_at", "purchase_ordered_by", "purchase_note"])
    record("orders.purchase_note" if ordered else "orders.purchase_undone", actor=user,
           request=request, obj=order, data={"line": line.position, "code": line.code})  # fmt: skip
    return order


def picking(user, order_id: int) -> tuple[bytes, str]:
    """Лист сборки для склада: товар, упаковки, количество, режим документов. Без цен."""
    order = get_order(user, order_id)
    if not (can_ship(user) or has_action(user, "orders.all")):
        raise ApiProblem(403, "forbidden")
    _stage(order, *SHIP_VIEW)
    return render.picking_pdf(_paper(order)), f"Сборка {order.pk}.pdf"


def copy(user, order_id: int) -> tuple[bytes, str]:
    """Копия заказа для клиента: та же, что уходит в диалог."""
    _need_prices(user)
    order = get_order(user, order_id)
    return render.order_pdf(_paper(order)), f"Заказ {order.pk}.pdf"


def _read(item: File) -> bytes:
    path = files.path_of(item.path)
    if not path.is_file():
        raise ApiProblem(404, "no_file")
    return path.read_bytes()


def file_of(user, order_id: int, file_id: int) -> tuple[Path, str, str]:
    order = get_order(user, order_id)
    item = _papers(user, order).filter(pk=file_id).first()
    if item is None:
        raise ApiProblem(404, "not_found")
    path = files.path_of(item.path)
    if not path.is_file():
        raise ApiProblem(404, "no_file")
    return path, item.name, item.mime


# ---------- Списки ----------


def person(user) -> str:
    """Имя сотрудника для экрана и отчёта: полное имя, иначе почта."""
    return (user.get_full_name() or user.email) if user else ""


def _counted(rows):
    """Число строк и строк «товара нет» — подзапросами: фильтр по строкам не множит счёт."""
    lines = Line.objects.filter(order=OuterRef("pk")).order_by().values("order")
    count = lines.annotate(n=Count("id")).values("n")
    gone = lines.filter(missing=True).annotate(n=Count("id")).values("n")
    return rows.annotate(lines_count=Coalesce(Subquery(count), 0),
                         missing_count=Coalesce(Subquery(gone), 0))  # fmt: skip


def _has_missing():
    return Exists(Line.objects.filter(order=OuterRef("pk"), missing=True))


def _like(text: str, user) -> Q:
    """Заказ по тому, что видно в его строке: клиент, номер, менеджер, адрес доставки, сумма или
    остаток долга. И по телефону клиента — тому, кому открыты клиенты: склад не видит ни
    телефонов, ни сумм и подобрать их поиском не может."""
    found = either(
        text,
        lambda said: (
            clients.named(said, "client__")
            | staff_named(said, "owner__")
            | all_words("ship_to", said)
        ),
    )
    amount = money_text(text) if sees_prices(user) else None
    if amount:  # «пришло 423 550, чей это заказ?» (T62, круг 100)
        found |= Q(total=amount) | Q(left_sum=amount)
    number = record_number(text)
    if number:
        found |= Q(pk=int(number))
    phone = clients.with_phone(text) if "clients" in sections_of(user) else None
    return found if phone is None else found | Q(client__in=phone)


# Очередь склада: ближайшая отгрузка сверху, заказы без даты — после них, кто ждёт дольше (T75).
SOONEST = (F("ship_on").asc(nulls_last=True), "stage_at", "id")


def stock_queue(user, *, view: str = "pick", q: str = "", limit: int = LIST_LIMIT) -> dict:
    """Очереди склада: собрать, собрано, отгрузить, разобрать, отгружено за 30 дней. Без цен.

    Заказ стоит в 1 очереди. Документы и оплата готовы — он в «Отгрузить», даже если не собран.
    «Собрано» — все коробки, что стоят и ждут: и та, чей заказ меняют или просят отменить (D-307).
    """
    if not has_action(user, "orders.ship"):
        raise ApiProblem(403, "forbidden")
    if view not in STOCK_VIEWS:
        raise ApiProblem(422, "bad_view")
    rows = visible(user)
    text = one_line(q)
    if text:
        rows = rows.filter(_like(text, user) | Q(pk__in=onec.numbered(text)))
    # Отмену оплаченного заказа уже попросили (D-305): собирать и везти его не надо.
    live = rows.filter(refund_asked_at=None)
    early = live.filter(stage__in=EARLY, shipped_at=None)
    since = timezone.now() - timedelta(days=DONE_DAYS)
    box = rows.filter(old_box__isnull=False, apart_at=None)
    waits = Q(stage__in=EARLY) | Q(stage=Stage.SHIPMENT, refund_asked_at__isnull=False)
    sets = {
        "pick": early.filter(packed_at=None),
        "packed": rows.filter(waits, packed_at__isnull=False, shipped_at=None)
        | box.filter(stage__in=(Stage.DRAFT, Stage.CHECK)),
        "ship": live.filter(stage=Stage.SHIPMENT, shipped_at=None),
        "apart": box.filter(stage=Stage.CANCELLED),
        "done": rows.filter(shipped_at__gte=since),
    }
    counts = {name: query.count() for name, query in sets.items()}
    order = ("-shipped_at", "-id") if view == "done" else SOONEST
    page = list(_counted(sets[view].select_related("client", "owner")).order_by(*order)[:limit])
    _mark_supply(page)
    prices = sees_prices(user)

    def todo(row: Order) -> list[str]:
        return ["pack"] if view == "ship" and not row.packed_at and not row.missing_count else []

    return {"items": [row_out(row, todo(row), prices=prices) for row in page], "counts": counts}


def sees_prices(user) -> bool:
    """Цены и суммы видит отдел продаж и бухгалтерия. Складу цены не нужны."""
    return has_action(user, "orders.work") or has_action(user, "orders.all")


def _papers(user, order: Order):
    """Файлы заказа, которые видит сотрудник. Кому цены не нужны, тот не видит счёт и копию заказа:
    в них суммы (T62, круг 90). Накладная едет с товаром. Заказ отменили или меняют — файлов нет."""
    if sees_prices(user):
        return order.files.all()
    if order.stage not in SHIP_VIEW:
        return order.files.none()
    return order.files.exclude(kind__in=(File.Kind.ORDER, File.Kind.INVOICE))


def _need_prices(user) -> None:
    """Сводка и продажи клиента — одни суммы: кому цены не нужны, тому они закрыты целиком."""
    if not sees_prices(user):
        raise ApiProblem(403, "forbidden")


def search(user, *, stage: str = "", q: str = "", client_id: int | None = None,
           mine: bool = False, limit: int = LIST_LIMIT, offset: int = 0) -> dict:  # fmt: skip
    """Заказы по этапу, клиенту и номеру. Счётчики и суммы по этапам для воронки."""
    rows = visible(user)
    if mine:
        rows = rows.filter(owner=user)
    if client_id is not None:
        rows = rows.filter(client_id=client_id)
    text = one_line(q)
    # Накладная 1С с набранным номером: строка заказа называет её, иначе непонятно, что нашлось.
    waybills = onec.numbered(text) if text else {}
    prices = sees_prices(user)
    # Клиент платит «по счёту № 15»: по этому номеру бухгалтер находит заказ (T88).
    bills = onec.numbered(text, "bill") if text and prices else {}
    if text:
        rows = rows.filter(_like(text, user) | Q(pk__in=[*waybills, *bills]))
    counts = {
        row["stage"]: {"count": row["count"], "sum": row["sum"] or Decimal(0)}
        for row in rows.values("stage").annotate(count=Count("id"), sum=Sum("total"))
    }
    if stage:
        if stage not in Stage.values:
            raise ApiProblem(422, "bad_stage")
        rows = rows.filter(stage=stage)
    total = rows.count()
    page = list(
        _counted(rows.select_related("client", "owner")).order_by("-id")[offset : offset + limit]
    )
    if not prices:
        counts = {key: {**value, "sum": None} for key, value in counts.items()}
    page = list(page)
    _mark_supply(page)
    items = [
        {
            **row_out(row, prices=prices),
            "waybill": waybills.get(row.pk, ""),
            "bill": bills.get(row.pk, ""),
        }
        for row in page
    ]
    return {"total": total, "counts": counts, "items": items}


def row_out(order: Order, reasons: Iterable[str] = (), *, prices: bool = True) -> dict:
    partly = (
        prices
        and order.left_sum is not None
        and order.paid_at is None
        and order.stage != Stage.CANCELLED
    )
    return {
        "id": order.pk,
        "client_id": order.client_id,
        "client_name": order.client.name,
        "owner": person(order.owner),
        "stage": order.stage,
        "stage_at": order.stage_at,
        "docs": order.docs,
        "deferral_days": order.deferral_days,
        "total": order.total if prices else None,
        # Часть оплаты и остаток долга из 1С. Клиент должен всю сумму или ничего — null.
        "paid_sum": order.paid_sum if partly else None,
        "left_sum": order.left_sum if partly else None,
        "lines": getattr(order, "lines_count", None),
        "missing": getattr(order, "missing_count", 0),
        "supply": SUPPLY[order.supply] if hasattr(order, "supply") else "",
        "packed": order.packed_at is not None,
        "old_box": order.old_box is not None and order.apart_at is None,
        "shipped": order.shipped_at is not None,
        "created_at": order.created_at,
        "due_on": order.due_on,
        "reserved_until": order.reserved_until,
        "reserve_released": _released(order),
        "returned": order.stage == Stage.DRAFT and bool(order.approval_note),
        "refund_asked": order.stage in HELD and order.refund_asked_at is not None,
        "ship_on": order.ship_on,
        "ship_way": order.ship_way,
        "ship_to": order.ship_to,
        "reasons": list(reasons),
    }


def counts(user) -> dict:
    """Числа для представлений раздела: ждут действия, мои заказы, все видимые заказы, клиенты
    в листе ожидания."""
    from apps.demand import service as demand  # спрос зовёт заказы: импорт при вызове

    rows = visible(user)
    return {
        "attention": len(attention(user)),
        "mine": rows.filter(owner=user).count(),
        "all": rows.count(),
        "waiting": demand.waiting_count(user),
    }


def _old_waybills(rows) -> list[int]:
    """Какие из заказов ждут, пока бухгалтерия исправит накладную в 1С."""
    changed = list(rows.filter(changed_at__isnull=False))
    tasks = onec.alive_sales([order.pk for order in changed])
    return [order.pk for order in changed
            if any(_old_waybill(order, task) for task in tasks.get(order.pk, []))]  # fmt: skip


def attention(user) -> list[dict]:
    """Заказы, которые ждут действия этого сотрудника. Порядок — как в ATTENTION.

    У заказа 1 строка, даже когда поводов несколько: собрать и сделать документ — это 1 заказ.
    """
    rows = _counted(visible(user).select_related("client", "owner")).order_by("stage_at", "id")
    found: dict[int, tuple[Order, list[str]]] = {}

    def add(reason: str, query):
        for order in query[:ATTENTION_LIMIT]:
            found.setdefault(order.pk, (order, []))[1].append(reason)

    if has_action(user, "orders.pay"):
        add("refund", rows.filter(refund_asked_at__isnull=False, stage__in=HELD))
    rows = rows.filter(refund_asked_at=None)  # остальным с таким заказом делать нечего
    if has_action(user, "orders.work"):
        mine = rows.filter(owner=user)
        add("returned", mine.filter(stage=Stage.DRAFT).exclude(approval_note=""))
        add("missing", mine.filter(_has_missing(), stage__in=HELD, shipped_at=None))
    # 1С отказала через минуты после нажатия: человек уже ушёл из заказа и ждал документ (T62).
    refused = rows.none()
    if has_action(user, "orders.onec_sale"):
        sales = Q(pk__in=onec.refused_sales(), shipped_at=None)
        bills = Q(pk__in=onec.refused_bills(), paid_at=None)
        refused = rows.filter(sales | bills, stage__in=HELD)
        if not has_action(user, "orders.documents"):
            refused = refused.filter(owner=user)
        add("onec_failed", refused)
    if has_action(user, "orders.documents"):
        # Заказ отменён, а накладная в 1С осталась: товар и долг числятся за клиентом (D-304).
        since = timezone.now() - timedelta(days=RECONCILE_DAYS)
        gone = rows.filter(stage=Stage.CANCELLED, stage_at__gte=since)
        add(
            "drop_waybill",
            gone.filter(pk__in=list(onec.alive_sales(gone.values_list("pk", flat=True)))),
        )
        add("fix_waybill", rows.filter(pk__in=_old_waybills(rows.filter(stage__in=HELD))))
    if has_action(user, "orders.work"):
        add("draft", rows.filter(owner=user, stage=Stage.DRAFT, approval_note=""))
    if has_action(user, "orders.approve"):
        add("approve", rows.filter(stage=Stage.CHECK))
    if has_action(user, "orders.documents") or has_action(user, "orders.onec_sale"):
        # Документ, который 1С делает сейчас, придёт сам: второй раз за него не берутся.
        waits = rows.filter(stage=Stage.RESERVE).exclude(pk__in=onec.busy_orders())
        waits = waits.exclude(pk__in=refused.values("pk"))  # «1С не создала документ» — о том же
        if not has_action(user, "orders.documents"):  # менеджер: свой заказ, где кнопка есть (T88)
            # Товара нет — сначала решают, что с ним: состав ещё сменится.
            waits = waits.filter(owner=user).exclude(_has_missing())
            if not catalog.two_bases():
                waits = waits.exclude(docs=Order.Docs.WITHOUT)
        # Накладная в 1С есть, но на прежний состав: новую CRM не создаст, эту правит бухгалтерия.
        old = _old_waybills(waits)
        add("make_documents", waits.exclude(pk__in=old))
    if has_action(user, "orders.work"):
        mine = rows.filter(owner=user)
        add("send_documents", mine.filter(stage=Stage.DOCUMENTS))
        add("reserve_released", mine.filter(stage__in=HELD, reserve_released_at__isnull=False,
                                            reserved_until=None, shipped_at=None))  # fmt: skip
        # Коробка стоит, клиент не платит и не забирает: продлить или отменить решает менеджер.
        stale = mine.filter(stage__in=HELD, paid_at=None, shipped_at=None,
                            reserved_until__lt=timezone.now())  # fmt: skip
        add("box_waits", stale.filter(packed_at__isnull=False))
    if has_action(user, "orders.pay"):
        add("mark_paid", rows.filter(stage=Stage.PAYMENT))
    if has_action(user, "orders.work"):
        add("overdue", rows.filter(OWES, owner=user, stage=Stage.PAYMENT,
                                   due_on__lt=timezone.localdate()))  # fmt: skip
        # Клиенту обещали день, а товар на складе: менеджер торопит или называет другой (T75).
        add("ship_late", rows.filter(owner=user, stage__in=HELD, shipped_at=None,
                                     ship_on__lt=timezone.localdate()))  # fmt: skip
    soon = rows.order_by(*SOONEST)
    if has_action(user, "orders.ship"):
        # Коробка отменённого заказа стоит, а товар в ней уже свободен для других (D-307).
        add("take_apart", rows.filter(stage=Stage.CANCELLED, old_box__isnull=False, apart_at=None))
        # Оплаченный, но не собранный заказ ждёт 2 дел: метки те же, что в очереди «Отгрузить».
        add("pack", soon.filter(stage__in=HELD, shipped_at=None, packed_at=None)
            .exclude(_has_missing()))  # fmt: skip
        add("ship", soon.filter(stage=Stage.SHIPMENT).exclude(_has_missing()))
    elif can_ship(user):
        # Склад не работает в CRM: отгрузку своих заказов отмечает отдел продаж (D-148).
        add("ship", soon.filter(stage=Stage.SHIPMENT).exclude(_has_missing()))
    prices = sees_prices(user)
    _mark_supply(order for order, _ in found.values())
    return [row_out(order, reasons, prices=prices) for order, reasons in found.values()]


def client_summary(user, client_id: int) -> dict:
    """Заказы в карточке клиента: условия, долг, последние заказы, частые товары."""
    _need_prices(user)
    client = clients.get_client(client_id)
    terms = terms_of(client.pk)
    owed = debt(client.pk)
    # Свободный лимит (A-035): лимит минус долг, не меньше 0. Лимит 0 — отсрочки в долг нет,
    # свободно 0. Условий нет — нет и лимита: None.
    free = max(terms.credit_limit - owed["debt"], Decimal(0)) if terms else None
    own = visible(user).filter(client=client)
    last = list(_counted(own.select_related("client", "owner")).order_by("-id")[:LAST_ORDERS])
    _mark_supply(last)
    return {
        "client_id": client.pk,
        "client_name": client.name,
        "terms": terms_view(terms),
        **owed,
        **onec_debt(client.pk),
        "free_limit": free,
        "orders": [row_out(row) for row in last],
        # Сколько всего: экран показывает последние и раскрывает остальные (T62, круг 66).
        "orders_total": own.count(),
        "frequent": frequent(client.pk),
        "rhythm": deals.rhythm_view(client.pk),
        "value": _value(client.pk),
        "can_terms": has_action(user, "orders.terms"),
        "can_order": has_action(user, "orders.work"),
    }


def _value(client_id: int) -> dict | None:
    """Ценность клиента: сумма отгрузок за год, класс ABC и день первой покупки. Не покупал — None.
    Класс считают «Отчёты»: у карточки и у отчёта он один."""
    from apps.reports import service as reports  # отчёты зовут заказы: импорт при вызове

    since = first_shipments().get(client_id)
    if since is None:
        return None
    return {**reports.client_class(client_id), "since": since}


def terms_view(terms: Terms | None) -> dict | None:
    if terms is None:
        return None
    return {
        "price_type_id": terms.price_type_id,
        "price_type": terms.price_type.label if terms.price_type else "",
        "deferral_days": terms.deferral_days,
        "credit_limit": terms.credit_limit,
        "docs": terms.docs,
        "updated_by": person(terms.updated_by),
        "updated_at": terms.updated_at,
    }


def frequent(client_id: int) -> list[dict]:
    """Частые товары клиента: чаще берёт — выше. Заказы CRM, а до CRM — реализации 1С за год
    (D-248): в первый месяц менеджер видит то, что клиент и так берёт."""
    today = timezone.localdate()
    times, last = Counter(), {}
    rows = _onec_lines(today - timedelta(days=364), today, "", client_ids=[client_id])
    for (product_id, _), row in {(row["product_id"], row["sale_id"]): row for row in rows}.items():
        times[product_id] += 1
        last[product_id] = (0, row["sale_id"], None, row["quantity"])
    lines = (
        Line.objects.filter(order__client_id=client_id)
        .exclude(order__stage__in=(Stage.CANCELLED, Stage.DRAFT))
        .order_by("order_id", "-position")
        .values_list("product_id", "order_id", "packs", "quantity")
    )
    for (product_id, order_id), line in {(row[0], row[1]): row for row in lines}.items():
        times[product_id] += 1
        last[product_id] = (1, order_id, line[2], line[3])
    products = catalog.order_products(times)
    # Равное число покупок: выше товар, который брали позже.
    order = sorted(products, key=lambda pk: (-times[pk], -last[pk][0], -last[pk][1], pk))
    return [
        {"product_id": pk, "name": products[pk].name, "orders": times[pk],
         "packs": last[pk][2], "quantity": last[pk][3]}
        for pk in order[:FREQUENT]
    ]  # fmt: skip


def purchases(client_id: int) -> list[dict]:
    """История покупок клиента для ритма (A-045): реализации 1С и отгрузки CRM без двойного счёта.

    1С — главная книга: заказ «с документами» уже есть в 1С реализацией. Отгрузка CRM считается,
    если заказ «без документов» или отгружен позже последней реализации 1С (обмен ещё не дошёл).
    Ответственный — менеджер последнего заказа CRM клиента; у реализации 1С менеджера нет.
    ordered_at — когда создан заказ, по которому известен ответственный."""
    rows = list(
        Order.objects.filter(client_id=client_id, shipped_at__isnull=False)
        .exclude(stage=Stage.CANCELLED)
        .prefetch_related("lines")
        .order_by("shipped_at", "id")
    )
    sales = ledger.client_sales(client_id)
    last_1c = sales[-1]["day"] if sales else None
    # Вторая база ведёт и продажи «без документов» (D-119): такой заказ в ней уже есть.
    apart = ledger.book() == Base.MAIN
    shipped = [
        (timezone.localtime(order.shipped_at).date(), order)
        for order in rows
        if (apart and order.docs == Order.Docs.WITHOUT) or last_1c is None
        or timezone.localtime(order.shipped_at).date() > last_1c
    ]  # fmt: skip
    ids = {line.product_id for _, order in shipped for line in order.lines.all()}
    ids |= {pk for sale in sales for pk in sale["product_ids"]}
    groups = catalog.groups_of(ids)
    owner, ordered_at = (rows[-1].owner_id, rows[-1].created_at) if rows else (None, None)
    found = [
        {"day": day, "total": order.total, "owner_id": order.owner_id,
         "ordered_at": order.created_at,
         "groups": frozenset(groups[line.product_id] for line in order.lines.all()
                             if groups.get(line.product_id))}
        for day, order in shipped
    ] + [
        {"day": sale["day"], "total": sale["total"], "owner_id": owner, "ordered_at": ordered_at,
         "groups": frozenset(groups[pk] for pk in sale["product_ids"] if groups.get(pk))}
        for sale in sales
    ]  # fmt: skip
    return sorted(found, key=lambda item: item["day"])


def on_the_way(client_ids) -> set[int]:
    """Клиенты с подтверждённым заказом, который ещё не отгружен: они купили, товар в пути."""
    rows = Order.objects.filter(client_id__in=list(client_ids), shipped_at=None)
    rows = rows.exclude(stage__in=(Stage.DRAFT, Stage.CHECK, Stage.CLOSED, Stage.CANCELLED))
    return set(rows.values_list("client_id", flat=True))


def clients_in_work():
    """Клиенты с подтверждённым заказом, который ещё не закрыт: подзапрос номеров."""
    done = (Stage.DRAFT, Stage.CHECK, Stage.CLOSED, Stage.CANCELLED)
    return Order.objects.exclude(stage__in=done).values("client_id")


def purchase_clients() -> list[int]:
    """Клиенты с отгруженным заказом CRM или реализацией 1С."""
    rows = Order.objects.filter(shipped_at__isnull=False).exclude(stage=Stage.CANCELLED)
    return sorted(set(rows.values_list("client_id", flat=True)) | ledger.sale_client_ids())


# ---------- Поиск товара и клиента для формы ----------


def find_products(query: str, price_type_id: int | None, *, product_id: int | None = None,
                  docs: str = Order.Docs.WITH):  # fmt: skip
    """Товары для строки заказа с ценой типа цен заказа, упаковкой и свободным остатком 1С
    режима документов заказа (S35, A-040).

    product_id: 1 товар по номеру — кнопка «Часто берёт».
    """
    if product_id is not None:
        found = catalog.order_products([product_id]).get(product_id)
        rows = [found] if found else []
    else:
        rows, _ = catalog.search_products(query, limit=catalog.PICK_ROWS)
    view = stock_view([SimpleNamespace(product_id=row.pk) for row in rows], docs) if rows else {}
    both = stock_both([row.pk for row in rows]) if rows else {}
    return [product_out(product, price_type_id, view.get(product.pk), both.get(product.pk))
            for product in rows]  # fmt: skip


def product_out(product, price_type_id: int | None, stock=None, both=None) -> dict:
    price, period = catalog.price_of(product, price_type_id)
    base = pack_base(product)
    return {
        "stock": stock[0] if stock else None,
        "free": stock[1] if stock else None,
        # 2 базы 1С (D-169): свободно на складе и с документами. 1 база — None.
        "free_shelf": both[0] if both else None,
        "free_docs": both[1] if both else None,
        "id": product.pk,
        "code": product.code,
        "name": product.name,
        "unit": product.unit,
        "group": product.group_name,
        "pack_base": base,
        "pack_label": render.pack_label(product.pack_size, product.pack_unit) if base else "",
        "price": price,
        "price_date": period,
    }


# ---------- Карточка заказа ----------


def allowed(user, order: Order) -> list[str]:
    """Действия, которые этот сотрудник может сделать с заказом сейчас."""
    work = _may_work(user, order)
    stage = order.stage
    if order.refund_asked_at and stage in HELD:
        # Просят отменить (D-305): дальше шаг бухгалтерии или ведущего заказ, если клиент передумал.
        can = {"keep"} if work else set()
        if has_action(user, "orders.pay"):
            can.add("unpay")
        return [action for action in ACTIONS if action in can]
    # «Отгружен» и «Товара нет»: склад или, пока склад не работает в CRM, кто ведёт заказ.
    ship = has_action(user, "orders.ship") or (work and can_ship(user))
    can = set()
    if work and stage == Stage.DRAFT:
        can |= {"edit", "submit"}
    if work and stage in OPEN and not order.shipped_at:
        can.add("shipping")
    if has_action(user, "orders.approve") and stage == Stage.CHECK:
        can.add("approve")
    if work and stage in (Stage.CHECK, Stage.RESERVE) and not order.paid_at:
        can.add("draft")
    if work and stage in OPEN and not order.paid_at and not order.shipped_at:
        can.add("cancel")
    if work and stage in HELD and not order.shipped_at:
        can |= {"extend", "reduce"}
        if order.paid_at:
            can.add("ask_cancel")
    if has_action(user, "orders.documents") and stage in (*HELD, Stage.CLOSED):
        can.add("upload")
    if _may_onec_sale(user, order, work):
        can.add("onec_sale")
    if _may_onec_bill(user, order, work):
        can.add("onec_bill")
    if _may_onec_buyer(user, order, work):
        can.add("onec_buyer")
    if work and stage != Stage.CANCELLED:
        can.add("send")
    if work and stage == Stage.DOCUMENTS:
        can.add("handed")
    if has_action(user, "orders.pay") and stage in HELD:
        # Оплату отгруженного заказа снимают в «Проверке оплат».
        if not order.paid_at:
            can.add("pay")
        elif not order.shipped_at:
            can.add("unpay")
    if ship and stage in HELD and not order.shipped_at:
        can.add("missing")
        # Строка «товара нет»: сервер не примет ни сборку, ни отгрузку, поэтому и не предлагает.
        whole = not order.lines.filter(missing=True).exists()
        if has_action(user, "orders.ship"):
            if order.packed_at:
                can.add("unpack")
            elif whole:
                can.add("pack")
        if whole and stage == Stage.SHIPMENT:
            can.add("ship")
    if has_action(user, "orders.ship") and stage == Stage.CANCELLED and order.old_box:
        can.add("apart_back" if order.apart_at else "apart")
    if (ship or has_action(user, "orders.all")) and stage in SHIP_VIEW:
        can.add("picking")
    if has_action(user, "orders.work") and stage != Stage.DRAFT:
        can.add("repeat")
    return [action for action in ACTIONS if action in can]


def _swaps(order: Order, lines, stock) -> dict[int, list[dict]]:
    """Замены для строк черновика, где свободного остатка не хватает (S35, D-141).

    Форма показывает только замены со свободным остатком того же режима документов."""
    if order.stage != Stage.DRAFT:
        return {}
    short = [line.product_id for line in lines
             if line.product_id in stock and stock[line.product_id][1] < line.quantity]  # fmt: skip
    found = catalog.substitutes(short) if short else {}
    ids = {item.pk for items in found.values() for item in items}
    if not ids:
        return {}
    free = stock_view([SimpleNamespace(product_id=pk) for pk in ids], order.docs, exclude=order.pk)
    out = {}
    for product_id, items in found.items():
        rows = [{"product_id": item.pk, "code": item.code, "name": item.name, "unit": item.unit,
                 "free": free[item.pk][1]}
                for item in items if item.pk in free and free[item.pk][1] > 0]  # fmt: skip
        if rows:
            out[product_id] = rows
    return out


def _line_out(line: Line, *, prices: bool = True, stock=None, swaps=None, received=None,
              both=None, gone=frozenset(), moved=None, units=None) -> dict:  # fmt: skip
    held = (stock or {}).get(line.product_id)
    pair = (both or {}).get(line.product_id)
    return {
        "id": line.pk,
        "position": line.position,
        "product_id": line.product_id,
        "code": line.code,
        "name": line.name,
        "unit": line.unit,
        "pack_base": line.pack_base,
        "pack_label": line.pack_label,
        "packs": line.packs,
        "quantity": line.quantity,
        "list_price": line.list_price if prices else None,
        "price": line.price if prices else None,
        "manual": line.manual,
        "amount": line.amount if prices else None,
        # Товара больше нет в каталоге: черновик с такой строкой не сохранить и не отправить.
        "gone": line.product_id in gone,
        # Цена 1С изменилась, пока заказ не ушёл в резерв: экран показывает обе (T62).
        "price_now": (moved or {}).get(line.product_id) if prices else None,
        # Единица 1С уже другая: количество строки введено в прежней (T62).
        "unit_now": (units or {}).get(line.product_id),
        "missing": line.missing,
        "missing_note": line.missing_note,
        "missing_at": line.missing_at,
        # Задача закупа (S65, D-147): «Заказали у поставщика», затем поступление 1С.
        "purchase_ordered_at": line.purchase_ordered_at,
        "purchase_ordered_by": person(line.purchase_ordered_by),
        "purchase_note": line.purchase_note,
        "purchase_received": (received or {}).get(line.pk),
        # Остаток 1С и свободный остаток (S35). Среза остатков нет — None.
        "stock": held[0] if held else None,
        "free": held[1] if held else None,
        # 2 базы 1С (D-169): свободно на складе и с документами — менеджер видит оба числа.
        "free_shelf": pair[0] if pair else None,
        "free_docs": pair[1] if pair else None,
        # Замены со свободным остатком, когда товара не хватает (S35).
        "substitutes": (swaps or {}).get(line.product_id, []),
    }


# Сколько записей журнала читает история заказа и сколько строк показывает.
STORY_READ, STORY_SHOWN = 500, 30


def _story(order: Order, prices: bool) -> list[dict]:
    """История заказа: новые строки сверху. Правки 1 человека подряд — 1 строка с их числом.

    Автосохранение пишет запись на каждую правку: 14 строк «Изменён» закрывали остальное, а после
    30 правок из истории пропадало, кто и когда создал заказ (T62). Журнал хранит каждую запись."""
    rows: list[dict] = []
    for item in history(order, limit=STORY_READ):
        actor = person(item.actor) or item.actor_email
        changed = item.action == "orders.changed"
        last = rows[-1] if rows else None
        if changed and last and (last["action"], last["actor"]) == (item.action, actor):
            last["times"] += 1
            continue
        total = item.data.get("total") if changed and prices else None
        cut = item.data if item.action == "orders.line_reduced" and "product" in item.data else None
        rows.append({"action": item.action, "actor": actor, "at": item.created_at,
                     "times": 1, "total": total, "cut": cut})  # fmt: skip
    # Начало заказа видно всегда, даже если строк больше предела.
    return rows if len(rows) <= STORY_SHOWN else [*rows[: STORY_SHOWN - 1], rows[-1]]


def _reasons(order: Order) -> list[dict]:
    """Проверка заказа на экране. Черновик и заказ на решении РОП проверяются сейчас: долг и
    остаток меняются каждый день, а РОП решал по дню отправки (T62). Дальше стоят поводы решения.
    """
    return run_checks(order) if order.stage in (Stage.DRAFT, Stage.CHECK) else order.checks


def view(user, order: Order) -> dict:
    from apps.demand import service as demand  # спрос зовёт заказы: импорт при вызове

    files = list(_papers(user, order).select_related("added_by", "sent_by"))
    states = channels.message_states([item.message_id for item in files])
    prices = sees_prices(user)
    lines = list(order.lines.select_related("purchase_ordered_by"))
    # Товар уехал или не уедет: сколько его на складе, этому заказу уже не важно.
    waits = lines and not order.shipped_at and order.stage != Stage.CANCELLED
    stock = stock_view(lines, order.docs, exclude=order.pk) if waits else {}
    swaps = _swaps(order, lines, stock)
    received = _receipts(lines)
    gone = gone_products(lines) if order.stage == Stage.DRAFT else frozenset()
    moved = new_prices(order, lines) if order.stage in (Stage.DRAFT, Stage.CHECK) else {}
    # И в резерве: накладной ещё нет, заказ можно вернуть в черновик.
    early = order.stage in (Stage.DRAFT, Stage.CHECK, Stage.RESERVE)
    units = new_units(lines) if early else {}
    both = stock_both({line.product_id for line in lines}, exclude=order.pk) if stock else {}
    actions = allowed(user, order)
    return {
        **row_out(order, prices=prices),
        "updated_at": order.updated_at,
        "client_city": order.client.city,
        "owner_id": order.owner_id,
        "price_type_id": order.price_type_id,
        "price_type": order.price_type.label if order.price_type else "",
        "currency": "KZT",  # заказ всегда в тенге (D-353): и со своей ценой без типа цен
        "deferral_days": order.deferral_days,
        "note": order.note,
        # В поводах проверки и в заметках — лимит, долг и скидка словами: склад их не видит.
        "checks": _reasons(order) if prices else [],
        "approval_note": order.approval_note if prices else "",
        "approved_by": person(order.approved_by),
        "approved_at": order.approved_at,
        "submitted_at": order.submitted_at,
        "docs_ready_at": order.docs_ready_at,
        "docs_handed_at": order.docs_handed_at,
        "paid_at": order.paid_at,
        "paid_by": person(order.paid_by),
        "shipped_at": order.shipped_at,
        "shipped_by": person(order.shipped_by),
        "ship_note": order.ship_note,
        "packed_at": order.packed_at,
        "packed_by": person(order.packed_by),
        "changed_at": order.changed_at,
        "box": _box_out(order, lines),
        "closed_at": order.closed_at,
        "cancel_reason": order.cancel_reason,
        "cancel_note": order.cancel_note if prices else "",
        "repeat_of": order.repeat_of_id,
        "lines_items": [
            _line_out(
                line,
                prices=prices,
                stock=stock,
                swaps=swaps,
                received=received,
                both=both,
                gone=gone,
                moved=moved,
                units=units,
            )  # fmt: skip
            for line in lines
        ],
        # Время среза остатков: и в пустом черновике — его видит поиск товара (A-040).
        "stock_at": stock_info()["stock_at"],
        "files": [
            {
                "id": item.pk,
                "kind": item.kind,
                "name": item.name,
                "size": item.size,
                "added_by": person(item.added_by),
                "added_at": item.added_at,
                "sent_by": person(item.sent_by),
                "sent_at": item.sent_at,
                "state": states.get(item.message_id, "gone") if item.message_id else "",
                "outdated": _outdated(order, item),
            }
            for item in files
        ],
        "history": _story(order, prices),
        "terms": terms_view(terms_of(order.client_id)) if prices else None,
        # Накладная в 1С (S10): задание коннектору своей базы заказа и его итог; у заказа с
        # документами — и документ второй базы (T43).
        "onec_sale": _sale_out(order, _own_base(order)),
        "onec_sale_second": (
            _sale_out(order, Base.SECOND) if order.docs == Order.Docs.WITH else None
        ),
        # Счёт на оплату (T88). Складу он не виден, как и файл счёта.
        "onec_bill": _bill_out(order) if prices else None,
        "onec_buyers": _buyers_out(order) if prices else [],
        "places": _places(user, order) if "shipping" in actions else [],
        "quality": _quality(user, order, lines),
        # Чего клиент ждёт по этому заказу: об этом спрашивает окно отмены (D-327).
        "waits": demand.waits_of(user, order_id=order.pk)
        if {"cancel", "ask_cancel"} & {*actions}
        else [],
        "actions": actions,
    }


def _paper(order: Order) -> dict:
    """Данные для файла заказа и листа сборки."""
    return {
        "number": order.pk,
        "client": order.client.name,
        "city": order.client.city,
        "made_on": timezone.localdate(),
        "made_at": timezone.localtime(),
        "created_on": timezone.localtime(order.created_at).date(),
        "manager": person(order.owner),
        "docs": order.docs,
        "deferral_days": order.deferral_days,
        "currency": "KZT",  # заказ всегда в тенге (D-353): и со своей ценой без типа цен
        "note": order.note,
        "ship_on": order.ship_on,
        "ship_way": order.ship_way,
        "ship_to": order.ship_to,
        "total": order.total,
        "lines": [_line_out(line) for line in order.lines.all()],
    }


def setup(user) -> dict:
    return {
        "price_types": [
            {"id": kind.pk, "name": kind.label, "currency": kind.currency}
            for kind in catalog.price_types()
        ],
        "foreign_types": catalog.foreign_types(),
        "synced_at": catalog.synced_at(),
        "can_work": has_action(user, "orders.work"),
        "can_all": has_action(user, "orders.all"),
        "can_approve": has_action(user, "orders.approve"),
        "can_terms": has_action(user, "orders.terms"),
        "can_documents": has_action(user, "orders.documents"),
        "can_pay": has_action(user, "orders.pay"),
        "can_ship": can_ship(user),
        # Склад работает в CRM (D-148); переключатель — РОП, директор, владелец платформы.
        "warehouse_active": warehouse_active(),
        "can_settings": has_action(user, "orders.settings"),
        # Режим накладной в 1С (A-022) и право его менять — бухгалтерия.
        "onec_post": onec_post(),
        "can_onec_post": has_action(user, "orders.onec_post"),
        "reserve_days": RESERVE_DAYS,
    }


# ---------- Отчёты ----------


def _report_row(order: Order) -> dict:
    return {
        "id": order.pk,
        "owner_id": order.owner_id,
        "owner": person(order.owner),
        "client_id": order.client_id,
        "client": order.client.name,
        "total": order.total,
        "docs": order.docs,
        "shipped_on": timezone.localtime(order.shipped_at).date() if order.shipped_at else None,
        "due_on": order.due_on,
        "from_onec": False,
    }


def _report_orders(docs: str):
    rows = Order.objects.exclude(stage=Stage.CANCELLED).select_related("client", "owner")
    return rows.filter(docs=docs) if docs else rows


# ---------- Отгрузки за всё время: до CRM — реализации 1С, дальше — заказы CRM (D-248) ----------


def _crm_start() -> tuple[dict[int, date], date | None]:
    """С какого дня клиент покупает через CRM: день создания его первого отгруженного заказа.
    Второе число — самый ранний такой день: граница для покупателя 1С без карточки."""
    rows = (
        Order.objects.exclude(stage=Stage.CANCELLED).filter(shipped_at__isnull=False)
        .values_list("client_id").annotate(first=Min(Least("created_at", "shipped_at"))).order_by()
    )  # fmt: skip
    found = {client: timezone.localtime(first).date() for client, first in rows}
    return found, min(found.values(), default=None)


def _before_crm(rows: list[dict]) -> list[dict]:
    """Строки продаж 1С до CRM. Реализация со дня первого заказа клиента в CRM — это уже заказ
    CRM: двойного счёта нет."""
    since, start = _crm_start()
    return [
        row for row in rows
        if row["day"] < ((since.get(row["client_id"]) if row["client_id"] else start) or date.max)
    ]  # fmt: skip


def _buyer(row: dict) -> int:
    """Номер покупателя 1С в отчёте: клиент CRM, без карточки — номер контрагента с минусом."""
    return row["client_id"] or -(row["party_id"] or 0)


def shipped_between(start, end, *, docs: str = "") -> list[dict]:
    """Отгрузки за период: день отгрузки по местному времени, обе даты входят. Сначала продажи 1С
    до CRM (from_onec): без менеджера, кто продал, 1С не знает. Потом заказы CRM."""
    rows = _report_orders(docs).filter(shipped_at__date__gte=start, shipped_at__date__lte=end)
    before = [
        {"id": row["sale_id"], "owner_id": None, "owner": "", "client_id": _buyer(row),
         "client": row["client"], "total": row["total"], "docs": docs, "shipped_on": row["day"],
         "due_on": None, "from_onec": True}
        for row in _before_crm(ledger.sales_between(start, end, docs=docs))
    ]  # fmt: skip
    return before + [_report_row(order) for order in rows.order_by("shipped_at", "id")]


def open_debts(*, docs: str = "") -> list[dict]:
    """Отгруженные и не оплаченные заказы: долг клиента на сегодня. total — остаток долга."""
    rows = _report_orders(docs).filter(OWES, shipped_at__isnull=False, paid_at=None)
    return [
        {**_report_row(order), "total": left_of(order)}
        for order in rows.order_by("shipped_at", "id")
    ]


def turnover(start, end) -> list[dict]:
    """Сумма покупок каждого клиента за период: те же отгрузки, что shipped_between, 1 строкой."""
    sums: dict[int, Decimal] = Counter()
    rows = _report_orders("").filter(shipped_at__date__gte=start, shipped_at__date__lte=end)
    for client, total in rows.order_by().values_list("client_id").annotate(sum=Sum("total")):
        sums[client] += total or Decimal(0)
    for row in _before_crm(ledger.sales_between(start, end)):
        sums[_buyer(row)] += row["total"]
    return [{"client_id": client, "client": "", "total": total} for client, total in sums.items()]


def first_shipments(*, docs: str = "") -> dict[int, date]:
    """День первой покупки каждого клиента: новый клиент периода. Кто покупал в 1С до CRM, тот не
    новый с первым заказом в CRM. С отбором по документам — только покупатели этого отбора."""
    rows = (
        _report_orders(docs).filter(shipped_at__isnull=False).values("client_id")
        .annotate(first=Min("shipped_at")).order_by()
    )  # fmt: skip
    found = {row["client_id"]: timezone.localtime(row["first"]).date() for row in rows}

    def bought(sales, among=None):
        for row in _before_crm(sales):
            client = _buyer(row)
            if among is None or client in among:
                found[client] = min(found.get(client, row["day"]), row["day"])

    # Отбор читает свою базу 1С, а «все продажи» — вторую: у покупателя без карточки там другой
    # номер, и новых клиентов «с документами» было 19 вместо 1058 (T62, круг 147).
    if docs:
        bought(ledger.first_sales(docs))
    bought(ledger.first_sales(), among=set(found) if docs else None)
    return found


def _line_row(line: Line) -> dict:
    order = line.order
    return {
        "owner_id": order.owner_id,
        "owner": person(order.owner),
        "client_id": order.client_id,
        "shipped_on": timezone.localtime(order.shipped_at).date() if order.shipped_at else None,
        "product_id": line.product_id,
        "product": line.name,
        "group": line.product.group_name,
        "quantity": line.quantity,
        "list_price": line.list_price,
        "price": line.price,
        "amount": line.amount,
    }


def _report_lines(docs: str):
    rows = Line.objects.select_related("order", "order__owner", "product")
    return rows.filter(order__docs=docs) if docs else rows


def shipped_lines(start, end, *, docs: str = "") -> list[dict]:
    """Строки отгрузок за период (S50): товар, группа, цена прайса, цена заказа, сумма.

    Заказ со строкой «Товара нет» склад не отгружает (missing_lines): такая строка — только
    упущенный спрос."""
    rows = (
        _report_lines(docs)
        .exclude(order__stage=Stage.CANCELLED)
        .filter(order__shipped_at__date__gte=start, order__shipped_at__date__lte=end)
    )
    before = [
        {"owner_id": None, "owner": "", "client_id": _buyer(row), "shipped_on": row["day"],
         "product_id": row["product_id"], "product": row["product"], "group": row["group"],
         "quantity": row["quantity"], "list_price": None, "price": None,
         "amount": row["revenue"] + row["vat"]}
        for row in _onec_lines(start, end, docs)
    ]  # fmt: skip
    rows = rows.order_by("order__shipped_at", "order_id", "position")
    return before + [_line_row(line) for line in rows]


def _onec_lines(start, end, docs: str, *, client_ids=None) -> list[dict]:
    """Строки реализаций 1С до CRM: только товары каталога, без возвратов."""
    rows = ledger.sales_lines(start, end, docs=docs, client_ids=client_ids)
    return _before_crm([row for row in rows if row["kind"] == "sale" and row["product_id"]])


def missing_between(start, end, *, docs: str = "") -> list[dict]:
    """Упущенный спрос за период: строки с отметкой «Товара нет» (склад или отдел продаж, D-148).

    Отменённый заказ остаётся: клиент мог отказаться от заказа именно из-за нехватки."""
    rows = _report_lines(docs).filter(
        missing=True, missing_at__date__gte=start, missing_at__date__lte=end
    )
    return [_line_row(line) for line in rows.order_by("missing_at", "id")]


def last_shipments(start, end, *, docs: str = "") -> dict[int, dict]:
    """Последняя отгрузка каждого товара, проданного с start по end: название, группа, день."""
    rows = (
        _report_lines(docs).exclude(order__stage=Stage.CANCELLED)
        .filter(order__shipped_at__date__gte=start,
                order__shipped_at__date__lte=end)
        .values("product_id", "product__name", "product__group_name")
        .annotate(last=Max("order__shipped_at")).order_by()
    )  # fmt: skip
    found = {
        row["product_id"]: {
            "product": row["product__name"],
            "group": row["product__group_name"],
            "last": timezone.localtime(row["last"]).date(),
        }
        for row in rows
    }
    for row in _onec_lines(start, end, docs):  # по дням: последняя строка товара — самая поздняя
        known = found.get(row["product_id"])
        if known is None or known["last"] < row["day"]:
            found[row["product_id"]] = {"product": row["product"], "group": row["group"],
                                        "last": row["day"]}  # fmt: skip
    return found


def order_days(start, end) -> dict[int, list]:
    """Дни заказов клиентов за период (S54), кроме отменённых: клиент → дни создания."""
    rows = Order.objects.exclude(stage=Stage.CANCELLED).filter(
        created_at__date__gte=start, created_at__date__lte=end
    )
    found: dict[int, list] = {}
    for client, moment in rows.values_list("client_id", "created_at").order_by("created_at"):
        found.setdefault(client, []).append(timezone.localtime(moment).date())
    return found


def paid_between(start, end) -> list[dict]:
    """Заказы, оплаченные за период (S53, S59, бонус): заказ, менеджер, клиент, день оплаты по
    местному времени и сумма заказа."""
    rows = Order.objects.exclude(stage=Stage.CANCELLED).filter(
        paid_at__date__gte=start, paid_at__date__lte=end
    )
    return [{"id": order.pk, "owner_id": order.owner_id, "client_id": order.client_id,
             "paid_on": timezone.localtime(order.paid_at).date(), "total": order.total}
            for order in rows.order_by("id")]  # fmt: skip


def client_people(client_ids) -> list[tuple[int, int]]:
    """Все менеджеры заказов клиентов: пары (клиент, сотрудник) без повторов."""
    rows = Order.objects.filter(client_id__in=list(client_ids)).exclude(owner=None)
    return list(rows.order_by().values_list("client_id", "owner_id").distinct())


def client_owners(client_ids, *, by_order: bool = False) -> dict[int, int]:
    """Менеджер клиента: владелец последнего заказа, а после «Передать работу» — новый сотрудник.

    by_order — только по заказу: бонус за прошлые продажи передача не меняет (S59)."""
    rows = (
        Order.objects.filter(client_id__in=list(client_ids)).exclude(owner=None)
        .order_by("client_id", "-created_at", "-id")
        .values_list("client_id", "owner_id", "created_at")
    )  # fmt: skip
    handed = {} if by_order else deals.handed_clients(client_ids)
    found: dict[int, int] = {}
    for client, owner, at in rows:
        if client in handed and handed[client][1] > at:
            owner = handed[client][0]
        found.setdefault(client, owner)
    return found


def created_between(start, end) -> list[dict]:
    """Заказы, созданные за период (S52), кроме отменённых: кто вёл и для какого клиента."""
    rows = Order.objects.exclude(stage=Stage.CANCELLED).filter(
        created_at__date__gte=start, created_at__date__lte=end
    )
    return [{"person_id": order.owner_id, "person": person(order.owner),
             "client_id": order.client_id}
            for order in rows.select_related("owner").order_by("created_at", "id")]  # fmt: skip


def clients_ordered(start, end) -> set[int]:
    """Клиенты с заказом, созданным за период (кроме отменённых): «диалоги с заказом»."""
    rows = Order.objects.exclude(stage=Stage.CANCELLED).filter(
        created_at__date__gte=start, created_at__date__lte=end
    )
    return set(rows.values_list("client_id", flat=True))


# ---------- Сегменты кампаний ----------


def overdue_clients() -> set[int]:
    """Должники: отгружено, не оплачено, срок оплаты прошёл."""
    rows = Order.objects.exclude(stage=Stage.CANCELLED).filter(
        OWES, shipped_at__isnull=False, paid_at=None, due_on__lt=timezone.localdate()
    )
    return set(rows.values_list("client_id", flat=True))


# Личный прайс (S102, D-188): товары клиента за 90 дней (до 10) и 3 рекомендации.
PERSONAL_DAYS, PERSONAL_MINE, PERSONAL_RECOMMEND = 90, 10, 3


def _shipped_lines(since):
    return Line.objects.filter(missing=False, order__shipped_at__gte=since).exclude(
        order__stage=Stage.CANCELLED
    )


def personal_prices(client_id: int, now=None) -> dict | None:
    """Личный прайс клиента: его товары за 90 дней и 3 товара, которые берут чаще всего, — с
    ценой типа цен клиента. Покупки — заказы CRM и реализации 1С. У клиента нет типа цен —
    None: цену без типа цен система не называет."""
    terms = terms_of(client_id)
    if terms is None or terms.price_type_id is None:
        return None
    now = now or timezone.now()
    since = now - timedelta(days=PERSONAL_DAYS)
    counts = ledger.client_products(client_id, since.date())
    own = _shipped_lines(since).filter(order__client_id=client_id)
    counts.update(own.values_list("product_id", flat=True))
    popular = Counter(
        dict(
            _shipped_lines(since).values("product_id")
            .annotate(clients=Count("order__client_id", distinct=True))
            .values_list("product_id", "clients")
        )
    )  # fmt: skip
    popular.update(ledger.popular_products(since.date(), 50))
    mine_ids = [product_id for product_id, _ in counts.most_common()]
    products = catalog.order_products(set(mine_ids) | set(popular))

    def priced(ids, limit):
        rows = []
        for product_id in ids:
            product = products.get(product_id)
            price = catalog.price_of(product, terms.price_type_id)[0] if product else None
            if price is not None:
                rows.append({"product_id": product_id, "name": product.name, "price": price})
            if len(rows) == limit:
                break
        return rows

    mine = priced(mine_ids, PERSONAL_MINE)
    taken = {row["product_id"] for row in mine} | set(mine_ids)
    others = [pk for pk, _ in popular.most_common() if pk not in taken]
    return {"mine": mine, "recommended": priced(others, PERSONAL_RECOMMEND),
            "with_vat": terms.price_type.with_vat}  # fmt: skip


def client_groups(days: int) -> dict[int, set[str]]:
    """Рубрики 1С товаров каждого клиента за N дней: реализации 1С и отгрузки CRM (S102)."""
    since = timezone.now() - timedelta(days=days)
    found = {client: set(groups) for client, groups in ledger.client_groups(since.date()).items()}
    rows = (
        _shipped_lines(since).exclude(product__group_name="")
        .values_list("order__client_id", "product__group_name").distinct()
    )  # fmt: skip
    for client_id, group in rows:
        found.setdefault(client_id, set()).add(group)
    return found


def buyers(days: int) -> set[int]:
    """Клиенты с отгрузкой за последние дни: «Активные». Отгрузка — заказ CRM или реализация 1С
    (D-188): до CRM вся история покупок — в 1С."""
    since = timezone.now() - timedelta(days=days)
    rows = Order.objects.exclude(stage=Stage.CANCELLED).filter(shipped_at__gte=since)
    return set(rows.values_list("client_id", flat=True)) | ledger.buyers_since(since.date())


# События заказа для автосообщений раздела «Кампании». Окно: событие не раньше since.
ORDER_FACTS = ("reserved", "docs_ready", "packed", "due_tomorrow", "overdue", "first_shipped",
               "third_shipped")  # fmt: skip
# Знакомство и опрос идут не сразу после отгрузки: клиент сначала получает товар.
AFTER_SHIPMENT = {"first_shipped": timedelta(days=3), "third_shipped": timedelta(days=2)}
OVERDUE_DAYS = 3


def order_facts(fact: str, since, now=None) -> list[dict]:
    """Заказы с событием fact после since: номер, клиент, сумма, срок оплаты.

    Отменённый заказ события не даёт. Напоминание об оплате — отгружен и не оплачен."""
    now = now or timezone.now()
    today = timezone.localdate(now)
    rows = Order.objects.exclude(stage=Stage.CANCELLED)
    unpaid = rows.filter(OWES, shipped_at__isnull=False, paid_at=None)
    if fact == "reserved":
        rows = rows.filter(stage=Stage.RESERVE, stage_at__gte=since)
    elif fact == "docs_ready":
        rows = rows.filter(docs=Order.Docs.WITH, docs_ready_at__gte=since)
    elif fact == "packed":
        rows = rows.filter(packed_at__gte=since, shipped_at=None)
    elif fact == "due_tomorrow":
        rows = unpaid.filter(due_on=today + timedelta(days=1))
    elif fact == "overdue":
        rows = unpaid.filter(due_on__lt=today, due_on__gte=today - timedelta(days=OVERDUE_DAYS))
    elif fact in AFTER_SHIPMENT:
        rows = rows.filter(shipped_at__gte=since, shipped_at__lte=now - AFTER_SHIPMENT[fact])
    else:
        raise ValueError(fact)
    found = []
    rows = list(rows.order_by("id"))
    # Старый покупатель 1С — не новый: первый заказ в CRM для него не первая покупка (D-248).
    earlier = Counter()
    if fact in AFTER_SHIPMENT and rows:
        ids = {row.client_id for row in rows}
        earlier.update(
            row["client_id"] for row in _before_crm(ledger.sales_between(client_ids=ids))
        )
    for row in rows:
        if fact in AFTER_SHIPMENT:
            before = Order.objects.exclude(stage=Stage.CANCELLED).filter(
                client_id=row.client_id, shipped_at__lt=row.shipped_at
            )
            count = before.count() + earlier[row.client_id]
            if count != (0 if fact == "first_shipped" else 2):
                continue
        # Клиенту называют остаток: часть он уже заплатил (T78).
        part = row.left_sum is not None
        found.append({"id": row.pk, "client_id": row.client_id, "part": part,
                      "total": left_of(row) if part else row.total,
                      "due_on": row.due_on})  # fmt: skip
    return found


def _missing_lines(days: int):
    """Строки с отметкой «Товара нет» за N дней."""
    return Line.objects.filter(missing=True, missing_at__gte=timezone.now() - timedelta(days=days))


def missing_top(days: int, limit: int = 5) -> list[dict]:
    """Упущенный спрос: товары, которых не было при сборке за N дней. Больше клиентов — выше."""
    rows = (
        _missing_lines(days)
        .values("product_id", "product__name")
        .annotate(clients=Count("order__client_id", distinct=True), lines=Count("id"))
        .order_by("-clients", "-lines", "product__name", "product_id")[:limit]
    )
    return [{"product_id": row["product_id"], "name": row["product__name"],
             "clients": row["clients"], "lines": row["lines"]} for row in rows]  # fmt: skip


def open_of(owner_id: int):
    """Открытые заказы сотрудника: всё, что не закрыто и не отменено."""
    return Order.objects.filter(owner_id=owner_id).exclude(
        stage__in=(Stage.CLOSED, Stage.CANCELLED)
    )


def transfer_open(owner_id: int, to_id: int, only=None) -> list[int]:
    """Передача работы (S48): открытые заказы сотрудника переходят другому. Номера заказов.
    only — условие, что вернуть: остальное человек вёл сам (D-302)."""
    rows = open_of(owner_id)
    if only is not None:
        rows = rows.filter(only)
    moved = list(rows.select_for_update().values_list("pk", flat=True))
    open_of(owner_id).filter(pk__in=moved).update(owner_id=to_id)
    return moved


def missing_clients(days: int, product_id: int | None = None) -> set[int]:
    """Лист ожидания: клиенты, чью строку отметили «Товара нет» за N дней."""
    rows = _missing_lines(days)
    if product_id is not None:
        rows = rows.filter(product_id=product_id)
    return set(rows.values_list("order__client_id", flat=True))


def product_buyers(product_ids, days: int) -> set[int]:
    """Клиенты, которым товар из списка отгружен за N дней: заказ CRM или реализация 1С (D-188).
    Отмена и «товара нет» не в счёт."""
    product_ids = list(product_ids)
    since = timezone.now() - timedelta(days=days)
    rows = Line.objects.filter(product_id__in=product_ids, missing=False,
                               order__shipped_at__gte=since).exclude(
        order__stage=Stage.CANCELLED
    )  # fmt: skip
    found = set(rows.values_list("order__client_id", flat=True))
    return found | ledger.buyers_since(since.date(), product_ids)


def orders_between(client_ids, since, until) -> list[tuple[int, datetime, Decimal]]:
    """Заказы клиентов, созданные после since и не позже until, кроме отменённых.

    Ответ — (клиент, время заказа, сумма). Окно рассылки каждого клиента считает раздел «Кампании».
    """
    return list(
        Order.objects.exclude(stage=Stage.CANCELLED)
        .filter(client_id__in=list(client_ids), created_at__gt=since, created_at__lte=until)
        .values_list("client_id", "created_at", "total")
    )


def client_history(user, client_id: int, offset: int = 0) -> dict:
    """Продажи 1С клиента за всё время в карточке (S06). Нет клиента — 404."""
    _need_prices(user)
    client = clients.get_client(client_id)
    history = ledger.client_history(client_id, offset=max(offset, 0))
    return {**history, "linked": history["count"] > 0 or bool(ledger.buyer_ref(client))}
