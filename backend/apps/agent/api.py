"""Маршруты агента общения: настройка в консоли и черновики в разделе «Сообщения»."""

from datetime import date, datetime

from ninja import Field, File, Query, Router, Schema
from ninja.files import UploadedFile

from apps.accounts.permissions import has_action, require_action, require_section
from apps.channels import service as channels

from . import catalog, learning, profiles, service, skillset

router = Router(tags=["agent"])


class PriceKind(Schema):
    id: int
    name: str


class ForeignKind(PriceKind):
    currency: str


class PolicyOut(Schema):
    drafts_on: bool
    intro: str
    model: str
    effort: str
    daily_limit: int
    key_set: bool
    calls_today: int
    work_from: str
    work_to: str
    work_days: str
    wait_minutes: int
    handoff_text: str
    prices_on: bool
    price_type_id: int | None
    price_types: list[PriceKind]
    foreign_types: list[ForeignKind]  # не в тенге: агент их не называет (D-353)
    bare_types: list[str]  # без НДС: цену называет менеджер (D-354)


class PolicyIn(Schema):
    drafts_on: bool | None = None
    intro: str | None = Field(None, max_length=1000)
    model: str | None = Field(None, max_length=200)
    effort: str | None = Field(None, max_length=20)
    daily_limit: int | None = None


class FileRef(Schema):
    """Файл базы в ответе агента: номер и название (S30)."""

    id: int
    title: str


class DraftOut(Schema):
    id: int
    status: str
    reason: str
    text: str
    note: str
    instruction: str
    files: list[FileRef]
    message_id: int
    created_at: datetime


class DraftBox(Schema):
    draft: DraftOut | None


class RedoIn(Schema):
    instruction: str = Field("", max_length=service.INSTRUCTION_MAX)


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
    price_type_id: int | None = None


class StateOut(Schema):
    stopped: bool
    stopped_at: datetime | None
    stopped_by: str
    blocked: str
    learn: int
    draft: int
    auto: int
    paused: int
    can_stop: bool
    can_resume: bool
    can_review: bool
    can_edit: bool


class LaunchIn(Schema):
    name: str | None = Field(None, max_length=200)
    skill: str | None = Field(None, max_length=40)
    skill_ids: list[int] | None = Field(None, max_length=20)
    function: str | None = Field(None, max_length=20)
    circle: str | None = Field(None, max_length=20)
    channel_ids: list[int] | None = Field(None, max_length=50)
    hours: str | None = Field(None, max_length=20)
    max_messages: int | None = None
    volume: int | None = None
    daily_dialogs: int | None = None
    intro: str | None = Field(None, max_length=1000)
    stop_on_complaint: bool | None = None
    model: str | None = Field(None, max_length=200)
    effort: str | None = Field(None, max_length=20)


class LaunchOut(Schema):
    id: int
    name: str
    skill: str
    # Свои скиллы агента (S73): id и название.
    skills: list[dict]
    # Проба версии скилла (S73): скилл, номер версии. Пусто — обычный запуск.
    probe: dict | None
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
    model: str
    effort: str
    state: str
    reason: str
    # Пауза (T62, круг 77): когда и диалог, из-за которого она встала.
    paused_at: datetime | None = None
    pause_dialog_id: int | None = None
    pause_who: str = ""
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
    # Сквозные скиллы: работают в каждом ответе агента (голос, правила, продавец).
    cross: list[str]
    channels: list[ChoiceOut]
    # Свои скиллы с рабочей версией: их владелец выбирает в карточке запуска (S73).
    own: list[ChoiceOut]
    can_edit: bool


class StateIn(Schema):
    state: str = Field(..., max_length=20)


class RunOut(Schema):
    id: int
    skill: str
    probe: dict | None
    function: str
    status: str
    reason: str
    dialog_id: int
    who: str
    client_text: str
    client_kind: str
    text: str
    note: str
    human_text: str
    review: str
    review_note: str
    reviewed_by: str
    # Судьба ответа клиенту: состояние сообщения или cancelled — сотрудник убрал его из очереди.
    delivery: str
    # Урок из комментария разбора: состояние и текст. Урока нет — пустые строки.
    lesson_state: str
    lesson_text: str
    # Файлы базы, которые агент приложил (режим «сам») или предложил.
    files: list[FileRef]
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


