"""Маршруты сделок. Сделки живут в разделе «Клиенты»; экран «Мой день» читает их списки."""

from datetime import datetime

from django.utils import timezone
from ninja import Query, Router, Schema

from apps.accounts.permissions import require_action, require_section

from . import funnels, service
from .models import Task

router = Router()


class PersonOut(Schema):
    id: int
    name: str
    role: str


class StageOut(Schema):
    code: str
    minutes: int | None


class FunnelOut(Schema):
    code: str
    stages: list[StageOut]


class MetaOut(Schema):
    funnels: list[FunnelOut]
    facts: list[str]
    reasons: list[str]
    sources: list[str]
    people: list[PersonOut]


class TaskOut(Schema):
    id: int
    deal_id: int
    client: str
    kind: str
    title: str
    due_at: datetime
    state: str
    overdue: bool
    assignee: str


class DealOut(Schema):
    id: int
    funnel: str
    stage: str
    result: str
    source: str
    title: str
    client_id: int
    client: str
    city: str
    owner_id: int | None
    owner: str
    stage_at: datetime
    due_at: datetime | None
    overdue: bool
    has_task: bool | None = None
    created_at: datetime
    closed_at: datetime | None
    lost_reason: str


class EventOut(Schema):
    action: str
    at: datetime
    by: str
    data: dict


class DealFull(DealOut):
    facts: dict
    lost_note: str
    tasks: list[TaskOut]
    events: list[EventOut]


class DayOut(Schema):
    overdue: list[TaskOut]
    today: list[TaskOut]
    later: int
    leads: list[DealOut]
    idle: list[DealOut]
    open: int


class ColumnOut(Schema):
    code: str
    total: int
    deals: list[DealOut]


class BoardOut(Schema):
    stages: list[ColumnOut]
    won: int
    lost: int


class DealIn(Schema):
    funnel: str = "new_client"
    client_id: int | None = None
    name: str = ""
    phone: str = ""
    city: str = ""
    contact_person: str = ""
    note: str = ""
    source: str = ""
    title: str = ""
    owner_id: int | None = None


class StageIn(Schema):
    stage: str


class FactsIn(Schema):
    production: str | None = None
    volume: str | None = None
    groups: str | None = None
    supplier: str | None = None


class LostIn(Schema):
    reason: str
    note: str = ""


class OwnerIn(Schema):
    owner_id: int


class TaskIn(Schema):
    title: str
    due_at: str


def _name(user) -> str:
    if user is None:
        return ""
    return f"{user.first_name} {user.last_name}".strip() or user.email


def _task(task: Task) -> dict:
    return {
        "id": task.id,
        "deal_id": task.deal_id,
        "client": task.deal.client.name,
        "kind": task.kind,
        "title": task.title,
        "due_at": task.due_at,
        "state": task.state,
        "overdue": task.state == Task.State.OPEN and task.due_at < timezone.now(),
        "assignee": _name(task.assignee),
    }


def _deal(deal) -> dict:
    return {
        "id": deal.id,
        "funnel": deal.funnel,
        "stage": deal.stage,
        "result": deal.result,
        "source": deal.source,
        "title": deal.title,
        "client_id": deal.client_id,
        "client": deal.client.name,
        "city": deal.client.city,
        "owner_id": deal.owner_id,
        "owner": _name(deal.owner),
        "stage_at": deal.stage_at,
        "due_at": deal.due_at,
        "overdue": deal.due_at is not None and deal.due_at < timezone.now(),
        "has_task": getattr(deal, "has_task", None),
        "created_at": deal.created_at,
        "closed_at": deal.closed_at,
        "lost_reason": deal.lost_reason,
    }


def _full(deal) -> dict:
    return {
        **_deal(deal),
        "facts": deal.facts,
        "lost_note": deal.lost_note,
        "tasks": [_task(task) for task in service.tasks_of(deal)],
        "events": [
            {"action": row.action, "at": row.created_at, "by": _name(row.actor), "data": row.data}
            for row in service.timeline(deal)
        ],
    }


