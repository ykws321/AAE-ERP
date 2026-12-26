"""Планы месяца (S53) и сетки бонусов (S59). Числа выполнения и бонус считает модуль reports."""

from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.accounts import service as accounts
from apps.accounts.permissions import has_action
from apps.audit.service import named, record
from apps.catalog import service as catalog
from config.edits import need_seen
from config.errors import ApiProblem
from config.text import cents

from .models import Grid, Line, Plan

# Чем журнал действий называет записи модуля (D-238).
named(Grid, "name", seen="reports")

MAX_TARGET = Decimal("999999999999.99")
MAX_AMOUNT = Decimal("999999999.99")
MAX_LINES = 500
# За сколько дней до нового месяца CRM напоминает о плане.
AHEAD_DAYS = 7


def next_month(day):
    return (day.replace(day=1) + timedelta(days=32)).replace(day=1)


def previous_month(day):
    return (day.replace(day=1) - timedelta(days=1)).replace(day=1)


def month_of(value) -> object:
    """Месяц плана — первое число. Другой день — ошибка."""
    if value.day != 1:
        raise ApiProblem(422, "bad_month")
    return value


def _person(user) -> str:
    return (user.get_full_name() or user.email) if user else ""


def _number(value, high: Decimal, code: str) -> Decimal:
    try:
        number = Decimal(str(value)).quantize(Decimal("0.01"), ROUND_HALF_UP)
    except InvalidOperation, ValueError:
        raise ApiProblem(422, code) from None
    if not number.is_finite() or number < 0 or number > high:
        raise ApiProblem(422, code)
    return number


def _rate(value) -> Decimal:
    """Ставка бонуса в процентах, до 4 знаков: 0,125 % молча становилась 0,12 % (T62, круг 117)."""
    short, rate = _number(value, Decimal(100), "bad_bonus"), Decimal(str(value))
    if rate == short:
        return short
    if rate > 100 or rate != rate.quantize(Decimal("0.0001"), ROUND_HALF_UP):
        raise ApiProblem(422, "bad_bonus")
    return rate


def _sum(value, high: Decimal, code: str) -> Decimal:
    """Сумма в тенге: «500.000» — разряды с точкой, а не 500 (config.text.cents)."""
    number = _number(value, high, code)
    if not cents(Decimal(str(value))):
        raise ApiProblem(422, code)
    return number


def _approved(plan) -> list[dict] | None:
    if plan.approved_lines is None:
        return None
    return [{**line, "target": Decimal(line["target"])} for line in plan.approved_lines]


def _kept(plan) -> tuple[set, set]:
    """Люди и группы, которые в плане уже стоят или утверждены: ушедшего сотрудника и убранную
    из 1С группу план помнит (T62)."""
    lines = [_line(line) for line in plan.lines.all()] + (_approved(plan) or []) if plan else []
    return ({line["owner_id"] for line in lines if line["owner_id"]},
            {line["group"] for line in lines if line["group"]})  # fmt: skip


def _in_force(plan) -> list[dict] | None:
    """Утверждённые цели плана, пока правка РОП ждёт директора. Правки нет — None (D-346)."""
    return _approved(plan) if plan and plan.status == Plan.Status.APPROVAL else None


def targets(month) -> dict:
    """Цели месяца для расчёта: статус, цели людей и цели групп. Плана нет — пустые цели.

    Правка утверждённого плана ждёт директора: до его решения расчёт идёт по утверждённым целям,
    статус — changed (D-346)."""
    plan = Plan.objects.filter(month=month).first()
    people, groups, status = {}, {}, plan.status if plan else "none"
    lines = _in_force(plan)
    if lines is not None:
        status = "changed"
    elif plan:
        lines = [_line(line) for line in plan.lines.all()]
    for line in lines or []:
        if line["group"]:
            groups[line["group"]] = line["target"]
        else:
            people.setdefault(line["owner_id"], {})[line["metric"]] = line["target"]
    return {"status": status, "people": people, "groups": groups}