def _launch(launch, user) -> dict:
    # Чей диалог остановил запуск, видит тот, кому открыт журнал ответов: там те же имена.
    dialog = launch.pause_dialog if has_action(user, "agent.review") else None
    picked = list(launch.channels.all())
    probe = launch.probe
    return {
        "id": launch.pk,
        "name": launch.name,
        "skill": launch.skill,
        "skills": [{"id": row.pk, "title": row.title} for row in launch.skills.order_by("id")],
        "probe": {"skill_id": probe.skill_id, "title": probe.skill.title, "number": probe.number}
        if probe
        else None,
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
        "model": launch.model,
        "effort": launch.effort,
        "state": launch.state,
        "reason": launch.reason,
        "paused_at": launch.paused_at,
        "pause_dialog_id": dialog.pk if dialog else None,
        "pause_who": _who(dialog) if dialog else "",
        "created_by": service._person(launch.created_by),
        "started_at": launch.started_at,
        "updated_at": launch.updated_at,
        "stats": service.launch_stats(launch),
    }


def _who(dialog) -> str:
    return dialog.title or (dialog.client.name if dialog.client else "") or dialog.phone


def _run(run) -> dict:
    dialog = run.dialog
    lesson = getattr(run, "lesson", None)
    return {
        "id": run.pk,
        "skill": run.skill,
        # Ответ пробы версии скилла (S73): название скилла и номер версии.
        "probe": {"title": run.probe.skill.title, "number": run.probe.number}
        if run.probe_id
        else None,
        "function": run.function,
        "status": run.status,
        "reason": run.reason,
        "dialog_id": dialog.pk,
        "who": _who(dialog),
        "client_text": run.message.text or run.message.transcript,
        "client_kind": run.message.kind,
        "text": run.text,
        "note": run.note,
        "human_text": run.human_text,
        "review": run.review,
        "review_note": run.review_note,
        "reviewed_by": service._person(run.reviewed_by),
        "delivery": run.sent.status if run.sent_id else "cancelled" if run.status == "sent" else "",
        "lesson_state": lesson.state if lesson else "",
        "lesson_text": lesson.text if lesson else "",
        "files": run.files or [],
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
        "items": [_launch(row, request.user) for row in service.launches()],
        "readiness": service.readiness(),
        "cross": service.cross_skills(),
        "channels": service.channel_choices(request.user),
        "own": [
            {"id": row.pk, "title": row.title}
            for row in skillset.all_skills()
            if row.part == "own" and row.active_id
        ],
        "can_edit": has_action(request.user, "agent.launch"),
    }


@router.post("/launches", response=LaunchOut)
@require_section("agent")
@require_action("agent.launch")
def create_launch(request, body: LaunchIn):
    data = body.dict(exclude_unset=True)
    return _launch(service.save_launch(data, actor=request.user, request=request), request.user)


@router.post("/launches/{launch_id}", response=LaunchOut)
@require_section("agent")
@require_action("agent.launch")
def edit_launch(request, launch_id: int, body: LaunchIn):
    data = body.dict(exclude_unset=True)
    saved = service.save_launch(data, actor=request.user, launch_id=launch_id, request=request)
    return _launch(saved, request.user)


@router.post("/launches/{launch_id}/state", response=LaunchOut)
@require_section("agent")
@require_action("agent.stop")
def launch_state(request, launch_id: int, body: StateIn):
    """Пауза 1 запуска: каждый, у кого есть «Стоп». Продолжение и выключение: владелец платформы."""
    changed = service.set_launch_state(request.user, launch_id, body.state, request=request)
    return _launch(changed, request.user)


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


class FileOut(Schema):
    kind: str
    name: str
    count: int


class StudyOut(Schema):
    channel_id: int
    title: str
    # Пусто: агент этот номер не изучал. run — изучает, done — изучил.
    state: str
    total: int
    done: int
    examples: int
    digest: str
    summary: str
    files: list[FileOut]
    finished_at: datetime | None


class LearningOut(Schema):
    studies: list[StudyOut]
    examples: dict[str, int]
    lessons: dict[str, int]
    can_edit: bool


