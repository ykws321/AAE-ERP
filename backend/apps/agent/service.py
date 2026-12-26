"""Агент общения: настройка и черновики ответов. Клиенту пишет только человек."""

import re
from datetime import time, timedelta

from django.db import transaction
from django.utils import timezone

from apps.accounts.permissions import has_action
from apps.audit.service import named, record
from apps.catalog import service as products
from apps.channels import service as channels
from apps.clients import service as clients
from apps.deals import service as deals
from apps.jobs import service as jobs
from apps.library import service as library
from apps.vault import service as vault
from config import clock
from config.errors import ApiProblem
from config.text import all_words, either, note_text, one_line, phone_like

from . import catalog, learning, llm, profiles, prompt, rules, runner, skillset
from .models import Draft, Fact, Launch, LearnCall, Lesson, Policy, Profile, Run, Skill, Study

# Чем журнал действий называет записи модуля (D-238).
named(Launch, "name", seen="agent")
named(Skill, "title", seen="agent")
named(Lesson, "text", seen="agent")
named(Profile, "client__name", seen="clients")
named(Fact, "profile__client__name", seen="clients")
named(
    Run,
    "dialog__client__name",
    seen="chat",
    rows=lambda user: Run.objects.filter(dialog__in=channels.visible_dialogs(user)),
)
named(Study, "channel__title", seen="agent")

# Новое сообщение клиента будит агента. Связь стоит здесь: модули загружают service.py при старте.
channels.message_received.connect(runner.on_message, dispatch_uid="agent.on_message")
# История чатов номера загружена: агент изучает чаты (D-063).
channels.history_loaded.connect(learning.on_history, dispatch_uid="agent.on_history")

LIVE = (Draft.Status.READY, Draft.Status.HANDOFF)


get_policy = runner.get_policy


def policy_view() -> dict:
    policy = get_policy()
    return {
        "drafts_on": policy.drafts_on,
        "intro": policy.intro,
        "model": policy.model,
        "effort": policy.effort,
        "daily_limit": policy.daily_limit,
        "key_set": bool(vault.get("ai_key")),
        "calls_today": runner.calls_today(),
        "work_from": policy.work_from.strftime("%H:%M"),
        "work_to": policy.work_to.strftime("%H:%M"),
        "work_days": policy.work_days,
        "wait_minutes": policy.wait_minutes,
        "handoff_text": policy.handoff_text,
        "prices_on": policy.prices_on,
        "price_type_id": policy.price_type_id,
        "price_types": [
            {"id": row.pk, "name": row.label} for row in products.price_types(vat=True)
        ],
        # Не в списке: «без НДС» агенту писать нельзя, такую цену называет менеджер (D-354).
        "bare_types": products.bare_types(),
        "foreign_types": products.foreign_types(),
    }


def _model(value, *, empty: bool = False) -> str:
    """Имя модели ИИ: буквы, цифры, «.», «:», «-». empty: пусто — как в настройке агента."""
    text = " ".join(str(value or "").split())
    if empty and not text:
        return ""
    if not re.fullmatch(r"[\w.:-]{3,60}", text):
        raise ApiProblem(422, "bad_model")
    return text


def _effort(value) -> str:
    """Уровень усилия модели. Пусто — уровень модели по умолчанию."""
    text = str(value or "")
    if text and text not in llm.EFFORTS:
        raise ApiProblem(422, "bad_effort")
    return text


def set_policy(changes: dict, *, actor, request=None) -> dict:
    """Правка настройки агента. В запросе только те поля, которые человек меняет."""
    with transaction.atomic():
        get_policy()
        policy = Policy.objects.select_for_update().get(pk=1)
        done = {}
        if changes.get("drafts_on") is not None and bool(changes["drafts_on"]) != policy.drafts_on:
            policy.drafts_on = done["drafts_on"] = bool(changes["drafts_on"])
        if changes.get("intro") is not None:
            text = " ".join(str(changes["intro"]).split())
            if len(text) > 200:
                raise ApiProblem(422, "too_long")
            if text != policy.intro:
                policy.intro = done["intro"] = text
        if changes.get("model") is not None:
            text = _model(changes["model"])
            if text != policy.model:
                policy.model = done["model"] = text
        if changes.get("effort") is not None and changes["effort"] != policy.effort:
            policy.effort = done["effort"] = _effort(changes["effort"])
        if changes.get("daily_limit") is not None:
            limit = changes["daily_limit"]
            if not 1 <= limit <= 5000:
                raise ApiProblem(422, "bad_limit")
            if limit != policy.daily_limit:
                policy.daily_limit = done["daily_limit"] = limit
        if done:
            policy.updated_by = actor
            policy.save()
    if done:
        record("agent.policy_changed", actor=actor, request=request, data=done)
    return policy_view()


