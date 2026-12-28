"""Маршруты сделок. Сделки живут в разделе «Клиенты»; экран «Мой день» читает их списки."""

from datetime import date, datetime
from decimal import Decimal

from django.utils import timezone
from ninja import Query, Router, Schema

from apps.accounts.permissions import require_action, require_section
from config.clock import Day

from . import funnels, service
from .models import Task

router = Router()


class PersonOut(Schema):
    id: int
    name: str
    role: str
    away: bool


class StageOut(Schema):
    code: str
    minutes: int | None


class FunnelOut(Schema):
    code: str
    stages: list[StageOut]


class MetaOut(Schema):
    funnels: list[FunnelOut]
    system_funnels: list[str]
    facts: list[str]
    reasons: list[str]
    sources: list[str]
    people: list[PersonOut]


class TaskOut(Schema):
    id: int
    deal_id: int
    # Задача претензии открывает претензию, а не её сделку.
    claim_id: int | None
    client: str
    # Воронка сделки: подпись задачи этапа зависит от воронки (S46).
    funnel: str
    kind: str
    title: str
    due_at: datetime
    state: str
    overdue: bool
    assignee: str
    # Свою отметку «Готово» человек ещё может снять (D-237).
    can_reopen: bool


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
    # Компания написала первой и ждёт ответа клиента: дело не за нами (D-259).
    waits: bool = False
    # Клиент уже отказывался и вернулся (D-313).
    back: bool = False
    created_at: datetime
    closed_at: datetime | None
    lost_reason: str


class EventOut(Schema):
    action: str
    at: datetime
    by: str
    data: dict
    whom: str = ""  # кому передали сделку: пусто — стала без менеджера
    task: dict | None = None  # какую задачу поставили, сделали, вернули: {title, kind}


class RefusalOut(Schema):
    at: datetime
    reason: str
    note: str
    owner: str


class LostDeal(DealOut):
    lost_note: str


class ReasonOut(Schema):
    code: str
    total: int


class LostOut(Schema):
    total: int
    reasons: list[ReasonOut]
    deals: list[LostDeal]


class ClientWaitOut(Schema):
    id: int
    product: str
    quantity: Decimal
    unit: str


class DealFull(DealOut):
    # Отказ ещё можно снять. Прошлый отказ этого клиента: на чём расстались (D-313).
    can_return: bool
    before: RefusalOut | None
    # Первый заказ подтверждён: сделку закроет его оплата.
    placed: bool
    # Этапы, на которые сделку можно перевести сейчас: остальные кнопки окно не предлагает.
    next_stages: list[str]
    # Этап, который откроют условия клиента: их утверждает РОП. Пусто — ждать нечего.
    needs_terms: str
    # Претензия этой сделки: этапы меняются в ней.
    claim_id: int | None
    # Чего не хватает для следующего этапа: поля квалификации и «city».
    missing: list[str]
    facts: dict
    lost_note: str
    client_waits: list[ClientWaitOut] = []
    # Ответственный не видит переписку с клиентом: название номера или пустая строка.
    closed_chat: str | None
    tasks: list[TaskOut]
    events: list[EventOut]


class Agreed(Schema):
    outcome: str
    on: date | None


class RhythmOut(Schema):
    client_id: int
    client: str
    city: str
    orders: int
    last_order_on: date
    interval_days: int | None
    threshold_days: int
    expected_on: date
    days: int
    ratio: Decimal
    status: str
    signals: list[dict]
    owner: str
    agreed: Agreed | None = None  # договорились с клиентом под риском (D-262)


class DayOut(Schema):
    free: list[DealOut]  # без менеджера: тому, кто видит все сделки
    terms: list[DealOut]
    overdue: list[TaskOut]
    today: list[TaskOut]
    later: int
    leads: list[DealOut]
    idle: list[DealOut]
    open: int
    due: list[RhythmOut]
    risk: list[RhythmOut]
    totals: dict[str, int]


class StageSettingOut(Schema):
    funnel: str
    stage: str
    default: int | None
    minutes: int | None


class SettingsOut(Schema):
    stages: list[StageSettingOut]
    rhythm: dict
    rhythm_default: dict
    # Пределы параметров ритма: экран называет поле, которое в них не попало (T62).
    limits: dict[str, tuple[float, float]]
    can_edit: bool


