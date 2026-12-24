"""Раздел «Склад» (вкладка «Роли и экраны»: «Сборка и отгрузка»)."""

from ninja import Query, Router, Schema

from apps.accounts.permissions import require_action, require_section
from apps.orders.api import RowOut
from apps.samples.api import SampleOut, SamplePage, page_out

from . import service

router = Router(tags=["stock"])


class MissingIn(Schema):
    product_id: int
    missing: bool = True


class QueueOut(Schema):
    items: list[RowOut]
    counts: dict[str, int]


@router.get("/orders", response=QueueOut)
@require_section("stock")
@require_action("orders.ship")
def orders(request, view: str = "pick", q: str = "", limit: int = Query(50, ge=1, le=500)):
    """Очередь склада: pick — собрать, packed — собрано, ship — отгрузить, done — отгружено."""
    return service.queue(request.user, view=view, q=q, limit=limit)


@router.get("/samples", response=SamplePage)
@require_section("stock")
@require_action("samples.issue")
def samples(
    request,
    view: str = "requested",
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=500),
):
    """Образцы для склада: requested — выдать, issued — выдано. Цен в заявке нет."""
    return page_out(service.samples(request.user, view=view, offset=offset, limit=limit))


@router.post("/samples/{request_id}/issue", response=SampleOut)
@require_section("stock")
@require_action("samples.issue")
def issue_sample(request, request_id: int):
    return service.issue_sample(request.user, request_id, request=request)


@router.get("/samples/{request_id}", response=SampleOut)
@require_section("stock")
@require_action("samples.issue")
def one_sample(request, request_id: int):
    """Заявка для окна склада: раздела «Образцы» у склада нет."""
    return service.sample(request.user, request_id)


@router.post("/samples/{request_id}/missing", response=SampleOut)
@require_section("stock")
@require_action("samples.issue")
def missing_sample(request, request_id: int, body: MissingIn):
    """Образца нет или он нашёлся (D-309)."""
    return service.sample_missing(request.user, request_id, body.product_id, missing=body.missing,
                                  request=request)  # fmt: skip


@router.post("/samples/{request_id}/back", response=SampleOut)
@require_section("stock")
@require_action("samples.issue")
def sample_back(request, request_id: int):
    """«Выдано» отметили по ошибке."""
    return service.sample_back(request.user, request_id, request=request)