def current(user, dialog_id: int) -> Draft | None:
    """Черновик, который ждёт решения сотрудника. Ответ уже отправлен — черновика нет."""
    dialog = channels.get_dialog(user, dialog_id)
    draft = dialog.drafts.filter(status__in=LIVE).first()
    if draft is None:
        return None
    if getattr(user, "viewed", False):  # просмотр экрана (S96) черновик не закрывает
        return None if channels.reply_after(draft.message) else draft
    return None if runner.close_draft(draft) else draft


INSTRUCTION_MAX = Draft._meta.get_field("instruction").max_length


def make(user, dialog_id: int, instruction: str = "", *, request=None) -> Draft:
    """Новый черновик ответа на последнее сообщение клиента. Правка менеджера — в instruction."""
    instruction = " ".join(str(instruction or "").split())
    if len(instruction) > INSTRUCTION_MAX:
        raise ApiProblem(422, "too_long")
    policy = get_policy()
    if not policy.drafts_on:
        raise ApiProblem(409, "drafts_off")
    dialog = channels.get_dialog(user, dialog_id)
    if dialog.is_personal:
        raise ApiProblem(409, "personal_dialog")
    if dialog.is_staff:
        raise ApiProblem(409, "staff_dialog")  # сводка сотруднику: черновик ответа не нужен
    message = channels.awaiting(dialog)
    if message is None:
        raise ApiProblem(409, "nothing_to_answer")
    old = dialog.drafts.filter(status__in=LIVE, message=message).first()
    draft = Draft(dialog=dialog, message=message, asked_by=user, instruction=instruction)
    if not message.text and not message.transcript and message.kind in ("voice", "audio"):
        # Голосовое без текста: агент просит расшифровку. Службы нет — диалог идёт человеку.
        try:
            message = channels.transcribe_now(user, message.pk, request=request)
        except ApiProblem:
            pass
    said = channels.said(message)
    reason = rules.handoff_reason(said) if said else "no_text"
    if reason:
        # Жёсткое правило сработало до модели: запроса к модели нет.
        draft.status, draft.reason = Draft.Status.HANDOFF, reason
    else:
        key = vault.get("ai_key")
        if not key:
            raise ApiProblem(409, "ai_key_missing")
        if runner.calls_today() >= policy.daily_limit:
            raise ApiProblem(429, "agent_limit")
        accepts = channels.reply_rules(dialog)
        # Канал не примет файл (Instagram, D-123): черновику файлы не предлагаются.
        offered = runner.offer_files(said) if accepts["files"] else []
        try:
            answer = llm.complete(
                prompt.system(
                    policy.intro,
                    lessons=learning.lessons_for(""),
                    files=bool(offered),
                    max_text=accepts["max_text"],
                ),
                prompt.user(
                    dialog=dialog,
                    messages=channels.history(dialog),
                    deal_facts=deals.lead_facts(dialog.client_id),
                    instruction=instruction,
                    previous=old.text if old is not None and instruction else "",
                    examples=learning.examples_text(learning.similar(said, dialog_id=dialog.pk)),
                    profile=profiles.prompt_lines(dialog.client_id),
                    files=prompt.file_lines(offered),
                    excerpts=library.excerpts(said),
                ),
                model=policy.model,
                effort=policy.effort,
                key=key,
            )
        except llm.LlmError as problem:
            raise ApiProblem(502, problem.code) from None
        action, text, note = runner.parse_answer(answer.text)
        draft.model, draft.tokens_in, draft.tokens_out = (
            policy.model,
            answer.tokens_in,
            answer.tokens_out,
        )
        draft.note = note[:500]
        if action == "handoff" or not text:
            draft.status, draft.reason = Draft.Status.HANDOFF, "model"
        elif rules.unsafe(text):
            draft.status, draft.reason = Draft.Status.HANDOFF, "unsafe"
        else:
            draft.status, draft.text = Draft.Status.READY, text[: channels.MAX_TEXT]
            draft.files = runner.chosen_files(answer.text, offered)
    with transaction.atomic():
        dialog.drafts.filter(status__in=LIVE).update(status=Draft.Status.DROPPED)
        draft.save()
    # Журнал хранит итог без текста: текст лежит в черновике.
    record("agent.draft_made", actor=user, request=request, obj=dialog,
           data={"draft": draft.pk, "status": draft.status, "reason": draft.reason,
                 "redo": bool(instruction)})  # fmt: skip
    return draft