class StageSettingIn(Schema):
    funnel: str
    stage: str
    minutes: int | None = None


class SettingsIn(Schema):
    stages: list[StageSettingIn] = []
    rhythm: dict = {}


class OutcomeIn(Schema):
    outcome: str
    on: str | None = None
    reason: str = ""
    note: str = ""
    drop_waits: bool = False


class ColumnOut(Schema):
    code: str
    total: int
    deals: list[DealOut]


class BoardOut(Schema):
    stages: list[ColumnOut]
    funnels: dict[str, int]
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
    drop_waits: bool = False  # клиент и товара больше не ждёт (D-327)


class OwnerIn(Schema):
    owner_id: int


class TaskIn(Schema):
    title: str
    due_at: str


def _name(user) -> str:
    if user is None:
        return ""
    return f"{user.first_name} {user.last_name}".strip() or user.email


def _tasks(tasks, user) -> list[dict]:
    claims = service.claim_ids([task.deal for task in tasks])
    return [_task(task, user, claims) for task in tasks]


def _task(task: Task, user, claims: dict[int, int]) -> dict:
    return {
        "id": task.id,
        "deal_id": task.deal_id,
        "claim_id": claims.get(task.deal_id),
        "client": task.deal.client.name,
        "funnel": task.deal.funnel,
        "kind": task.kind,
        "title": task.title,
        "due_at": task.due_at,
        "state": task.state,
        "overdue": task.state == Task.State.OPEN and task.due_at < timezone.now(),
        "assignee": _name(task.assignee),
        "can_reopen": service.can_reopen(user, task),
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
        "waits": getattr(deal, "waits", False),
        "back": getattr(deal, "back", False),
        "created_at": deal.created_at,
        "closed_at": deal.closed_at,
        "lost_reason": deal.lost_reason,
    }


def _refusal(found: dict | None) -> dict | None:
    return found and {**found, "owner": _name(found["owner"])}


def _events(deal) -> list[dict]:
    """История сделки. Журнал хранит номера: имя и название задачи даёт service.told_in."""
    rows = service.timeline(deal)
    people, tasks = service.told_in(deal, rows)
    return [
        {
            "action": row.action,
            "at": row.created_at,
            "by": _name(row.actor),
            "data": row.data,
            "whom": _name(people.get(row.data.get("to"))),
            "task": tasks.get(row.data.get("task")),
        }
        for row in rows
    ]


def _full(deal, user) -> dict:
    return {
        "can_return": service.can_return(deal),
        "before": _refusal(service.before(user, deal)),
        "placed": service.placed(deal),
        "claim_id": service.claim_ids([deal]).get(deal.pk),
        **_deal(deal),
        "waits": service.waits(deal),
        **service.next_stages(user, deal),
        "missing": service.missing(deal),
        "facts": service.facts_of(deal),
        "lost_note": deal.lost_note,
        "client_waits": service.client_waits(user, deal),
        "closed_chat": service.closed_chat(user, deal),
        "tasks": _tasks(service.tasks_of(deal), user),
        "events": _events(deal),
    }


@router.get("/meta", response=MetaOut)
@require_section("clients")
@require_action("deals.work")
def meta(request):
    """Воронки, причины отказа, источники и сотрудники для форм."""
    table, gone = service.stage_table(), service.away()
    return {
        "funnels": [
            {
                "code": code,
                "stages": [{"code": stage, "minutes": table[(code, stage)]} for stage, _ in order],
            }
            for code, order in funnels.FUNNELS.items()
        ],
        "system_funnels": list(funnels.SYSTEM_FUNNELS),
        "facts": list(funnels.FACTS),
        "reasons": list(funnels.LOST_REASONS),
        "sources": list(funnels.SOURCES),
        "people": [
            {"id": user.id, "name": _name(user), "role": user.role, "away": user.id in gone}
            for user in service.people()
        ],
    }


