"""Лист ожидания и упущенный спрос (S35, D-141; вкладка «Товары и документы»).

Лист ожидания: менеджер нажимает «Сообщить о поступлении». Запись хранит клиента, товар,
количество и режим документов. Срез 1С показал свободный остаток — менеджер получает задачу,
экран дня даёт черновик сообщения клиенту.
Упущенный спрос: каждый отказ клиента — запись с товаром, количеством и причиной.
Отметки склада «Товара нет» модуль заказов хранит сам; отчёт и сегмент берут оба источника.
"""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.accounts.permissions import has_action
from apps.audit.service import EVERYONE, named, record
from apps.catalog import service as catalog
from apps.channels import service as channels
from apps.clients import service as clients
from apps.deals import service as deals
from apps.jobs import service as jobs
from apps.orders import service as orders
from config.errors import ApiProblem
from config.undo import need_undo

from .models import Ask, Docs, Lost, Pair, Waiting

# Чем журнал действий называет записи модуля (D-238).
named(Waiting, "client__name", "product__name", seen="clients")
named(Lost, "client__name", "name", seen="clients")
named(Pair, "product__name", "other__name", seen=EVERYONE)
named(
    Ask,
    "name",
    seen="chat",
    rows=lambda user: Ask.objects.filter(message__dialog__in=channels.visible_dialogs(user)),
)

ARRIVALS_JOB = "demand.arrivals"
# Срез остатков 1С приходит раз в 5 минут (D-115): проверка прихода идёт так же часто.
ARRIVALS_EVERY = 300
OPEN = (Waiting.State.WAITING, Waiting.State.ARRIVED)


def _need(user) -> None:
    if not has_action(user, "orders.work"):
        raise ApiProblem(403, "forbidden")


def _docs(value) -> str:
    if value not in Docs.values:
        raise ApiProblem(422, "bad_docs")
    return value


def _source(user, data: dict):
    """Клиент и заказ записи. Запись из заказа берёт клиента заказа."""
    if data.get("order_id") is not None:
        order = orders.get_order(user, data["order_id"])
        return order.client, order
    if data.get("client_id") is None:
        raise ApiProblem(404, "not_found")
    return clients.get_client(data["client_id"]), None


def _product(product_id):
    product = catalog.order_products([product_id]).get(product_id) if product_id else None
    if product is None:
        raise ApiProblem(422, "bad_product")
    return product


def _amount(data: dict, product) -> Decimal:
    """Количество записи. Штучный товар клиент ждёт целыми штуками."""
    quantity = orders.parse_quantity(data.get("quantity"))
    if product is not None and catalog.by_piece(product.unit) and quantity % 1:
        raise ApiProblem(422, "whole_pieces")
    return quantity


# ---------- Лист ожидания ----------


def add_waiting(user, data: dict, *, more=False, request=None) -> Waiting:
    """«Сообщить о поступлении». Открытая запись клиента на тот же товар получает новое число.

    more — остаток уменьшенного заказа (D-304): он прибавляется к тому, что клиент уже ждёт."""
    _need(user)
    client, order = _source(user, data)
    product = _product(data.get("product_id"))
    docs = _docs(order.docs if order else data.get("docs"))
    quantity = _amount(data, product)
    with transaction.atomic():
        # Замок товара: 2 нажатия подряд не создают 2 открытые записи.
        catalog.lock_products([product.pk])
        row = (
            Waiting.objects.select_for_update()
            .filter(client=client, product=product, docs=docs, state__in=OPEN)
            .first()
        )
        if row is None:
            row = Waiting.objects.create(client=client, product=product, docs=docs,
                                         quantity=quantity, unit=product.unit, order=order,
                                         owner=user)  # fmt: skip
        else:
            if more and not catalog.other_unit(row.unit, product.unit):
                quantity += row.quantity
            row.quantity, row.unit, row.order = quantity, product.unit, order or row.order
            row.save(update_fields=["quantity", "unit", "order"])
    record("demand.waiting_added", actor=user, request=request, obj=row,
           data={"client": client.pk, "product": product.pk, "quantity": str(quantity),
                 "docs": docs})  # fmt: skip
    return row