MAX_SPOKEN = channels.MAX_VOICE  # 3 минуты записи с телефона тяжелее 2 МБ (T62, круг 128)


def make_spoken(user, dialog_id: int, data: bytes, *, request=None) -> tuple[Draft, str]:
    """Правка черновика голосом. Звук идёт в расшифровку и не хранится. Отдаёт черновик и текст."""
    channels.get_dialog(user, dialog_id)  # чужой диалог: 404 до разбора звука
    text = channels.speech_to_text(data)  # длиннее предела — отказ в make(), а не срез
    return make(user, dialog_id, text, request=request), text


def drop(user, dialog_id: int, *, request=None) -> None:
    dialog = channels.get_dialog(user, dialog_id)
    changed = dialog.drafts.filter(status__in=LIVE).update(status=Draft.Status.DROPPED)
    if changed:
        record("agent.draft_dropped", actor=user, request=request, obj=dialog)


# --- Запуски агента: карточка запуска, пауза, «Стоп» --------------------------------------

LAUNCH_FIELDS = ("skill", "function", "circle", "channel_ids", "hours", "max_messages", "volume",
                 "daily_dialogs", "intro", "stop_on_complaint", "model", "effort", "name",
                 "skill_ids")  # fmt: skip
# Черновики и «сам» пишут клиенту: в 1 круге скилла работает 1 такой запуск.
TO_CLIENT = (Launch.Function.DRAFT, Launch.Function.AUTO)


def _clean_launch(data: dict, launch: Launch | None) -> dict:
    """Поля карточки запуска после проверки. Ошибка — код для экрана."""
    clean = {}
    if launch is None or "skill" in data:
        if data.get("skill") not in catalog.SKILLS:
            raise ApiProblem(422, "bad_skill")
        clean["skill"] = data["skill"]
    if launch is None or "function" in data:
        if data.get("function") not in catalog.FUNCTIONS:
            raise ApiProblem(422, "bad_function")
        clean["function"] = data["function"]
    if "circle" in data:
        if data["circle"] not in catalog.CIRCLES:
            raise ApiProblem(422, "bad_circle")
        clean["circle"] = data["circle"]
    if "hours" in data:
        if data["hours"] not in Launch.Hours.values:
            raise ApiProblem(422, "bad_launch_hours")
        clean["hours"] = data["hours"]
    # Коды ошибок стоят буквально: проверка веб-приложения ищет текст для каждого кода.
    if "max_messages" in data:
        value = data["max_messages"]
        if value is not None and not 1 <= value <= 50:
            raise ApiProblem(422, "bad_max_messages")
        clean["max_messages"] = value
    if "volume" in data:
        value = data["volume"]
        if value is not None and not 1 <= value <= 10000:
            raise ApiProblem(422, "bad_volume")
        clean["volume"] = value
    if "daily_dialogs" in data:
        if not 1 <= (data["daily_dialogs"] or 0) <= 1000:
            raise ApiProblem(422, "bad_daily_dialogs")
        clean["daily_dialogs"] = data["daily_dialogs"]
    if "intro" in data:
        intro = " ".join(str(data["intro"] or "").split())
        if len(intro) > 200:
            raise ApiProblem(422, "too_long")
        clean["intro"] = intro
    if "stop_on_complaint" in data:
        clean["stop_on_complaint"] = bool(data["stop_on_complaint"])
    if "model" in data:
        clean["model"] = _model(data["model"], empty=True)
    if "effort" in data:
        clean["effort"] = _effort(data["effort"])
    if "name" in data:
        name = " ".join(str(data["name"] or "").split())
        if len(name) > 80:
            raise ApiProblem(422, "too_long")
        clean["name"] = name
    if "skill_ids" in data:
        clean["own"] = skillset.own_skills(data["skill_ids"])
    if "channel_ids" in data:
        ids = sorted({int(pk) for pk in data["channel_ids"] or []})
        found = channels.channels_by_ids(ids)
        if len(found) != len(ids):
            raise ApiProblem(422, "bad_channel")
        clean["channels"] = found
    return clean


def _channel_set(launch: Launch) -> set:
    return set(launch.channels.values_list("pk", flat=True))


