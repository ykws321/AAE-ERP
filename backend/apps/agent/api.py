"""Маршруты агента общения: настройка в консоли и черновики в разделе «Сообщения»."""

from datetime import date, datetime

from ninja import Field, File, Query, Router, Schema
from ninja.files import UploadedFile

from apps.accounts.permissions import has_action, require_action, require_section

from . import service

router = Router(tags=["agent"])


class PolicyOut(Schema):
    drafts_on: bool
    intro: str
    model: str
    daily_limit: int
    key_set: bool
    calls_today: int
    work_from: str
    work_to: str
    work_days: str
    wait_minutes: int
    handoff_text: str
    prices_on: bool


class PolicyIn(Schema):
    drafts_on: bool | None = None
    intro: str | None = Field(None, max_length=1000)
    model: str | None = Field(None, max_length=200)
    daily_limit: int | None = None


class DraftOut(Schema):
    id: int
    status: str
    reason: str
    text: str
    note: str
    instruction: str
    message_id: int
    created_at: datetime


class DraftBox(Schema):
    draft: DraftOut | None


class RedoIn(Schema):
    instruction: str = Field("", max_length=2000)


@router.get("/policy", response=PolicyOut)
@require_section("chat")
@require_action("chat.work")
def policy(request):
    """Настройка агента. Экран диалога читает её, чтобы знать, просить ли черновик."""
    return service.policy_view()


@router.post("/policy", response=PolicyOut)
@require_section("console")
@require_action("console.agent")
def set_policy(request, body: PolicyIn):
    return service.set_policy(body.dict(exclude_unset=True), actor=request.user, request=request)


@router.get("/dialogs/{dialog_id}/draft", response=DraftBox)
@require_section("chat")
@require_action("chat.work")
def draft(request, dialog_id: int):
    return {"draft": service.current(request.user, dialog_id)}


@router.post("/dialogs/{dialog_id}/draft", response=DraftBox)
@require_section("chat")
@require_action("chat.work")
def make_draft(request, dialog_id: int, body: RedoIn):
    """Новый черновик. Поле instruction — правка менеджера: «короче», «спроси объём»."""
    made = service.make(request.user, dialog_id, body.instruction, request=request)
    return {"draft": made}


class SpokenOut(Schema):
    draft: DraftOut | None
    instruction: str


@router.post("/dialogs/{dialog_id}/draft/voice", response=SpokenOut)
@require_section("chat")
@require_action("chat.work")
def spoken_draft(request, dialog_id: int, file: File[UploadedFile]):
    """Правка черновика голосом: система делает из записи текст правки и просит новый черновик."""
    data = file.read(service.MAX_SPOKEN + 1)
    made, text = service.make_spoken(request.user, dialog_id, data, request=request)
    return {"draft": made, "instruction": text}


@router.post("/dialogs/{dialog_id}/draft/drop", response=DraftBox)
@require_section("chat")
@require_action("chat.work")
def drop_draft(request, dialog_id: int):
    service.drop(request.user, dialog_id, request=request)
    return {"draft": None}


# --- Раздел «Агент»: запуски, «Стоп», журнал, разбор, расход ----------------------------


class HoursIn(Schema):
    work_from: str | None = Field(None, max_length=10)
    work_to: str | None = Field(None, max_length=10)
    work_days: str | None = Field(None, max_length=20)
    wait_minutes: int | None = None
    handoff_text: str | None = Field(None, max_length=1000)
    prices_on: bool | None = None


class StateOut(Schema):
    stopped: bool
    stopped_at: datetime | None
    stopped_by: str
    learn: int
    draft: int
    auto: int
    paused: int
    can_stop: bool
    can_resume: bool
    can_review: bool
    can_edit: bool


class LaunchIn(Schema):
    skill: str | None = Field(None, max_length=40)
    function: str | None = Field(None, max_length=20)
    circle: str | None = Field(None, max_length=20)
    channel_ids: list[int] | None = Field(None, max_length=50)
    hours: str | None = Field(None, max_length=20)
    max_messages: int | None = None
    volume: int | None = None
    daily_dialogs: int | None = None
    intro: str | None = Field(None, max_length=1000)
    stop_on_complaint: bool | None = None


class LaunchOut(Schema):
    id: int
    skill: str
    function: str
    circle: str
    channel_ids: list[int]
    channels: list[str]
    hours: str
    max_messages: int | None
    volume: int | None
    daily_dialogs: int
    intro: str
    stop_on_complaint: bool
    state: str
    reason: str
    created_by: str
    started_at: datetime | None
    updated_at: datetime
    stats: dict


class ChoiceOut(Schema):
    id: int
    title: str


class LaunchesOut(Schema):
    items: list[LaunchOut]
    readiness: list[dict]
    channels: list[ChoiceOut]
    can_edit: bool


class StateIn(Schema):
    state: str = Field(..., max_length=20)


class RunOut(Schema):
    id: int
    skill: str
    function: str
    status: str
    reason: str
    dialog_id: int
    who: str
    client_text: str
    text: str
    note: str
    human_text: str
    review: str
    review_note: str
    reviewed_by: str
    # Судьба ответа клиенту: состояние сообщения или cancelled — сотрудник убрал его из очереди.
    delivery: str
    created_at: datetime


