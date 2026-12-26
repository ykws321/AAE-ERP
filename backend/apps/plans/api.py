"""План месяца (S53) и сетки бонусов (S59): окна плана и бонусов в разделе «Отчёты»."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ninja import Router, Schema

from apps.accounts.permissions import require_action, require_section
from apps.reports import service as reports
from config.clock import Day, read_day
from config.errors import ApiProblem

from . import service

router = Router(tags=["plans"])


class GridOut(Schema):
    id: int
    name: str
    status: str
    since: date | None
    until: date | None
    rules: list[dict[str, Any]]
    updated_by: str
    updated_at: datetime | None
    activated_by: str
    activated_at: datetime | None
    waits: bool = False  # ждёт, что этот человек введёт сетку в работу


class GridsOut(Schema):
    grids: list[GridOut]
    people: list[dict[str, Any]]
    can_edit: bool
    can_activate: bool
    own: bool  # только сетка в работе и свои правила в ней


class GridIn(Schema):
    name: str
    rules: list[Any]


class ActivateIn(Schema):
    since: Day


class SimulateIn(Schema):
    rules: list[Any]
    month_from: Day
    month_to: Day


class SimRow(Schema):
    month: date
    owner_id: int
    owner: str
    bonus: Decimal
    current: Decimal
    grid: str
    parts: list[dict[str, Any]]


class SimPerson(Schema):
    owner_id: int
    owner: str
    bonus: Decimal
    current: Decimal


class SimulateOut(Schema):
    months: list[date]
    no_plan: list[date]  # месяцы без плана, когда у правила есть порог плана: оно даёт 0
    rows: list[SimRow]
    people: list[SimPerson]
    total: dict[str, Decimal]


class LineIO(Schema):
    owner_id: int | None = None
    group: str = ""
    metric: str
    target: Decimal


class LastRow(Schema):
    owner_id: int | None = None
    group: str = ""
    shipped_sum: Decimal
    new_clients: int = 0


class LastOut(Schema):
    month: date
    rows: list[LastRow]


class PlanOut(Schema):
    month: date
    status: str
    lines: list[LineIO]
    # Цели прошлого месяца: ими начинают новый план (T62, круг 77).
    before: list[LineIO]
    # Утверждённые цели, пока правка ждёт директора: до его решения считают по ним (D-346).
    approved_lines: list[LineIO] | None
    # Итог прошлого месяца: по нему ставят и утверждают цель (T62, круг 119).
    last: LastOut
    people: list[dict[str, Any]]
    groups: list[str]
    updated_by: str
    updated_at: datetime | None
    approved_by: str
    approved_at: datetime | None
    can_edit: bool
    can_approve: bool


class PlanIn(Schema):
    lines: list[dict[str, Any]]


def _shown(view: dict) -> dict:
    return {**view, "last": reports.month_result(service.previous_month(view["month"]))}


def _month(text: str) -> date:
    try:
        return read_day(text)
    except ApiProblem:
        raise ApiProblem(422, "bad_month") from None


@router.get("/grids", response=GridsOut)
@require_section("reports")
def grids(request):
    """Сетки бонусов. Менеджер без права plans.view видит только сетку в работе."""
    return service.grids(request.user)


@router.post("/grids", response=GridOut)
@require_section("reports")
@require_action("plans.bonus")
def create_grid(request, body: GridIn):
    return service.save_grid(request.user, None, body.name, body.rules, request=request)


@router.post("/grids/{grid_id}", response=GridOut)
@require_section("reports")
@require_action("plans.bonus")
def save_grid(request, grid_id: int, body: GridIn):
    return service.save_grid(request.user, grid_id, body.name, body.rules, request=request)


@router.post("/grids/{grid_id}/copy", response=GridOut)
@require_section("reports")
@require_action("plans.bonus")
def copy_grid(request, grid_id: int):
    return service.copy_grid(request.user, grid_id, request=request)


@router.post("/grids/{grid_id}/delete")
@require_section("reports")
@require_action("plans.bonus")
def delete_grid(request, grid_id: int):
    service.delete_grid(request.user, grid_id, request=request)
    return {"ok": True}


@router.post("/grids/{grid_id}/activate", response=GridOut)
@require_section("reports")
@require_action("plans.rules")
def activate(request, grid_id: int, body: ActivateIn):
    return service.activate(request.user, grid_id, body.since, request=request)


@router.post("/simulate", response=SimulateOut)
@require_section("reports")
@require_action("plans.bonus")
def simulate(request, body: SimulateIn):
    """Проверка правил на истории: правила не сохраняются и в работу не идут."""
    return reports.simulate_bonus(service.clean_rules(body.rules), body.month_from, body.month_to)


@router.get("/{month}", response=PlanOut)
@require_section("reports")
@require_action("plans.view")
def plan(request, month: str):
    return _shown(service.plan_view(request.user, _month(month)))


@router.post("/{month}", response=PlanOut)
@require_section("reports")
@require_action("plans.edit")
def save_plan(request, month: str, body: PlanIn):
    return _shown(service.save_plan(request.user, _month(month), body.lines, request=request))


@router.post("/{month}/approve", response=PlanOut)
@require_section("reports")
@require_action("plans.approve")
def approve(request, month: str):
    return _shown(service.approve(request.user, _month(month), request=request))
