"""Раздел «Отчёты»: панели по ролям, период и режим документов."""

from datetime import date, datetime
from typing import Any

from django.http import HttpResponse
from django.utils.http import content_disposition_header
from ninja import Query, Router, Schema

from apps.accounts.permissions import require_action, require_section
from apps.printing import service as printing
from config.clock import Day

from . import service

router = Router(tags=["reports"])


class SetupOut(Schema):
    panels: list[str]
    docs_panels: list[str]
    undated_panels: list[str]
    today: date
    export: bool


class PanelFilter(Schema):
    day_from: Day | None = None
    day_to: Day | None = None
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


class AnalysisOut(Schema):
    text: str
    day: date | None
    made_at: datetime | None
    made_by: str


@router.get("/forecast/analysis", response=AnalysisOut)
@require_section("reports")
def analysis(request):
    """Разбор ИИ по прогнозу компании за сегодня (S57)."""
    return service.analysis(request.user)


@router.post("/forecast/analysis", response=AnalysisOut)
@require_section("reports")
def make_analysis(request):
    return service.make_analysis(request.user, request=request)


class FileIn(Schema):
    day_from: Day | None = None
    day_to: Day | None = None
    docs: str = ""
    labels: dict[str, Any] = {}


@router.post("/{name}/file")
@require_section("reports")
@require_action("reports.export")
def make_file(request, name: str, body: FileIn):
    """Панель в Excel: те же числа, что на экране, с подписями экрана."""
    data, file_name = service.export(
        request.user,
        name,
        start=body.day_from,
        end=body.day_to,
        docs=body.docs,
        labels=body.labels,
        request=request,
    )
    response = HttpResponse(data, content_type=printing.XLSX)
    response["Content-Disposition"] = content_disposition_header(True, file_name)
    return response


@router.get("/{name}", response=PanelOut)
@require_section("reports")
def panel(request, name: str, filters: Query[PanelFilter]):
    return service.panel(request.user, name, start=filters.day_from, end=filters.day_to,
                         docs=filters.docs)  # fmt: skip
