"""Планы месяца и правила бонуса (S53). Числа выполнения считает модуль reports по каталогу."""

from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from apps.accounts import service as accounts
from apps.accounts.permissions import has_action
from apps.audit.service import record
from apps.catalog import service as catalog
from config.errors import ApiProblem

from .models import BonusRule, Line, Plan

MAX_TARGET = Decimal("999999999999.99")
MAX_AMOUNT = Decimal("999999999.99")
MAX_LINES = 500
RULE_PERCENTS = ("sum_percent", "paid_percent", "threshold_percent")


def month_of(value) -> object:
    """Месяц плана — первое число. Другой день — ошибка."""
    if value.day != 1:
        raise ApiProblem(422, "bad_month")
    return value


def _person(user) -> str:
    return (user.get_full_name() or user.email) if user else ""


def _number(value, high: Decimal, code: str) -> Decimal:
    try:
        number = Decimal(str(value)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        raise ApiProblem(422, code) from None
    if not number.is_finite() or number < 0 or number > high:
        raise ApiProblem(422, code)
    return number


def targets(month) -> dict:
    """Цели месяца для расчёта: статус, цели людей и цели групп. Плана нет — пустые цели."""
    plan = Plan.objects.filter(month=month).first()
    people, groups = {}, {}
    if plan:
        for line in plan.lines.all():
            if line.group:
                groups[line.group] = line.target
            else:
                people.setdefault(line.owner_id, {})[line.metric] = line.target
    return {"status": plan.status if plan else "none", "people": people, "groups": groups}


def plan_view(user, month) -> dict:
    """План месяца для окна плана: цели, продавцы, группы товара, кто менял и утвердил."""
    month = month_of(month)
    plan = Plan.objects.filter(month=month).select_related("updated_by", "approved_by").first()
    lines = list(plan.lines.all()) if plan else []
    owners = {line.owner_id for line in lines if line.owner_id}
    status = plan.status if plan else "none"
    return {
        "month": month,
        "status": status,
        "lines": [
            {
                "owner_id": line.owner_id,
                "group": line.group,
                "metric": line.metric,
                "target": line.target,
            }
            for line in lines
        ],  # fmt: skip
        "people": accounts.sellers(owners),
        "groups": catalog.group_names(),
        "updated_by": _person(plan.updated_by) if plan else "",
        "updated_at": plan.updated_at if plan else None,
        "approved_by": _person(plan.approved_by) if plan else "",
        "approved_at": plan.approved_at if plan else None,
        "can_edit": has_action(user, "plans.edit"),
        "can_approve": has_action(user, "plans.approve") and status == Plan.Status.APPROVAL,
    }


def _clean_lines(items, month) -> list[dict]:
    if not isinstance(items, list) or len(items) > MAX_LINES:
        raise ApiProblem(422, "bad_line")
    plan = Plan.objects.filter(month=month).first()
    known = {line.owner_id for line in plan.lines.all()} if plan else set()
    people = {row["id"] for row in accounts.sellers(known)}
    groups = set(catalog.group_names())
    found, seen = [], set()
    for item in items:
        owner, group = item.get("owner_id"), str(item.get("group") or "")
        metric = item.get("metric")
        if metric not in Line.Metric.values:
            raise ApiProblem(422, "bad_line")
        if group:
            if owner is not None or group not in groups or metric != Line.Metric.SHIPPED:
                raise ApiProblem(422, "bad_line")
        elif owner not in people:
            raise ApiProblem(422, "bad_line")
        key = (owner, group, metric)
        if key in seen:
            raise ApiProblem(422, "bad_line")
        seen.add(key)
        target = _number(item.get("target"), MAX_TARGET, "bad_target")
        if metric == Line.Metric.NEW and target != target.to_integral_value():
            raise ApiProblem(422, "bad_target")
        if target:  # пустая цель — нет цели
            found.append({"owner_id": owner, "group": group, "metric": metric, "target": target})
    return found


def save_plan(user, month, items, *, request=None) -> dict:
    """РОП сохраняет план месяца. Любое изменение снова ждёт решения директора.

    Право plans.edit проверяет маршрут API."""
    month = month_of(month)
    lines = _clean_lines(items, month)
    with transaction.atomic():
        plan, _created = Plan.objects.select_for_update().get_or_create(month=month)
        plan.lines.all().delete()
        Line.objects.bulk_create(Line(plan=plan, **line) for line in lines)
        plan.status = Plan.Status.APPROVAL
        plan.updated_by, plan.approved_by, plan.approved_at = user, None, None
        plan.save()
    record("plans.saved", actor=user, request=request, obj=plan,
           data={"month": str(month), "lines": len(lines)})  # fmt: skip
    return plan_view(user, month)


def approve(user, month, *, request=None) -> dict:
    """Директор утверждает план месяца. Право plans.approve проверяет маршрут API."""
    month = month_of(month)
    with transaction.atomic():
        plan = Plan.objects.select_for_update().filter(month=month).first()
        if plan is None:
            raise ApiProblem(404, "not_found")
        if plan.status != Plan.Status.APPROVAL:
            raise ApiProblem(409, "bad_status")
        plan.status, plan.approved_by, plan.approved_at = Plan.Status.APPROVED, user, timezone.now()
        plan.save(update_fields=["status", "approved_by", "approved_at", "updated_at"])
    record("plans.approved", actor=user, request=request, obj=plan, data={"month": str(month)})
    return plan_view(user, month)


def _rule() -> BonusRule:
    return BonusRule.objects.order_by("id").first() or BonusRule()


def bonus_rule() -> dict:
    """Правила бонуса для расчёта и окна правил."""
    rule = _rule()
    names = (*RULE_PERCENTS, "new_client_amount")
    return {name: Decimal(getattr(rule, name)).quantize(Decimal("0.01")) for name in names}


def save_rule(user, data: dict, *, request=None) -> dict:
    """Директор задаёт правила бонуса. Журнал хранит новые значения.

    Право plans.rules проверяет маршрут API."""
    values = {name: _number(data.get(name, 0), Decimal(100), "bad_bonus") for name in RULE_PERCENTS}
    values["new_client_amount"] = _number(data.get("new_client_amount", 0), MAX_AMOUNT,
                                          "bad_bonus")  # fmt: skip
    with transaction.atomic():
        rule = BonusRule.objects.select_for_update().order_by("id").first() or BonusRule()
        for name, value in values.items():
            setattr(rule, name, value)
        rule.updated_by = user
        rule.save()
    record("plans.rule_saved", actor=user, request=request,
           data={name: str(value) for name, value in values.items()})  # fmt: skip
    return bonus_rule()
