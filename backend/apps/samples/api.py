"""Раздел «Образцы» (S44): заявки из сделок, отзыв клиента, заметка технолога."""

from datetime import datetime
from decimal import Decimal

from ninja import Query, Router, Schema

from apps.accounts.permissions import require_section

from . import service

router = Router(tags=["samples"])


class ClientRef(Schema):
    id: int
    name: str


class LineOut(Schema):
    product_id: int
    name: str
    quantity: Decimal
    unit: str
    missing: bool = False  # склад: этого образца нет


class SampleOut(Schema):
    id: int
    status: str
    client: ClientRef
    deal_id: int | None
    owner: str
    note: str
    tech_note: str
    result: str
    result_note: str
    created_at: datetime
    issued_at: datetime | None
    done_at: datetime | None
    feedback_due: datetime | None = None  # до этого дня менеджер узнаёт отзыв
    deal_closed: bool = False
    lines: list[LineOut]


class SamplePage(Schema):
    items: list[SampleOut]
    counts: dict[str, int]
    total: int


class LineIn(Schema):
    product_id: int
    # Количество проверяет модуль: ответ sample_quantity, а не общая ошибка формы.
    quantity: str


class SampleIn(Schema):
    deal_id: int
    lines: list[LineIn]
    note: str = ""


class AnswerIn(Schema):
    result: str
    note: str = ""


class NoteIn(Schema):
    note: str = ""


def page_out(data: dict) -> dict:
    return {**data, "items": [service.out(item) for item in data["items"]]}


@router.get("", response=SamplePage)
@require_section("samples")
def listing(request, view: str = "requested", deal_id: int | None = None,
            client_id: int | None = None, offset: int = Query(0, ge=0),
            limit: int = Query(service.PAGE, ge=1, le=500)):  # fmt: skip
    """Виды: requested — ждут выдачи, issued — ждут отзыва, done — с отзывом, cancelled."""
    return page_out(service.listing(request.user, view=view, deal_id=deal_id,
                                    client_id=client_id, offset=offset, limit=limit))  # fmt: skip


@router.post("", response=SampleOut)
@require_section("samples")
def create(request, body: SampleIn):
    return service.out(service.create(request.user, body.dict(), request=request))


@router.get("/{request_id}", response=SampleOut)
@require_section("samples")
def detail(request, request_id: int):
    return service.out(service.get_request(request.user, request_id))


@router.post("/{request_id}/answer", response=SampleOut)
@require_section("samples")
def answer(request, request_id: int, body: AnswerIn):
    item = service.answer(request.user, request_id, body.result, body.note, request=request)
    return service.out(item)


@router.post("/{request_id}/tech-note", response=SampleOut)
@require_section("samples")
def tech_note(request, request_id: int, body: NoteIn):
    return service.out(service.tech_note(request.user, request_id, body.note, request=request))


@router.post("/{request_id}/cancel", response=SampleOut)
@require_section("samples")
def cancel(request, request_id: int):
    return service.out(service.cancel(request.user, request_id, request=request))