def _conflict(launch: Launch) -> None:
    """В 1 круге клиентов скилл пишет клиенту по 1 запуску: черновик или «сам», не 2 сразу."""
    if launch.function not in TO_CLIENT:
        return
    mine = _channel_set(launch)
    circles = set(catalog.WIDER.get(launch.circle, ())) | {launch.circle}
    for row in Launch.objects.filter(
        skill=launch.skill,
        function__in=TO_CLIENT,
        state=Launch.State.ON,
    ).exclude(pk=launch.pk):
        theirs = _channel_set(row)
        overlap = not mine or not theirs or mine & theirs
        crossed = row.circle in circles or launch.circle in catalog.WIDER.get(row.circle, ())
        if overlap and (crossed or row.circle == "all" or launch.circle == "all"):
            raise ApiProblem(409, "launch_conflict")


def save_launch(data: dict, *, actor, launch_id: int | None = None, request=None) -> Launch:
    """Новая карточка или правка. Запуск работает сразу: агентов настраивает владелец платформы."""
    with transaction.atomic():
        launch = None
        if launch_id is not None:
            launch = Launch.objects.select_for_update().filter(pk=launch_id).first()
            if launch is None:
                raise ApiProblem(404, "not_found")
            # Проба скилла (S73) живёт по своим правилам: 20 диалогов, обучение, 1 версия.
            if launch.probe_id is not None:
                raise ApiProblem(409, "probe_launch")
        clean = _clean_launch(data, launch)
        picked = clean.pop("channels", None)
        own = clean.pop("own", None)
        if launch is None:
            launch = Launch(created_by=actor)
        for name, value in clean.items():
            setattr(launch, name, value)
        # Новая карточка и правка выключенной карточки включают запуск. Пауза остаётся паузой.
        if launch.pk is None or launch.state == Launch.State.OFF:
            launch.state, launch.reason, launch.started_at = Launch.State.ON, "", timezone.now()
        launch.save()
        if picked is not None:
            launch.channels.set(picked)
        if own is not None:
            launch.skills.set(own)
        _conflict(launch)
    record("agent.launch_saved", actor=actor, request=request, obj=launch,
           data={"launch": launch.pk, "skill": launch.skill, "function": launch.function,
                 "circle": launch.circle, "state": launch.state})  # fmt: skip
    return launch


def set_launch_state(user, launch_id: int, state: str, *, request=None) -> Launch:
    """Пауза, продолжение или выключение 1 запуска.

    Паузу ставит каждый, у кого есть кнопка «Стоп». Продолжение и выключение — владелец платформы.
    """
    if state not in (Launch.State.ON, Launch.State.PAUSED, Launch.State.OFF):
        raise ApiProblem(422, "bad_state")
    if state != Launch.State.PAUSED and not has_action(user, "agent.launch"):
        raise ApiProblem(403, "forbidden")
    with transaction.atomic():
        launch = Launch.objects.select_for_update().filter(pk=launch_id).first()
        if launch is None:
            raise ApiProblem(404, "not_found")
        was = launch.state
        if state == Launch.State.ON and was != Launch.State.PAUSED:
            raise ApiProblem(409, "launch_not_paused")
        if state == Launch.State.PAUSED and was != Launch.State.ON:
            raise ApiProblem(409, "launch_not_on")
        if state == Launch.State.ON:
            _conflict(launch)
        launch.state = state
        paused = state == Launch.State.PAUSED
        launch.reason = "manual" if paused else ""
        launch.paused_at, launch.pause_dialog = timezone.now() if paused else None, None
        launch.save(update_fields=["state", "reason", "paused_at", "pause_dialog", "updated_at"])
    record("agent.launch_state", actor=user, request=request, obj=launch,
           data={"launch": launch.pk, "from": was, "to": state})  # fmt: skip
    return launch


def hold_after_restore() -> None:
    """База восстановлена из копии: на вопросы из этой копии клиентам уже могли ответить (D-361)."""
    jobs.drop(runner.ANSWER)


def stop_all(user, *, request=None) -> dict:
    """Кнопка «Стоп»: агент молчит сразу. Сообщения агента, которые не ушли, уходят из очереди."""
    with transaction.atomic():
        policy = get_policy()
        Policy.objects.select_for_update().get(pk=policy.pk)
        first = not Policy.objects.filter(pk=policy.pk, stopped_at__isnull=False).exists()
        if first:
            Policy.objects.filter(pk=policy.pk).update(stopped_at=timezone.now(), stopped_by=user)
    dropped = channels.drop_agent_queue()
    if first or dropped:
        record("agent.stopped", actor=user, request=request, data={"dropped": dropped})
    return agent_state(user)