class LessonOut(Schema):
    id: int
    source: str
    skill: str
    situation: str
    answer: str
    review: str
    comment: str
    text: str
    state: str
    topic: str
    author: str
    edited: bool
    switched_by: str
    switched_at: datetime | None
    created_at: datetime


class LessonsOut(Schema):
    items: list[LessonOut]
    total: int


class LessonIn(Schema):
    text: str | None = Field(None, max_length=2000)
    state: str | None = Field(None, max_length=10)


def _lesson(row) -> dict:
    return {
        "id": row.pk,
        "source": row.source,
        "skill": row.skill,
        "situation": row.situation,
        "answer": row.answer,
        "review": row.review,
        "comment": row.comment,
        "text": row.text,
        "state": row.state,
        "topic": row.topic,
        "author": service._person(row.author),
        "edited": row.edited,
        "switched_by": service._person(row.switched_by),
        "switched_at": row.switched_at,
        "created_at": row.created_at,
    }


@router.get("/learning", response=LearningOut)
@require_section("agent")
@require_action("agent.review")
def learning_view(request):
    """Обучение агента: изучение переписки по номерам, число примеров и уроков."""
    return {
        "studies": learning.studies(request.user),
        **learning.counts(),
        "can_edit": has_action(request.user, "agent.lessons"),
    }


@router.post("/learning/{channel_id}/study", response=StudyOut)
@require_section("agent")
@require_action("agent.lessons")
def study(request, channel_id: int):
    """Агент изучает все чаты номера заново."""
    channels.get_channel(request.user, channel_id)
    learning.start_study(channel_id, actor=request.user, request=request)
    return next(row for row in learning.studies(request.user) if row["channel_id"] == channel_id)


@router.post("/learning/{channel_id}/digest", response=StudyOut)
@require_section("agent")
@require_action("agent.lessons")
def digest(request, channel_id: int):
    """Выводы по истории номера заново: после ключа модели или ошибки модели."""
    channels.get_channel(request.user, channel_id)
    learning.ask_digest(channel_id, actor=request.user, request=request)
    return next(row for row in learning.studies(request.user) if row["channel_id"] == channel_id)


@router.get("/lessons", response=LessonsOut)
@require_section("agent")
@require_action("agent.review")
def lessons(
    request,
    state: str = Query("", max_length=10),
    skill: str = Query("", max_length=20),
    source: str = Query("", max_length=10),
    offset: int = Query(0, ge=0),
):
    rows, total = learning.lessons(state=state, skill=skill, source=source, offset=offset)
    return {"items": [_lesson(row) for row in rows], "total": total}


@router.post("/lessons/{lesson_id}", response=LessonOut)
@require_section("agent")
@require_action("agent.lessons")
def set_lesson(request, lesson_id: int, body: LessonIn):
    """Владелец платформы правит урок, включает или выключает его."""
    changed = learning.set_lesson(lesson_id, text=body.text, state=body.state,
                                  actor=request.user, request=request)  # fmt: skip
    return _lesson(changed)


class SourceOut(Schema):
    message: int
    at: datetime
    channel: str


class FactOut(Schema):
    id: int
    field: str
    value: str
    # new — предложил ИИ, confirmed — подтвердил менеджер.
    state: str
    # Пусто: факт написал менеджер.
    sources: list[SourceOut]
    by: str
    changed_at: datetime | None


class ProfileOut(Schema):
    # Пусто: профиля нет. wait — ИИ собирает профиль.
    state: str
    built_at: datetime | None
    messages: int
    facts: list[FactOut]


class FactIn(Schema):
    field: str = Field(..., max_length=20)
    value: str = Field(..., max_length=2000)


class FactChangeIn(Schema):
    value: str | None = Field(None, max_length=2000)
    state: str | None = Field(None, max_length=20)


@router.get("/clients/{client_id}/profile", response=ProfileOut)
@require_section("clients")
def client_profile(request, client_id: int):
    """ИИ-профиль клиента в карточке: факты с источником."""
    return profiles.view(client_id)


@router.post("/clients/{client_id}/profile", response=ProfileOut)
@require_section("clients")
@require_action("clients.edit")
def build_profile(request, client_id: int):
    """Менеджер просит собрать профиль заново."""
    profiles.ask(client_id, actor=request.user, request=request)
    return profiles.view(client_id)


