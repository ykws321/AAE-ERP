"""Маршруты листа ожидания и упущенного спроса (S35, D-141). Раздел «Заказы»."""

from datetime import datetime
from decimal import Decimal

from ninja import Router, Schema

from apps.accounts.permissions import require_action, require_section

from . import service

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


class LostIn(Schema):
    order_id: int | None = None
    client_id: int | None = None
    product_id: int | None = None
    name: str = ""
    quantity: str
    reason: str
    docs: str = ""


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
    return service.waiting_out(service.add_waiting(request.user, body.dict(), request=request))


@router.post("/waiting/{waiting_id}/done", response=WaitingOut)
@require_section("orders")
@require_action("orders.work")
def waiting_done(request, waiting_id: int):
    """Клиенту сообщили о приходе."""
    return service.waiting_out(
        service.close_waiting(request.user, waiting_id, done=True, request=request)
    )


@router.post("/waiting/{waiting_id}/cancel", response=WaitingOut)
@require_section("orders")
@require_action("orders.work")
def waiting_cancel(request, waiting_id: int):
    return service.waiting_out(
        service.close_waiting(request.user, waiting_id, done=False, request=request)
    )


@router.post("/lost", response=LostOut)
@require_section("orders")
@require_action("orders.work")
def log_lost(request, body: LostIn):
    """Отказ клиента: товар, количество, причина."""
    row = service.log_lost(request.user, body.dict(), request=request)
    return {"id": row.pk, "name": row.name, "quantity": row.quantity, "reason": row.reason}
