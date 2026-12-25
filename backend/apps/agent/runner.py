"""Агент общения отвечает по карточкам запуска: обучение, черновик или «сам».

Порядок ответа (вкладка «Агенты и скиллы», раздел «Как агент обрабатывает сообщение»):
событие → клиент → право на ответ → выбор скилла → факты → ответ → контролёр → действие по
функции → журнал. Модуль зовут только service.py этого модуля и очередь заданий.
"""

import re
from datetime import datetime, timedelta

from django.db.models import Q
from django.utils import timezone

from apps.audit.service import record
from apps.catalog import service as products
from apps.channels import service as channels
from apps.deals import service as deals
from apps.jobs import service as jobs
from apps.library import service as library
from apps.orders import service as orders
from apps.vault import service as vault
from config import clock, net
from config.errors import ApiProblem
from config.text import number_text

from . import catalog, learning, llm, profiles, prompt, rules
from .models import Draft, Launch, LearnCall, Policy, Run

ANSWER = "agent.answer"
CLOSE = "agent.close"
# Вопрос о цене или наличии: скилл «Цена и наличие».
PRICE_WORDS = re.compile(
    r"\bцен[аыуе]|сколько|\bпоч[её]м\b|\bпрайс|\bналичи|\bостат|\bесть ли|\bе[щш][её] есть"
    r"|\bесть\s*\?|\bбага|\bканша"
)
LIVE = (Draft.Status.READY, Draft.Status.HANDOFF)
MAX_FILES = 3  # файлов базы в 1 ответе агента
OFFER = 12  # файлов базы в запросе к модели
# Ответ агента ушёл клиенту или менеджеру: столько раз агент писал в диалоге по запуску.
SPOKE = (Run.Status.SENT, Run.Status.DRAFT)


def asks_price(text: str) -> bool:
    return bool(PRICE_WORDS.search(rules.plain(text)))


def get_policy() -> Policy:
    policy, _ = Policy.objects.get_or_create(pk=1)
    return policy


def in_work(policy: Policy, moment: datetime) -> bool:
    local = timezone.localtime(moment)
    return (
        str(local.isoweekday()) in policy.work_days
        and policy.work_from <= local.time() < policy.work_to
    )


def company_wrote(dialog) -> bool:
    """Компания уже писала в диалоге: человек или агент."""
    return dialog.messages.filter(direction="out").exclude(status="failed").exists()


def circle_of(dialog) -> str:
    """Круг клиентов диалога: новый лид, лид или клиент."""
    lead = dialog.client_id is None or bool(deals.lead_facts(dialog.client_id))
    if not lead:
        return "clients"
    return "leads" if company_wrote(dialog) else "new_leads"


def route(dialog, message) -> str:
    """Скилл задачи для ответа на сообщение клиента."""
    said = channels.said(message)
    if not company_wrote(dialog):
        return "first_reply"
    if rules.handoff_reason(said) == "complaint":
        return "complaint"
    if asks_price(said):
        return "price"
    return "qualify" if circle_of(dialog) != "clients" else "product"


def matching(skill: str, circle: str, channel_id: int, policy: Policy, now) -> list[Launch]:
    """Работающие запуски для этого скилла, круга, номера и времени."""
    hours = ["always", "work" if in_work(policy, now) else "off_hours"]
    rows = (
        Launch.objects.filter(
            state=Launch.State.ON, skill=skill, circle__in=catalog.WIDER[circle], hours__in=hours
        )
        .filter(Q(channels=None) | Q(channels=channel_id))
        .distinct()
        .order_by("id")
    )
    return list(rows)


def _dialogs(launch: Launch, since=None) -> int:
    rows = launch.runs.all()
    if since is not None:
        rows = rows.filter(created_at__gte=since)
    return rows.values("dialog").distinct().count()


def calls_today() -> int:
    """Запросы к модели за сегодня: черновики по кнопке, ответы по запускам и обучение."""
    day = timezone.localdate()
    drafts = Draft.objects.filter(created_at__date=day, tokens_out__gt=0).count()
    learn = LearnCall.objects.filter(created_at__date=day).count()
    return drafts + learn + Run.objects.filter(created_at__date=day, tokens_out__gt=0).count()


