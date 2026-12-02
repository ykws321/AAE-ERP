"""План месяца и правила бонуса: окно плана в разделе «Отчёты» (S53)."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ninja import Router, Schema

from apps.accounts.permissions import require_action, require_section
from config.errors import ApiProblem

from . import service

router = Router(tags=["plans"])


class RuleIO(Schema):
    sum_percent: Decimal = Decimal(0)
    paid_percent: Decimal = Decimal(0)
    new_client_amount: Decimal = Decimal(0)
    threshold_percent: Decimal = Decimal(0)


class LineIO(Schema):
    owner_id: int | None = None
    group: str = ""
    metric: str
    target: Decimal


class PlanOut(Schema):
    month: date
    status: str
    lines: list[LineIO]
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


def _month(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ApiProblem(422, "bad_month") from None


@router.get("/rules", response=RuleIO)
@require_section("reports")
def rule(request):
    return service.bonus_rule()


@router.post("/rules", response=RuleIO)
@require_section("reports")
@require_action("plans.rules")
def save_rule(request, body: RuleIO):
    return service.save_rule(request.user, body.dict(), request=request)


@router.get("/{month}", response=PlanOut)
@require_section("reports")
@require_action("plans.view")
def plan(request, month: str):
    return service.plan_view(request.user, _month(month))


@router.post("/{month}", response=PlanOut)
@require_section("reports")
@require_action("plans.edit")
def save_plan(request, month: str, body: PlanIn):
    return service.save_plan(request.user, _month(month), body.lines, request=request)


@router.post("/{month}/approve", response=PlanOut)
@require_section("reports")
@require_action("plans.approve")
def approve(request, month: str):
    return service.approve(request.user, _month(month), request=request)
