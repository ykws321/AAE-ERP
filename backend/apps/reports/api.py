"""Раздел «Отчёты»: панели по ролям, период и режим документов."""

from datetime import date
from typing import Any

from ninja import Query, Router, Schema

from apps.accounts.permissions import require_section

from . import service

router = Router(tags=["reports"])


class SetupOut(Schema):
    panels: list[str]
    docs_panels: list[str]
    today: date


class PanelFilter(Schema):
    day_from: date | None = None
    day_to: date | None = None
    docs: str = ""


class PanelOut(Schema):
    panel: str
    start: date
    end: date
    docs: str
    tiles: list[dict[str, Any]]
    tables: list[dict[str, Any]]
    bars: list[dict[str, Any]]


@router.get("/setup", response=SetupOut)
@require_section("reports")
def setup(request):
    return service.setup(request.user)


@router.get("/{name}", response=PanelOut)
@require_section("reports")
def panel(request, name: str, filters: Query[PanelFilter]):
    return service.panel(request.user, name, start=filters.day_from, end=filters.day_to,
                         docs=filters.docs)  # fmt: skip