@router.get("/meta", response=MetaOut)
@require_section("clients")
@require_action("deals.work")
def meta(request):
    """Воронки, причины отказа, источники и сотрудники для форм."""
    return {
        "funnels": [
            {"code": code, "stages": [{"code": s, "minutes": m} for s, m in order]}
            for code, order in funnels.FUNNELS.items()
        ],
        "facts": list(funnels.FACTS),
        "reasons": list(funnels.LOST_REASONS),
        "sources": list(funnels.SOURCES),
        "people": [
            {"id": user.id, "name": _name(user), "role": user.role} for user in service.people()
        ],
    }


@router.get("/my-day", response=DayOut)
@require_section("clients")
@require_action("deals.work")
def my_day(request, scope: str = Query("mine", pattern="^(mine|all)$")):
    """Списки дня. Раздел «Мой день» видят роли, у которых есть и раздел «Клиенты»."""
    day = service.my_day(request.user, scope)
    return {
        **day,
        "overdue": [_task(task) for task in day["overdue"]],
        "today": [_task(task) for task in day["today"]],
        "leads": [_deal(deal) for deal in day["leads"]],
        "idle": [_deal(deal) for deal in day["idle"]],
    }


@router.get("/board", response=BoardOut)
@require_section("clients")
@require_action("deals.work")
def board(request, funnel: str = "new_client", scope: str = Query("mine", pattern="^(mine|all)$")):
    """Воронка: открытые сделки по этапам."""
    data = service.board(request.user, funnel, scope)
    return {
        **data,
        "stages": [
            {**column, "deals": [_deal(deal) for deal in column["deals"]]}
            for column in data["stages"]
        ],
    }


@router.get("/client/{client_id}", response=list[DealOut])
@require_section("clients")
@require_action("deals.work")
def client_deals(request, client_id: int):
    """Сделки 1 клиента, которые видит человек."""
    return [_deal(deal) for deal in service.client_deals(request.user, client_id)]


@router.post("", response=DealFull)
@require_section("clients")
@require_action("deals.work")
def create_deal(request, body: DealIn):
    """Новый лид или новая сделка клиента."""
    deal = service.create_deal(body.dict(), actor=request.user, request=request)
    return _full(service.get_deal(request.user, deal.pk))


@router.post("/tasks/{task_id}/done", response=TaskOut)
@require_section("clients")
@require_action("deals.work")
def finish_task(request, task_id: int):
    return _task(service.finish_task(request.user, task_id, request=request))


@router.get("/{deal_id}", response=DealFull)
@require_section("clients")
@require_action("deals.work")
def read_deal(request, deal_id: int):
    """Сделка с задачами и историей. Менеджер видит свои сделки."""
    return _full(service.get_deal(request.user, deal_id))


@router.post("/{deal_id}/stage", response=DealFull)
@require_section("clients")
@require_action("deals.work")
def move(request, deal_id: int, body: StageIn):
    return _full(service.move(request.user, deal_id, body.stage, request=request))


@router.post("/{deal_id}/facts", response=DealFull)
@require_section("clients")
@require_action("deals.work")
def set_facts(request, deal_id: int, body: FactsIn):
    facts = body.dict(exclude_unset=True)
    return _full(service.set_facts(request.user, deal_id, facts, request=request))


@router.post("/{deal_id}/lost", response=DealFull)
@require_section("clients")
@require_action("deals.work")
def lost(request, deal_id: int, body: LostIn):
    deal = service.close_lost(request.user, deal_id, body.reason, body.note, request=request)
    return _full(deal)


@router.post("/{deal_id}/won", response=DealFull)
@require_section("clients")
@require_action("deals.work")
def won(request, deal_id: int):
    return _full(service.close_won(request.user, deal_id, request=request))


@router.post("/{deal_id}/owner", response=DealFull)
@require_section("clients")
@require_action("deals.all")
def reassign(request, deal_id: int, body: OwnerIn):
    """Передача сделки другому сотруднику: право руководителя."""
    return _full(service.reassign(request.user, deal_id, body.owner_id, request=request))


@router.post("/{deal_id}/tasks", response=DealFull)
@require_section("clients")
@require_action("deals.work")
def add_task(request, deal_id: int, body: TaskIn):
    service.add_task(request.user, deal_id, body.title, body.due_at, request=request)
    return _full(service.get_deal(request.user, deal_id))