def pause(launch: Launch, reason: str, *, dialog=None, actor=None, request=None) -> bool:
    if reason not in catalog.PAUSES:
        raise ValueError(reason)  # экран знает текст только для причин из списка
    changed = Launch.objects.filter(pk=launch.pk, state=Launch.State.ON).update(
        state=Launch.State.PAUSED, reason=reason, paused_at=timezone.now(), pause_dialog=dialog
    )
    if changed:
        launch.state, launch.reason = Launch.State.PAUSED, reason
        record("agent.launch_paused", actor=actor, request=request, obj=launch,
               data={"reason": reason})  # fmt: skip
    return bool(changed)


def offer_files(said: str) -> list:
    """Файлы базы для запроса к модели: подходящие к словам клиента выше, потом частые и новые."""
    key = learning.words(said)

    def score(item) -> int:
        text = " ".join([item.title, item.note, *(row.name for row in item.products.all())])
        return len(key & learning.words(text))

    # Сортировка устойчивая: при равном счёте остаётся порядок базы (частые и новые выше).
    return sorted(library.candidates(), key=lambda item: -score(item))[:OFFER]


def engine(launches, policy: Policy) -> tuple[str, str]:
    """Модель и уровень усилия ответа: первый запуск, где они заданы, иначе настройка агента."""
    model = next((launch.model for launch in launches if launch.model), policy.model)
    effort = next((launch.effort for launch in launches if launch.effort), policy.effort)
    return model, effort


def variant(launch: Launch) -> tuple[tuple, object]:
    """Скиллы запуска сверх задачи (S73): коды своих скиллов и версия на пробе.

    Запуски с 1 набором делят 1 запрос к модели. Свой скилл без рабочей версии не идёт.
    """
    own = launch.skills.filter(active__isnull=False).order_by("id").values_list("code", flat=True)
    return tuple(own), launch.probe


def price_type_of(dialog, policy: Policy) -> int | None:
    """Тип цен, по которому агент называет цену: из условий клиента, без них — из настройки агента.
    Нет ни того, ни другого — цену назовёт менеджер (D-347). Тип из условий убрали из 1С — тоже:
    общая цена была бы не той, о которой договорились."""
    if not policy.prices_on:
        return None
    terms = orders.terms_of(dialog.client_id) if dialog.client_id else None
    own = terms.price_type_id if terms else None
    return own or policy.price_type_id


def _generate(dialog, message, skill: str, policy: Policy, intro: str, send: bool,
              engine_of: tuple[str, str] | None = None, own: tuple = (),
              probe=None):  # fmt: skip
    """1 запрос к модели. Отдаёт ответ модели, цены каталога, которые агенту можно назвать,
    и файлы базы, которые агенту можно приложить. own и probe — скиллы запуска (S73)."""
    found = None
    allowed = ()
    said = channels.said(message)
    if skill in ("product", "price"):
        kind = price_type_of(dialog, policy) if skill == "price" else None
        found = products.match_products(said, price_type_id=kind)
        allowed = tuple(card["цена в тенге"] for card in found if "цена в тенге" in card)
    rules = channels.reply_rules(dialog)
    # Канал не примет файл (Instagram, D-123): агенту файлы не предлагаются.
    offered = offer_files(said) if rules["files"] else []
    answer = llm.complete(
        prompt.system(
            intro,
            skill=skill,
            send=send,
            prices=bool(allowed),
            lessons=learning.lessons_for(skill),
            files=bool(offered),
            max_text=rules["max_text"],
            own=own,
            probe=probe,
        ),
        prompt.user(
            dialog=dialog,
            messages=channels.history(dialog),
            deal_facts=deals.lead_facts(dialog.client_id),
            instruction="",
            previous="",
            products=found,
            examples=learning.examples_text(learning.similar(said, dialog_id=dialog.pk)),
            profile=profiles.prompt_lines(dialog.client_id),
            files=prompt.file_lines(offered),
            excerpts=library.excerpts(said),
        ),  # fmt: skip
        model=(engine_of or (policy.model, policy.effort))[0],
        effort=(engine_of or (policy.model, policy.effort))[1],
        key=vault.get("ai_key"),
    )
    return answer, allowed, offered