@router.get("/my-day", response=DayOut)
@require_section("clients")
@require_action("deals.work")
def my_day(
    request,
    scope: str = Query("mine", pattern="^(mine|all)$"),
    limit: int = Query(service.LIST_LIMIT, ge=1, le=500),
):
    """Списки дня. Без раздела «Клиенты» экран их не просит: today отвечает sales = нет."""
    day = service.my_day(request.user, scope, limit)
    rhythm = service.rhythm_lists(request.user, scope, limit)
    return {
        **day,
        **rhythm,
        "totals": {**day["totals"], **rhythm["totals"]},
        "free": [_deal(deal) for deal in day["free"]],
        "terms": [_deal(deal) for deal in day["terms"]],
        "overdue": _tasks(day["overdue"], request.user),
        "today": _tasks(day["today"], request.user),
        "leads": [_deal(deal) for deal in day["leads"]],
        "idle": [_deal(deal) for deal in day["idle"]],
    }


@router.get("/board", response=BoardOut)
@require_section("clients")
@require_action("deals.work")
def board(
    request,
    funnel: str = "new_client",
    scope: str = Query("mine", pattern="^(mine|all)$"),
    limit: int = Query(service.LIST_LIMIT, ge=1, le=500),
):
    """Воронка: открытые сделки по этапам."""
    data = service.board(request.user, funnel, scope, limit)
    return {
        **data,
        "stages": [
            {**column, "deals": [_deal(deal) for deal in column["deals"]]}
            for column in data["stages"]
        ],
    }


@router.get("/lost", response=LostOut)
@require_section("clients")
@require_action("deals.work")
def lost_list(
    request,
    funnel: str = "new_client",
    scope: str = Query("mine", pattern="^(mine|all)$"),
    limit: int = Query(service.LIST_LIMIT, ge=1, le=500),
):
    """Отказы за 30 дней: причины и сделки."""
    data = service.lost_list(request.user, funnel, scope, limit)
    rows = [{**_deal(deal), "lost_note": deal.lost_note} for deal in data["deals"]]
    return {**data, "deals": rows}


@router.get("/settings", response=SettingsOut)
@require_section("clients")
@require_action("deals.work")
def read_settings(request):
    """Сроки этапов и параметры ритма. Править может РОП, директор, владелец платформы."""
    return service.settings_view(request.user)


@router.post("/settings", response=SettingsOut)
@require_section("clients")
@require_action("deals.settings")
def change_settings(request, body: SettingsIn):
    return service.set_settings(request.user, body.model_dump(), request=request)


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
    return _full(service.get_deal(request.user, deal.pk), request.user)


@router.post("/tasks/{task_id}/done", response=TaskOut)
@require_section("clients")
@require_action("deals.work")
def finish_task(request, task_id: int):
    task = service.finish_task(request.user, task_id, request=request)
    return _tasks([task], request.user)[0]


@router.post("/tasks/{task_id}/reopen", response=TaskOut)
@require_section("clients")
@require_action("deals.work")
def reopen_task(request, task_id: int):
    """«Вернуть» после «Готово»: свой шаг, в течение часа."""
    task = service.reopen_task(request.user, task_id, request=request)
    return _tasks([task], request.user)[0]


@router.get("/{deal_id}", response=DealFull)
@require_section("clients")
@require_action("deals.work")
def read_deal(request, deal_id: int):
    """Сделка с задачами и историей. Менеджер видит свои сделки."""
    return _full(service.get_deal(request.user, deal_id), request.user)


@router.post("/{deal_id}/stage", response=DealFull)
@require_section("clients")
@require_action("deals.work")
def move(request, deal_id: int, body: StageIn):
    return _full(service.move(request.user, deal_id, body.stage, request=request), request.user)


@router.post("/{deal_id}/facts", response=DealFull)
@require_section("clients")
@require_action("deals.work")
def set_facts(request, deal_id: int, body: FactsIn):
    facts = body.dict(exclude_unset=True)
    return _full(service.set_facts(request.user, deal_id, facts, request=request), request.user)


@router.post("/{deal_id}/lost", response=DealFull)
@require_section("clients")
@require_action("deals.work")
def lost(request, deal_id: int, body: LostIn):
    deal = service.close_lost(request.user, deal_id, body.reason, body.note,
                              drop_waits=body.drop_waits, request=request)  # fmt: skip
    return _full(deal, request.user)


@router.post("/{deal_id}/reopen", response=DealFull)
@require_section("clients")
@require_action("deals.work")
def reopen(request, deal_id: int):
    """Снять отказ: сделка снова открыта на том же этапе."""
    return _full(service.reopen_deal(request.user, deal_id, request=request), request.user)