def waiting():
    """Ближайший месяц, чей план ждёт директора: экрану дня того, кто утверждает (T62, круг 77)."""
    now = timezone.localdate().replace(day=1)
    rows = Plan.objects.filter(status=Plan.Status.APPROVAL, month__gte=now)
    return rows.order_by("month").values_list("month", flat=True).first()


def missing():
    """Месяц без плана: этот или, за неделю до его начала, следующий. Экрану дня того, кто
    составляет план (T62, круг 77). Месяц до него тоже без плана — компания планов не ведёт."""
    today = timezone.localdate()
    month, coming = today.replace(day=1), next_month(today)
    known = set(Plan.objects.filter(month__in=[previous_month(month), month, coming])
                .values_list("month", flat=True))  # fmt: skip
    if month not in known:
        return month if previous_month(month) in known else None
    return coming if coming not in known and (coming - today).days <= AHEAD_DAYS else None


def _line(line: Line) -> dict:
    return {"owner_id": line.owner_id, "group": line.group, "metric": line.metric,
            "target": line.target}  # fmt: skip


def plan_view(user, month) -> dict:
    """План месяца для окна плана: цели, продавцы, группы товара, кто менял и утвердил."""
    month = month_of(month)
    plan = Plan.objects.filter(month=month).select_related("updated_by", "approved_by").first()
    lines = list(plan.lines.all()) if plan else []
    status = plan.status if plan else "none"
    people, groups = accounts.sellers(_kept(plan)[0]), catalog.group_names()
    # Цели прошлого месяца — начало нового плана. Кто ушёл и какой группы нет, туда не идёт.
    now = {row["id"] for row in people}
    before = Line.objects.filter(plan__month=previous_month(month)).order_by("id")
    return {
        "month": month,
        "status": status,
        "lines": [_line(line) for line in lines],
        "approved_lines": _in_force(plan),
        "before": [
            _line(line)
            for line in before
            if (line.group in groups if line.group else line.owner_id in now)
        ],
        "people": people,
        "groups": groups,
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
    known, kept = _kept(Plan.objects.filter(month=month).first())
    people = {row["id"] for row in accounts.sellers(known)}
    # Группу переименовали или убрали в 1С: цель прошлого плана остаётся, и план записывается (T62).
    groups = set(catalog.group_names()) | kept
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
        target = _sum(item.get("target"), MAX_TARGET, "bad_target")
        if metric == Line.Metric.NEW and target != target.to_integral_value():
            raise ApiProblem(422, "bad_target")
        if target:  # пустая цель — нет цели
            found.append({"owner_id": owner, "group": group, "metric": metric, "target": target})
    return found


def _goals(lines) -> set[tuple]:
    return {(line["owner_id"], line["group"], line["metric"], line["target"]) for line in lines}


def _total(lines) -> str:
    """Сумма целей людей: по ней план читают в журнале."""
    found = (line["target"] for line in lines
             if not line["group"] and line["metric"] == Line.Metric.SHIPPED)  # fmt: skip
    return str(sum(found, Decimal("0.00")))


def save_plan(user, month, items, *, request=None) -> dict:
    """РОП сохраняет план месяца. Любое изменение снова ждёт решения директора.

    Те же цели план не меняют: утверждение остаётся. Вернул утверждённые цели — ждать нечего. План
    без целей директора не ждёт: пока его никто не утверждал, он убирается (T62, круг 119).
    Право plans.edit проверяет маршрут API."""
    month = month_of(month)
    lines = _clean_lines(items, month)
    with transaction.atomic():
        plan, made = Plan.objects.select_for_update().get_or_create(month=month)
        need_seen(request, None if made else plan.updated_at)
        before = [_line(line) for line in plan.lines.all()]
        if not lines and (made or plan.approved_lines is not None):
            raise ApiProblem(422, "plan_empty")
        if not made and _goals(lines) == _goals(before):
            return plan_view(user, month)
        data = {"month": str(month), "total_was": _total(before), "total": _total(lines)}
        if not lines:
            record("plans.removed", actor=user, request=request, obj=plan, data=data)
            plan.lines.all().delete()
            plan.delete()
            return plan_view(user, month)
        plan.lines.all().delete()
        Line.objects.bulk_create(Line(plan=plan, **line) for line in lines)
        back = _goals(lines) == _goals(_approved(plan) or [])
        plan.status = Plan.Status.APPROVED if back else Plan.Status.APPROVAL
        plan.updated_by = user
        plan.save()
    record("plans.saved", actor=user, request=request, obj=plan,
           data={**data, "lines": len(lines)})  # fmt: skip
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
        # Директор утверждает те цели, которые видит: РОП мог изменить план после открытия окна.
        need_seen(request, plan.updated_at)
        lines = [_line(line) for line in plan.lines.all()]
        plan.status, plan.approved_by, plan.approved_at = Plan.Status.APPROVED, user, timezone.now()
        plan.approved_lines = [{**line, "target": str(line["target"])} for line in lines]
        plan.save(update_fields=["status", "approved_by", "approved_at", "approved_lines",
                                 "updated_at"])  # fmt: skip
    record("plans.approved", actor=user, request=request, obj=plan,
           data={"month": str(month), "total": _total(lines)})  # fmt: skip
    return plan_view(user, month)


# --- Сетки бонусов (S59, D-105) ---------------------------------------------------------------

KINDS = ("percent", "steps", "fixed")
BASES = ("shipped", "paid", "revenue_1c", "margin_1c")
SCOPES = ("own", "company")
WHO = ("all", "people")
UNITS = ("month", "order")
VALUES = ("percent", "amount")
EVENTS = ("new_client", "order")
MAX_RULES = 20
MAX_STEPS = 12
MAX_GATE = Decimal(1000)
MAX_NAME = 120
MAX_RULE_NAME = 80


def _bad_rule():
    return ApiProblem(422, "bad_bonus")


def _pick(item: dict, key: str, allowed) -> str:
    value = item.get(key)
    if value not in allowed:
        raise _bad_rule()
    return value


def _people(item: dict, who: str, staff: set[int]) -> list[int]:
    people = item.get("people") or []
    if not isinstance(people, list) or any(not isinstance(one, int) for one in people):
        raise _bad_rule()
    if who != "people":
        return []
    if not people or any(one not in staff for one in people):
        raise _bad_rule()
    return sorted(set(people))


def _rates(item: dict, staff: set[int]) -> dict[str, Decimal]:
    """Личные ставки: сотрудник → процент. Ставка человека заменяет общую ставку правила."""
    rates = item.get("rates") or {}
    if not isinstance(rates, dict):
        raise _bad_rule()
    found = {}
    for key, value in rates.items():
        if not str(key).isdigit() or int(key) not in staff:
            raise _bad_rule()
        found[str(int(key))] = _rate(value)
    return found


def clean_rules(items) -> list[dict]:
    """Проверка правил сетки. Вид: процент от базы, ступени за нового клиента, сумма за событие.
    База: отгрузки CRM, оплаты CRM, выручка 1С без НДС, маржа 1С. Ошибка — bad_bonus."""
    if not isinstance(items, list) or len(items) > MAX_RULES:
        raise _bad_rule()
    # Отключённый остаётся в правиле: бонус за его месяц считается, и сетку можно менять (T62).
    staff = accounts.staff_ids()
    found = []
    for item in items:
        if not isinstance(item, dict):
            raise _bad_rule()
        kind, who = _pick(item, "kind", KINDS), _pick(item, "who", WHO)
        rule = {"name": str(item.get("name") or "").strip()[:MAX_RULE_NAME], "kind": kind,
                "base": _pick(item, "base", BASES), "who": who,
                "people": _people(item, who, staff),
                "gate": _number(item.get("gate", 0), MAX_GATE, "bad_bonus"),
                "cap": _sum(item.get("cap", 0), MAX_AMOUNT, "bad_bonus")}  # fmt: skip
        if kind == "percent":
            rule["scope"] = _pick(item, "scope", SCOPES)
            rule["rate"] = _rate(item.get("rate", 0))
            rule["rates"] = _rates(item, staff)
            rule["threshold"] = _sum(item.get("threshold", 0), MAX_TARGET, "bad_bonus")
        elif kind == "steps":
            rule["unit"] = _pick(item, "unit", UNITS)
            rule["value"] = _pick(item, "value", VALUES)
            steps = item.get("steps")
            if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS:
                raise _bad_rule()
            share = rule["value"] == "percent"
            rule["steps"] = [
                _rate(step) if share else _sum(step, MAX_AMOUNT, "bad_bonus") for step in steps
            ]
        else:
            rule["event"] = _pick(item, "event", EVENTS)
            rule["amount"] = _sum(item.get("amount", 0), MAX_AMOUNT, "bad_bonus")
        found.append(rule)
    return found


def _stored(value):
    """Правило в базе: числа строкой, чтобы JSON хранил их точно."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {key: _stored(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_stored(item) for item in value]
    return value


NUMBER_FIELDS = ("gate", "cap", "rate", "threshold", "amount")


def parse_rules(stored: list[dict]) -> list[dict]:
    """Правила из базы для расчёта: строки чисел → Decimal. Люди не проверяются: в архивной
    сетке может стоять человек, который уже ушёл."""
    found = []
    for rule in stored:
        item = dict(rule)
        for key in NUMBER_FIELDS:
            if key in item:
                item[key] = Decimal(str(item[key]))
        if "steps" in item:
            item["steps"] = [Decimal(str(step)) for step in item["steps"]]
        if "rates" in item:
            item["rates"] = {key: Decimal(str(value)) for key, value in item["rates"].items()}
        found.append(item)
    return found


def _grid_out(grid: Grid) -> dict:
    return {
        "id": grid.pk,
        "name": grid.name,
        "status": grid.status,
        "since": grid.since,
        "until": grid.until,
        "rules": grid.rules,
        "updated_by": _person(grid.updated_by),
        "updated_at": grid.updated_at,
        "activated_by": _person(grid.activated_by),
        "activated_at": grid.activated_at,
    }


def _named(rows) -> set[int]:
    """Люди, которых называют правила сеток: поимённо и личной ставкой."""
    return {
        int(person)
        for grid in rows
        for rule in grid.rules
        for person in [*rule.get("people", []), *rule.get("rates", {})]
    }


def _own_rules(rules: list[dict], user) -> list[dict]:
    """Правила, которые касаются человека: общие и те, где он назван. Личная ставка — только его:
    чужие ставки менеджер видел под номерами сотрудников (T62, круг 117)."""
    me = str(user.pk)
    return [
        {**rule, "people": [user.pk] if rule["who"] == "people" else [],
         **({"rates": {key: rate for key, rate in rule["rates"].items() if key == me}}
            if "rates" in rule else {})}
        for rule in rules if rule["who"] != "people" or user.pk in rule["people"]
    ]  # fmt: skip


def grids(user) -> dict:
    """Сетки бонусов для окна «Сетки бонусов»: черновики, сетка в работе, архив; права человека.
    Без права plans.view (менеджер) — только сетка в работе и свои правила в ней: черновики РОП и
    чужие ставки ему не видны. Кто не правит сетки, получает имена только тех, кто назван."""
    rows = Grid.objects.select_related("updated_by", "activated_by")
    editor, starts = has_action(user, "plans.bonus"), has_action(user, "plans.rules")
    whole = has_action(user, "plans.view")
    if not whole:
        rows = rows.filter(status=Grid.Status.ACTIVE)
    waits = set(_to_start(user).values_list("pk", flat=True)) if starts else set()
    found = [{**_grid_out(grid), "waits": grid.pk in waits} for grid in rows]
    if not whole:
        found = [{**grid, "rules": _own_rules(grid["rules"], user)} for grid in found]
    named = _named(rows)
    people = accounts.staff(named) if editor or whole else []
    return {
        "grids": found,
        "people": people if editor else [one for one in people if one["id"] in named],
        "can_edit": editor,
        "can_activate": starts,
        "own": not whole,
    }


def _to_start(user):
    """Черновики сетки, которые сохранил другой человек: РОП проверил сетку, а в работу её вводит
    директор. Пустой черновик ждать нечего (T62, круг 78)."""
    rows = Grid.objects.filter(status=Grid.Status.DRAFT).exclude(rules=[])
    return rows.exclude(updated_by=user)


def grids_waiting(user) -> int:
    return _to_start(user).count()


def _grid(grid_id: int, *, lock=False) -> Grid:
    rows = Grid.objects.select_for_update() if lock else Grid.objects
    grid = rows.filter(pk=grid_id).first()
    if grid is None:
        raise ApiProblem(404, "not_found")
    return grid


def _grid_name(value) -> str:
    name = str(value or "").strip()
    if not name or len(name) > MAX_NAME:
        raise ApiProblem(422, "bad_grid_name")
    return name


def save_grid(user, grid_id: int | None, name, items, *, request=None) -> dict:
    """РОП создаёт или правит черновик сетки. Сетку в работе и архив менять нельзя: только
    копия. Право plans.bonus проверяет маршрут API."""
    name, rules = _grid_name(name), _stored(clean_rules(items))
    with transaction.atomic():
        if grid_id is None:
            grid = Grid.objects.create(name=name, rules=rules, updated_by=user)
        else:
            grid = _grid(grid_id, lock=True)
            if grid.status != Grid.Status.DRAFT:
                raise ApiProblem(409, "grid_not_draft")
            need_seen(request, grid.updated_at)
            grid.name, grid.rules, grid.updated_by = name, rules, user
            grid.save()
    record("plans.grid_saved", actor=user, request=request, obj=grid,
           data={"name": name, "rules": len(rules)})  # fmt: skip
    return _grid_out(grid)


def copy_grid(user, grid_id: int, *, request=None) -> dict:
    """Копия любой сетки — новый черновик с теми же правилами."""
    source = _grid(grid_id)
    grid = Grid.objects.create(name=source.name, rules=source.rules, updated_by=user)
    record("plans.grid_copied", actor=user, request=request, obj=grid, data={"from": source.pk})
    return _grid_out(grid)


def delete_grid(user, grid_id: int, *, request=None) -> None:
    """Удалить можно только черновик: сетка в работе и архив — история выплат."""
    with transaction.atomic():
        grid = _grid(grid_id, lock=True)
        if grid.status != Grid.Status.DRAFT:
            raise ApiProblem(409, "grid_not_draft")
        name = grid.name
        grid.delete()
    record("plans.grid_deleted", actor=user, request=request, data={"id": grid_id, "name": name})


def _month_before(month):
    return (month - timedelta(days=1)).replace(day=1)


def activate(user, grid_id: int, since, *, request=None) -> dict:
    """Директор вводит черновик в работу с 1-го числа текущего или будущего месяца. Сетка в
    работе уходит в архив: её последний месяц — месяц перед since. Право plans.rules."""
    if since.day != 1 or since < timezone.localdate().replace(day=1):
        raise ApiProblem(422, "bad_since")
    with transaction.atomic():
        grid = _grid(grid_id, lock=True)
        if grid.status != Grid.Status.DRAFT:
            raise ApiProblem(409, "grid_not_draft")
        need_seen(request, grid.updated_at)
        Grid.objects.select_for_update().filter(status=Grid.Status.ACTIVE).update(
            status=Grid.Status.ARCHIVE, until=_month_before(since)
        )
        grid.status, grid.since, grid.until = Grid.Status.ACTIVE, since, None
        grid.activated_by, grid.activated_at = user, timezone.now()
        grid.save()
    record("plans.grid_activated", actor=user, request=request, obj=grid,
           data={"name": grid.name, "since": str(since)})  # fmt: skip
    return _grid_out(grid)


def grid_for(month) -> dict | None:
    """Сетка, по которой считается бонус месяца: в работе или в архиве, месяц внутри её срока.
    Нет такой сетки — нет бонуса."""
    rows = Grid.objects.exclude(status=Grid.Status.DRAFT).filter(since__lte=month)
    rows = rows.filter(Q(until=None) | Q(until__gte=month)).order_by("-since", "-id")
    grid = rows.first()
    if grid is None:
        return None
    return {"id": grid.pk, "name": grid.name, "rules": parse_rules(grid.rules)}
