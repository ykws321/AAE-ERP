"""Раздел «Склад» (вкладка «Роли и экраны»: «Сборка и отгрузка»)."""

from ninja import Router, Schema

from apps.accounts.permissions import require_action, require_section
from apps.orders.api import RowOut

from . import service

router = Router(tags=["stock"])


class QueueOut(Schema):
    items: list[RowOut]
    counts: dict[str, int]


@router.get("/orders", response=QueueOut)
@require_section("stock")
@require_action("orders.ship")
def orders(request, view: str = "pick", q: str = ""):
    """Очередь склада: pick — собрать, packed — собрано, ship — отгрузить, done — отгружено."""
    return service.queue(request.user, view=view, q=q)