@router.post("/{deal_id}/won", response=DealFull)
@require_section("clients")
@require_action("deals.work")
def won(request, deal_id: int):
    return _full(service.close_won(request.user, deal_id, request=request), request.user)


@router.post("/{deal_id}/outcome", response=DealFull)
@require_section("clients")
@require_action("deals.work")
def outcome(request, deal_id: int, body: OutcomeIn):
    """Результат сигнала «Возврат клиента»: заказ будет, отложить, клиент ушёл."""
    deal = service.return_outcome(request.user, deal_id, body.outcome, on=body.on,
                                  reason=body.reason, note=body.note,
                                  drop_waits=body.drop_waits, request=request)  # fmt: skip
    return _full(service.get_deal(request.user, deal.pk), request.user)


class TakerOut(Schema):
    id: int
    name: str
    deals: int
    away: bool
    closed: int  # раздача: клиентов, чью переписку он не видит


class WorkOut(Schema):
    user_id: int
    name: str
    deals: int
    tasks: int
    rhythm: int
    orders: int
    waiting: int
    samples: int
    active: bool
    people: list[TakerOut]


class TransferIn(Schema):
    to_id: int
    on_leave: bool = False
    until: Day | None = None


class SpreadIn(Schema):
    to_ids: list[int]


class SpreadPart(Schema):
    id: int
    name: str
    deals: int
    closed: int


class SpreadOut(Schema):
    people: list[SpreadPart]
    handovers: list[int]


class BackOut(Schema):
    deals: int
    tasks: int
    rhythm: int
    orders: int
    waiting: int
    samples: int


class MovedOut(Schema):
    deals: int
    tasks: int
    rhythm: int
    orders: int
    waiting: int
    samples: int
    closed: int  # клиентов, чью переписку новый сотрудник не видит
    handover: int | None  # запись передачи: по ней работу возвращают


@router.get("/work/{owner_id}", response=WorkOut)
@require_section("clients")
@require_action("deals.all")
def work_of(request, owner_id: int):
    """Что уйдёт при передаче работы сотрудника (S48)."""
    return service.work_of(request.user, owner_id)


@router.post("/work/{owner_id}/transfer", response=MovedOut)
@require_section("clients")
@require_action("deals.all")
def transfer_work(request, owner_id: int, body: TransferIn):
    """Передача работы сотрудника другому: право руководителя (S48)."""
    return service.transfer_work(
        request.user, owner_id, body.to_id,
        on_leave=body.on_leave, until=body.until, request=request,
    )  # fmt: skip


class HandedOut(Schema):
    to: str
    deals: int
    tasks: int
    rhythm: int
    orders: int
    waiting: int
    samples: int
    closed: int  # 1 — новый менеджер не видит переписку с клиентом


@router.post("/clients/{client_id}/hand", response=HandedOut)
@require_section("clients")
@require_action("deals.work")
def hand_client(request, client_id: int, body: OwnerIn):
    """Клиент — другому менеджеру (T63): своего отдаёт менеджер, любого — РОП."""
    return service.hand_client(request.user, client_id, body.owner_id, request=request)


@router.post("/free/spread", response=SpreadOut)
@require_section("clients")
@require_action("deals.all")
def spread(request, body: SpreadIn):
    """Сделки без менеджера — нескольким людям поровну (D-303)."""
    return service.spread(request.user, body.to_ids, request=request)


@router.post("/handovers/{handover_id}/return", response=BackOut)
@require_section("clients")
@require_action("deals.all")
def give_back(request, handover_id: int):
    """Вернуть переданную работу (D-302)."""
    return service.give_back(request.user, handover_id, request=request)


@router.post("/{deal_id}/owner", response=DealFull)
@require_section("clients")
@require_action("deals.all")
def reassign(request, deal_id: int, body: OwnerIn):
    """Передача сделки другому сотруднику: право руководителя."""
    deal = service.reassign(request.user, deal_id, body.owner_id, request=request)
    return _full(deal, request.user)


@router.post("/{deal_id}/tasks", response=DealFull)
@require_section("clients")
@require_action("deals.work")
def add_task(request, deal_id: int, body: TaskIn):
    service.add_task(request.user, deal_id, body.title, body.due_at, request=request)
    return _full(service.get_deal(request.user, deal_id), request.user)