@router.post("/clients/{client_id}/profile/facts", response=FactOut)
@require_section("clients")
@require_action("clients.edit")
def add_fact(request, client_id: int, body: FactIn):
    fact = profiles.add_fact(client_id, body.field, body.value, actor=request.user,
                             request=request)  # fmt: skip
    return profiles.fact_view(fact)


@router.post("/facts/{fact_id}", response=FactOut)
@require_section("clients")
@require_action("clients.edit")
def change_fact(request, fact_id: int, body: FactChangeIn):
    """Менеджер подтверждает, правит или убирает факт профиля."""
    fact = profiles.set_fact(fact_id, value=body.value, state=body.state, actor=request.user,
                             request=request)  # fmt: skip
    return profiles.fact_view(fact)


# --- Скиллы агента в базе (S73, D-137) ---------------------------------------------------------


class SkillIn(Schema):
    title: str = Field("", max_length=400)
    text: str = Field("", max_length=40000)
    note: str = Field("", max_length=1000)


class VersionIn(Schema):
    text: str = Field("", max_length=40000)
    note: str = Field("", max_length=1000)


class ProbeIn(Schema):
    task: str = Field(..., max_length=40)


def _version(version, active_id) -> dict:
    return {
        "id": version.pk,
        "number": version.number,
        "text": version.text,
        "note": version.note,
        "author": service._person(version.created_by),
        "created_at": version.created_at,
        "active": version.pk == active_id,
        "was_active": version.activated_at is not None,
        "probe": skillset.probe_out(version),
    }


def _skill(skill, *, full: bool = False) -> dict:
    out = {
        "id": skill.pk,
        "code": skill.code,
        "title": skill.title,
        "part": skill.part,
        "active": skill.active.number if skill.active else None,
        "versions": skill.versions.count(),
        "tasks": skillset.tasks_of(skill),
    }
    if full:
        rows = skill.versions.select_related("created_by").order_by("-number")
        out["history"] = [_version(row, skill.active_id) for row in rows]
    return out


class SkillsOut(Schema):
    items: list[dict]
    # Задачи, на которых идёт проба: скиллы задач ответа.
    tasks: list[str]
    can_edit: bool
    can_activate: bool


@router.get("/skills", response=SkillsOut)
@require_section("agent")
def skills(request):
    """Скиллы агента: сквозные, задачи и свои. Номер рабочей версии у каждого."""
    return {
        "items": [_skill(row) for row in skillset.all_skills()],
        "tasks": list(catalog.SKILLS),
        "can_edit": has_action(request.user, "agent.skills"),
        "can_activate": has_action(request.user, "agent.launch"),
    }


@router.get("/skills/{skill_id}", response=dict)
@require_section("agent")
def skill(request, skill_id: int):
    """Скилл со всеми версиями: текст, автор, что изменено, проба."""
    return _skill(skillset.get_skill(skill_id), full=True)


@router.post("/skills", response=dict)
@require_section("agent")
@require_action("agent.skills")
def create_skill(request, body: SkillIn):
    made = skillset.create(request.user, body.dict(), request=request)
    return _skill(made, full=True)


@router.post("/skills/{skill_id}/versions", response=dict)
@require_section("agent")
@require_action("agent.skills")
def add_version(request, skill_id: int, body: VersionIn):
    """Новая версия текста. Рабочая версия остаётся, пока новая не пройдёт пробу."""
    skillset.add_version(request.user, skill_id, body.dict(), request=request)
    return _skill(skillset.get_skill(skill_id), full=True)


@router.post("/skills/versions/{version_id}/probe", response=dict)
@require_section("agent")
@require_action("agent.skills")
def probe(request, version_id: int, body: ProbeIn):
    """Проба версии на 20 диалогах: ответы в стол, клиент их не видит."""
    launch = skillset.start_probe(request.user, version_id, body.task, request=request)
    return _skill(skillset.get_skill(launch.probe.skill_id), full=True)


@router.post("/skills/versions/{version_id}/activate", response=dict)
@require_section("agent")
@require_action("agent.launch")
def activate(request, version_id: int):
    """Версия становится рабочей: новая — после пробы, прежняя рабочая — сразу."""
    skill = skillset.activate(request.user, version_id, request=request)
    return _skill(skillset.get_skill(skill.pk), full=True)