def chosen_files(text: str, offered: list) -> list[dict]:
    """Файлы, которые приложил агент: номера только из списка базы в запросе, не больше 3."""
    data = net.embedded(text)
    picked = data.get("files") if data else None
    if not isinstance(picked, list):
        return []
    allowed = {item.pk: item.title for item in offered}
    out: list[dict] = []
    for value in picked:
        # Номер — число или строка из цифр. true в JSON даёт строку «True»: такой номер не берётся.
        digits = number_text(str(value)) if isinstance(value, (int, str)) else None
        number = int(digits) if digits else None
        if number in allowed and all(item["id"] != number for item in out):
            out.append({"id": number, "title": allowed[number]})
        if len(out) == MAX_FILES:
            break
    return out


def send_files(dialog_id: int, files: list[dict]) -> tuple[list[dict], str]:
    """Режим «сам»: файлы базы идут клиенту после текста. Отдаёт ушедшие файлы и код отказа."""
    sent, code = [], ""
    for item in files:
        try:
            row, data = library.for_send(item["id"])
            channels.send_agent_file(dialog_id, name=row.name, data=data, library_id=row.pk)
        except ApiProblem as problem:
            code = code or problem.code  # файл ушёл в архив или потерян: остальные идут
            continue
        library.note_sent(row.pk)
        sent.append(item)
    return sent, code


def parse_answer(text: str) -> tuple[str, str, str]:
    """Ответ модели: действие, текст клиенту, сводка менеджеру. Не JSON — это текст ответа."""
    data = net.embedded(text)
    if data is None:
        return "draft", text.strip(), ""
    action = "handoff" if data.get("action") == "handoff" else "draft"
    return action, str(data.get("text") or "").strip(), str(data.get("note") or "").strip()


def close_draft(draft: Draft) -> bool:
    """Сотрудник ответил клиенту: черновик закрыт. Система запоминает ответ для обучения."""
    reply = channels.reply_after(draft.message)
    if reply is None:
        return False
    draft.status = Draft.Status.USED
    draft.final_text = reply.text
    draft.edited = bool(draft.text) and reply.text.strip() != draft.text.strip()
    draft.save(update_fields=["status", "final_text", "edited"])
    return True


def on_message(sender, message, **kwargs) -> None:
    """Новое сообщение клиента: задание ответа агента, если хоть 1 запуск работает."""
    if get_policy().stopped_at or not Launch.objects.filter(state=Launch.State.ON).exists():
        return
    jobs.enqueue(ANSWER, {"dialog": message.dialog_id}, key=f"answer:{message.dialog_id}")


def _handoff(dialog, run: Run, policy: Policy, launch: Launch, note: str, to_head=False) -> None:
    """Режим «сам»: агент называет клиенту срок ответа, ставит задачу и передаёт диалог."""
    try:
        run.sent = channels.send_agent(dialog.pk, policy.handoff_text)
    except ApiProblem as problem:
        run.reason = run.reason or problem.code
    channels.hand_to_human(dialog)
    title = f"Агент передал диалог: {note or dialog.title or dialog.phone}"
    deals.agent_task(dialog.client_id, title, minutes=30, to_head=to_head,
                     fallback=dialog.channel.owner)  # fmt: skip