def resume_all(user, *, request=None) -> dict:
    """Агент снова работает по своим запускам. Снимает остановку владелец платформы."""
    changed = Policy.objects.filter(pk=get_policy().pk, stopped_at__isnull=False).update(
        stopped_at=None, stopped_by=None
    )
    if changed:
        record("agent.resumed", actor=user, request=request)
    return agent_state(user)


def agent_state(user) -> dict:
    """Строка состояния агента для шапки экрана. blocked — почему работающие запуски молчат:
    нет ключа модели или кончился лимит запросов на день."""
    policy = get_policy()
    blocked = ""
    if not vault.get("ai_key"):
        blocked = "ai_key_missing"
    elif runner.calls_today() >= policy.daily_limit:
        blocked = "agent_limit"
    working = Launch.objects.filter(state=Launch.State.ON)
    return {
        "stopped": policy.stopped_at is not None,
        "stopped_at": policy.stopped_at,
        "stopped_by": _person(policy.stopped_by),
        "blocked": blocked,
        "learn": working.filter(function=Launch.Function.LEARN).count(),
        "draft": working.filter(function=Launch.Function.DRAFT).count(),
        "auto": working.filter(function=Launch.Function.AUTO).count(),
        "paused": Launch.objects.filter(state=Launch.State.PAUSED).count(),
        "can_stop": has_action(user, "agent.stop"),
        "can_resume": has_action(user, "agent.resume"),
        "can_review": has_action(user, "agent.review"),
        "can_edit": has_action(user, "agent.launch"),
    }


def _person(user) -> str:
    if user is None:
        return ""
    return user.get_full_name() or user.email


def launches() -> list[Launch]:
    """Работающие запуски и запуски на паузе по порядку создания, потом 20 последних выключенных."""
    return list(
        Launch.objects.exclude(state=Launch.State.OFF)
        .select_related("created_by", "probe__skill", "pause_dialog__client")
        .prefetch_related("channels", "skills")
        .order_by("id")
    ) + list(
        Launch.objects.filter(state=Launch.State.OFF)
        .select_related("created_by", "probe__skill", "pause_dialog__client")
        .prefetch_related("channels", "skills")
        .order_by("-updated_at", "-id")[:20]
    )


def channel_choices(user) -> list[dict]:
    """Номера для карточки запуска. Список нужен только тому, кто меняет запуски."""
    if not has_action(user, "agent.launch"):
        return []
    rows = channels.visible_channels(user).order_by("title", "id").distinct()
    return [{"id": row.pk, "title": row.title} for row in rows]


# Агент передал диалог человеку: сам решил передать или контролёр остановил ответ.
HANDED = (Run.Status.HANDOFF, Run.Status.BLOCKED)


def launch_stats(launch: Launch) -> dict:
    """Числа карточки: диалогов всего и сегодня, ответов, передач, черновиков без правок."""
    runs = launch.runs.all()
    day = clock.day_start()
    drafts = Draft.objects.filter(pk__in=runs.exclude(draft=None).values("draft"))
    closed = drafts.filter(status=Draft.Status.USED)
    return {
        "dialogs": runs.values("dialog").distinct().count(),
        "dialogs_today": runs.filter(created_at__gte=day).values("dialog").distinct().count(),
        "answers": runs.count(),
        "handoffs": runs.filter(status__in=HANDED).count(),
        "drafts_used": closed.count(),
        "drafts_clean": closed.filter(edited=False).count(),
    }


def report_runs(start, end) -> list[dict]:
    """Ответы агента за период для панели «Агенты» (S54), без запусков «обучение».

    Время ответа: от сообщения клиента до сообщения агента, которое ушло клиенту."""
    rows = (
        Run.objects.filter(created_at__date__gte=start, created_at__date__lte=end)
        .exclude(function=Launch.Function.LEARN)
        .select_related("dialog__channel", "message", "sent").order_by("created_at", "id")
    )  # fmt: skip
    gone = channels.GONE
    return [
        {
            "skill": run.skill,
            # «Ответил» — только когда сообщение ушло: из очереди оно ещё может не уйти.
            "status": run.status
            if run.status != Run.Status.SENT or (run.sent and run.sent.status in gone)
            else "unconfirmed",
            "reason": run.reason,
            "review": run.review,
            "dialog_id": run.dialog_id,
            "client_id": run.dialog.client_id,
            "channel_id": run.dialog.channel_id,
            "channel": run.dialog.channel.title,
            "asked_at": run.message.sent_at,
            "replied_at": run.sent.sent_at if run.sent and run.sent.status in gone else None,
            "tokens": run.tokens_in + run.tokens_out,
        }
        for run in rows
    ]


