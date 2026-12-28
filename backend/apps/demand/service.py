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
from config.text import note_text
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
MAX_SUPPLY_NOTE = 200  # как заметка закупа у строки заказа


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


def _open_rows(user):
    """Открытые записи, которые ведёт сотрудник: свои, а с правом на все заказы — все."""
    rows = Waiting.objects.filter(state__in=OPEN)
    return rows if has_action(user, "orders.all") else rows.filter(owner=user)


def _to_drop(user, whose: dict):
    """Записи, которые человек снимает вместе с отказом. Лист ожидания ведёт тот, кто ведёт заказы:
    директор закрывает сделку, но записи менеджеров не трогает, как и в самом листе."""
    rows = _open_rows(user).filter(**whose)
    return rows if has_action(user, "orders.work") else rows.none()


def _lead(user, waiting_id: int) -> Waiting:
    """Запись под замком. Чужая — «не найдено»: её ведёт свой сотрудник или РОП."""
    row = Waiting.objects.select_for_update().filter(pk=waiting_id).first()
    if row is None or (row.owner_id != user.pk and not has_action(user, "orders.all")):
        raise ApiProblem(404, "not_found")
    return row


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
                                         rest=more, owner=user,
                                         **_supply_of(product.pk, docs))  # fmt: skip
        else:
            if more and not catalog.other_unit(row.unit, product.unit):
                quantity += row.quantity
            row.quantity, row.unit, row.order = quantity, product.unit, order or row.order
            row.rest = more
            row.save(update_fields=["quantity", "unit", "order", "rest"])
    record("demand.waiting_added", actor=user, request=request, obj=row,
           data={"client": client.pk, "product": product.pk, "quantity": str(quantity),
                 "docs": docs})  # fmt: skip
    return row


def _supply_of(product_id: int, docs: str) -> dict:
    """Ответ закупа о товаре верен и для нового клиента: второй раз закуп не спрашивают."""
    known = Waiting.objects.filter(product_id=product_id, docs=docs, state=Waiting.State.WAITING)
    row = known.exclude(supply="").order_by("-supply_at").first()
    names = ("supply", "supply_note", "supply_at", "supply_by")
    return {name: getattr(row, name) for name in names} if row else {}


def _wait_on(row: Waiting) -> None:
    """Запись снова ждёт товар. Закуп мог ответить о нём, пока она стояла закрытой."""
    row.state, row.arrived_at, row.task = Waiting.State.WAITING, None, None
    for name, value in _supply_of(row.product_id, row.docs).items():
        setattr(row, name, value)


def join_clients(source_id: int, target_id: int) -> list[list]:
    """Слияние карточек: обе ждут 1 товар. Остаётся 1 открытая запись с большим количеством,
    вторая снята и видна в истории. Ответ для split_clients: [снятая, оставшаяся, приход снятой
    перешёл на оставшуюся, прежнее количество оставшейся]."""
    open_rows = Waiting.objects.filter(state__in=OPEN)
    own = {(row.product_id, row.docs): row for row in open_rows.filter(client_id=target_id)}
    joined = []
    for row in open_rows.filter(client_id=source_id):
        kept = own.get((row.product_id, row.docs))
        if kept is not None:
            joined.append([row.pk, kept.pk, _join(row, kept), str(kept.quantity)])
    return joined


def split_clients(client_id: int, data: list[list]) -> None:
    """Отмена слияния: карточка снова ждёт товар. Общую запись уже закрыли — клиенту сказали."""
    waits = Waiting.objects.filter(state__in=OPEN).in_bulk([pair[1] for pair in data])
    for row_id, kept_id, *rest in data:  # до круга 99 запись хранила только 2 номера
        passed, was = rest or (False, "")
        row = Waiting.objects.filter(
            pk=row_id, client_id=client_id, state=Waiting.State.CANCELLED
        ).first()
        if row is not None and kept_id in waits:
            row.state = Waiting.State.ARRIVED if row.arrived_at else Waiting.State.WAITING
            row.closed_at = None
            row.save(update_fields=["state", "closed_at"])
            kept = waits[kept_id]
            if was and kept.quantity == row.quantity:  # число снятой записи уходит с ней
                kept.quantity = Decimal(was)
            if passed:  # приход был у этой карточки: общая снова ждёт товар
                _wait_on(kept)
            elif row.task_id:
                deals.unsettle_task(row.task_id)
            kept.save()