def join_clients(source_id: int, target_id: int) -> list[list[int]]:
    """Слияние карточек: обе ждут 1 товар. Остаётся 1 открытая запись с большим количеством,
    вторая снята и видна в истории. Ответ: [снятая, оставшаяся] для split_clients."""
    open_rows = Waiting.objects.filter(state__in=OPEN)
    own = {(row.product_id, row.docs): row for row in open_rows.filter(client_id=target_id)}
    joined = []
    for row in open_rows.filter(client_id=source_id):
        kept = own.get((row.product_id, row.docs))
        if kept is not None:
            _join(row, kept)
            joined.append([row.pk, kept.pk])
    return joined


def split_clients(client_id: int, data: list[list[int]]) -> None:
    """Отмена слияния: карточка снова ждёт товар. Общую запись уже закрыли — клиенту сказали."""
    waits = set(Waiting.objects.filter(state__in=OPEN).values_list("pk", flat=True))
    for row_id, kept_id in data:
        row = Waiting.objects.filter(
            pk=row_id, client_id=client_id, state=Waiting.State.CANCELLED
        ).first()
        if row is not None and kept_id in waits:
            row.state = Waiting.State.ARRIVED if row.arrived_at else Waiting.State.WAITING
            row.closed_at = None
            row.save(update_fields=["state", "closed_at"])


def _join(row: Waiting, kept: Waiting) -> None:
    if row.quantity > kept.quantity and not catalog.other_unit(row.unit, kept.unit):
        Waiting.objects.filter(pk=kept.pk).update(quantity=row.quantity)
    Waiting.objects.filter(pk=row.pk).update(
        state=Waiting.State.CANCELLED, closed_at=timezone.now()
    )


def join_products(moves: dict[int, int]) -> None:
    """Записи на прежнем коде товара переходят на главный: {прежний: главный} (T62).

    Клиент уже ждёт товар на главном коде — остаётся 1 запись. Пара товаров на 2 кодах — 1 пара:
    ответ человека важнее новой находки. Пара «товар и он сам» уходит."""
    open_rows = Waiting.objects.filter(state__in=OPEN)
    for row in open_rows.filter(product_id__in=list(moves)):
        main = moves[row.product_id]
        kept = open_rows.filter(client_id=row.client_id, product_id=main, docs=row.docs).first()
        if kept is None:
            Waiting.objects.filter(pk=row.pk).update(product=main)
        else:
            _join(row, kept)
    old = list(moves)
    for pair in Pair.objects.filter(Q(product_id__in=old) | Q(other_id__in=old)).order_by("pk"):
        ends = {"product_id": moves.get(pair.product_id, pair.product_id),
                "other_id": moves.get(pair.other_id, pair.other_id)}  # fmt: skip
        twin = Pair.objects.filter(kind=pair.kind, **ends).first()
        if twin is not None and twin.state == Pair.State.NEW:
            twin.delete()
            twin = None
        if twin is not None or ends["product_id"] == ends["other_id"]:
            pair.delete()
        else:
            Pair.objects.filter(pk=pair.pk).update(**ends)


def open_of(owner_id: int):
    """Открытые записи сотрудника: клиент ждёт товар или товар уже пришёл."""
    return Waiting.objects.filter(owner_id=owner_id, state__in=OPEN)


def transfer_open(owner_id: int, to_id: int, only=None) -> list[int]:
    """Передача работы: о приходе товара клиенту скажет новый сотрудник. Номера записей.
    only — условие, что вернуть: остальное человек вёл сам (D-302)."""
    rows = open_of(owner_id)
    if only is not None:
        rows = rows.filter(only)
    moved = list(rows.select_for_update().values_list("pk", flat=True))
    open_of(owner_id).filter(pk__in=moved).update(owner_id=to_id)
    return moved


def close_waiting(user, waiting_id: int, *, done: bool, request=None) -> Waiting:
    """Клиенту сообщили о приходе (done) или запись снята. Закрывает свой сотрудник или РОП."""
    _need(user)
    with transaction.atomic():
        row = Waiting.objects.select_for_update().filter(pk=waiting_id).first()
        if row is None or (row.owner_id != user.pk and not has_action(user, "orders.all")):
            raise ApiProblem(404, "not_found")
        if row.state not in OPEN:
            raise ApiProblem(409, "waiting_closed")
        row.state = Waiting.State.DONE if done else Waiting.State.CANCELLED
        row.closed_at, row.closed_by = timezone.now(), user
        row.save(update_fields=["state", "closed_at", "closed_by"])
    record("demand.waiting_closed", actor=user, request=request, obj=row,
           data={"state": row.state})  # fmt: skip
    return row