def report_drafts(start, end) -> list[dict]:
    """Черновики агента за период: закрыт ли черновик ответом и правил ли его менеджер."""
    rows = Draft.objects.filter(created_at__date__gte=start, created_at__date__lte=end)
    skills = dict(Run.objects.exclude(draft=None).filter(draft__in=rows)
                  .values_list("draft_id", "skill"))  # fmt: skip
    return [{"skill": skills.get(draft.pk, ""), "channel_id": draft.dialog.channel_id,
             "used": draft.status == Draft.Status.USED, "edited": draft.edited,
             "tokens": draft.tokens_in + draft.tokens_out}
            for draft in rows.select_related("dialog")]  # fmt: skip


def ready_drafts(user) -> int:
    """Черновики агента, которые ждут сотрудника: в диалогах номеров, которые он видит."""
    return Draft.objects.filter(
        status=Draft.Status.READY, dialog__channel__in=channels.visible_channels(user)
    ).count()


def day_counts(user) -> dict:
    """Агент сегодня: сам ответил клиенту, передал человеку, дал черновик менеджеру.

    paused — запуски, которые встали на паузу сами: клиентам агент уже не отвечает, а CRM об этом
    молчала (T62, круг 77). lessons — уроки, которые ждут этого человека. failed — клиенты, которым
    агент не смог ответить и которых никто не открыл: кончился лимит, нет ключа, служба модели ИИ
    молчит. Запуск при этом «работает», и никто не знал, что агент стоит (T62, круг 120).

    Запуск «обучение» клиенту не пишет и людям не передаёт: его ответы не в счёт.
    """
    runs = Run.objects.filter(created_at__gte=clock.day_start()).exclude(
        function=Launch.Function.LEARN
    )
    week = timezone.now() - timedelta(days=7)
    lost = Run.objects.filter(status=Run.Status.FAILED, created_at__gte=week).exclude(
        function=Launch.Function.LEARN
    )
    unheard = channels.unheard(lost.values("message"))
    last = lost.filter(dialog__in=unheard).order_by("-id").values_list("reason", flat=True).first()
    return {
        "failed": len(unheard),
        "failed_reason": last or "",
        "sent": runs.filter(status=Run.Status.SENT).count(),
        "handoffs": runs.filter(status__in=HANDED).count(),
        "drafts": runs.filter(status=Run.Status.DRAFT).count(),
        "paused": Launch.objects.filter(state=Launch.State.PAUSED).exclude(reason="manual").count(),
        "lessons": learning.held_count() if has_action(user, "agent.lessons") else 0,
    }


# --- Журнал агента и разбор ответов --------------------------------------------------------


def runs(user, *, status: str = "", skill: str = "", review: str = "", query: str = "",
         offset: int = 0, limit: int = 50, request=None) -> tuple[list[Run], int]:  # fmt: skip
    """Ответы агента: новые сверху. Текст клиентов виден в журнале: запись о просмотре — в журнал.

    review: «todo» — ответы в стол и черновики, которые ещё никто не разобрал;
    «noted» — ответы с комментарием разбора. Комментарий читает владелец платформы.
    """
    rows = Run.objects.select_related(
        "dialog__client", "message", "launch", "reviewed_by", "sent", "lesson", "probe__skill"
    )
    if status:
        rows = rows.filter(status=status)
    if skill:
        rows = rows.filter(skill=skill)
    if review == "todo":
        rows = rows.filter(review="").exclude(status=Run.Status.FAILED)
    elif review == "noted":
        rows = rows.exclude(review_note="")
    elif review:
        rows = rows.filter(review=review)
    text = one_line(query)
    if text:
        found = either(
            text,
            lambda said: all_words("dialog__title", said) | clients.named(said, "dialog__client__"),
        )
        phone = phone_like("dialog__phone", text)
        rows = rows.filter(found if phone is None else found | phone)
    total = rows.count()
    page = list(rows[offset : offset + min(limit, 100)])
    if page:
        record("agent.runs_opened", actor=user, request=request,
               data={"runs": [row.pk for row in page][:100]})  # fmt: skip
    return page, total


