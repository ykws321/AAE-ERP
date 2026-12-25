"""Маршруты листа ожидания и упущенного спроса (S35, D-141). Раздел «Заказы»."""

from datetime import datetime
from decimal import Decimal

from ninja import Query, Router, Schema

from apps.accounts.permissions import require_action, require_section

from . import hints, service

router = Router(tags=["demand"])


class WaitingIn(Schema):
    # Запись из заказа берёт клиента и режим документов заказа.
    order_id: int | None = None
    client_id: int | None = None
    product_id: int
    quantity: str
    docs: str = ""


class WaitingOut(Schema):
    id: int
    client_id: int
    client: str
    product_id: int
    product: str
    unit: str
    quantity: Decimal
    docs: str
    order_id: int | None
    state: str
    created_at: datetime
    arrived_at: datetime | None
    order_stage: str
    # Клиент ждёт это сверх заказа order_id: заказ товара не закроет.
    rest: bool
    owner: str
    mine: bool
    can_close: bool
    # Свободно в 1С для этого клиента. Пусто — остатков в CRM нет.
    free: Decimal | None
    gone: bool
    supply: str
    supply_note: str
    supply_at: datetime | None
    supply_by: str


class WaitingOrderOut(Schema):
    order_id: int


class SupplyIn(Schema):
    docs: str
    # ordered — заказали, refused — не закупаем, пусто — отметка снята.
    supply: str
    note: str = ""


class SupplyOut(Schema):
    product_id: int
    product: str
    code: str
    docs: str
    unit: str
    quantity: Decimal | None
    clients: int
    since: datetime
    supply: str
    note: str
    supply_at: datetime | None
    supply_by: str


class LostIn(Schema):
    order_id: int | None = None
    client_id: int | None = None
    product_id: int | None = None
    name: str = ""
    quantity: str
    reason: str
    docs: str = ""
    drop_waits: bool = False  # клиент товара больше не ждёт (D-327)


class LostOut(Schema):
    id: int
    name: str
    quantity: Decimal
    reason: str


@router.get("/waiting", response=list[WaitingOut])
@require_section("orders")
@require_action("orders.work")
def waiting(request, client_id: int | None = None):
    """Открытые записи клиента, а без клиента — свои: товар пришёл — выше."""
    return service.waiting(request.user, client_id=client_id)


@router.post("/waiting", response=WaitingOut)
@require_section("orders")
@require_action("orders.work")
def add_waiting(request, body: WaitingIn):
    row = service.add_waiting(request.user, body.dict(), request=request)
    return service.waiting_out(request.user, row)


@router.get("/waiting/all", response=list[WaitingOut])
@require_section("orders")
@require_action("orders.work")
def waiting_all(request):
    """Кто и чего ждёт: свои записи, у РОП — все."""
    return service.waiting_all(request.user)


@router.post("/waiting/{waiting_id}/order", response=WaitingOrderOut)
@require_section("orders")
@require_action("orders.work")
def waiting_order(request, waiting_id: int):
    """Черновик заказа с товаром, которого клиент ждал."""
    return {"order_id": service.order_waiting(request.user, waiting_id, request=request)}


@router.get("/supply", response=list[SupplyOut])
@require_section("orders")
@require_action("orders.purchase")
def supply(request):
    """Чего ждут клиенты, по товарам: список закупа."""
    return service.supply_list(request.user)


@router.post("/supply/{product_id}", response=list[SupplyOut])
@require_section("orders")
@require_action("orders.purchase")
def set_supply(request, product_id: int, body: SupplyIn):
    return service.set_supply(request.user, product_id, docs=body.docs, supply=body.supply,
                              note=body.note, request=request)  # fmt: skip


@router.post("/waiting/{waiting_id}/done", response=WaitingOut)
@require_section("orders")
@require_action("orders.work")
def waiting_done(request, waiting_id: int):
    """Клиенту сообщили о приходе."""
    row = service.close_waiting(request.user, waiting_id, done=True, request=request)
    return service.waiting_out(request.user, row)