def reopen_waiting(user, waiting_id: int, *, request=None) -> Waiting:
    """«Вернуть» после «Сообщили» и «Снять»: запись снова ждёт или снова «товар пришёл» (D-237)."""
    _need(user)
    with transaction.atomic():
        row = Waiting.objects.select_for_update().filter(pk=waiting_id).first()
        if row is None or (row.owner_id != user.pk and not has_action(user, "orders.all")):
            raise ApiProblem(404, "not_found")
        if row.state in OPEN:
            raise ApiProblem(409, "undo_gone")
        need_undo(user, row.closed_by_id, row.closed_at)
        same = Waiting.objects.filter(client_id=row.client_id, product_id=row.product_id)
        if same.filter(docs=row.docs, state__in=OPEN).exists():  # клиента записали заново
            raise ApiProblem(409, "undo_gone")
        row.state = Waiting.State.ARRIVED if row.arrived_at else Waiting.State.WAITING
        row.closed_at, row.closed_by = None, None
        row.save(update_fields=["state", "closed_at", "closed_by"])
    record("demand.waiting_reopened", actor=user, request=request, obj=row)
    return row


def waiting(user, *, client_id: int | None = None) -> list[dict]:
    """Открытые записи: клиента (форма заказа) или свои (экран дня). Пришедшие — выше."""
    rows = Waiting.objects.filter(state__in=OPEN).select_related("client", "product")
    rows = rows.filter(client_id=client_id) if client_id is not None else rows.filter(owner=user)
    rows = sorted(rows, key=lambda row: (row.state != Waiting.State.ARRIVED, -row.pk))
    return [waiting_out(row) for row in rows]


def waiting_out(row: Waiting) -> dict:
    return {
        "id": row.pk,
        "client_id": row.client_id,
        "client": row.client.name,
        "product_id": row.product_id,
        "product": row.product.name,
        "unit": row.unit or row.product.unit,
        "quantity": row.quantity,
        "docs": row.docs,
        "order_id": row.order_id,
        "state": row.state,
        "created_at": row.created_at,
        "arrived_at": row.arrived_at,
    }


def arrived_count(user) -> int:
    """Экран дня: товар пришёл, клиенту ещё не сообщили."""
    return Waiting.objects.filter(owner=user, state=Waiting.State.ARRIVED).count()


def waiting_clients(days: int, product_id: int | None = None) -> set[int]:
    """Сегмент «Лист ожидания»: открытые записи и отметки склада «Товара нет» за N дней."""
    rows = Waiting.objects.filter(state__in=OPEN)
    if product_id is not None:
        rows = rows.filter(product_id=product_id)
    return set(rows.values_list("client_id", flat=True)) | orders.missing_clients(days, product_id)


@jobs.handler(ARRIVALS_JOB, every=ARRIVALS_EVERY)
def _arrivals_job(payload: dict) -> None:
    """Приход: свободный остаток 1С покрывает запись. Менеджер получает задачу по сделке."""
    rows = list(Waiting.objects.filter(state=Waiting.State.WAITING).select_related("product"))
    for docs in sorted({row.docs for row in rows}):
        part = [row for row in rows if row.docs == docs]
        view = orders.stock_view([SimpleNamespace(product_id=row.product_id) for row in part], docs)
        for row in part:
            held = view.get(row.product_id)
            # Единица 1С уже другая: 100 кг со штуками не сравнить. Есть остаток — товар пришёл.
            other = catalog.other_unit(row.unit, row.product.unit)
            if held is None or held[1] <= 0 or (not other and held[1] < row.quantity):
                continue
            with transaction.atomic():
                fresh = (
                    Waiting.objects.select_for_update()
                    .filter(pk=row.pk, state=Waiting.State.WAITING)
                    .first()
                )
                # Запись могли снять между выборкой и замком.
                if fresh is None:
                    continue
                fresh.state, fresh.arrived_at = Waiting.State.ARRIVED, timezone.now()
                fresh.save(update_fields=["state", "arrived_at"])
            deals.agent_task(row.client_id, f"Товар пришёл, клиент ждёт: {row.product.name}",
                             minutes=60, fallback=row.owner)  # fmt: skip
            record("demand.arrived", obj=fresh, data={"free": str(held[1])})