def _join(row: Waiting, kept: Waiting) -> bool:
    """Из 2 записей клиента об 1 товаре остаётся kept. Товар пришёл только для снятой — о нём
    скажет оставшаяся, задача идёт с ней (ответ True). Иначе задача снятой лишняя: клиенту
    звонят 1 раз."""
    values = {}
    if row.quantity > kept.quantity and not catalog.other_unit(row.unit, kept.unit):
        values["quantity"] = row.quantity
    passed = row.state == Waiting.State.ARRIVED and kept.state == Waiting.State.WAITING
    if passed:
        values |= {"state": row.state, "arrived_at": row.arrived_at, "task_id": row.task_id}
    elif row.task_id:
        deals.settle_task(row.task_id, done=False)
    if values:
        Waiting.objects.filter(pk=kept.pk).update(**values)
    Waiting.objects.filter(pk=row.pk).update(
        state=Waiting.State.CANCELLED, closed_at=timezone.now()
    )
    return passed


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


def client_people(client_ids) -> list[tuple[int, int]]:
    """Кто вёл записи этих клиентов: пары (клиент, сотрудник) без повторов (T63)."""
    rows = Waiting.objects.filter(client_id__in=list(client_ids)).exclude(owner=None)
    return list(rows.order_by().values_list("client_id", "owner_id").distinct())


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
        row = _lead(user, waiting_id)
        if row.state not in OPEN:
            raise ApiProblem(409, "waiting_closed")
        _finish(row, Waiting.State.DONE if done else Waiting.State.CANCELLED, user)
    record("demand.waiting_closed", actor=user, request=request, obj=row,
           data={"state": row.state})  # fmt: skip
    return row


def _finish(row: Waiting, state: str, actor=None, *, at=None) -> None:
    """Запись закрыта — и её задача в сделке тоже: 1 дело не стоит в 2 списках (D-312)."""
    row.state, row.closed_at, row.closed_by = state, at or timezone.now(), actor
    row.save(update_fields=["state", "closed_at", "closed_by"])
    if row.task_id:
        deals.settle_task(row.task_id, done=state == Waiting.State.DONE, actor=actor)


def task_finished(task_id: int, actor) -> None:
    """«Готово» у задачи «Товар пришёл»: клиенту сообщили — запись закрыта."""
    row = Waiting.objects.select_for_update().filter(task_id=task_id, state__in=OPEN).first()
    if row is not None:
        row.state, row.closed_at, row.closed_by = Waiting.State.DONE, timezone.now(), actor
        row.save(update_fields=["state", "closed_at", "closed_by"])
        record("demand.waiting_closed", actor=actor, obj=row, data={"state": row.state})


def task_reopened(task_id: int, actor) -> None:
    """«Вернуть» у той же задачи: клиент о товаре ещё не знает. Клиента записали заново —
    прежняя запись остаётся закрытой."""
    row = Waiting.objects.select_for_update().filter(
        task_id=task_id, state=Waiting.State.DONE
    ).first()  # fmt: skip
    if row is None or _twin(row):
        return
    row.state, row.closed_at, row.closed_by = Waiting.State.ARRIVED, None, None
    row.save(update_fields=["state", "closed_at", "closed_by"])
    record("demand.waiting_reopened", actor=actor, obj=row)


def _twin(row: Waiting) -> bool:
    """У клиента уже есть другая открытая запись на этот товар."""
    same = Waiting.objects.filter(client_id=row.client_id, product_id=row.product_id)
    return same.filter(docs=row.docs, state__in=OPEN).exists()


def reopen_waiting(user, waiting_id: int, *, request=None) -> Waiting:
    """«Вернуть» после «Сообщили» и «Снять»: запись снова ждёт или снова «товар пришёл» (D-237)."""
    _need(user)
    with transaction.atomic():
        row = _lead(user, waiting_id)
        if row.state in OPEN:
            raise ApiProblem(409, "undo_gone")
        need_undo(user, row.closed_by_id, row.closed_at)
        if _twin(row):  # клиента записали заново
            raise ApiProblem(409, "undo_gone")
        _open_again(row)
    record("demand.waiting_reopened", actor=user, request=request, obj=row)
    return row