@router.post("/waiting/{waiting_id}/cancel", response=WaitingOut)
@require_section("orders")
@require_action("orders.work")
def waiting_cancel(request, waiting_id: int):
    row = service.close_waiting(request.user, waiting_id, done=False, request=request)
    return service.waiting_out(request.user, row)


@router.post("/waiting/{waiting_id}/reopen", response=WaitingOut)
@require_section("orders")
@require_action("orders.work")
def waiting_reopen(request, waiting_id: int):
    """«Вернуть»: свой шаг, в течение часа."""
    row = service.reopen_waiting(request.user, waiting_id, request=request)
    return service.waiting_out(request.user, row)


# ---------- Подсказки спроса (S80) ----------


class PairProduct(Schema):
    id: int
    name: str
    code: str


class PairOut(Schema):
    id: int
    kind: str
    product: PairProduct
    other: PairProduct
    clients: int


class PairsOut(Schema):
    total: int
    items: list[PairOut]


class PairIn(Schema):
    accept: bool


class AskOut(Schema):
    id: int
    dialog_id: int
    client_id: int
    client: str
    name: str
    product: str
    unit: str
    text: str
    sent_at: datetime


class AskIn(Schema):
    # true — записать отказ в упущенный спрос, false — это не спрос.
    log: bool
    # true — клиент ждёт товар: запись листа ожидания.
    wait: bool = False
    quantity: str | None = None
    docs: str | None = None


@router.get("/pairs", response=PairsOut)
@require_section("products")
@require_action("catalog.substitutes")
def pairs(request):
    """Пары товаров из продаж 1С, которые ждут ответа человека."""
    return hints.pairs(request.user)


@router.post("/pairs/{pair_id}", response=PairsOut)
@require_section("products")
@require_action("catalog.substitutes")
def decide_pair(request, pair_id: int, body: PairIn):
    hints.decide_pair(request.user, pair_id, accept=body.accept, request=request)
    return hints.pairs(request.user)


@router.post("/pairs/{pair_id}/reopen", response=PairsOut)
@require_section("products")
@require_action("catalog.substitutes")
def reopen_pair(request, pair_id: int):
    """«Вернуть» ответ на пару: свой шаг, в течение часа."""
    hints.reopen_pair(request.user, pair_id, request=request)
    return hints.pairs(request.user)


@router.get("/companions", response=list[PairProduct])
@require_section("orders")
@require_action("orders.work")
def companions(request, ids: list[int] = Query(..., max_length=200)):  # noqa: B008
    """Что ещё берут с товарами заказа: только принятые пары. Форма шлёт строки до сохранения."""
    return hints.companions(ids)


@router.get("/asks", response=list[AskOut])
@require_section("orders")
@require_action("orders.work")
def asks(request):
    """Вопросы клиентов о товаре, которого нет, в диалогах сотрудника."""
    return hints.asks(request.user)


@router.post("/asks/{ask_id}", response=list[AskOut])
@require_section("orders")
@require_action("orders.work")
def decide_ask(request, ask_id: int, body: AskIn):
    hints.decide_ask(request.user, ask_id, body.dict(), request=request)
    return hints.asks(request.user)


@router.post("/asks/{ask_id}/reopen", response=list[AskOut])
@require_section("orders")
@require_action("orders.work")
def reopen_ask(request, ask_id: int):
    """«Вернуть» после «Не спрос»: свой шаг, в течение часа."""
    hints.reopen_ask(request.user, ask_id, request=request)
    return hints.asks(request.user)


@router.post("/lost", response=LostOut)
@require_section("orders")
@require_action("orders.work")
def log_lost(request, body: LostIn):
    """Отказ клиента: товар, количество, причина."""
    row = service.log_lost(request.user, body.dict(), request=request)
    return {"id": row.pk, "name": row.name, "quantity": row.quantity, "reason": row.reason}