def arrival_facts(since, until) -> list[dict]:
    """Приходы для автосообщения «Снова в наличии» (S43, D-186): «товар пришёл» после включения."""
    rows = (
        Waiting.objects.filter(state=Waiting.State.ARRIVED, arrived_at__gte=since,
                               arrived_at__lte=until)
        .select_related("product").order_by("arrived_at", "id")
    )  # fmt: skip
    return [
        {
            "id": row.pk,
            "client_id": row.client_id,
            "product": row.product.name,
            "quantity": row.quantity,
        }  # fmt: skip
        for row in rows
    ]


def mark_told(waiting_id: int) -> bool:
    """Автосообщение сообщило клиенту о приходе: запись закрыта системой. False — уже закрыта."""
    with transaction.atomic():
        row = (
            Waiting.objects.select_for_update()
            .filter(pk=waiting_id, state=Waiting.State.ARRIVED)
            .first()
        )
        if row is None:
            return False
        row.state, row.closed_at = Waiting.State.DONE, timezone.now()
        row.save(update_fields=["state", "closed_at"])
    record("demand.told", obj=row, data={"by": "auto_message"})
    return True


def not_told(waiting_id: int) -> bool:
    """Автосообщение о приходе не ушло (T62): клиент о товаре не знает, запись снова «пришёл»."""
    with transaction.atomic():
        row = (
            Waiting.objects.select_for_update()
            .filter(pk=waiting_id, state=Waiting.State.DONE, closed_by=None)
            .first()
        )
        if row is None:
            return False
        row.state, row.closed_at = Waiting.State.ARRIVED, None
        row.save(update_fields=["state", "closed_at"])
    record("demand.waiting_reopened", obj=row, data={"by": "auto_message"})
    return True


# ---------- Упущенный спрос ----------


def log_lost(user, data: dict, *, request=None) -> Lost:
    """Отказ клиента: товар, количество, причина. Цена клиента на сегодня — для суммы спроса."""
    _need(user)
    client, order = _source(user, data)
    reason = data.get("reason")
    if reason not in Lost.Reason.values:
        raise ApiProblem(422, "bad_reason")
    docs = _docs(order.docs if order else data.get("docs"))
    product, price = None, None
    if data.get("product_id") is not None:
        product = _product(data["product_id"])
        terms = orders.terms_of(client.pk)
        price, _ = catalog.price_of(product, terms.price_type_id if terms else None)
        name = product.name
    else:
        # Без товара из каталога — только «нет в ассортименте» с названием, как сказал клиент.
        name = " ".join(str(data.get("name") or "").split())[:255]
        if reason != Lost.Reason.NOT_IN_RANGE:
            raise ApiProblem(422, "bad_product")
        if not name:
            raise ApiProblem(422, "lost_name_required")
    quantity = _amount(data, product)
    row = Lost.objects.create(client=client, product=product, name=name, quantity=quantity,
                              price=price, reason=reason, docs=docs, order=order,
                              created_by=user)  # fmt: skip
    record("demand.lost_logged", actor=user, request=request, obj=row,
           data={"client": client.pk, "product": product.pk if product else None,
                 "quantity": str(quantity), "reason": reason})  # fmt: skip
    return row


def lost_between(start: date, end: date, *, docs: str = "") -> list[dict]:
    """Отказы за период в форме строк отчёта о товарах. Сумма = количество × цена клиента."""
    rows = Lost.objects.filter(created_at__date__gte=start, created_at__date__lte=end)
    if docs:
        rows = rows.filter(docs=docs)
    out = []
    for row in rows.select_related("created_by", "product").order_by("created_at", "id"):
        amount = orders.line_amount(row.quantity, row.price) if row.price is not None else None
        out.append({
            "order_id": row.order_id,
            "owner_id": row.created_by_id,
            "owner": orders.person(row.created_by),
            "client_id": row.client_id,
            "shipped_on": None,
            "product_id": row.product_id,
            "product": row.name,
            "group": row.product.group_name if row.product else "",
            "quantity": row.quantity,
            "list_price": row.price,
            "price": row.price,
            "amount": amount,
            "reason": row.reason,
        })  # fmt: skip
    return out


# ---------- Вопросы о товаре из переписки (S80): подсказки находит hints.py ----------


def open_asks(user):
    """Вопросы без ответа в диалогах сотрудника. Ведёт тот, кто работает с заказами."""
    _need(user)
    return Ask.objects.filter(state=Ask.State.NEW, message__dialog__in=channels.dialog_ids(user))


def asks_count(user) -> int:
    """Число вопросов для экрана дня. Роль без заказов — 0, как у листа ожидания."""
    return open_asks(user).count() if has_action(user, "orders.work") else 0