def _act(launch: Launch, dialog, message, policy, result: dict) -> Run:
    """Действие по функции запуска: ответ в стол, черновик менеджеру или ответ клиенту."""
    run = Run(launch=launch, skill=launch.skill, function=launch.function, dialog=dialog,
              message=message, model=result["model"], text=result["text"], note=result["note"],
              reason=result["reason"], files=result["files"], probe=launch.probe)  # fmt: skip
    if result["first"]:  # стоимость запроса пишем в 1 запись, а не в каждую
        run.tokens_in, run.tokens_out = result["tokens_in"], result["tokens_out"]
    blocked, handoff = result["blocked"], result["handoff"]
    if launch.function == Launch.Function.LEARN:
        run.status = Run.Status.BLOCKED if blocked else Run.Status.SHADOW
    elif launch.function == Launch.Function.DRAFT:
        draft = Draft(dialog=dialog, message=message, note=result["note"][:500],
                      model=result["model"], files=result["files"])  # fmt: skip
        if handoff or blocked:
            # Окно черновика знает причины передачи. Отказ контролёра там зовётся «unsafe».
            reason = "unsafe" if blocked else result["reason"] or "model"
            draft.status, draft.reason = Draft.Status.HANDOFF, reason
            run.status = Run.Status.BLOCKED if blocked else Run.Status.HANDOFF
        else:
            draft.status, draft.text = Draft.Status.READY, result["text"]
            run.status = Run.Status.DRAFT
        dialog.drafts.filter(status__in=LIVE).update(status=Draft.Status.DROPPED)
        draft.save()
        run.draft = draft
    elif handoff or blocked:
        run.status = Run.Status.BLOCKED if blocked else Run.Status.HANDOFF
        _handoff(dialog, run, policy, launch, result["note"],
                 to_head=launch.skill == "complaint")  # fmt: skip
    else:
        try:
            run.sent = channels.send_agent(dialog.pk, result["text"])
            run.status = Run.Status.SENT
        except ApiProblem as problem:
            run.status, run.reason = Run.Status.FAILED, problem.code
        if run.status == Run.Status.SENT and result["files"]:
            run.files, missed = send_files(dialog.pk, result["files"])
            run.reason = run.reason or missed
        if launch.skill == "complaint":
            channels.hand_to_human(dialog)
            deals.agent_task(dialog.client_id, f"Жалоба клиента: {result['note']}"[:200],
                             minutes=24 * 60, to_head=True,
                             fallback=dialog.channel.owner)  # fmt: skip
    run.save()
    record("agent.answered", obj=dialog,
           data={"run": run.pk, "launch": launch.pk, "status": run.status,
                 "reason": run.reason})  # fmt: skip
    return run


def _stop_conditions(dialog, said: str, policy: Policy) -> None:
    """Жалоба клиента после ответа агента: запуски «сам» этого диалога встают на паузу."""
    if rules.handoff_reason(said) != "complaint":
        return
    spoke = Launch.objects.filter(
        runs__dialog=dialog, runs__status=Run.Status.SENT, state=Launch.State.ON,
        function=Launch.Function.AUTO, stop_on_complaint=True,
    ).distinct()  # fmt: skip
    for launch in spoke:
        pause(launch, "complaint", dialog=dialog)


@jobs.handler(ANSWER, attempts=2)
def answer_job(payload: dict) -> None:
    """Ответ агента на последнее сообщение клиента в диалоге. Повтор задания ничего не дублирует."""
    from apps.channels.models import Dialog

    dialog = Dialog.objects.select_related("channel", "client").filter(pk=payload.get("dialog"))
    dialog = dialog.first()
    message = channels.awaiting(dialog) if dialog else None
    policy = get_policy()
    if message is None or policy.stopped_at:
        return
    now = timezone.now()
    said = channels.said(message)
    _stop_conditions(dialog, said, policy)
    if channels.agent_may_answer(dialog, now):
        return
    skill = route(dialog, message)
    launches = [
        launch
        for launch in matching(skill, circle_of(dialog), dialog.channel_id, policy, now)
        if not launch.runs.filter(message=message).exists()
    ]
    wait = message.sent_at + timedelta(minutes=policy.wait_minutes)
    later = any(launch.function == Launch.Function.AUTO for launch in launches) and (
        in_work(policy, now) and now < wait
    )
    if later:  # рабочее время: агент даёт менеджеру ответить первым
        launches = [launch for launch in launches if launch.function != Launch.Function.AUTO]
    day_start = clock.day_start(now)
    ready = []
    writer = None  # клиенту пишет 1 запуск: старший из черновиков и «сам»
    for launch in launches:
        writing = launch.function != Launch.Function.LEARN
        if writing and writer is not None:
            continue
        if not launch.runs.filter(dialog=dialog).exists():
            if _dialogs(launch, day_start) >= launch.daily_dialogs:
                continue  # лимит диалогов в день
        if writing:
            writer = launch
        ready.append(launch)
    if ready:
        _answer(dialog, message, skill, ready, policy)
    if later:
        raise jobs.Later(wait)
    newest = channels.awaiting(dialog)
    if newest is not None and newest.pk != message.pk:
        raise jobs.Later(timezone.now())  # клиент написал ещё раз, пока агент отвечал