def _open_again(row: Waiting) -> None:
    if row.arrived_at:
        row.state = Waiting.State.ARRIVED
    else:
        _wait_on(row)
    row.closed_at, row.closed_by = None, None
    row.save()
    if row.task_id:
        deals.unsettle_task(row.task_id)


def waits_of(user, **whose) -> list[dict]:
    """Чего клиент ждёт: окно отказа спрашивает, ждёт ли он дальше (D-327). whose — заказ
    (order_id) или весь клиент (client_id). Запись другого менеджера отказ не снимет — и окно её
    не называет."""
    rows = _to_drop(user, whose).select_related("product")
    return [{"id": row.pk, "product": row.product.name, "quantity": row.quantity,
             "unit": row.unit or row.product.unit} for row in rows.order_by("id")]  # fmt: skip


def refused(actor, *, at, request=None, **whose) -> None:
    """Клиент отказался и товара больше не ждёт (D-327). Звать внутри транзакции.
    at — момент отказа: по нему refusal_undone находит эти же записи."""
    _call_off(_to_drop(actor, whose), actor, at=at, request=request)


def _call_off(rows, actor, *, at=None, request=None) -> None:
    for row in rows.select_for_update():
        _finish(row, Waiting.State.CANCELLED, actor, at=at)
        record("demand.waiting_closed", actor=actor, request=request, obj=row,
               data={"state": row.state})  # fmt: skip


def refusal_undone(actor, *, at, request=None, **whose) -> None:
    """Отказ сняли: клиент снова ждёт ровно то, что снял этот отказ, кто бы его ни вернул. Иначе
    сделка вернулась бы, а ожидание пропало бы молча."""
    rows = Waiting.objects.filter(state=Waiting.State.CANCELLED, closed_at=at, **whose)
    for row in rows.select_for_update():
        if not _twin(row):
            _open_again(row)
            record("demand.waiting_reopened", actor=actor, request=request, obj=row)


def waiting(user, *, client_id: int | None = None) -> list[dict]:
    """Открытые записи: клиента (форма заказа, карточка) или свои (экран дня). Пришедшие — выше."""
    rows = Waiting.objects.filter(state__in=OPEN)
    rows = rows.filter(client_id=client_id) if client_id is not None else rows.filter(owner=user)
    return _out(user, rows)


def waiting_all(user) -> list[dict]:
    """«Заказы» → «Ждут товар»: кто и чего ждёт (D-312). Менеджер видит свои записи, РОП — все."""
    _need(user)
    return _out(user, _open_rows(user))


def waiting_count(user) -> int:
    return _open_rows(user).count() if has_action(user, "orders.work") else 0


def _out(user, rows) -> list[dict]:
    rows = list(rows.select_related("client", "product", "owner", "supply_by", "order"))
    rows.sort(key=lambda row: (row.state != Waiting.State.ARRIVED, row.pk))
    free = _free(rows)
    live = catalog.order_products({row.product_id for row in rows})
    # Заказ открывает только тот, кто его видит: ссылка в отказ хуже, чем её нет.
    mine = orders.openable(user, [row.order_id for row in rows if row.order_id])
    everyone = has_action(user, "orders.all")
    return [_row_out(row, user.pk, everyone=everyone, free=free.get(row.pk),
                     gone=row.product_id not in live, seen=row.order_id in mine)
            for row in rows]  # fmt: skip


def waiting_out(user, row: Waiting) -> dict:
    return _out(user, Waiting.objects.filter(pk=row.pk))[0]


