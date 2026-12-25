"""Раздел «Претензии» (S45): воронка 5 «Рекламация» с данными претензии."""

from datetime import datetime

from django.http import FileResponse
from ninja import File, Query, Router, Schema
from ninja.files import UploadedFile

from apps.accounts.permissions import require_section

from . import service

router = Router(tags=["claims"])


class Ref(Schema):
    id: int
    name: str


class PhotoOut(Schema):
    id: int
    name: str


class ClaimOut(Schema):
    id: int
    status: str
    client: Ref
    deal_id: int
    owner: str
    order_id: int | None
    # Заказ претензии откроется у этого сотрудника: экран ставит ссылку.
    order_open: bool
    product: Ref | None
    batch: str
    problem: str
    photos: list[PhotoOut]
    check_note: str
    checked_at: datetime | None
    decision: str
    source: str
    decision_note: str
    decided_at: datetime | None
    execution_note: str
    executed_at: datetime | None
    told_at: datetime | None
    # Клиент ещё не знает решения. Сообщает: me — тот, кто смотрит, manager — менеджер претензии.
    to_tell: str
    created_at: datetime
    due_at: datetime
    late: bool


class ClaimPage(Schema):
    items: list[ClaimOut]
    counts: dict[str, int]
    # Сколько из них ждут шага этого сотрудника: только представления, где такие есть.
    waits: dict[str, int]
    total: int


class ClaimIn(Schema):
    client_id: int
    order_id: int | None = None
    product_id: int | None = None
    batch: str = ""
    problem: str = ""


class ClaimEdit(Schema):
    order_id: int | None = None
    product_id: int | None = None
    batch: str | None = None
    problem: str | None = None


class NoteIn(Schema):
    note: str = ""


class ToldIn(Schema):
    done: bool = True


class WaitingOut(Schema):
    count: int


class DecisionIn(Schema):
    decision: str
    source: str
    note: str = ""


def one(request, item) -> dict:
    return many(request, [item])[0]


def many(request, items) -> list[dict]:
    known = service.open_orders(request.user, items)
    tell = service.tellers(request.user, items)
    return [
        {
            **service.out(item),
            "order_open": item.order_id in known,
            "to_tell": tell.get(item.pk, ""),
        }
        for item in items
    ]


@router.get("", response=ClaimPage)
@require_section("claims")
def listing(request, view: str = "accepted", client_id: int | None = None, q: str = "",
            offset: int = Query(0, ge=0),
            limit: int = Query(service.PAGE, ge=1, le=500)):  # fmt: skip
    """Виды: accepted, check, decision, execution — этапы; tell — клиент не знает решения;
    closed — закрытые; all — все."""
    data = service.listing(request.user, view=view, client_id=client_id, q=q,
                           offset=offset, limit=limit)  # fmt: skip
    return {**data, "items": many(request, data["items"])}


@router.post("", response=ClaimOut)
@require_section("claims")
def create(request, body: ClaimIn):
    return one(request, service.create(request.user, body.dict(), request=request))


@router.get("/waiting", response=WaitingOut)
@require_section("claims")
def waiting(request):
    """Сколько претензий ждут шага этого сотрудника: число в меню."""
    return {"count": sum(service.waits(request.user).values())}


@router.get("/{claim_id}", response=ClaimOut)
@require_section("claims")
def detail(request, claim_id: int):
    return one(request, service.get_claim(request.user, claim_id))


@router.post("/{claim_id}", response=ClaimOut)
@require_section("claims")
def edit(request, claim_id: int, body: ClaimEdit):
    """Правка на этапе «Принята»: в запросе только поля, которые меняются."""
    data = body.dict(exclude_unset=True)
    return one(request, service.edit(request.user, claim_id, data, request=request))


@router.post("/{claim_id}/photos", response=ClaimOut)
@require_section("claims")
def add_photo(request, claim_id: int, file: File[UploadedFile]):
    item = service.add_photo(request.user, claim_id, name=file.name or "", data=file.read(),
                             request=request)  # fmt: skip
    return one(request, item)


@router.get("/{claim_id}/photos/{photo_id}")
@require_section("claims")
def photo(request, claim_id: int, photo_id: int):
    path, name, mime = service.photo_of(request.user, claim_id, photo_id)
    return FileResponse(path.open("rb"), filename=name, content_type=mime)


@router.post("/{claim_id}/to-check", response=ClaimOut)
@require_section("claims")
def to_check(request, claim_id: int):
    return one(request, service.to_check(request.user, claim_id, request=request))


@router.post("/{claim_id}/checked", response=ClaimOut)
@require_section("claims")
def checked(request, claim_id: int, body: NoteIn):
    return one(request, service.checked(request.user, claim_id, body.note, request=request))


@router.post("/{claim_id}/decide", response=ClaimOut)
@require_section("claims")
def decide(request, claim_id: int, body: DecisionIn):
    item = service.decide(request.user, claim_id, body.decision, body.source, body.note,
                          request=request)  # fmt: skip
    return one(request, item)


@router.post("/{claim_id}/executed", response=ClaimOut)
@require_section("claims")
def executed(request, claim_id: int, body: NoteIn):
    return one(request, service.executed(request.user, claim_id, body.note, request=request))


@router.post("/{claim_id}/told", response=ClaimOut)
@require_section("claims")
def told(request, claim_id: int, body: ToldIn):
    """Клиенту сообщили решение; done=false снимает свою отметку."""
    item = service.told(request.user, claim_id, done=body.done, request=request)
    return one(request, item)