def _answer(dialog, message, skill: str, launches: list[Launch], policy: Policy) -> None:
    """Ответ всех готовых запусков. Запуски с 1 набором скиллов делят 1 запрос к модели (S73)."""
    said = channels.said(message)
    reason = rules.handoff_reason(said) if said else "no_text"
    if reason == "complaint" and skill == "complaint":
        reason = ""  # скилл «Жалоба» сам отвечает на жалобу и передаёт диалог РОП
    over = {
        launch.pk
        for launch in launches
        if launch.max_messages is not None
        and launch.runs.filter(dialog=dialog, status__in=SPOKE).count() >= launch.max_messages
    }
    groups: dict[tuple, list[Launch]] = {}
    for launch in launches:
        own, probe = variant(launch)
        groups.setdefault((own, probe.pk if probe else None), []).append(launch)
    for (own, _), group in groups.items():
        _answer_group(dialog, message, skill, group, policy, reason, over, own)


def _answer_group(dialog, message, skill: str, launches: list[Launch], policy: Policy,
                  reason: str, over: set, own: tuple) -> None:  # fmt: skip
    """1 запрос к модели на запуски с одним набором скиллов и действие каждого запуска."""
    probe = launches[0].probe
    result = {"model": "", "text": "", "note": "", "reason": reason, "blocked": False,
              "handoff": bool(reason), "tokens_in": 0, "tokens_out": 0, "first": True,
              "files": []}  # fmt: skip
    needs_model = not reason and any(launch.pk not in over for launch in launches)
    if needs_model:
        if not vault.get("ai_key") or calls_today() >= policy.daily_limit:
            for launch in launches:
                Run.objects.create(launch=launch, skill=skill, function=launch.function,
                                   dialog=dialog, message=message, status=Run.Status.FAILED,
                                   probe=probe, reason="ai_key_missing" if not vault.get("ai_key")
                                   else "agent_limit")  # fmt: skip
            return
        send = any(launch.function == Launch.Function.AUTO for launch in launches)
        intro = next((launch.intro for launch in launches if launch.intro), policy.intro)
        model, effort = engine(launches, policy)
        try:
            answer, allowed, offered = _generate(dialog, message, skill, policy, intro, send,
                                                 (model, effort), own, probe)  # fmt: skip
        except llm.LlmError as problem:
            for launch in launches:
                Run.objects.create(launch=launch, skill=skill, function=launch.function,
                                   dialog=dialog, message=message, status=Run.Status.FAILED,
                                   probe=probe, reason=problem.code)  # fmt: skip
            return
        action, text, note = parse_answer(answer.text)
        result.update(model=model, note=note[:500], tokens_in=answer.tokens_in,
                      tokens_out=answer.tokens_out)  # fmt: skip
        verdict = rules.check(text, allowed) if text else ""
        if action == "handoff" or not text:
            result.update(handoff=True, reason="model")
        elif verdict:
            result.update(blocked=True, reason=verdict, text=text[: channels.MAX_TEXT])
        else:
            result["text"] = text[: channels.MAX_TEXT]
            result["files"] = chosen_files(answer.text, offered)
    for launch in launches:
        own_result = dict(result)
        if launch.pk in over:
            own_result.update(handoff=True, reason="max_messages", text="", blocked=False,
                              files=[])  # fmt: skip
        _act(launch, dialog, message, policy, own_result)
        result["first"] = False
        if launch.volume and _dialogs(launch) >= launch.volume:
            pause(launch, "volume")


@jobs.handler(CLOSE, every=600)
def close_job(payload: dict) -> None:
    """Раз в 10 минут: ответ человека рядом с ответом агента в стол; черновики, на которые
    человек уже ответил, закрыты. Так копятся данные для обучения."""
    since = timezone.now() - timedelta(days=14)
    for run in Run.objects.filter(
        status__in=(Run.Status.SHADOW, Run.Status.BLOCKED), human_text="", created_at__gte=since
    ).select_related("message__dialog"):
        reply = channels.reply_after(run.message)
        if reply is not None and reply.origin != "agent":
            Run.objects.filter(pk=run.pk).update(human_text=reply.text or f"[{reply.kind}]")
    for draft in Draft.objects.filter(status__in=LIVE, created_at__gte=since).select_related(
        "message__dialog"
    ):
        close_draft(draft)