def _row_out(row: Waiting, me: int, *, everyone: bool, free: Decimal | None, gone: bool,
             seen: bool) -> dict:  # fmt: skip
    return {
        "id": row.pk,
        "client_id": row.client_id,
        "client": row.client.name,
        "product_id": row.product_id,
        "product": row.product.name,
        "unit": row.unit or row.product.unit,
        "quantity": row.quantity,
        "docs": row.docs,
        "order_id": row.order_id if seen else None,
        "order_stage": row.order.stage if seen else "",
        "rest": row.rest,
        "state": row.state,
        "created_at": row.created_at,
        "arrived_at": row.arrived_at,
        "owner": orders.person(row.owner),
        "mine": row.owner_id == me,
        "can_close": everyone or row.owner_id == me,
        # Единицу товара сменила 1С: число остатка с единицей записи было бы неправдой.
        "free": None if catalog.other_unit(row.unit, row.product.unit) else free,
        "gone": gone,
        "supply": row.supply,
        "supply_note": row.supply_note,
        "supply_at": row.supply_at,
        "supply_by": orders.person(row.supply_by),
    }


def _free(rows) -> dict[int, Decimal]:
    """Сколько товара свободно для клиента каждой записи. Его же заказ держит товар для него:
    раньше такой заказ съедал весь приход, и менеджер о товаре не узнавал (D-312). Остатков 1С
    нет — пусто."""
    own = orders.own_reserve({row.order_id for row in rows if row.order_id})
    out = {}
    for docs in sorted({row.docs for row in rows}):
        part = [row for row in rows if row.docs == docs]
        view = orders.stock_view([SimpleNamespace(product_id=row.product_id) for row in part], docs)
        for row in part:
            held = view.get(row.product_id)
            if held is not None:
                out[row.pk] = held[1] + own.get((row.order_id, row.product_id), Decimal(0))
    return out


def arrived_count(user) -> int:
    """Экран дня: товар пришёл или закупа не будет, а клиент об этом ещё не знает."""
    news = Q(state=Waiting.State.ARRIVED)
    news |= Q(state=Waiting.State.WAITING, supply=Waiting.Supply.REFUSED)
    return Waiting.objects.filter(news, owner=user).count()


def order_waiting(user, waiting_id: int, *, request=None) -> int:
    """«Создать заказ» из записи: черновик с этим товаром (D-312). Черновик, в котором клиент
    просил товар, ещё стоит — открывается он, второго заказа нет. Отдаёт номер заказа."""
    _need(user)
    with transaction.atomic():
        row = _lead(user, waiting_id)
        if row.state not in OPEN:
            raise ApiProblem(409, "waiting_closed")
        if row.owner_id != user.pk:
            raise ApiProblem(403, "forbidden")  # заказ стал бы заказом РОП, а не менеджера
        if row.order is not None and row.order.stage == "draft":
            if orders.openable(user, [row.order_id]):
                return row.order_id
        product = _product(row.product_id)
        if catalog.other_unit(row.unit, product.unit):
            raise ApiProblem(422, "unit_changed")
        order, _ = orders.create(user, row.client_id, request=request)
        orders.update(user, order.pk, {
            "docs": row.docs,
            "lines": [{"product_id": row.product_id, "quantity": str(row.quantity)}],
        }, request=request)  # fmt: skip
        row.order, row.rest = order, False
        row.save(update_fields=["order", "rest"])
    return order.pk


def order_took(order, lines, *, shipped=False) -> None:
    """Клиент заказал то, чего ждал: запись закрывается сама (D-312). Заказали меньше — клиент
    ждёт остаток. Товара под заказ ещё нет — запись стоит: о приходе скажет она. Отгрузка
    закрывает её в любом случае."""
    theirs = Waiting.objects.select_for_update().filter(
        client_id=order.client_id, docs=order.docs,
        product_id__in=[line.product_id for line in lines],
    )  # fmt: skip
    # О приходе клиенту написала CRM, и он заказал: задача «Товар пришёл» сделана.
    for row in theirs.filter(state=Waiting.State.DONE, task__state="open"):
        _finish(row, Waiting.State.DONE, order.owner)
    rows = theirs.filter(state__in=OPEN)
    # Остаток уменьшенного заказа клиент ждёт сверх него: сам заказ его не закрывает.
    rows = [row for row in rows if not (row.rest and row.order_id == order.pk)]
    if not rows:
        return
    asked = {line.product_id: line for line in lines}
    free = {} if shipped else _free_with(order, rows)
    for row in rows:
        line = asked[row.product_id]
        if catalog.other_unit(row.unit, line.unit):
            continue
        took = min(line.quantity, row.quantity)
        if row.pk in free and free[row.pk] < took:
            continue
        left = row.quantity - took
        if left > 0:
            row.quantity, row.rest, row.order = left, True, order
            row.save(update_fields=["quantity", "rest", "order"])
        else:
            _finish(row, Waiting.State.DONE, order.owner)
        record("demand.waiting_ordered", obj=row,
               data={"order": order.pk, "left": str(left)})  # fmt: skip