def review_run(user, run_id: int, verdict: str, note: str = "", *, request=None) -> Run:
    """Разбор ответа агента: совпадает, отличается или критичная ошибка.

    Комментарий учит агента (D-063): модель делает из него урок для скилла. Урок о деньгах,
    документах и «я человек» ждёт владельца платформы. Критичная ошибка — тормоз: запуски «сам»
    этого скилла встают на паузу, паузу снимает владелец платформы. Ответ пробы (S73) тормоз
    не включает: его ошибка закрывает путь в работу новой версии скилла.
    """
    if verdict not in Run.Review.values:
        raise ApiProblem(422, "bad_review")
    note = " ".join(str(note or "").split())
    if len(note) > 300:
        raise ApiProblem(422, "too_long")
    run = Run.objects.select_related("launch", "dialog__client", "message").filter(pk=run_id)
    run = run.first()
    if run is None:
        raise ApiProblem(404, "not_found")
    run.review, run.review_note = verdict, note
    run.reviewed_by, run.reviewed_at = user, timezone.now()
    with transaction.atomic():
        run.save(update_fields=["review", "review_note", "reviewed_by", "reviewed_at"])
        learning.comment_lesson(run, author=user)
    record("agent.run_reviewed", actor=user, request=request, obj=run.dialog,
           data={"run": run.pk, "review": verdict})  # fmt: skip
    # Ошибка пробы (S73) — ошибка новой версии: она закрывает версии путь в работу, а рабочие
    # запуски идут дальше.
    if verdict == Run.Review.CRITICAL and run.probe_id is None:
        for launch in Launch.objects.filter(
            skill=run.skill, function=Launch.Function.AUTO, state=Launch.State.ON
        ):
            runner.pause(launch, "critical", dialog=run.dialog, actor=user, request=request)
    # Свежая запись: урок мог появиться или уйти.
    return Run.objects.select_related(
        "dialog__client", "message", "launch", "reviewed_by", "sent", "lesson", "probe__skill"
    ).get(pk=run.pk)


def cross_skills() -> list[str]:
    """Сквозные скиллы без приставки «aae-»: voice, rules, salesman. Их включать не нужно."""
    return [name.removeprefix("aae-") for name in catalog.CROSS]


def readiness() -> list[dict]:
    """Показатели готовности каждого скилла. Это совет: функцию включают и без них."""
    result = []
    for skill in catalog.SKILLS:
        rows = Run.objects.filter(skill=skill, probe__isnull=True)  # проба — не рабочая версия
        shadow = rows.filter(function=Launch.Function.LEARN)
        reviewed = shadow.exclude(review="")
        last = list(rows.exclude(review="").order_by("-id").values_list("review", flat=True)[:50])
        first = rows.order_by("id").values_list("created_at", flat=True).first()
        drafts = Draft.objects.filter(
            pk__in=rows.exclude(draft=None).values("draft"), status=Draft.Status.USED
        )
        result.append({
            "skill": skill,
            "days": (timezone.now() - first).days if first else 0,
            "shadow": shadow.count(),
            "reviewed": reviewed.count(),
            "match": reviewed.filter(review=Run.Review.MATCH).count(),
            "critical_last50": last.count(Run.Review.CRITICAL),
            "drafts": drafts.count(),
            "drafts_clean": drafts.filter(edited=False).count(),
        })  # fmt: skip
    return result


def ask_text(kind: str, system: str, user: str, *, max_tokens: int = 1500) -> str:
    """Запрос другого модуля к модели ИИ по кнопке человека (S57). Ответ — текст модели.

    Расход идёт в учёт обучения (LearnCall вида kind). Нет ключа — 409 ai_key_missing. Запас
    запросов на сегодня кончился — 429 agent_limit. Модель не ответила — 502 с кодом ошибки.
    """
    key = vault.get("ai_key")
    if not key:
        raise ApiProblem(409, "ai_key_missing")
    policy = runner.get_policy()
    if runner.calls_today() >= policy.daily_limit:
        raise ApiProblem(429, "agent_limit")
    try:
        answer = llm.complete(system, user, model=policy.model, key=key, max_tokens=max_tokens,
                              effort=policy.effort)  # fmt: skip
    except llm.LlmError as problem:
        raise ApiProblem(502, problem.code) from None
    LearnCall.objects.create(kind=kind, model=policy.model, tokens_in=answer.tokens_in,
                             tokens_out=answer.tokens_out)  # fmt: skip
    return answer.text.strip()


