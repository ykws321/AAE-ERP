"""Поиск компаний (S78): маршруты раздела «Клиенты»."""

from datetime import datetime

from ninja import Field, File, Form, Router, Schema
from ninja.files import UploadedFile

from apps.accounts.permissions import has_action, require_action, require_section

from . import service
from .models import Prospect

router = Router(tags=["prospects"])


class CriteriaIn(Schema):
    name: str = Field("", max_length=400)
    cities: str = Field("", max_length=2000)
    rubrics: str = Field("", max_length=2000)
    min_rating: float | None = None
    min_reviews: int = 0
    min_followers: int = 0
    max_branches: int | None = None
    need_whatsapp: bool = True
    note: str = Field("", max_length=1000)


class TouchIn(Schema):
    ids: list[int] = Field(..., max_length=200)
    channel_id: int
    text: str = Field("", max_length=4000)


class ProspectOut(Schema):
    id: int
    name: str
    city: str
    rubric: str
    phone: str
    whatsapp: str
    instagram: str
    email: str
    site: str
    address: str
    rating: float | None
    reviews: int | None
    followers: int | None
    branches: int | None
    score: int
    fit: bool
    reasons: list[str]
    state: str
    version: int | None
    client_id: int | None
    client: str
    dialog_id: int | None
    touched_by: str
    touched_at: datetime | None
    # Чем кончилось касание: ordered, answered, silent. Касания не было — пусто.
    outcome: str = ""


class ListOut(Schema):
    items: list[ProspectOut]
    total: int


def _person(user) -> str:
    return (user.get_full_name() or user.email) if user else ""


def _criteria(row, *, full: bool = False) -> dict:
    out = {
        "id": row.pk,
        "name": row.name,
        "version": row.current.number if row.current else None,
        "rules": service.version_rules(row.current) if row.current else None,
        "count": row.prospects.count(),
    }
    if full:
        out["history"] = service.analytics(row.pk)
    return out


def _prospect(row: Prospect, outcome: str = "") -> dict:
    return {
        "id": row.pk,
        "name": row.name,
        "city": row.city,
        "rubric": row.rubric,
        "phone": row.phone,
        "whatsapp": row.whatsapp,
        "instagram": row.instagram,
        "email": row.email,
        "site": row.site,
        "address": row.address,
        "rating": float(row.rating) if row.rating is not None else None,
        "reviews": row.reviews,
        "followers": row.followers,
        "branches": row.branches,
        "score": row.score,
        "fit": row.fit,
        "reasons": row.reasons or [],
        "state": row.state,
        "version": row.version.number if row.version else None,
        "client_id": row.client_id,
        "client": row.client.name if row.client else "",
        "dialog_id": row.dialog_id,
        "touched_by": _person(row.touched_by),
        "touched_at": row.touched_at,
        "outcome": outcome,
    }


@router.get("/setup", response=dict)
@require_section("clients")
def setup(request):
    """Критерии, номера для первого касания и права экрана."""
    return {
        "criteria": [_criteria(row) for row in service.criteria_list()],
        "channels": service.touch_channels(request.user),
        "can_manage": has_action(request.user, "prospects.manage"),
        "can_touch": has_action(request.user, "prospects.touch"),
        "reasons": list(service.REASONS),
        "name_mark": service.NAME_MARK,
    }


@router.post("/criteria", response=dict)
@require_section("clients")
@require_action("prospects.manage")
def create_criteria(request, body: CriteriaIn):
    return _criteria(service.save_criteria(request.user, body.dict(), request=request), full=True)


@router.get("/criteria/{criteria_id}", response=dict)
@require_section("clients")
def criteria(request, criteria_id: int):
    """Критерии с историей версий и воронкой «найдено → подходит → касание → ответ → заказ»."""
    return _criteria(service.get_criteria(criteria_id), full=True)


@router.post("/criteria/{criteria_id}", response=dict)
@require_section("clients")
@require_action("prospects.manage")
def edit_criteria(request, criteria_id: int, body: CriteriaIn):
    """Правка даёт новую версию. Старая версия остаётся в истории."""
    saved = service.save_criteria(request.user, body.dict(), criteria_id, request=request)
    return _criteria(saved, full=True)


@router.post("/criteria/{criteria_id}/import", response=dict)
@require_section("clients")
@require_action("prospects.manage")
def import_file(request, criteria_id: int, file: File[UploadedFile], city: Form[str] = ""):
    """Файл компаний: выгрузка 2ГИС (Excel) или CSV."""
    data = file.read(service.source.MAX_FILE + 1)
    return service.import_file(request.user, criteria_id, file.name or "", data, city=city,
                               request=request)  # fmt: skip


@router.get("/criteria/{criteria_id}/items", response=ListOut)
@require_section("clients")
def items(request, criteria_id: int, state: str = "", fit: str = "", q: str = "",
          offset: int = 0):  # fmt: skip
    rows, total = service.listing(criteria_id, state=state[:20], fit=fit[:5], q=q[:80],
                                  offset=max(0, offset))  # fmt: skip
    ends = service.outcomes(rows)
    return {"items": [_prospect(row, ends.get(row.pk, "")) for row in rows], "total": total}


@router.post("/{prospect_id}/reject", response=ProspectOut)
@require_section("clients")
@require_action("prospects.manage")
def reject(request, prospect_id: int):
    return _prospect(service.reject(request.user, prospect_id, request=request))


@router.post("/{prospect_id}/restore", response=ProspectOut)
@require_section("clients")
@require_action("prospects.manage")
def restore(request, prospect_id: int):
    """Вернуть компанию, отмеченную «не подходит»."""
    return _prospect(service.restore(request.user, prospect_id, request=request))


@router.post("/touch", response=dict)
@require_section("clients")
@require_action("prospects.touch")
def touch(request, body: TouchIn):
    """Первое касание выбранным компаниям в лимит номера. Второго касания нет (D-129)."""
    return service.touch(request.user, body.ids, body.channel_id, body.text, request=request)