def _free_with(order, rows) -> dict[int, Decimal]:
    """Свободный остаток для записей, если товар держит этот заказ."""
    lines = [SimpleNamespace(product_id=row.product_id) for row in rows]
    view = orders.stock_view(lines, order.docs, exclude=order.pk)
    return {row.pk: view[row.product_id][1] for row in rows if row.product_id in view}


# ---------- Закуп: чего ждут клиенты (D-312) ----------


def _need_supply(user) -> None:
    if not has_action(user, "orders.purchase"):
        raise ApiProblem(403, "forbidden")


def _supply_rows():
    """Записи, по которым закуп ещё может помочь. Товар с отметкой склада «Товара нет» уже стоит
    в задачах закупа строкой заказа: второй раз он не нужен."""
    listed = orders.purchase_products()
    rows = Waiting.objects.filter(state=Waiting.State.WAITING).select_related(
        "product", "client", "supply_by"
    )
    return [row for row in rows if (row.order_id, row.product_id) not in listed or row.rest]


def waiting_sums() -> dict[int, Decimal]:
    """Сколько каждого товара ждут клиенты — для отчёта «Что закупить». Запись в прежней единице
    товара не в счёт: её с остатком не сложить."""
    out: dict[int, Decimal] = {}
    rows = Waiting.objects.filter(state=Waiting.State.WAITING).select_related("product")
    for row in rows:
        if not catalog.other_unit(row.unit, row.product.unit):
            out[row.product_id] = out.get(row.product_id, Decimal(0)) + row.quantity
    return out


def supply_count() -> int:
    """Экран дня закупа: товары, о которых он ещё не ответил."""
    rows = _supply_rows()
    known = {(row.product_id, row.docs) for row in rows if row.supply}
    return len({(row.product_id, row.docs) for row in rows} - known)


def supply_list(user) -> list[dict]:
    """Чего ждут клиенты, по товарам: сколько, сколько клиентов, с какого дня. Без ответа — выше,
    старые — выше."""
    _need_supply(user)
    found: dict[tuple, list[Waiting]] = {}
    for row in _supply_rows():
        found.setdefault((row.product_id, row.docs), []).append(row)
    out = []
    for (product_id, docs), rows in found.items():
        last = max(rows, key=lambda row: (bool(row.supply), row.pk))
        units = {row.unit or row.product.unit for row in rows}
        # 100 кг и 3 шт не складываются: у товара сменилась единица.
        same = len(units) == 1
        out.append({
            "product_id": product_id,
            "product": last.product.name,
            "code": last.product.code,
            "docs": docs,
            "unit": units.pop() if same else "",
            "quantity": sum(row.quantity for row in rows) if same else None,
            "clients": len({row.client_id for row in rows}),
            "since": min(row.created_at for row in rows),
            "supply": last.supply,
            "note": last.supply_note,
            "supply_at": last.supply_at,
            "supply_by": orders.person(last.supply_by),
        })  # fmt: skip
    return sorted(out, key=lambda row: (bool(row["supply"]), row["since"]))