class RunsOut(Schema):
    items: list[RunOut]
    total: int


class ReviewIn(Schema):
    review: str = Field(..., max_length=20)
    note: str = Field("", max_length=300)


class CostOut(Schema):
    day: date
    skill: str
    calls: int
    tokens_in: int
    tokens_out: int


def _launch(launch) -> dict:
    picked = list(launch.channels.all())
    return {
        "id": launch.pk,
        "skill": launch.skill,
        "function": launch.function,
        "circle": launch.circle,
        "channel_ids": [row.pk for row in picked],
        "channels": [row.title for row in picked],
        "hours": launch.hours,
        "max_messages": launch.max_messages,
        "volume": launch.volume,
        "daily_dialogs": launch.daily_dialogs,
        "intro": launch.intro,
        "stop_on_complaint": launch.stop_on_complaint,
        "state": launch.state,
        "reason": launch.reason,
        "created_by": service._person(launch.created_by),
        "started_at": launch.started_at,
        "updated_at": launch.updated_at,
        "stats": service.launch_stats(launch),
    }


def _run(run) -> dict:
    dialog = run.dialog
    return {
        "id": run.pk,
        "skill": run.skill,
        "function": run.function,
        "status": run.status,
        "reason": run.reason,
        "dialog_id": dialog.pk,
        "who": dialog.title or (dialog.client.name if dialog.client else "") or dialog.phone,
        "client_text": run.message.text or run.message.transcript,
        "text": run.text,
        "note": run.note,
        "human_text": run.human_text,
        "review": run.review,
        "review_note": run.review_note,
        "reviewed_by": service._person(run.reviewed_by),
        "delivery": run.sent.status if run.sent_id else "cancelled" if run.status == "sent" else "",
        "created_at": run.created_at,
    }


@router.post("/hours", response=PolicyOut)
@require_section("console")
@require_action("console.agent")
def set_hours(request, body: HoursIn):
    """Рабочее время компании, ожидание менеджера, текст передачи и цены агента."""
    return service.set_hours(body.dict(exclude_unset=True), actor=request.user, request=request)


@router.get("/state", response=StateOut)
@require_section("agent")
def state(request):
    return service.agent_state(request.user)


@router.post("/stop", response=StateOut)
@require_section("agent")
@require_action("agent.stop")
def stop(request):
    """Кнопка «Стоп»: агент молчит сразу во всех запусках."""
    return service.stop_all(request.user, request=request)


@router.post("/resume", response=StateOut)
@require_section("agent")
@require_action("agent.resume")
def resume(request):
    return service.resume_all(request.user, request=request)


@router.get("/launches", response=LaunchesOut)
@require_section("agent")
def launches(request):
    return {
        "items": [_launch(row) for row in service.launches()],
        "readiness": service.readiness(),
        "channels": service.channel_choices(request.user),
        "can_edit": has_action(request.user, "agent.launch"),
    }


@router.post("/launches", response=LaunchOut)
@require_section("agent")
@require_action("agent.launch")
def create_launch(request, body: LaunchIn):
    data = body.dict(exclude_unset=True)
    return _launch(service.save_launch(data, actor=request.user, request=request))


@router.post("/launches/{launch_id}", response=LaunchOut)
@require_section("agent")
@require_action("agent.launch")
def edit_launch(request, launch_id: int, body: LaunchIn):
    data = body.dict(exclude_unset=True)
    saved = service.save_launch(data, actor=request.user, launch_id=launch_id, request=request)
    return _launch(saved)


@router.post("/launches/{launch_id}/state", response=LaunchOut)
@require_section("agent")
@require_action("agent.stop")
def launch_state(request, launch_id: int, body: StateIn):
    """Пауза 1 запуска: каждый, у кого есть «Стоп». Продолжение и выключение: владелец платформы."""
    changed = service.set_launch_state(request.user, launch_id, body.state, request=request)
    return _launch(changed)


@router.get("/runs", response=RunsOut)
@require_section("agent")
@require_action("agent.review")
def runs(
    request,
    status: str = Query("", max_length=20),
    skill: str = Query("", max_length=40),
    review: str = Query("", max_length=20),
    q: str = Query("", max_length=200),
    offset: int = Query(0, ge=0),
):
    """Журнал ответов агента и очередь разбора. Чтение записывается в журнал действий."""
    rows, total = service.runs(request.user, status=status, skill=skill, review=review,
                               query=q, offset=offset, request=request)  # fmt: skip
    return {"items": [_run(row) for row in rows], "total": total}


@router.post("/runs/{run_id}/review", response=RunOut)
@require_section("agent")
@require_action("agent.review")
def review(request, run_id: int, body: ReviewIn):
    return _run(service.review_run(request.user, run_id, body.review, body.note, request=request))


@router.get("/costs", response=list[CostOut])
@require_section("agent")
@require_action("agent.launch")
def costs(request):
    return service.costs()