def ask_json(kind: str, system: str, user: str, *, max_tokens: int = 1500) -> dict:
    """Запрос другого модуля к модели ИИ для задания. Ответ — словарь из JSON модели.

    Расход идёт в учёт обучения (LearnCall, строка «learning» в расходе).
    Нет ключа или ключ не принят — jobs.Failed. Запас на сегодня кончился — jobs.Later.
    Модель не ответила — jobs.Retry.
    """
    if not learning._ready_key():
        raise jobs.Failed("ai_key_missing")
    try:
        return learning._call(kind, system, user, max_tokens=max_tokens)
    except llm.LlmError as problem:
        if problem.kind == "auth":
            raise jobs.Failed(problem.code) from None
        raise jobs.Retry(problem.code) from None


def costs(days: int = 14) -> list[dict]:
    """Расход на модель ИИ по дням и скиллам: запросы и токены. button — черновик по кнопке,
    learning — уроки и выводы по истории."""
    since = timezone.localdate() - timedelta(days=days - 1)
    table: dict = {}
    for row in Run.objects.filter(created_at__date__gte=since, tokens_out__gt=0).values(
        "created_at", "skill", "tokens_in", "tokens_out"
    ):
        key = (timezone.localtime(row["created_at"]).date(), row["skill"])
        cell = table.setdefault(key, [0, 0, 0])
        cell[0] += 1
        cell[1] += row["tokens_in"]
        cell[2] += row["tokens_out"]
    for kind, rows in (
        ("button", Draft.objects.filter(created_at__date__gte=since, tokens_out__gt=0)),
        ("learning", LearnCall.objects.filter(created_at__date__gte=since)),
    ):
        for row in rows.values("created_at", "tokens_in", "tokens_out"):
            key = (timezone.localtime(row["created_at"]).date(), kind)
            cell = table.setdefault(key, [0, 0, 0])
            cell[0] += 1
            cell[1] += row["tokens_in"]
            cell[2] += row["tokens_out"]
    return [
        {"day": day, "skill": skill, "calls": cell[0], "tokens_in": cell[1], "tokens_out": cell[2]}
        for (day, skill), cell in sorted(table.items(), reverse=True)
    ]


def set_hours(changes: dict, *, actor, request=None) -> dict:
    """Рабочее время компании, ожидание менеджера, текст передачи и цены агента."""
    done = {}
    with transaction.atomic():
        get_policy()
        policy = Policy.objects.select_for_update().get(pk=1)
        for name in ("work_from", "work_to"):
            if changes.get(name) is not None:
                try:
                    value = time.fromisoformat(str(changes[name]))
                except ValueError:
                    raise ApiProblem(422, "bad_work_hours") from None
                if value.second or value.tzinfo is not None:
                    raise ApiProblem(422, "bad_work_hours")
                if value != getattr(policy, name):
                    setattr(policy, name, value)
                    done[name] = value.strftime("%H:%M")
        # Свои коды: тексты часов и дней отправки номера говорят о другом правиле.
        if policy.work_from >= policy.work_to:
            raise ApiProblem(422, "bad_work_hours")
        if changes.get("work_days") is not None:
            try:
                days = channels.parse_days(changes["work_days"])
            except ApiProblem:
                raise ApiProblem(422, "bad_work_days") from None
            if days != policy.work_days:
                policy.work_days = done["work_days"] = days
        if changes.get("wait_minutes") is not None:
            if not 0 <= changes["wait_minutes"] <= 60:
                raise ApiProblem(422, "bad_wait")
            if changes["wait_minutes"] != policy.wait_minutes:
                policy.wait_minutes = done["wait_minutes"] = changes["wait_minutes"]
        if changes.get("handoff_text") is not None:
            text = note_text(changes["handoff_text"], 1000)
            if not text or len(text) > 300:
                raise ApiProblem(422, "bad_handoff_text")
            if text != policy.handoff_text:
                policy.handoff_text = done["handoff_text"] = text
        if changes.get("prices_on") is not None and bool(changes["prices_on"]) != policy.prices_on:
            policy.prices_on = done["prices_on"] = bool(changes["prices_on"])
        if "price_type_id" in changes and changes["price_type_id"] != policy.price_type_id:
            kind = changes["price_type_id"]
            if kind is not None and products.get_price_type(kind, vat=True) is None:
                raise ApiProblem(422, "bad_price_type")
            policy.price_type_id = done["price_type_id"] = kind
        if done:
            policy.updated_by = actor
            policy.save()
    if done:
        record("agent.policy_changed", actor=actor, request=request, data=done)
    return policy_view()