def set_supply(user, product_id: int, *, docs: str, supply: str, note: str = "",
               request=None) -> list[dict]:  # fmt: skip
    """Ответ закупа по товару: «Заказали», «Не закупаем» с причиной или отметка снята. Его видят
    менеджеры всех клиентов, которые ждут этот товар."""
    _need_supply(user)
    _docs(docs)
    if supply not in ("", *Waiting.Supply.values):
        raise ApiProblem(422, "bad_supply")
    note = note_text(note, MAX_SUPPLY_NOTE) if supply else ""
    if supply == Waiting.Supply.REFUSED and not note:
        raise ApiProblem(422, "note_required")
    with transaction.atomic():
        rows = Waiting.objects.select_for_update().filter(
            product_id=product_id, docs=docs, state=Waiting.State.WAITING
        )
        ids = list(rows.values_list("pk", flat=True))
        if not ids:
            raise ApiProblem(409, "waiting_closed")
        Waiting.objects.filter(pk__in=ids).update(
            supply=supply, supply_note=note, supply_at=timezone.now() if supply else None,
            supply_by=user if supply else None,
        )  # fmt: skip
        product = catalog.order_products([product_id]).get(product_id)
    record("demand.supply", actor=user, request=request, obj=product,
           data={"supply": supply or "off", "count": len(ids)})  # fmt: skip
    return supply_list(user)


def waiting_clients(days: int, product_id: int | None = None) -> set[int]:
    """Сегмент «Лист ожидания»: открытые записи и отметки склада «Товара нет» за N дней."""
    rows = Waiting.objects.filter(state__in=OPEN)
    if product_id is not None:
        rows = rows.filter(product_id=product_id)
    return set(rows.values_list("client_id", flat=True)) | orders.missing_clients(days, product_id)


@jobs.handler(ARRIVALS_JOB, every=ARRIVALS_EVERY)
def _arrivals_job(payload: dict) -> None:
    """Приход: свободный остаток 1С покрывает запись. Менеджер получает задачу по сделке. Товар
    разобрали раньше, чем клиенту сказали, — запись снова ждёт (D-312)."""
    rows = list(Waiting.objects.filter(state__in=OPEN).select_related("product", "owner"))
    free = _free(rows)
    for row in rows:
        have = free.get(row.pk)
        if have is None:
            continue
        if row.state == Waiting.State.ARRIVED:
            if have <= 0:
                _sold_again(row)
            continue
        # Единица 1С уже другая: 100 кг со штуками не сравнить. Есть остаток — товар пришёл.
        other = catalog.other_unit(row.unit, row.product.unit)
        if have <= 0 or (not other and have < row.quantity):
            continue
        with transaction.atomic():
            # Запись могли снять между выборкой и замком.
            fresh = _still(row, Waiting.State.WAITING)
            if fresh is None:
                continue
            task = deals.agent_task(row.client_id, f"Товар пришёл, клиент ждёт: {row.product.name}",
                                    minutes=60, fallback=row.owner)  # fmt: skip
            fresh.state, fresh.arrived_at, fresh.task = Waiting.State.ARRIVED, timezone.now(), task
            # Ответ закупа был об этом приходе: разберут товар — закуп спросят заново.
            fresh.supply, fresh.supply_note, fresh.supply_at, fresh.supply_by = "", "", None, None
            fresh.save(update_fields=["state", "arrived_at", "task", "supply", "supply_note",
                                      "supply_at", "supply_by"])  # fmt: skip
        record("demand.arrived", obj=fresh, data={"free": str(have)})


def _still(row: Waiting, state: str) -> Waiting | None:
    return Waiting.objects.select_for_update().filter(pk=row.pk, state=state).first()


def _sold_again(row: Waiting) -> None:
    """Менеджер ещё не сказал клиенту, а товара уже нет: звать клиента не на что."""
    with transaction.atomic():
        fresh = _still(row, Waiting.State.ARRIVED)
        if fresh is None:
            return
        if fresh.task_id:
            deals.settle_task(fresh.task_id, done=False)
        _wait_on(fresh)
        fresh.save()
    record("demand.sold_again", obj=fresh)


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
        # Задача остаётся: клиент о товаре знает, а заказ оформляет менеджер (D-186).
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
    with transaction.atomic():
        row = Lost.objects.create(client=client, product=product, name=name, quantity=quantity,
                                  price=price, reason=reason, docs=docs, order=order,
                                  created_by=user)  # fmt: skip
        if product and data.get("drop_waits"):  # отказался и ждать не будет (D-327)
            theirs = _open_rows(user).filter(client=client, product=product, docs=docs)
            _call_off(theirs, user, request=request)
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
