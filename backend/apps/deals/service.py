"""Сделки и задачи: лид, этапы воронки, отказ, успех. Другие модули зовут только этот файл."""

from collections import Counter
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import (
    BooleanField,
    Case,
    Count,
    Exists,
    ExpressionWrapper,
    F,
    OuterRef,
    Q,
    Value,
    When,
)
from django.db.models.functions import Concat
from django.utils import timezone

from apps.accounts import service as accounts
from apps.accounts.models import Role
from apps.accounts.permissions import has_action
from apps.audit.service import history, named, record
from apps.clients import service as clients
from apps.jobs import service as jobs
from config import clock
from config.errors import ApiProblem
from config.undo import can_undo, need_undo

from . import funnels, rhythm
from .models import Deal, Handover, Rhythm, Setting, Task

# Чем журнал действий называет записи модуля (D-238).
named(Deal, "client__name", seen="clients", rows=lambda user: visible(user))
# Задача этапа без своих слов: код «воронка_этап», слова знает экран.
named(
    Task,
    "title",
    instead=(Concat("deal__funnel", Value("_"), "kind"),),
    seen="clients",
    rows=lambda user: Task.objects.filter(deal__in=visible(user)),
)

User = get_user_model()
# Роли, за которыми закрепляют сделку.
OWNER_ROLES = (Role.MANAGER, Role.TEAM_LEAD, Role.SALES_HEAD)
BUSINESS = "production"  # «Тип производства»: тот же ответ, что «Деятельность» в карточке клиента
LIST_LIMIT = 50
TASK_MAX = 200  # знаков в названии задачи
TASK_DAYS = 730  # срок задачи человек ставит от сегодня и не дальше 2 лет
RETURN_DAYS = 180  # «заказ будет» и «отложить» — не дальше полугода
# Компания написала первой: столько дней ждём ответа клиента, потом решает менеджер (D-259).
CLIENT_DAYS = 3
# Клиент отказался и пишет снова: раньше этого срока «жаль, спасибо» — ещё не новый лид (D-313).
COMEBACK_DAYS = 3
# Итог воронки «за 30 дней». Столько же дней отказ можно снять.
CLOSED_DAYS = 30


def people() -> list:
    """Сотрудники, за которыми можно закрепить сделку."""
    return list(
        User.objects.filter(is_active=True, role__in=OWNER_ROLES).order_by(
            "first_name", "last_name", "email"
        )
    )


def away() -> dict[int, int]:
    """Кто передал работу на время и кому: сотрудник → тот, кто его замещает (D-302)."""
    rows = Handover.objects.filter(away=True, returned_at=None).order_by("made_at", "id")
    return dict(rows.values_list("source_id", "target_id"))


def cover(person):
    """Кто работает за человека сейчас: он сам или тот, кто его замещает."""
    gone, seen = away(), set()
    who = person.pk if person is not None else None
    while who in gone and who not in seen:
        seen.add(who)
        who = gone[who]
    return person if not seen else User.objects.filter(pk=who).first()


def visible(user):
    """Сделки, которые видит человек: свои или все, если у него есть право видеть все."""
    rows = Deal.objects.select_related("client", "owner")
    return rows if has_action(user, "deals.all") else rows.filter(owner=user)


def get_deal(user, deal_id: int, *, lock=False) -> Deal:
    rows = visible(user)
    if lock:
        rows = rows.select_for_update(of=("self",))
    deal = rows.filter(pk=deal_id).first()
    if deal is None:
        raise ApiProblem(404, "not_found")
    return deal


def _open(deal: Deal):
    if deal.result != Deal.Result.OPEN:
        raise ApiProblem(409, "deal_closed")


def _worker(actor):
    """Чья это работа с клиентом: продавца. Склад и технолог в отчёт отдела продаж не идут."""
    sells = getattr(actor, "is_authenticated", False) and (
        actor.role in OWNER_ROLES or has_action(actor, "deals.all")
    )
    return actor if sells else None


def _stage_done(deal: Deal, by=None):
    """Сделка пошла дальше: задача её этапа сделана. CRM писала «снята», и работа менеджера,
    который ведёт сделки по этапам, не попадала в отчёт (D-255)."""
    deal.tasks.filter(state=Task.State.OPEN, kind=deal.stage).update(
        state=Task.State.DONE, done_at=timezone.now(), done_by=_worker(by)
    )


def _forward(deal: Deal, stage: str) -> bool:
    order = funnels.stages(deal.funnel)
    return order.index(stage) > order.index(deal.stage)


def _enter(deal: Deal, stage: str, *, actor):
    """Вход в этап: срок этапа и задача этапа. Старую задачу этапа система снимает.

    Шаг претензии делает не менеджер — задачи ему нет: «Проверить партию» и «Оформить решение»
    стояли в его списке с кнопкой «Готово», а делали их склад и бухгалтерия (D-257)."""
    now = timezone.now()
    span = stage_minutes(deal.funnel, stage)
    deal.stage, deal.stage_at, deal.client_turn = stage, now, False
    deal.due_at = now + timedelta(minutes=span) if span else None
    deal.tasks.filter(state=Task.State.OPEN).exclude(kind="").update(
        state=Task.State.CANCELLED, done_at=now
    )
    if deal.funnel == funnels.CLAIM_FUNNEL and stage != funnels.CLAIM_OWN:
        return
    Task.objects.create(
        deal=deal,
        assignee=deal.owner,
        kind=stage,
        due_at=now + timedelta(minutes=span or funnels.DEFAULT_TASK_MINUTES),
        created_by=actor if getattr(actor, "is_authenticated", False) else None,
    )


def _owner_for(actor, owner_id: int | None):
    """Ответственный новой сделки. Чужого ответственного назначает руководитель."""
    if owner_id is None or owner_id == actor.pk:
        if actor.role not in OWNER_ROLES:
            raise ApiProblem(422, "owner_required")
        return actor
    if not has_action(actor, "deals.all"):
        raise ApiProblem(403, "forbidden")
    owner = User.objects.filter(pk=owner_id, is_active=True, role__in=OWNER_ROLES).first()
    if owner is None:
        raise ApiProblem(422, "bad_owner")
    if owner.pk in away():
        raise ApiProblem(422, "owner_away")  # новый лид ждал бы конца отпуска (T62, круг 121)
    return owner


def _refused(client_id: int) -> Deal | None:
    """Прошлый отказ: последняя сделка клиента «Новый клиент», если она закрыта отказом."""
    last = Deal.objects.filter(client_id=client_id, funnel="new_client").order_by("-pk").first()
    return last if last is not None and last.result == Deal.Result.LOST else None


def _known(old: Deal | None) -> dict:
    """Квалификация из прошлой сделки: клиент вернулся, второй раз его не расспрашивают."""
    facts = old.facts if old is not None else {}
    return {name: facts[name] for name in funnels.FACTS if facts.get(name)}


def _keeper(client):
    """Менеджер, который уже работал с клиентом. В отпуске он — тот, кто его замещает."""
    known = clients.crm_managers([client]).get(client.pk)
    owner = cover(User.objects.filter(pk=known).first())
    return owner if owner is not None and owner.pk in {row.pk for row in people()} else None


def create_deal(data: dict, *, actor, request=None) -> Deal:
    """Новый лид или новая сделка клиента.

    С client_id сделка идёт к этому клиенту. Без него система ищет клиента по телефону.
    Клиента нет — система создаёт карточку. Так лид из любого канала не даёт дубль.
    """
    funnel = data.get("funnel") or "new_client"
    if funnel not in funnels.FUNNELS or funnel in funnels.SYSTEM_FUNNELS:
        raise ApiProblem(422, "bad_funnel")
    source = data.get("source") or ""
    if source and source not in funnels.SOURCES:
        raise ApiProblem(422, "bad_source")
    title = " ".join(str(data.get("title") or "").split())
    if len(title) > 200:
        raise ApiProblem(422, "too_long")
    owner = _owner_for(actor, data.get("owner_id"))
    with transaction.atomic():
        if data.get("client_id"):
            client = clients.get_client(data["client_id"])
        else:
            phone = str(data.get("phone") or "").strip()
            client = clients.find_by_phone(phone, str(data.get("city") or "")) if phone else None
            if client is None:
                card = {name: data[name] for name in ("name", "city", "contact_person", "note")
                        if data.get(name)}  # fmt: skip
                if phone:
                    card["contacts"] = [{"phone": phone}]
                client = clients.create_client(card, actor=actor, request=request)
        old = _refused(client.pk) if funnel == "new_client" else None
        # Ответы клиента из чужой сделки человек не получает: её он не видит.
        if old is not None and not visible(actor).filter(pk=old.pk).exists():
            old = None
        deal = Deal(client=client, funnel=funnel, owner=owner, source=source, title=title,
                    facts=_known(old), created_by=actor)  # fmt: skip
        _enter_new(deal, actor)
    record(
        "deals.created",
        actor=actor,
        request=request,
        obj=deal,
        data={"funnel": funnel, "client": client.pk, "owner": owner.pk, "source": source},
    )
    return deal


def open_lead(client, *, owner=None, source: str = "") -> Deal:
    """Лид из канала: сделка в воронке «Новый клиент» и задача «ответить».

    У клиента уже есть открытая сделка в этой воронке — функция отдаёт её. Клиента уже кто-то вёл,
    а канал менеджера не назвал — лид идёт к нему: заявка с сайта от знакомого клиента вставала
    в «Без менеджера» (D-313).
    """
    known = _open_leads().filter(client=client).first()
    if known is not None:
        return known
    owner, old = owner or _keeper(client), _refused(client.pk)
    deal = Deal(client=client, funnel="new_client", owner=owner, facts=_known(old),
                source=source if source in funnels.SOURCES else "")  # fmt: skip
    with transaction.atomic():
        _enter_new(deal, None)
    data = {"funnel": deal.funnel, "client": client.pk, "owner": owner.pk if owner else None,
            "source": deal.source}  # fmt: skip
    record("deals.created", obj=deal, data={**data, "by": "comeback"} if old else data)
    return deal


def _came_back(client_id: int, *, source: str = "", pick=None, ordered=False) -> Deal | None:
    """Клиент отказался, а теперь пишет или заказывает: новая сделка (D-313).

    Он писал в WhatsApp, а сделки не было: его не видели ни воронка, ни отчёт, ни срок ответа.
    «Жаль, спасибо» сразу после отказа — не новое обращение: ждём COMEBACK_DAYS. «Нет связи»
    опровергает само сообщение. «Нецелевой» сделку не получает, покупатель — тоже: он уже клиент.
    pick — кому отдать лид, если прежнего менеджера нет.
    """
    from apps.orders import service as orders  # заказы зовут сделки: импорт при вызове

    old = _refused(client_id)
    if old is None or orders.purchases(client_id):
        return None
    if not ordered:
        since = timezone.now() - timedelta(days=COMEBACK_DAYS)
        fresh = old.closed_at is not None and old.closed_at > since
        if old.lost_reason == "not_target" or (fresh and old.lost_reason != "no_contact"):
            return None
    try:
        with transaction.atomic():
            owner = _keeper(old.client) or (pick() if pick else None)
            return open_lead(old.client, owner=owner, source=source or old.source)
    except ApiProblem:
        return None  # 2 сообщения сразу: сделку уже завело другое


def _enter_new(deal: Deal, actor):
    first = funnels.stages(deal.funnel)[0]
    deal.stage, deal.stage_at = first, timezone.now()
    try:
        with transaction.atomic():
            deal.save()
    except IntegrityError:
        raise ApiProblem(409, "deal_exists") from None
    _enter(deal, first, actor=actor)
    deal.save(update_fields=["stage", "stage_at", "client_turn", "due_at"])


def facts_of(deal: Deal) -> dict:
    """Квалификация для экрана. «Тип производства» и «Деятельность» клиента — 1 ответ: то, что
    карточка уже знает, второй раз не спрашиваем (T62, круг 115)."""
    if deal.funnel != "new_client" or deal.facts.get(BUSINESS) or not deal.client.activity:
        return dict(deal.facts)
    return {**deal.facts, BUSINESS: deal.client.activity}


def set_facts(user, deal_id: int, facts: dict, *, request=None) -> Deal:
    """Поля квалификации. В запросе только те поля, которые человек меняет."""
    with transaction.atomic():
        deal = get_deal(user, deal_id, lock=True)
        _open(deal)
        # Прежний ответ этой сделки. Слово из карточки сюда не входит: его написал человек.
        changed, was, told = [], facts_of(deal), deal.facts.get(BUSINESS, "")
        for name in funnels.FACTS:
            if name not in facts:
                continue
            text = " ".join(str(facts[name] or "").split())
            if len(text) > 255:
                raise ApiProblem(422, "too_long")
            if was.get(name, "") != text:
                deal.facts[name] = text
                changed.append(name)
        if changed:
            deal.save(update_fields=["facts", "updated_at"])
    if changed:
        record("deals.facts_changed", actor=user, request=request, obj=deal,
               data={"fields": changed})  # fmt: skip
    # Карточку меняет только тот, кому можно её править: права роли РОП настраивает сам (S97).
    if BUSINESS in changed and has_action(user, "clients.edit"):
        clients.learn_activity(deal.client_id, deal.facts[BUSINESS], was=told,
                               actor=user, request=request)  # fmt: skip
    return deal


def missing(deal: Deal) -> list[str]:
    """Чего не хватает, чтобы уйти с этапа «Квалификация»: поля квалификации и город клиента."""
    if deal.result != Deal.Result.OPEN or (deal.funnel, deal.stage) != funnels.FACTS_STAGE:
        return []
    known = facts_of(deal)
    empty = [name for name in funnels.FACTS if not known.get(name)]
    return empty if deal.client.city else [*empty, "city"]


def _at_terms() -> Q:
    """Сделки на этапе, за которым нужны условия клиента."""
    found = Q(pk__in=[])
    for funnel, stage in funnels.APPROVAL_WAIT:
        found |= Q(funnel=funnel, stage=stage)
    return found


def _approval(deal: Deal) -> str:
    """Этап, который откроют условия клиента. Пусто — ждать нечего: условия РОП уже утвердил."""
    from apps.orders import service as orders  # заказы зовут сделки: импорт при вызове

    code = funnels.APPROVAL_WAIT.get((deal.funnel, deal.stage), "")
    return "" if deal.result != Deal.Result.OPEN or orders.terms_of(deal.client_id) else code


def next_stages(user, deal: Deal) -> dict:
    """Куда сотрудник переведёт сделку сейчас и какой этап ждёт условий клиента.

    Окно велело менеджеру нажать «Первый заказ», а открывает его РОП (T62, круг 73)."""
    if deal.result != Deal.Result.OPEN:
        return {"next_stages": [], "needs_terms": ""}
    code = _approval(deal)
    closed = () if has_action(user, "deals.approve") else (code,)
    stages = [stage for stage in funnels.reach(deal.funnel, deal.stage) if stage not in closed]
    return {"next_stages": stages, "needs_terms": code}


def terms_approved(client_id: int, *, actor, request=None) -> None:
    """РОП утвердил условия клиента: сделка, которая их ждала, идёт на «Первый заказ» (D-256)."""
    rows = Deal.objects.select_for_update().filter(_at_terms(), client_id=client_id)
    for deal in rows.filter(result=Deal.Result.OPEN):
        before, stage = deal.stage, funnels.APPROVAL_WAIT[(deal.funnel, deal.stage)]
        _stage_done(deal, actor)
        _enter(deal, stage, actor=actor)
        deal.save(update_fields=["stage", "stage_at", "client_turn", "due_at", "updated_at"])
        record("deals.stage_changed", actor=actor, request=request, obj=deal,
               data={"from": before, "to": stage, "by": "terms"})  # fmt: skip


def move(user, deal_id: int, stage: str, *, request=None) -> Deal:
    """Переход на этап: на 1 шаг вперёд, через разрешённые этапы или назад."""
    with transaction.atomic():
        deal = get_deal(user, deal_id, lock=True)
        _open(deal)
        if stage not in funnels.reach(deal.funnel, deal.stage):
            raise ApiProblem(422, "bad_stage")
        forward = _forward(deal, stage)
        if forward:
            if missing(deal):
                raise ApiProblem(422, "facts_required")
            if stage == _approval(deal) and not has_action(user, "deals.approve"):
                raise ApiProblem(403, "approval_required")
        before = deal.stage
        if forward:
            _stage_done(deal, user)
        _enter(deal, stage, actor=user)
        deal.save(update_fields=["stage", "stage_at", "client_turn", "due_at", "updated_at"])
    record("deals.stage_changed", actor=user, request=request, obj=deal,
           data={"from": before, "to": stage})  # fmt: skip
    return deal


def answered(client_id: int, *, by=None, first: bool = False, agent: bool = False) -> None:
    """Клиенту написали: задача «Ответить клиенту» сделана (D-259).

    Клиент писал сам — контакт состоялся, сделка идёт на «Квалификацию»: так этап назван в
    документе проекта. first — компания пишет первой: контакта ещё нет, сделка ждёт клиента
    CLIENT_DAYS. Он молчит — сделка встаёт в «Без задачи», и решает менеджер.
    Ответ агента — не работа менеджера: в отчёт отдела продаж он не идёт.
    Менеджер отвечал в чате, а CRM держала задачу открытой и писала «просрочено» (T62, круг 74).
    """
    start, after = funnels.stages("new_client")[:2]
    with transaction.atomic():
        leads = _open_leads().filter(client_id=client_id, stage=start)
        deal = leads.select_for_update().select_related(None).first()
        if deal is None:
            return
        by = None if agent else by or deal.owner
        if first:
            task = deal.tasks.filter(state=Task.State.OPEN, kind=start).first()
            if task is None:
                return
            what = ("deals.task_done", {"task": task.pk})
            _stage_done(deal, by)
            deal.client_turn, deal.due_at = True, timezone.now() + timedelta(days=CLIENT_DAYS)
            deal.save(update_fields=["client_turn", "due_at", "updated_at"])
        else:
            what = ("deals.stage_changed", {"from": start, "to": after})
            _stage_done(deal, by)
            _enter(deal, after, actor=by)
            deal.save(update_fields=["stage", "stage_at", "client_turn", "due_at", "updated_at"])
    record(what[0], actor=by, obj=deal, data=what[1])


def asked(client_id: int, *, source: str = "", pick=None) -> None:
    """Клиент написал, а «Ответить клиенту» уже сделана: он ответил на наше первое сообщение.
    Сделка снова ждёт нас: новая задача и срок этапа (D-259). Сделка закрыта отказом — клиент
    вернулся (D-313)."""
    start = funnels.stages("new_client")[0]
    if not _open_leads().filter(client_id=client_id).exists():
        _came_back(client_id, source=source, pick=pick)
        return
    with transaction.atomic():
        leads = _open_leads().filter(client_id=client_id, stage=start)
        deal = leads.select_for_update().select_related(None).first()
        if deal is None or deal.tasks.filter(state=Task.State.OPEN, kind=start).exists():
            return
        _enter(deal, start, actor=None)
        deal.save(update_fields=["stage", "stage_at", "client_turn", "due_at", "updated_at"])


def sample_deal(user, deal_id: int) -> Deal:
    """Сделка заявки на образцы: сотрудник её видит, она открыта, в воронке есть этап образцов."""
    deal = get_deal(user, deal_id)
    _open(deal)
    if deal.funnel not in funnels.SAMPLE_STAGES:
        raise ApiProblem(422, "sample_funnel")
    return deal


def samples_requested(deal_id: int, *, actor, request=None) -> None:
    """Менеджер заказал образцы: сделка идёт на этап образцов, если это её следующий этап.

    Она оставалась на «Предложении», и выдача склада не вела её в тест (D-254)."""
    with transaction.atomic():
        deal = Deal.objects.select_for_update().get(pk=deal_id)
        sample = funnels.SAMPLE_STAGES[deal.funnel][0]
        order = funnels.stages(deal.funnel)
        before = deal.stage
        if order.index(sample) != order.index(before) + 1:
            return
        _stage_done(deal, actor)
        _enter(deal, sample, actor=actor)
        deal.save(update_fields=["stage", "stage_at", "client_turn", "due_at", "updated_at"])
    record("deals.stage_changed", actor=actor, request=request, obj=deal,
           data={"from": before, "to": sample, "by": "samples"})  # fmt: skip


def samples_issued(deal_id: int, *, actor, request=None) -> None:
    """Склад выдал образцы: «Клиент получил образцы» — сделка идёт с этапа образцов в тест.

    Задача «получить отзыв» ставится через 5 дней. Закрытую сделку система не трогает.
    """
    with transaction.atomic():
        deal = Deal.objects.select_for_update().filter(pk=deal_id).first()
        if deal is None or deal.result != Deal.Result.OPEN:
            return
        sample, trial = funnels.SAMPLE_STAGES.get(deal.funnel, ("", ""))
        before = deal.stage
        if sample and deal.stage == sample:
            _stage_done(deal, actor)
            _enter(deal, trial, actor=actor)
            deal.save(update_fields=["stage", "stage_at", "client_turn", "due_at", "updated_at"])
        task = Task.objects.create(
            deal=deal,
            assignee=deal.owner,
            kind=funnels.SAMPLE_FEEDBACK,
            due_at=timezone.now() + timedelta(days=funnels.SAMPLE_FEEDBACK_DAYS),
        )
    if deal.stage != before:
        record("deals.stage_changed", actor=actor, request=request, obj=deal,
               data={"from": before, "to": deal.stage, "by": "samples"})  # fmt: skip
    record("deals.task_added", actor=actor, request=request, obj=deal,
           data={"task": task.pk, "by": "samples"})  # fmt: skip


def samples_back(deal_id: int, *, first: bool, actor, request=None) -> None:
    """Склад снял отметку «Выдано» (D-309): отзыв ждать не о чем. first — других выданных образцов
    в сделке нет: она возвращается с теста на этап образцов."""
    with transaction.atomic():
        deal = Deal.objects.select_for_update().get(pk=deal_id)
        if deal.result != Deal.Result.OPEN:
            return
        sample, trial = funnels.SAMPLE_STAGES.get(deal.funnel, ("", ""))
        waits = deal.tasks.filter(kind=funnels.SAMPLE_FEEDBACK, state=Task.State.OPEN)
        last = waits.order_by("-pk").values_list("pk", flat=True)[:1]
        deal.tasks.filter(pk__in=list(last)).update(state=Task.State.CANCELLED,
                                                    done_at=timezone.now())  # fmt: skip
        if not first or deal.stage != trial:
            return
        _enter(deal, sample, actor=None)
        deal.save(update_fields=["stage", "stage_at", "client_turn", "due_at", "updated_at"])
    record("deals.stage_changed", actor=actor, request=request, obj=deal,
           data={"from": trial, "to": sample, "by": "samples"})  # fmt: skip


def samples_missing(deal_id: int, missing: bool, *, actor, request=None) -> None:
    """Склад не нашёл образец: у менеджера задача решить — ждать, отменить или заказать другое
    (D-309). Образец нашёлся, выдан или заявку отменили — задача закрыта."""
    with transaction.atomic():
        deal = Deal.objects.select_for_update().get(pk=deal_id)
        rows = deal.tasks.filter(kind=funnels.SAMPLE_MISSING, state=Task.State.OPEN)
        if not missing:
            rows.update(state=Task.State.DONE, done_at=timezone.now(), done_by=_worker(actor))
            return
        if deal.result != Deal.Result.OPEN or rows.exists():
            return
        due = timezone.now() + timedelta(hours=funnels.SAMPLE_MISSING_HOURS)
        task = Task.objects.create(
            deal=deal, assignee=deal.owner, kind=funnels.SAMPLE_MISSING, due_at=due
        )
    record("deals.task_added", actor=actor, request=request, obj=deal,
           data={"task": task.pk, "by": "samples"})  # fmt: skip


def samples_answered(deal_id: int, *, waiting: int, actor) -> None:
    """Отзыв об образцах записан: его задача «получить отзыв» закрыта. waiting — сколько выданных
    заявок сделки ещё ждут отзыв: их задачи остаются. Раньше отзыв об одной закрывал все (D-309)."""
    rows = Task.objects.filter(
        deal_id=deal_id, kind=funnels.SAMPLE_FEEDBACK, state=Task.State.OPEN
    ).order_by("due_at", "pk")
    done = list(rows.values_list("pk", flat=True))
    done = done[: max(len(done) - waiting, 0)]
    Task.objects.filter(pk__in=done).update(
        state=Task.State.DONE, done_at=timezone.now(), done_by=_worker(actor)
    )


def _close(deal: Deal, result: str, by=None):
    if result == Deal.Result.WON:
        _stage_done(deal, by)
    now = timezone.now()
    deal.result, deal.closed_at, deal.due_at = result, now, None
    deal.tasks.filter(state=Task.State.OPEN).update(state=Task.State.CANCELLED, done_at=now)


def _not_claim(deal: Deal):
    """Претензию закрывает решение в разделе «Претензии», а не кнопка сделки."""
    if deal.funnel == funnels.CLAIM_FUNNEL:
        raise ApiProblem(409, "claim_deal")


def client_waits(user, deal: Deal) -> list[dict]:
    """Чего клиент ждёт: отказ в сделке спрашивает, ждёт ли он дальше (D-327)."""
    from apps.demand import service as demand

    if deal.result != Deal.Result.OPEN or deal.funnel == funnels.CLAIM_FUNNEL:
        return []
    return demand.waits_of(user, client_id=deal.client_id)


def close_lost(user, deal_id: int, reason: str, note: str = "", *, drop_waits: bool = False,
               request=None) -> Deal:  # fmt: skip
    """Отказ. Система требует причину из списка. Образцы, которые склад ещё не выдал, отменяются.
    drop_waits — клиент и товара больше не ждёт (D-327)."""
    from apps.demand import service as demand
    from apps.samples import service as samples

    if reason not in funnels.LOST_REASONS:
        raise ApiProblem(422, "bad_reason")
    note = " ".join(str(note or "").split())
    if len(note) > 255:
        raise ApiProblem(422, "too_long")
    with transaction.atomic():
        deal = get_deal(user, deal_id, lock=True)
        _open(deal)
        _not_claim(deal)
        deal.lost_reason, deal.lost_note = reason, note
        _close(deal, Deal.Result.LOST)
        deal.save()
        samples.deal_lost(deal.pk, actor=user, request=request)
        if drop_waits:
            demand.refused(user, at=deal.closed_at, request=request, client_id=deal.client_id)
    record("deals.lost", actor=user, request=request, obj=deal,
           data={"stage": deal.stage, "reason": reason})  # fmt: skip
    return deal


def can_return(deal: Deal) -> bool:
    """Отказ ещё можно снять: он свежий, и другой такой сделки у клиента нет — ни позже, ни
    открытой (после слияния карточек открытая бывает и старше)."""
    if deal.result != Deal.Result.LOST or deal.funnel == funnels.CLAIM_FUNNEL:
        return False
    if not deal.closed_at or deal.closed_at < timezone.now() - timedelta(days=CLOSED_DAYS):
        return False
    same = Deal.objects.filter(client_id=deal.client_id, funnel=deal.funnel)
    return not same.filter(Q(pk__gt=deal.pk) | Q(result=Deal.Result.OPEN)).exists()


def reopen_deal(user, deal_id: int, *, request=None) -> Deal:
    """Отказ нажали по ошибке или клиент передумал: сделка снова идёт с того же этапа (D-313).

    Возвращается и то, что снял отказ: задачи человека, заявки на образцы и лист ожидания.
    """
    from apps.demand import service as demand
    from apps.orders import service as orders
    from apps.samples import service as samples

    with transaction.atomic():
        deal = get_deal(user, deal_id, lock=True)
        if not can_return(deal):
            raise ApiProblem(409, "deal_stays_closed")
        since, sellers = deal.closed_at, {person.pk for person in people()}
        owner = cover(deal.owner)
        if owner is None or owner.pk not in sellers:
            owner = user if user.pk in sellers else None
        deal.owner, deal.result, deal.closed_at = owner, Deal.Result.OPEN, None
        deal.lost_reason, deal.lost_note = "", ""
        deal.tasks.filter(state=Task.State.CANCELLED, kind="", done_at=since).update(
            state=Task.State.OPEN, done_at=None, assignee=owner
        )
        _enter(deal, deal.stage, actor=user)
        deal.save()
        samples.deal_back(deal.pk, since, actor=user, request=request)
        demand.refusal_undone(user, at=since, request=request, client_id=deal.client_id)
    record("deals.reopened", actor=user, request=request, obj=deal, data={"stage": deal.stage})
    if deal.funnel == "new_client" and orders.clients_in_work().filter(client=deal.client).exists():
        _first_order(deal.client_id)  # заказ уже подтверждён: просить «Оформить» его нечего
        deal.refresh_from_db()
    return deal


def lost_list(user, funnel: str, scope: str = "mine", limit: int = LIST_LIMIT) -> dict:
    """Отказы воронки за 30 дней и их причины. Число «отказ 5» никуда не вело (T62, круг 94)."""
    if funnel not in funnels.FUNNELS:
        raise ApiProblem(422, "bad_funnel")
    since = timezone.now() - timedelta(days=CLOSED_DAYS)
    rows = _scope(user, scope).filter(funnel=funnel, result=Deal.Result.LOST, closed_at__gte=since)
    reasons = Counter(rows.values_list("lost_reason", flat=True))
    return {
        "total": rows.count(),
        "reasons": [{"code": code, "total": total} for code, total in reasons.most_common()],
        "deals": list(rows.select_related("client", "owner").order_by("-closed_at", "-pk")[:limit]),
    }


def before(user, deal: Deal) -> dict | None:
    """Прошлый отказ этого клиента в той же воронке: окно сделки говорит, на чём расстались.

    Когда и почему — знает каждый, кто ведёт клиента сейчас. Пояснение и менеджера прошлой сделки
    видит тот, кто видит саму сделку.
    """
    if deal.funnel == funnels.CLAIM_FUNNEL:
        return None
    rows = Deal.objects.filter(client_id=deal.client_id, funnel=deal.funnel, pk__lt=deal.pk)
    old = rows.filter(result=Deal.Result.LOST).select_related("owner").order_by("-pk").first()
    if old is None:
        return None
    seen = visible(user).filter(pk=old.pk).exists()
    return {"at": old.closed_at or old.stage_at, "reason": old.lost_reason,
            "note": old.lost_note if seen else "",
            "owner": old.owner if seen else None}  # fmt: skip


def close_won(user, deal_id: int, *, request=None) -> Deal:
    """Успех. Сделка закрывается только с последнего этапа воронки."""
    with transaction.atomic():
        deal = get_deal(user, deal_id, lock=True)
        _open(deal)
        _not_claim(deal)
        if deal.stage != funnels.stages(deal.funnel)[-1]:
            raise ApiProblem(422, "bad_stage")
        _close(deal, Deal.Result.WON, user)
        deal.save()
    record("deals.won", actor=user, request=request, obj=deal, data={"funnel": deal.funnel})
    return deal


def open_claim(client, *, owner, actor, request=None) -> Deal:
    """Сделка воронки «Рекламация» для новой претензии: этап «Принята», задача этапа."""
    deal = Deal(client=client, funnel=funnels.CLAIM_FUNNEL, owner=owner, created_by=actor)
    _enter_new(deal, actor)
    data = {"funnel": deal.funnel, "client": client.pk, "owner": owner.pk, "source": ""}
    record("deals.created", actor=actor, request=request, obj=deal, data=data)
    return deal


def claim_stage(deal_id: int, stage: str, *, actor, request=None) -> Deal:
    """Претензия прошла шаг: сделка на следующем этапе воронки «Рекламация»."""
    with transaction.atomic():
        deal = Deal.objects.select_for_update().get(pk=deal_id)
        _open(deal)
        before = deal.stage
        if _forward(deal, stage):
            _stage_done(deal, actor)
        _enter(deal, stage, actor=actor)
        deal.save(update_fields=["stage", "stage_at", "client_turn", "due_at", "updated_at"])
    record("deals.stage_changed", actor=actor, request=request, obj=deal,
           data={"from": before, "to": stage, "by": "claims"})  # fmt: skip
    return deal


def claim_closed(deal_id: int, *, actor, request=None) -> Deal:
    """Решение по претензии исполнено или претензия отклонена: сделка закрыта с успехом."""
    with transaction.atomic():
        deal = Deal.objects.select_for_update().get(pk=deal_id)
        _open(deal)
        _close(deal, Deal.Result.WON, actor)
        deal.save()
    record("deals.won", actor=actor, request=request, obj=deal, data={"funnel": deal.funnel})
    return deal


def _first_order(client_id: int) -> None:
    """Заказ клиента подтверждён: сделка «Новый клиент» стоит на «Первом заказе» без задачи.

    CRM просила «Ответить клиенту» и «Оформить первый заказ» у того, кто его оформил (T62, круг
    94). Дальше заказ ведут склад и бухгалтерия, а сделку закроет оплата (D-253)."""
    last = funnels.stages("new_client")[-1]
    with transaction.atomic():
        deal = _open_leads().filter(client_id=client_id).select_for_update().first()
        if deal is None:
            return
        before = deal.stage
        _stage_done(deal, deal.owner)
        deal.tasks.filter(state=Task.State.OPEN).exclude(kind="").update(
            state=Task.State.CANCELLED, done_at=timezone.now()
        )
        deal.stage, deal.client_turn, deal.due_at = last, False, None
        if before != last:
            deal.stage_at = timezone.now()
        deal.save(update_fields=["stage", "stage_at", "client_turn", "due_at", "updated_at"])
    if before != last:
        record("deals.stage_changed", obj=deal, data={"from": before, "to": last, "by": "order"})


def first_order_closed(client_id: int) -> Deal | None:
    """Заказ клиента отгружен и оплачен (воронка 2): сделка «Новый клиент» получает успех.

    Цель воронки — первый оплаченный заказ, поэтому этап сделки не важен (D-253). Клиент купил
    сразу, а сделка осталась «Новый лид» и требовала «Ответить клиенту» (T62, круг 73).
    """
    with transaction.atomic():
        deal = (
            Deal.objects.select_for_update()
            .filter(client_id=client_id, funnel="new_client", result=Deal.Result.OPEN)
            .first()
        )
        if deal is None:
            return None
        _close(deal, Deal.Result.WON)
        deal.save()
    record("deals.won", obj=deal, data={"funnel": deal.funnel, "by": "order"})
    return deal


def reassign(user, deal_id: int, owner_id: int, *, request=None) -> Deal:
    """Передача сделки другому сотруднику. Открытые задачи уходят вместе со сделкой."""
    owner = User.objects.filter(pk=owner_id, is_active=True, role__in=OWNER_ROLES).first()
    if owner is None:
        raise ApiProblem(422, "bad_owner")
    with transaction.atomic():
        deal = get_deal(user, deal_id, lock=True)
        _open(deal)
        before = deal.owner_id
        if before == owner.pk:
            return deal
        if owner.pk in away():
            raise ApiProblem(422, "owner_away")
        deal.owner = owner
        deal.save(update_fields=["owner", "updated_at"])
        deal.tasks.filter(state=Task.State.OPEN).update(assignee=owner)
    record("deals.reassigned", actor=user, request=request, obj=deal,
           data={"from": before, "to": owner.pk})  # fmt: skip
    return deal


def open_clients() -> dict:
    """Клиенты открытых сделок по работающему ответственному."""
    found: dict = {}
    rows = Deal.objects.filter(result=Deal.Result.OPEN, owner__is_active=True)
    for deal in rows.select_related("owner").order_by("owner_id"):
        found.setdefault(deal.owner, set()).add(deal.client_id)
    return found


def closed_chat(user, deal: Deal) -> str | None:
    """Номер, чью переписку с клиентом не видит ответственный за открытую сделку. Видит — None.
    Название номера — тому, кто видит все номера; остальным пустая строка."""
    from apps.channels import service as channels  # каналы зовут сделки: импорт при вызове

    if deal.owner is None or deal.result != Deal.Result.OPEN:
        return None
    title = channels.closed_chats(deal.owner, [deal.client_id]).get(deal.client_id)
    return title if title is None or has_action(user, "chat.all") else ""


def _parse_due(value) -> datetime:
    try:
        due = datetime.fromisoformat(str(value))
    except ValueError:
        raise ApiProblem(422, "bad_date") from None
    clock.real_day(due.date())
    due = timezone.make_aware(due) if timezone.is_naive(due) else due
    # Срок «вчера» — описка: в январе год часто остаётся прошлым, и дело сразу просрочено.
    today = clock.day_start()
    if not today <= due < today + timedelta(days=TASK_DAYS):
        raise ApiProblem(422, "bad_due")
    return due


def add_task(user, deal_id: int, title: str, due_at, *, request=None) -> Task:
    title = " ".join(str(title or "").split())
    if not title:
        raise ApiProblem(422, "title_required")
    if len(title) > 200:
        raise ApiProblem(422, "too_long")
    due = _parse_due(due_at)
    with transaction.atomic():
        deal = get_deal(user, deal_id, lock=True)
        _open(deal)
        task = Task.objects.create(deal=deal, assignee=deal.owner, title=title, due_at=due,
                                   created_by=user)  # fmt: skip
    record("deals.task_added", actor=user, request=request, obj=deal, data={"task": task.pk})
    return task


def _leads(person: User) -> bool:
    """Человек ведёт сделки сейчас: работает, и роль не сменили."""
    return person.is_active and person.role in OWNER_ROLES


def _doer(*people, to_head: bool = False):
    """Кому задача системы: первый из людей, кто ведёт сделки. Таких нет — РОП (T62).

    Отключённый и тот, кому сменили роль, задачу не увидят: она уходила им, и клиент ждал."""
    people = [cover(one) for one in people]
    working = next((one for one in people if one is not None and _leads(one)), None)
    if working is not None and not to_head:
        return working
    head = User.objects.filter(is_active=True, role=Role.SALES_HEAD).order_by("id").first()
    return head or working or next((one for one in people if one is not None), None)


def short_title(text: str) -> str:
    """Название задачи, которую ставит CRM. Длинный текст кончается многоточием на целом слове:
    менеджер видит, что это не всё (D-352)."""
    text = " ".join(text.split())
    if len(text) <= TASK_MAX:
        return text
    return text[:TASK_MAX].rsplit(" ", 1)[0][: TASK_MAX - 1].rstrip() + "…"


def agent_task(
    client_id: int | None, title: str, *, minutes: int = 30, to_head=False, fallback=None
) -> Task | None:
    """Задача от агента общения: он передал диалог человеку.

    Задача идёт сотруднику открытой сделки клиента. Его нет или он уже не работает —
    fallback (сотрудник номера), иначе РОП.
    to_head: задача РОП (жалоба).
    Клиента без карточки или без открытой сделки система не трогает: задачи нет.
    """
    deal = (
        Deal.objects.filter(client_id=client_id, result=Deal.Result.OPEN).order_by("-id").first()
        if client_id
        else None
    )
    if deal is None:
        return None
    assignee = _doer(deal.owner, fallback, to_head=to_head)
    task = Task.objects.create(deal=deal, assignee=assignee, title=short_title(title),
                               due_at=timezone.now() + timedelta(minutes=minutes))  # fmt: skip
    record("deals.task_added", obj=deal, data={"task": task.pk, "by": "agent"})
    return task


def settle_task(task_id: int, *, done: bool, actor=None) -> None:
    """Дело, ради которого стояла задача, закрыто в своём разделе: задача сделана или снята."""
    state = Task.State.DONE if done else Task.State.CANCELLED
    Task.objects.filter(pk=task_id, state=Task.State.OPEN).update(
        state=state, done_at=timezone.now(), done_by=_worker(actor) if done else None
    )


def unsettle_task(task_id: int) -> None:
    """Дело вернули: задача снова открыта. Сделку закрыли — задача ей не нужна."""
    Task.objects.filter(pk=task_id, deal__result=Deal.Result.OPEN).update(
        state=Task.State.OPEN, done_at=None, done_by=None
    )


def finish_task(user, task_id: int, *, request=None) -> Task:
    from apps.demand import service as demand  # спрос зовёт сделки: импорт при вызове

    with transaction.atomic():
        task = Task.objects.select_for_update().select_related("deal").filter(pk=task_id).first()
        if task is None or not visible(user).filter(pk=task.deal_id).exists():
            raise ApiProblem(404, "not_found")
        if task.state != Task.State.OPEN:
            raise ApiProblem(409, "task_closed")
        if task.kind and task.deal.funnel == "return":
            # Сигнал закрывает только результат: «Готово» прятало клиента, а почему он не
            # заказывает, не узнавал никто (D-262).
            raise ApiProblem(422, "outcome_required")
        if task.kind in (funnels.SAMPLE_FEEDBACK, funnels.SAMPLE_MISSING):
            # «Готово» закрывало задачу, а отзыва в заявке не было: она ждала его вечно (D-309).
            raise ApiProblem(422, "sample_required")
        task.state, task.done_at, task.done_by = Task.State.DONE, timezone.now(), user
        task.save(update_fields=["state", "done_at", "done_by"])
        demand.task_finished(task.pk, user)
    record("deals.task_done", actor=user, request=request, obj=task.deal, data={"task": task.pk})
    return task


def _done_now(task: Task) -> bool:
    """Задача сделана и ещё к месту: сделка открыта, а задача этапа — от нынешнего этапа."""
    here = task.kind in ("", task.deal.stage) and task.deal.result == Deal.Result.OPEN
    if not here or task.state != Task.State.DONE:
        return False
    # Сделка вернулась на этап или записала новый результат: у этапа уже есть своя открытая задача.
    twin = Task.objects.filter(deal_id=task.deal_id, kind=task.kind, state=Task.State.OPEN)
    return not task.kind or not twin.exists()


def can_reopen(user, task: Task) -> bool:
    """Свою отметку «Готово» человек снимает в течение часа (D-237)."""
    return _done_now(task) and can_undo(user, task.done_by_id, task.done_at)


def reopen_task(user, task_id: int, *, request=None) -> Task:
    """«Вернуть»: задача снова открыта, срок прежний."""
    from apps.demand import service as demand  # спрос зовёт сделки: импорт при вызове

    with transaction.atomic():
        task = Task.objects.select_for_update().filter(pk=task_id).first()
        if task is None or not visible(user).filter(pk=task.deal_id).exists():
            raise ApiProblem(404, "not_found")
        if not _done_now(task):
            raise ApiProblem(409, "undo_gone")
        need_undo(user, task.done_by_id, task.done_at)
        task.state, task.done_at, task.done_by = Task.State.OPEN, None, None
        task.save(update_fields=["state", "done_at", "done_by"])
        demand.task_reopened(task.pk, user)
    record("deals.task_reopened", actor=user, request=request, obj=task.deal,
           data={"task": task.pk})  # fmt: skip
    return task


# --- Чтение ---------------------------------------------------------------------


def _scope(user, scope: str):
    """«mine» — свои сделки. «all» — все сделки: нужно право видеть все."""
    if scope == "all":
        if not has_action(user, "deals.all"):
            raise ApiProblem(403, "forbidden")
        return Deal.objects.all()
    return Deal.objects.filter(owner=user)


def _with_task():
    """У сделки есть следующее дело. Претензию после приёма ведут другие роли: задачи у менеджера
    нет, но и забытой она не считается (D-257)."""
    task = Exists(Task.objects.filter(deal=OuterRef("pk"), state=Task.State.OPEN))
    others = Q(funnel=funnels.CLAIM_FUNNEL) & ~Q(stage=funnels.CLAIM_OWN)
    return ExpressionWrapper(task | others | _placed(), output_field=BooleanField())


def _placed() -> Q:
    """Первый заказ подтверждён: дальше его ведёт сам заказ, делать по сделке нечего (D-313)."""
    from apps.orders import service as orders  # заказы зовут сделки: импорт при вызове

    return Q(funnel="new_client", stage=funnels.stages("new_client")[-1],
             result=Deal.Result.OPEN, client_id__in=orders.clients_in_work())  # fmt: skip


def placed(deal: Deal) -> bool:
    return Deal.objects.filter(_placed(), pk=deal.pk).exists()


def _waits():
    """Компания написала первой, клиент ещё не ответил, и срок ожидания идёт: дело за клиентом."""
    task = Exists(Task.objects.filter(deal=OuterRef("pk"), state=Task.State.OPEN))
    # Срока нет — сравнение в SQL даёт «пусто», а не «нет»: сделка пропала бы из всех списков.
    timed = Q(due_at__isnull=False, due_at__gt=timezone.now())
    return ExpressionWrapper(Q(client_turn=True) & timed & ~task, output_field=BooleanField())


def _returned():
    """Клиент уже отказывался и вернулся: метка на карточке новой сделки."""
    lost = Deal.objects.filter(
        client=OuterRef("client"), funnel="new_client", result=Deal.Result.LOST
    )
    return ExpressionWrapper(Q(funnel="new_client") & Exists(lost), output_field=BooleanField())


def waits(deal: Deal) -> bool:
    return Deal.objects.annotate(waits=_waits()).filter(pk=deal.pk, waits=True).exists()


def led_by(user, prefix: str = "") -> Q:
    """Сделки, по которым с клиентом говорит этот сотрудник: свои. Тому, кто видит все сделки, —
    ещё и те, чей менеджер ушёл или сменил роль: иначе с клиентом не говорит никто."""
    mine = Q(**{f"{prefix}owner": user})
    if has_action(user, "deals.all"):
        working = User.objects.filter(is_active=True, role__in=OWNER_ROLES)
        mine |= ~Q(**{f"{prefix}owner__in": working})  # сделка без менеджера сюда тоже входит
    return mine


def claim_ids(deals) -> dict[int, int]:
    """Претензии этих сделок: задача и сделка воронки «Рекламация» открывают саму претензию."""
    from apps.claims import service as claims  # претензии зовут сделки: импорт при вызове

    ids = {deal.pk for deal in deals if deal.funnel == funnels.CLAIM_FUNNEL}
    return claims.of_deals(ids) if ids else {}


def _wait_terms(user):
    """Сделки ждут условий клиента. Их видит тот, кто утверждает условия, — у чужих сделок тоже:
    менеджер дальше не идёт, а РОП об этом не узнавал (T62, круг 73)."""
    from apps.orders import service as orders  # заказы зовут сделки: импорт при вызове

    if not has_action(user, "deals.approve"):
        return Deal.objects.none()
    rows = visible(user).filter(_at_terms(), result=Deal.Result.OPEN)
    return rows.exclude(client_id__in=orders.clients_with_terms())


def _free():
    """Сделки без менеджера: сначала те, кому ещё не ответили, потом новые."""
    rows = Deal.objects.filter(result=Deal.Result.OPEN, owner=None)
    return (
        rows.select_related("client", "owner")
        .annotate(waits=_waits(), back=_returned())
        .order_by(
            Case(When(funnel="new_client", stage="new", waits=False, then=0), default=1), "-id"
        )
    )


def my_day(user, scope: str = "mine", limit: int = LIST_LIMIT) -> dict:
    """Списки дня: сделки, которые ждут условий РОП, просроченные задачи, задачи на сегодня,
    новые лиды, сделки без менеджера, сделки без задачи.

    Без менеджера — тому, кто видит все сделки: лид номера с правилом «назначает руководитель»
    стоял только под «Все», и новому клиенту не отвечал никто (T62, круг 74).

    totals — сколько в каждом списке всего: список короче, а число раздела полное (T62)."""
    deals = _scope(user, scope).filter(result=Deal.Result.OPEN)
    tasks = (
        Task.objects.filter(state=Task.State.OPEN, deal__in=deals)
        .exclude(deal__owner=None, assignee=None)  # их сделка уже стоит в «Без менеджера»
        .select_related("deal__client", "assignee")
        .order_by("due_at", "id")
    )
    now = timezone.now()
    end = clock.day_end()
    first = {name: order[0][0] for name, order in funnels.FUNNELS.items()}
    leads = deals.filter(funnel="new_client", stage=first["new_client"])
    leads = leads.annotate(waits=_waits()).filter(waits=False).values("pk")
    idle = deals.annotate(has_task=_with_task(), waits=_waits())
    idle = idle.filter(has_task=False, waits=False)
    rows = deals.select_related("client", "owner").annotate(back=_returned())
    boss = has_action(user, "deals.all")
    lists = {
        "free": _free() if boss else deals.none(),
        "terms": _wait_terms(user).select_related("client", "owner").order_by("stage_at", "id"),
        "overdue": tasks.filter(due_at__lt=now),
        "today": tasks.filter(due_at__gte=now, due_at__lt=end),
        "leads": rows.filter(pk__in=leads).exclude(owner=None).order_by("stage_at", "id"),
        "idle": rows.filter(pk__in=idle.values("pk"))
        .exclude(owner=None)
        .order_by("stage_at", "id"),
    }
    return {
        **{name: list(query[:limit]) for name, query in lists.items()},
        "later": tasks.filter(due_at__gte=end).count(),
        "open": deals.count(),
        "totals": {name: query.count() for name, query in lists.items()},
    }


def load() -> list[dict]:
    """Нагрузка отдела: у каждого менеджера и руководителя группы открытые сделки,
    просроченные задачи и задачи на сегодня. Для экрана руководителя.

    В списке и тот, у кого остались открытые сделки или задачи, хотя его отключили или
    сменили роль: его работу руководитель передаёт другому (S48).
    """
    now = timezone.now()
    end = clock.day_end()
    tasks = Task.objects.filter(state=Task.State.OPEN, deal__result=Deal.Result.OPEN)
    holders = Q(pk__in=Deal.objects.filter(result=Deal.Result.OPEN).values("owner_id")) | Q(
        pk__in=tasks.values("assignee_id")
    )
    people = User.objects.filter(
        Q(is_active=True, role__in=(Role.MANAGER, Role.TEAM_LEAD)) | holders
    ).distinct()
    out = []
    for person in people.order_by("first_name", "email"):
        mine = tasks.filter(assignee=person)
        out.append({
            "user_id": person.pk,
            "name": person.get_full_name() or person.email,
            "active": _leads(person),
            "open": Deal.objects.filter(owner=person, result=Deal.Result.OPEN).count(),
            "overdue": mine.filter(due_at__lt=now).count(),
            "today": mine.filter(due_at__gte=now, due_at__lt=end).count(),
        })  # fmt: skip
    # Отключённый без сделок, но с заказами и образцами: работа стояла, и её не видел никто.
    gone = User.objects.exclude(is_active=True, role__in=OWNER_ROLES)
    for person in gone.exclude(pk__in=[row["user_id"] for row in out]).order_by(
        "first_name", "email"
    ):
        if any(_rest(person.pk).values()):
            out.append({"user_id": person.pk, "name": person.get_full_name() or person.email,
                        "active": False, "open": 0, "overdue": 0, "today": 0})  # fmt: skip
    left = away()
    for row in out:
        row["away"] = row["active"] and row["user_id"] in left
        row["rest"] = 0 if row["active"] else sum(_rest(row["user_id"]).values())
    # Сделки без менеджера — первой строкой: их передают так же, как работу сотрудника.
    deals, mine, _ = _work(NOBODY)
    if free := deals.count():
        out.insert(0, {
            "user_id": NOBODY, "name": "", "active": True, "open": free, "rest": 0, "away": False,
            "overdue": mine.filter(due_at__lt=now).count(),
            "today": mine.filter(due_at__gte=now, due_at__lt=end).count(),
        })  # fmt: skip
    return out


# Вместо сотрудника: сделки, у которых менеджера нет.
NOBODY = 0


def _work(owner_id: int):
    deals = Deal.objects.filter(owner_id=owner_id or None, result=Deal.Result.OPEN)
    tasks = Task.objects.filter(state=Task.State.OPEN, deal__result=Deal.Result.OPEN)
    if owner_id == NOBODY:
        # Ритм без менеджера — покупатели 1С: их раздаёт сверка, а не эта передача.
        return deals, tasks.filter(deal__in=deals), Rhythm.objects.none()
    tasks = tasks.filter(Q(assignee_id=owner_id) | Q(deal__in=deals))
    return deals, tasks, Rhythm.objects.filter(owner_id=owner_id)


def _rest(owner_id: int) -> dict[str, int]:
    """Работа, кроме сделок и задач: ритм клиентов, заказы, лист ожидания, образцы."""
    # Эти модули зовут сделки: импорт при вызове.
    from apps.demand import service as demand
    from apps.orders import service as orders
    from apps.samples import service as samples

    if owner_id == NOBODY:
        return {"rhythm": 0, "orders": 0, "waiting": 0, "samples": 0}
    return {
        "rhythm": Rhythm.objects.filter(owner_id=owner_id).count(),
        "orders": orders.open_of(owner_id).count(),
        "waiting": demand.open_of(owner_id).count(),
        "samples": samples.open_of(owner_id).count(),
    }


def work_of(user, owner_id: int) -> dict:
    """Что уйдёт при передаче работы сотрудника: сделки, задачи, ритм клиентов, заказы, лист
    ожидания и образцы. people — кому отдать: сколько сделок у каждого и кто сам в отпуске.

    У раздачи closed — сколько из этих клиентов человек не увидит в чате: РОП узнавал об этом
    после раздачи."""
    from apps.channels import service as channels  # каналы зовут сделки: импорт при вызове

    if not has_action(user, "deals.all"):
        raise ApiProblem(403, "forbidden")
    source = User.objects.filter(pk=owner_id).first()
    if source is None and owner_id != NOBODY:
        raise ApiProblem(404, "not_found")
    deals, tasks, _ = _work(owner_id)
    gone = away()
    buyers = set() if source else set(deals.values_list("client_id", flat=True))
    held = dict(
        Deal.objects.filter(result=Deal.Result.OPEN).exclude(owner=None)
        .values_list("owner_id").annotate(total=Count("id"))
    )  # fmt: skip
    return {
        "user_id": source.pk if source else NOBODY,
        "name": (source.get_full_name() or source.email) if source else "",
        "active": source is None or _leads(source),
        "deals": deals.count(),
        "tasks": tasks.count(),
        **_rest(owner_id),
        "people": [
            {"id": person.pk, "name": person.get_full_name() or person.email,
             "deals": held.get(person.pk, 0), "away": person.pk in gone,
             "closed": len(channels.closed_chats(person, buyers)) if buyers else 0}
            for person in people() if person.pk != owner_id
        ],
    }  # fmt: skip


def _takers(to_ids) -> list:
    """Кому можно отдать работу: продавцы, которые сами не в отпуске. В том же порядке."""
    found = {person.pk: person for person in people()}
    if not to_ids or any(pk not in found for pk in to_ids):
        raise ApiProblem(422, "bad_owner")
    gone = away()
    if any(pk in gone for pk in to_ids):
        raise ApiProblem(422, "owner_away")
    return [found[pk] for pk in dict.fromkeys(to_ids)]


def _buyers(owner_id: int) -> list[int]:
    """Клиенты, которых человек ведёт: у них есть его сделка, ритм или другая открытая работа."""
    from apps.demand import service as demand
    from apps.orders import service as orders
    from apps.samples import service as samples

    deals, _, rhythms = _work(owner_id)
    rows = [deals, rhythms, *(module.open_of(owner_id) for module in (orders, demand, samples))]
    found = {pk for part in rows for pk in part.values_list("client_id", flat=True)}
    return sorted(found - {None})


def _give(user, source, target, deal_ids: list[int], tasks, *, request, **extra) -> Handover:
    """Сделки и задачи — новому сотруднику. Запись помнит, что ушло и чьим было."""
    row = Handover.objects.create(
        source=source, target=target, made_by=user, made_at=timezone.now(),
        items={"deals": deal_ids, "tasks": [list(one) for one in tasks]}, **extra
    )  # fmt: skip
    Task.objects.filter(pk__in=[pk for pk, _ in tasks]).update(assignee=target)
    Deal.objects.filter(pk__in=deal_ids).update(owner=target)
    # История каждой сделки показывает передачу, как при передаче 1 сделки.
    for deal in Deal.objects.filter(pk__in=deal_ids):
        record("deals.reassigned", actor=user, request=request, obj=deal,
               data={"from": source.pk if source else None, "to": target.pk})  # fmt: skip
    return row


def transfer_work(
    user, owner_id: int, to_id: int, *, on_leave=False, until: date | None = None, request=None
) -> dict:
    """Передача работы сотрудника другому: открытые сделки с задачами, клиенты по ритму
    (сделка «Возврат клиента» пойдёт новому сотруднику), открытые заказы (S48), лист ожидания
    и образцы: их видит только свой сотрудник, и после ухода их не видел никто (T62, круг 60).

    on_leave — на время, until — последний день отсутствия (D-302)."""
    # Эти модули зовут сделки: импорт при вызове.
    from apps.channels import service as channels
    from apps.demand import service as demand
    from apps.orders import service as orders
    from apps.samples import service as samples

    if not has_action(user, "deals.all"):
        raise ApiProblem(403, "forbidden")
    source = User.objects.filter(pk=owner_id).first()
    if source is None and owner_id != NOBODY:
        raise ApiProblem(422, "bad_owner")
    # В отпуск уходит тот, кто работает: отключённому возвращать нечего.
    if on_leave and (source is None or not _leads(source)):
        raise ApiProblem(422, "leave_nobody")
    if until is not None and (not on_leave or until < timezone.localdate()):
        raise ApiProblem(422, "bad_date")
    (target,) = _takers([to_id])
    if target.pk == owner_id:
        raise ApiProblem(422, "same_owner")
    with transaction.atomic():
        deals, tasks, rhythms = _work(owner_id)
        ours = _buyers(owner_id) if on_leave else []
        locked = list(deals.select_for_update().values_list("pk", flat=True))
        row = _give(user, source, target, locked, list(tasks.values_list("pk", "assignee_id")),
                    request=request, away=on_leave, until=until)  # fmt: skip
        row.items |= {
            "rhythm": list(rhythms.values_list("pk", flat=True)),
            "orders": orders.transfer_open(owner_id, target.pk),
            "waiting": demand.transfer_open(owner_id, target.pk),
            "samples": samples.transfer_open(owner_id, target.pk),
        }
        moved = {kind: len(rows) for kind, rows in row.items.items()}
        if on_leave:  # новая работа этих клиентов вернётся вместе с ними
            row.items["clients"] = ours
        row.save(update_fields=["items"])
        rhythms.update(owner=target, handed_at=timezone.now())
    leave = {"away": True, "until": until.isoformat() if until else ""} if on_leave else {}
    record("deals.transferred", actor=user, request=request,
           data={"from": owner_id or None, "to": target.pk, **moved, **leave})  # fmt: skip
    buyers = Deal.objects.filter(pk__in=locked).values_list("client_id", flat=True)
    # Ничего не ушло — возвращать нечего. Отпуск действует и без работы: лиды идут замещающему.
    if not on_leave and not any(moved.values()):
        row.delete()
    return {**moved, "closed": len(channels.closed_chats(target, set(buyers))),
            "handover": row.pk}  # fmt: skip


def hand_client(user, client_id: int, to_id: int, *, request=None) -> dict:
    """Клиент — другому менеджеру (T63, D-373): имя в карточке, открытые сделки с задачами, ритм,
    заказы, лист ожидания и образцы. Чужого клиента отдаёт РОП, своего — сам менеджер; работу
    коллег с этим клиентом менеджер не трогает.

    Менять только имя мало: сделку и заказ видит их сотрудник, и новый менеджер их не нашёл бы."""
    # Эти модули зовут сделки: импорт при вызове.
    from apps.channels import service as channels
    from apps.demand import service as demand
    from apps.orders import service as orders
    from apps.samples import service as samples

    head = has_action(user, "clients.manager")
    with transaction.atomic():
        client = clients.lock_client(client_id)
        if not head and not clients.led_by(client, user):
            raise ApiProblem(403, "not_your_client")
        (target,) = _takers([to_id])
        if clients.led_by(client, target):
            raise ApiProblem(422, "same_owner")
        mark = clients.set_manager(client, accounts.person_name(target), actor=user)
        deals = Deal.objects.filter(client_id=client_id, result=Deal.Result.OPEN)
        rhythms = Rhythm.objects.filter(client_id=client_id)
        if not head:
            deals, rhythms = deals.filter(owner=user), rhythms.filter(owner=user)
        moving = deals.exclude(owner=target) | deals.filter(owner=None)
        before = dict(moving.select_for_update().values_list("pk", "owner_id"))
        tasks = Task.objects.filter(state=Task.State.OPEN, deal_id__in=before)
        moved = {
            "deals": len(before),
            "tasks": tasks.exclude(assignee=target).update(assignee=target),
            "rhythm": rhythms.exclude(owner=target).update(owner=target, handed_at=timezone.now()),
        }
        Deal.objects.filter(pk__in=before).update(owner=target)
        holders = accounts.staff_ids() - {target.pk} if head else {user.pk}
        ours = Q(client_id=client_id)
        for kind, module in (("orders", orders), ("waiting", demand), ("samples", samples)):
            moved[kind] = sum(len(module.transfer_open(one, target.pk, ours)) for one in holders)
        for deal in Deal.objects.filter(pk__in=before):
            record("deals.reassigned", actor=user, request=request, obj=deal,
                   data={"from": before[deal.pk], "to": target.pk})  # fmt: skip
        record("clients.handed", actor=user, request=request, obj=client,
               data={"to": target.pk, **moved, **mark})  # fmt: skip
    return {**moved, "to": accounts.person_name(target),
            "closed": len(channels.closed_chats(target, {client_id}))}  # fmt: skip


def spread(user, to_ids: list[int], *, request=None) -> dict:
    """Сделки без менеджера — нескольким людям поровну (D-303).

    88 лидов раздавали по 1 или отдавали все 1 человеку. Сделки 1 клиента идут вместе. Клиента,
    с которым уже работает 1 из выбранных, получает он. При равном числе первым идёт тот, кто
    видит переписку с клиентом. Порядок — как на экране дня: кому не ответили, раздают первыми,
    и таких клиентов у всех тоже поровну."""
    from apps.channels import service as channels  # каналы зовут сделки: импорт при вызове

    if not has_action(user, "deals.all"):
        raise ApiProblem(403, "forbidden")
    targets = _takers(to_ids)
    with transaction.atomic():
        free = list(_free().select_for_update(of=("self",)))
        buyers = {deal.client_id for deal in free}
        known = dict(
            Deal.objects.filter(result=Deal.Result.OPEN, owner__in=targets, client_id__in=buyers)
            .values_list("client_id", "owner_id")
        )  # fmt: skip
        closed = {one.pk: channels.closed_chats(one, buyers) for one in targets}
        given = {one.pk: 0 for one in targets}
        parts: dict[int, list[int]] = {one.pk: [] for one in targets}
        for deal in free:
            who = known.get(deal.client_id)
            if who is None:
                who = min(given, key=lambda pk: (given[pk], deal.client_id in closed[pk]))
                known[deal.client_id] = who
            given[who] += 1
            parts[who].append(deal.pk)
        rows = []
        for one in targets:
            if ids := parts[one.pk]:
                tasks = Task.objects.filter(state=Task.State.OPEN, deal_id__in=ids)
                tasks = list(tasks.values_list("pk", "assignee_id"))
                rows.append(_give(user, None, one, ids, tasks, request=request))
    for row in rows:
        record("deals.transferred", actor=user, request=request,
               data={"from": None, "to": row.target_id, "deals": len(row.items["deals"]),
                     "tasks": len(row.items["tasks"])})  # fmt: skip
    mine = {row.target_id: {deal.client_id for deal in free if deal.pk in set(row.items["deals"])}
            for row in rows}  # fmt: skip
    return {
        "people": [
            {"id": row.target_id, "name": row.target.get_full_name() or row.target.email,
             "deals": len(row.items["deals"]),
             "closed": len(mine[row.target_id] & set(closed[row.target_id]))}
            for row in rows
        ],
        "handovers": [row.pk for row in rows],
    }  # fmt: skip


def _holders(row: Handover) -> set[int]:
    """Кто ведёт эту работу сейчас: замещающий и те, кому её потом передали целиком. Он сам ушёл
    в отпуск или уволился — работа уехала дальше, а вернуть её надо первому."""
    found, queue = set(), [row.target_id]
    later = Handover.objects.filter(returned_at=None, made_at__gte=row.made_at).exclude(pk=row.pk)
    while queue:
        one = queue.pop()
        if one not in found:
            found.add(one)
            queue += later.filter(source_id=one).values_list("target_id", flat=True)
    return found


def give_back(user, handover_id: int, *, request=None) -> dict:
    """«Вернуть работу» (D-302): записи, которые ушли этой передачей, идут назад.

    Возвращается только то, что открыто и стоит у замещающего: сделку, которую РОП потом отдал
    третьему, возврат не трогает. Своя работа замещающего остаётся у него. После отпуска идут
    назад и новые сделки, заказы, ожидания и образцы этих клиентов: клиент спрашивает о заказе
    своего менеджера, а чужой заказ ему не открыть."""
    from apps.demand import service as demand
    from apps.orders import service as orders
    from apps.samples import service as samples

    if not has_action(user, "deals.all"):
        raise ApiProblem(403, "forbidden")
    with transaction.atomic():
        row = Handover.objects.select_for_update().filter(pk=handover_id).first()
        if row is None:
            raise ApiProblem(404, "not_found")
        if row.returned_at is not None:
            raise ApiProblem(409, "handover_closed")
        if not row.away:
            need_undo(user, row.made_by_id, row.made_at)
        elif not _leads(row.source):
            raise ApiProblem(422, "bad_owner")
        holders, items, to_id = _holders(row), row.items, row.source_id
        fresh = Q(client_id__in=items.get("clients", []), created_at__gt=row.made_at)
        deals = Deal.objects.filter(
            Q(pk__in=items["deals"]) | fresh, result=Deal.Result.OPEN, owner_id__in=holders
        )
        deal_ids = list(deals.select_for_update().values_list("pk", flat=True))
        before = {pk: who for pk, who in items["tasks"]}
        tasks = Task.objects.filter(
            Q(pk__in=before) | Q(deal_id__in=deal_ids),
            state=Task.State.OPEN, deal__result=Deal.Result.OPEN, assignee_id__in=holders,
        )  # fmt: skip
        count = 0
        for task in tasks:
            who = before.get(task.pk, to_id)
            if who != task.assignee_id:
                count += Task.objects.filter(pk=task.pk).update(assignee_id=who)
        Deal.objects.filter(pk__in=deal_ids).update(owner_id=to_id)
        rhythms = Rhythm.objects.filter(pk__in=items.get("rhythm", []), owner_id__in=holders)
        back = {
            "deals": len(deal_ids),
            "tasks": count,
            "rhythm": rhythms.update(owner_id=to_id, handed_at=timezone.now()),
        }
        for kind, module in (("orders", orders), ("waiting", demand), ("samples", samples)):
            ours = Q(pk__in=items.get(kind, [])) | fresh
            back[kind] = sum(len(module.transfer_open(one, to_id, ours)) for one in holders)
        row.returned_by, row.returned_at = user, timezone.now()
        row.save(update_fields=["returned_by", "returned_at"])
    pair = {"from": row.target_id, "to": to_id}
    for deal in Deal.objects.filter(pk__in=deal_ids):
        record("deals.reassigned", actor=user, request=request, obj=deal, data=pair)
    record("deals.returned", actor=user, request=request, data={**pair, **back})
    return back


def handovers(user) -> list[dict]:
    """Работа, переданная на время: руководителю — вся, сотруднику — своя и та, что он ведёт.

    Отключённый не вернётся: его работа остаётся у того, кто её ведёт, и строки нет."""
    rows = Handover.objects.filter(
        away=True, returned_at=None, source__is_active=True, source__role__in=OWNER_ROLES
    ).select_related("source", "target")
    if not has_action(user, "deals.all"):
        rows = rows.filter(Q(source=user) | Q(target=user))
    today = timezone.localdate()
    return [
        {"id": row.pk, "source": row.source.get_full_name() or row.source.email,
         "target": row.target.get_full_name() or row.target.email,
         "role": {row.source_id: "source", row.target_id: "target"}.get(user.pk, ""),
         "since": row.made_at, "until": row.until,
         "over": row.until is not None and row.until < today}
        for row in rows.order_by(F("until").asc(nulls_last=True), "id")
    ]  # fmt: skip


def board(user, funnel: str, scope: str = "mine", limit: int = LIST_LIMIT) -> dict:
    """Воронка: открытые сделки по этапам, итог за 30 дней и число сделок в каждой воронке."""
    if funnel not in funnels.FUNNELS:
        raise ApiProblem(422, "bad_funnel")
    seen = _scope(user, scope)
    base = seen.filter(funnel=funnel)
    live = base.filter(result=Deal.Result.OPEN).select_related("client", "owner")
    counts = dict(live.values_list("stage").annotate(total=Count("id")))
    since = timezone.now() - timedelta(days=CLOSED_DAYS)
    closed = base.filter(closed_at__gte=since)
    return {
        "stages": [
            {
                "code": code,
                "total": counts.get(code, 0),
                "deals": list(
                    live.filter(stage=code)
                    .annotate(has_task=_with_task(), waits=_waits(), back=_returned())
                    .order_by("due_at", "stage_at", "id")[:limit]
                ),
            }
            for code in funnels.stages(funnel)
        ],
        "funnels": dict(
            seen.filter(result=Deal.Result.OPEN).values_list("funnel").annotate(total=Count("id"))
        ),
        "won": closed.filter(result=Deal.Result.WON).count(),
        "lost": closed.filter(result=Deal.Result.LOST).count(),
    }


def funnel_summary(funnel: str = "new_client") -> dict:
    """Воронка отдела для экрана РОП (S49): открытые сделки по этапам, из них просрочены
    по сроку этапа, и итог за 30 дней."""
    now = timezone.now()
    base = Deal.objects.filter(funnel=funnel)
    live = base.filter(result=Deal.Result.OPEN)
    totals = dict(live.values_list("stage").annotate(total=Count("id")))
    late = dict(live.filter(due_at__lt=now).values_list("stage").annotate(total=Count("id")))
    closed = base.filter(closed_at__gte=now - timedelta(days=CLOSED_DAYS))
    return {
        "funnel": funnel,
        "stages": [
            {"code": code, "total": totals.get(code, 0), "late": late.get(code, 0)}
            for code in funnels.stages(funnel)
        ],  # fmt: skip
        "won": closed.filter(result=Deal.Result.WON).count(),
        "lost": closed.filter(result=Deal.Result.LOST).count(),
    }


def client_deals(user, client_id: int) -> list[Deal]:
    clients.get_client(client_id)
    return list(visible(user).filter(client_id=client_id).order_by("-id")[:LIST_LIMIT])


def _open_leads():
    """Открытые сделки воронки «Новый клиент». Клиент такой сделки — лид (S70)."""
    return Deal.objects.filter(funnel="new_client", result=Deal.Result.OPEN)


def lead_client_ids():
    """Клиенты-лиды: подзапрос id для фильтра списков клиентов и диалогов (S70)."""
    return _open_leads().filter(client_id__isnull=False).values("client_id")


def lead_ids(client_ids) -> set[int]:
    """Какие из клиентов — лиды. Строка списка ставит метку «Лид»."""
    return set(
        lead_client_ids().filter(client_id__in=list(client_ids)).values_list("client_id", flat=True)
    )


def lead_facts(client_id: int | None) -> dict:
    """Этап и поля квалификации открытой сделки клиента в воронке «Новый клиент». Для агента."""
    deal = _open_leads().filter(client_id=client_id).first() if client_id else None
    return {"stage": deal.stage, **facts_of(deal)} if deal else {}


def timeline(deal: Deal) -> list:
    return history(deal)


def told_in(deal: Deal, rows) -> tuple[dict, dict]:
    """Люди и задачи, которых называют записи истории: {номер: сотрудник}, {номер: задача}.

    «to» у передачи — номер сотрудника, у нового этапа — код этапа."""
    ids = {row.data.get("to") for row in rows if row.action == "deals.reassigned"} - {None}
    numbers = {row.data.get("task") for row in rows} - {None}
    tasks = deal.tasks.filter(pk__in=numbers).values("pk", "title", "kind")
    return (
        User.objects.in_bulk(ids),
        {task["pk"]: {"title": task["title"], "kind": task["kind"]} for task in tasks},
    )


def tasks_of(deal: Deal) -> list[Task]:
    """Открытые задачи сделки и 5 последних закрытых."""
    rows = deal.tasks.select_related("assignee")
    closed = rows.exclude(state=Task.State.OPEN).order_by("-done_at", "-id")[:5]
    return [*rows.filter(state=Task.State.OPEN), *closed]


# ---------- Настройки воронок без программиста (S24, D-073) ----------

MAX_STAGE_MINUTES = 90 * funnels.DAY
# Пределы параметров ритма: (наименьшее, наибольшее).
RHYTHM_LIMITS = {
    "min_days": (1, 60),
    "max_days": (7, 365),
    "new_days": (7, 180),
    "lost_days": (30, 730),
    "window": (3, 12),
    "drop_percent": (10, 90),
}
FACTOR_LIMITS = (Decimal("1.0"), Decimal("3.0"))


def _stage_key(funnel: str, stage: str) -> str:
    return f"stage:{funnel}:{stage}"


def _stored() -> dict:
    return {row.key: row.value for row in Setting.objects.all()}


def stage_table() -> dict[tuple[str, str], int | None]:
    """Сроки всех этапов за 1 запрос: настройка РОП или стартовое значение."""
    stored = _stored()
    return {
        (funnel, stage): stored.get(_stage_key(funnel, stage), default)
        if _stage_key(funnel, stage) in stored
        else default
        for funnel, order in funnels.FUNNELS.items()
        for stage, default in order
    }


def stage_minutes(funnel: str, stage: str) -> int | None:
    """Срок этапа: настройка РОП или стартовое значение из документа. None — без срока."""
    row = Setting.objects.filter(key=_stage_key(funnel, stage)).first()
    return row.value if row is not None else funnels.minutes(funnel, stage)


def rhythm_config() -> dict:
    stored = _stored()
    return {name: stored.get(f"rhythm:{name}", value) for name, value in funnels.RHYTHM.items()}


def settings_view(user) -> dict:
    table = stage_table()
    return {
        "stages": [
            {
                "funnel": funnel,
                "stage": stage,
                "default": default,
                "minutes": table[(funnel, stage)],
            }
            for funnel, order in funnels.FUNNELS.items()
            for stage, default in order
        ],
        "rhythm": rhythm_config(),
        "rhythm_default": dict(funnels.RHYTHM),
        "limits": {**RHYTHM_LIMITS, "factor": FACTOR_LIMITS},
        "can_edit": has_action(user, "deals.settings"),
    }


def _clean_minutes(value) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MAX_STAGE_MINUTES:
        raise ApiProblem(422, "bad_setting")
    return value


def _clean_rhythm(data: dict) -> dict:
    clean = dict(rhythm_config())
    for name, value in data.items():
        if name == "factor":
            try:
                factor = Decimal(str(value).replace(",", "."))
            except InvalidOperation:
                raise ApiProblem(422, "bad_setting") from None
            low, high = FACTOR_LIMITS
            if (
                not factor.is_finite()
                or not low <= factor <= high
                or factor != factor.quantize(Decimal("0.1"), ROUND_HALF_UP)
            ):
                raise ApiProblem(422, "bad_setting")
            clean[name] = str(factor.quantize(Decimal("0.1"), ROUND_HALF_UP))
        elif name in RHYTHM_LIMITS:
            low, high = RHYTHM_LIMITS[name]
            if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
                raise ApiProblem(422, "bad_setting")
            clean[name] = value
        else:
            raise ApiProblem(422, "bad_setting")
    if clean["min_days"] > clean["max_days"]:
        raise ApiProblem(422, "bad_setting")
    # «Потерян» раньше порога риска: сигнала «под риском» не будет, и вернуть клиента некому (T62).
    if clean["lost_days"] <= max(clean["max_days"], clean["new_days"]):
        raise ApiProblem(422, "bad_setting")
    return clean


def set_settings(user, data: dict, *, request=None) -> dict:
    """РОП меняет сроки этапов и параметры ритма. Значение по умолчанию — строка удаляется."""
    wanted: dict[str, object] = {}
    for item in data.get("stages") or []:
        funnel, stage = item.get("funnel"), item.get("stage")
        if funnel not in funnels.FUNNELS or stage not in funnels.stages(funnel):
            raise ApiProblem(422, "bad_setting")
        wanted[_stage_key(funnel, stage)] = (_clean_minutes(item.get("minutes")),
                                             funnels.minutes(funnel, stage))  # fmt: skip
    if data.get("rhythm"):
        for name, value in _clean_rhythm(data["rhythm"]).items():
            wanted[f"rhythm:{name}"] = (value, funnels.RHYTHM[name])
    changed = {}
    with transaction.atomic():
        stored = {row.key: row for row in Setting.objects.select_for_update()}
        for key, (value, default) in wanted.items():
            row = stored.get(key)
            before = row.value if row is not None else default
            if before == value:
                continue
            changed[key] = {"before": before, "after": value}
            if value == default:
                Setting.objects.filter(key=key).delete()
            else:
                values = {"value": value, "updated_by": user}
                Setting.objects.update_or_create(key=key, defaults=values)
    if changed:
        record("deals.settings_changed", actor=user, request=request, data=changed)
    if any(key.startswith("rhythm:") for key in changed):
        # Плановый пересчёт идёт раз в 6 часов: РОП менял порог, а «Под риском» молчал до вечера.
        jobs.enqueue(RHYTHM_JOB, {}, key=f"{RHYTHM_JOB}:now")
    return settings_view(user)


# ---------- Ритм клиента и воронка «Возврат клиента» (S24, D-073) ----------

RHYTHM_JOB = "deals.rhythm"
SIGNAL_STATUSES = ("risk", "high", "sleeping")


def join_clients(source_id: int, target_id: int) -> None:
    """Слияние карточек: ритм есть у обеих — остаётся 1. Его пересчитает refresh_rhythm."""
    if Rhythm.objects.filter(client_id=target_id).exists():
        Rhythm.objects.filter(client_id=source_id).delete()


def refresh_rhythm(client_id: int, *, today: date | None = None) -> Rhythm | None:
    """Ритм клиента по истории отгрузок. Нарушение ритма или сигнал — сделка «Возврат клиента».

    Обмен с 1С стоит — дни без покупки считаются по день его остановки: клиент мог купить, а CRM
    звала менеджера выяснять, почему он ушёл (T62)."""
    from apps.onec import service as onec  # 1С зовёт клиентов, а они — сделки
    from apps.orders import service as orders  # заказы зовут сделки: импорт при вызове

    history = orders.purchases(client_id)
    data = rhythm.compute(
        [rhythm.Purchase(item["day"], item["total"], item["groups"]) for item in history],
        today or onec.known_day(),
        rhythm_config(),
    )
    if data is None:
        Rhythm.objects.filter(client_id=client_id).delete()
        return None
    latest = max(history, key=lambda item: item["day"])
    owner, handed = latest["owner_id"], handed_clients({client_id}).get(client_id)
    if handed and (latest["ordered_at"] is None or latest["ordered_at"] <= handed[1]):
        owner = handed[0]  # клиента передали, нового заказа не было: он не уходит к прежнему
    row, _ = Rhythm.objects.update_or_create(client_id=client_id,
                                             defaults={**data, "owner_id": owner})  # fmt: skip
    _signal(row)
    return row


def handed_clients(client_ids) -> dict[int, tuple[int, datetime]]:
    """Переданные клиенты: клиент → (новый менеджер, когда передали)."""
    rows = Rhythm.objects.filter(client_id__in=list(client_ids), handed_at__isnull=False)
    rows = rows.exclude(owner=None).values_list("client_id", "owner_id", "handed_at")
    return {client: (owner, at) for client, owner, at in rows}


def lent_clients(client_ids) -> set[int]:
    """Клиенты, которых ведут на время отпуска: они вернутся к своему менеджеру (D-302). Карточку
    слили за это время — в отпуске та, что осталась."""
    rows = Handover.objects.filter(away=True, returned_at=None).values_list("items", flat=True)
    lent = {pk for items in rows for pk in items.get("clients", [])}
    return clients.current_ids(lent) & set(client_ids)


def _bought(row: Rhythm, deal: Deal, *, quiet: bool) -> bool:
    """После сигнала была покупка: цель сделки «Возврат клиента» достигнута.

    Продажа прошла через 1С без заказа CRM — сделка стояла открытой, и CRM просила «выяснить
    причину» у того, кто уже купил (D-262). У сделок до D-262 дня прошлой покупки нет: им хватает
    того, что сигнал погас (quiet), или покупки позже самой сделки.
    """
    since = deal.facts.get("since")
    if since:
        return row.last_order_on > date.fromisoformat(since)
    return quiet or row.last_order_on > timezone.localdate(deal.created_at)


def _signal(row: Rhythm) -> Deal | None:
    """Сигнал → 1 открытая сделка «Возврат клиента». Повтор обновляет сигналы сделки.

    Сделка, закрытая после последнего заказа, новую сделку не даёт до следующего заказа:
    «клиент ушёл» не возвращается каждые 6 часов.
    """
    from apps.orders import service as orders  # заказы зовут сделки: импорт при вызове

    found = []
    if row.status in SIGNAL_STATUSES:
        found.append({"code": "rhythm", "status": row.status, "days": row.days,
                      "threshold": row.threshold_days})  # fmt: skip
    found += row.signals
    open_deal = Deal.objects.filter(client_id=row.client_id, funnel="return",
                                    result=Deal.Result.OPEN).first()  # fmt: skip
    if open_deal is not None and _bought(row, open_deal, quiet=not found):
        order_placed(row.client_id, by="sale")
        return None
    if not found:
        return None
    if open_deal is not None:
        if open_deal.facts.get("signals") != found:
            open_deal.facts = {**open_deal.facts, "signals": found}
            open_deal.save(update_fields=["facts", "updated_at"])
        return open_deal
    closed = Deal.objects.filter(client_id=row.client_id, funnel="return",
                                 closed_at__date__gte=row.last_order_on)  # fmt: skip
    if closed.exists():
        return None
    if orders.on_the_way([row.client_id]):
        return None  # заказ есть, его ещё не отгрузили: спрашивать «почему не берёте» не о чем
    deal = Deal(client_id=row.client_id, funnel="return", owner_id=row.owner_id,
                facts={"signals": found, "since": row.last_order_on.isoformat()})  # fmt: skip
    try:
        with transaction.atomic():
            _enter_new(deal, None)
    except ApiProblem:
        return None  # другой процесс создал сделку раньше
    record("deals.created", obj=deal,
           data={"funnel": "return", "client": row.client_id, "owner": row.owner_id,
                 "signals": [item["code"] for item in found]})  # fmt: skip
    return deal


@jobs.handler(RHYTHM_JOB, every=6 * 3600)
def _rhythm_job(payload: dict) -> None:
    """Ритм всех клиентов с заказами: статус меняется с каждым днём без заказа."""
    from apps.onec import service as onec
    from apps.orders import service as orders

    today = onec.known_day()
    for client_id in orders.purchase_clients():
        refresh_rhythm(client_id, today=today)


def order_placed(client_id: int, *, by: str = "order") -> Deal | None:
    """Клиент сделал заказ (order) или купил через 1С (sale): сделка «Возврат клиента» получает
    успех. Цель воронки достигнута. Заказ нового клиента ведёт его сделку на «Первый заказ»."""
    if by == "order":
        _came_back(client_id, ordered=True)
        _first_order(client_id)
    with transaction.atomic():
        deal = (
            Deal.objects.select_for_update()
            .filter(client_id=client_id, funnel="return", result=Deal.Result.OPEN)
            .first()
        )
        if deal is None:
            return None
        _close(deal, Deal.Result.WON)
        deal.save()
    record("deals.won", obj=deal, data={"funnel": "return", "by": by})
    return deal


def _day(value) -> date:
    day, today = clock.read_day(value), timezone.localdate()
    if not today <= day <= today + timedelta(days=RETURN_DAYS):
        raise ApiProblem(422, "bad_return_date")
    return day


def return_outcome(user, deal_id: int, outcome: str, *, on=None, reason: str = "",
                   note: str = "", drop_waits: bool = False, request=None) -> Deal:  # fmt: skip
    """Результат сигнала: «заказ будет» к дате, «отложить до даты», «клиент ушёл» с причиной."""
    if outcome not in funnels.OUTCOMES:
        raise ApiProblem(422, "bad_outcome")
    probe = get_deal(user, deal_id)
    if probe.funnel != "return":
        raise ApiProblem(422, "bad_funnel")
    if outcome == "left":
        return close_lost(user, deal_id, reason, note, drop_waits=drop_waits, request=request)
    day = _day(on)
    due = timezone.make_aware(datetime.combine(day, time(10, 0)))
    with transaction.atomic():
        deal = get_deal(user, deal_id, lock=True)
        _open(deal)
        stage = "waiting" if outcome == "will_order" else "signal"
        _stage_done(deal, user)  # менеджер поговорил с клиентом и записал результат
        _enter(deal, stage, actor=user)
        deal.tasks.filter(state=Task.State.OPEN, kind=stage).update(due_at=due)
        deal.due_at = due
        deal.facts = {**deal.facts, "outcome": outcome, "on": day.isoformat()}
        deal.save(
            update_fields=["stage", "stage_at", "client_turn", "due_at", "facts", "updated_at"]
        )
    record("deals.outcome", actor=user, request=request, obj=deal,
           data={"outcome": outcome, "on": day.isoformat()})  # fmt: skip
    return deal


def agreed(client_ids) -> dict[int, dict]:
    """Клиенты под риском, с которыми дело идёт (D-262): заказ ждёт отгрузки (ordered) или менеджер
    записал результат — «заказ будет», «отложить» — и день. День прошёл — спросить пора снова."""
    from apps.orders import service as orders  # заказы зовут сделки: импорт при вызове

    ids = list(client_ids)
    rows = Deal.objects.filter(client_id__in=ids, funnel="return", result=Deal.Result.OPEN,
                               facts__on__gte=timezone.localdate().isoformat())  # fmt: skip
    out = {
        client: {"outcome": facts["outcome"], "on": facts["on"]}
        for client, facts in rows.values_list("client_id", "facts")
    }
    return out | dict.fromkeys(orders.on_the_way(ids), {"outcome": "ordered", "on": None})


def rhythm_view(client_id: int) -> dict | None:
    row = Rhythm.objects.filter(client_id=client_id).first()
    return rhythm_out(row) if row else None


def rhythm_out(row: Rhythm) -> dict:
    return {
        "client_id": row.client_id,
        "client": row.client.name,
        "city": row.client.city,
        "orders": row.orders,
        "last_order_on": row.last_order_on,
        "interval_days": row.interval_days,
        "threshold_days": row.threshold_days,
        "expected_on": row.expected_on,
        "days": row.days,
        "ratio": row.ratio,
        "status": row.status,
        "signals": row.signals,
        "owner": (row.owner.get_full_name() or row.owner.email) if row.owner else "",
    }


def expected_rhythms(start, end) -> list[dict]:
    """Клиенты, чей следующий заказ по ритму ждём с start по end (S57): прогноз заказов."""
    rows = Rhythm.objects.select_related("client", "owner").filter(
        expected_on__gte=start, expected_on__lte=end
    )
    return [rhythm_out(row) for row in rows.order_by("expected_on", "id")]


def risk_count() -> int:
    """Клиенты компании под риском по ритму: для плитки руководителя (S47)."""
    return Rhythm.objects.filter(status__in=SIGNAL_STATUSES).count()


def risk_rhythms(user) -> dict[int, dict]:
    """Список «Под риском» в «Клиентах» (T62): дни без заказа, порог и статус ритма.

    Менеджер видит своих клиентов по ритму, как в «Моём дне»; всех — право deals.all.
    """
    rows = Rhythm.objects.filter(status__in=SIGNAL_STATUSES)
    if not has_action(user, "deals.all"):
        rows = rows.filter(owner=user)
    rows = list(rows)
    deals = agreed(row.client_id for row in rows)
    return {
        row.client_id: {"days": row.days, "threshold": row.threshold_days, "status": row.status,
                        "agreed": deals.get(row.client_id)}
        for row in rows
    }  # fmt: skip


def rhythm_lists(user, scope: str = "mine", limit: int = LIST_LIMIT) -> dict:
    """«Мой день»: кто должен заказать сегодня по ритму и кто под риском."""
    rows = Rhythm.objects.select_related("client", "owner")
    if scope == "all":
        if not has_action(user, "deals.all"):
            raise ApiProblem(403, "forbidden")
    else:
        rows = rows.filter(owner=user)
    today = timezone.localdate()
    due = rows.filter(status="active", expected_on__lte=today).order_by("expected_on", "id")
    risk = rows.filter(status__in=SIGNAL_STATUSES)
    # Сначала те, с кем ещё не говорили: договорились — дело стоит в задачах на свой день.
    talked = agreed(risk.values_list("client_id", flat=True))
    risk = risk.annotate(talked=Case(When(client_id__in=list(talked), then=1), default=0)).order_by(
        "talked", "-ratio", "id"
    )
    return {
        "due": [rhythm_out(row) for row in due[:limit]],
        "risk": [{**rhythm_out(row), "agreed": talked.get(row.client_id)} for row in risk[:limit]],
        "totals": {"due": due.count(), "risk": risk.count()},
    }


# ---------- Отчёты ----------


def report_tasks(start, end) -> list[dict]:
    """Задачи, сделанные за период (S52): кто сделал и по какому клиенту."""
    rows = (
        Task.objects.filter(state=Task.State.DONE, done_at__date__gte=start,
                            done_at__date__lte=end)
        .select_related("done_by", "deal").order_by("done_at", "id")
    )  # fmt: skip
    return [
        {
            "person_id": task.done_by_id,
            "person": (task.done_by.get_full_name() or task.done_by.email) if task.done_by else "",
            "client_id": task.deal.client_id,
        }
        for task in rows
    ]


def report_leads(start, end, funnel: str = "new_client") -> list[dict]:
    """Сделки воронки (по умолчанию «Новый клиент»), созданные или закрытые за период."""
    rows = (
        Deal.objects.filter(funnel=funnel).select_related("owner")
        .filter(Q(created_at__date__gte=start, created_at__date__lte=end)
                | Q(closed_at__date__gte=start, closed_at__date__lte=end))
    )  # fmt: skip
    return [
        {
            "id": deal.pk,
            "owner_id": deal.owner_id,
            "owner": (deal.owner.get_full_name() or deal.owner.email) if deal.owner else "",
            "source": deal.source,
            "client_id": deal.client_id,
            "created_on": timezone.localtime(deal.created_at).date(),
            "closed_on": timezone.localtime(deal.closed_at).date() if deal.closed_at else None,
            "result": deal.result,
            "reason": deal.lost_reason,
        }
        for deal in rows.order_by("id")
    ]


def rhythm_counts() -> dict[str, int]:
    """Клиенты по статусу ритма: активные, под риском, высокий риск, уснувшие, потерянные."""
    rows = Rhythm.objects.values("status").annotate(n=Count("id")).order_by()
    found = {row["status"]: row["n"] for row in rows}
    return {status: found.get(status, 0) for status in funnels.RHYTHM_STATUSES}


def rhythm_clients(statuses) -> set[int]:
    """Клиенты с нужным статусом ритма: «Под риском и уснувшие», «Потерянные»."""
    rows = Rhythm.objects.filter(status__in=list(statuses))
    return set(rows.values_list("client_id", flat=True))


def stale_leads(days: int) -> set[int]:
    """Клиенты с открытой сделкой «Новый клиент» старше N дней: лид без заказа."""
    since = timezone.now() - timedelta(days=days)
    rows = Deal.objects.filter(funnel="new_client", result=Deal.Result.OPEN, created_at__lt=since)
    return set(rows.values_list("client_id", flat=True))


def client_people(client_ids) -> list[tuple[int, int]]:
    """Все менеджеры сделок клиентов: пары (клиент, сотрудник) без повторов."""
    rows = Deal.objects.filter(client_id__in=list(client_ids)).exclude(owner=None)
    return list(rows.order_by().values_list("client_id", "owner_id").distinct())


def client_owners(client_ids) -> dict[int, int]:
    """Менеджер клиента по последней сделке (S59, бонус): владелец последней сделки клиента."""
    rows = (
        Deal.objects.filter(client_id__in=list(client_ids)).exclude(owner=None)
        .order_by("client_id", "-created_at", "-id").values_list("client_id", "owner_id")
    )  # fmt: skip
    found: dict[int, int] = {}
    for client, owner in rows:
        found.setdefault(client, owner)
    return found


# ---------- Воронка 3 «Развитие клиента»: белые пятна (S102, D-189) ----------

GROWTH_JOB = "deals.growth"
GROWTH_YEAR, GROWTH_ACTIVE = 365, 90  # группы клиента за год; клиент брал товар за 90 дней
GROWTH_PEERS = 5  # меньше 5 похожих клиентов — сравнение случайно
GROWTH_SHARE = Decimal("0.5")  # группу берёт половина сегмента
GROWTH_PAUSE_DAYS = 180  # закрытая сделка по группе не повторяется полгода
GROWTH_PER_OWNER = 3  # новых сделок в день на менеджера: сигналы не заваливают работу


def white_spots() -> dict[int, list[dict]]:
    """Белые пятна (вкладка «Процессы и воронки», воронка 3): клиент берёт меньше групп, чем
    похожие клиенты его сегмента. Пятно — группа, которую берёт половина сегмента, а клиент нет.
    Ответ: клиент → пятна от самой частой группы сегмента."""
    from apps.orders import service as orders  # заказы зовут сделки: импорт при вызове
    from apps.pricelists import service as pricelists

    groups = orders.client_groups(GROWTH_YEAR)
    active = orders.buyers(GROWTH_ACTIVE)
    # Сегмент — тот же, что у панели «Рынок» (S60): индустрия по «деятельности» и названию.
    rows = [row for row in clients.market_rows() if row["id"] in groups]
    members: dict[str, list[int]] = {}
    for client_id, segment in pricelists.client_segments(rows).items():
        if segment:
            members.setdefault(segment, []).append(client_id)
    found = {}
    for segment, people in members.items():
        if len(people) < GROWTH_PEERS:
            continue
        sizes = sorted(len(groups[client_id]) for client_id in people)
        middle = sizes[len(sizes) // 2]
        share = {}
        for client_id in people:
            for group in groups[client_id]:
                share[group] = share.get(group, 0) + 1
        need = GROWTH_SHARE * len(people)
        common = sorted(((count, group) for group, count in share.items() if count >= need),
                        reverse=True)  # fmt: skip
        for client_id in people:
            if client_id not in active or len(groups[client_id]) >= middle:
                continue
            spots = [{"group": group, "segment": segment, "peers": len(people), "share": count}
                     for count, group in common if group not in groups[client_id]]  # fmt: skip
            if spots:
                found[client_id] = spots
    return found


@jobs.handler(GROWTH_JOB, every=24 * 3600)
def _growth_job(payload: dict) -> None:
    growth_round()


def growth_round(now: datetime | None = None) -> list[int]:
    """Раз в день: белое пятно → сделка «Развитие клиента» на этапе «Идея». У клиента 1 открытая
    сделка воронки; группа закрытой сделки ждёт полгода. Ответ — номера новых сделок."""
    now = now or timezone.now()
    spots = white_spots()
    growth = Deal.objects.filter(funnel="growth", client_id__in=list(spots))
    busy = set(growth.filter(result=Deal.Result.OPEN).values_list("client_id", flat=True))
    paused = set(
        growth.filter(closed_at__gte=now - timedelta(days=GROWTH_PAUSE_DAYS))
        .values_list("client_id", "facts__white_spot")
    )  # fmt: skip
    rhythms = Rhythm.objects.filter(client_id__in=list(spots))
    owners = dict(rhythms.values_list("client_id", "owner_id"))
    given: dict[int | None, int] = {}
    made = []

    # Сначала самые явные пятна: группу берёт большая доля сегмента.
    def strength(item):
        first = item[1][0]
        return -first["share"] / first["peers"], item[0]

    ranked = sorted(spots.items(), key=strength)
    for client_id, items in ranked:
        owner_id = owners.get(client_id)
        if client_id in busy or given.get(owner_id, 0) >= GROWTH_PER_OWNER:
            continue
        spot = next((item for item in items if (client_id, item["group"]) not in paused), None)
        if spot is None:
            continue
        deal = Deal(client_id=client_id, funnel="growth", owner_id=owner_id,
                    title=f"Белое пятно: {spot['group']}"[:200],
                    facts={"white_spot": spot["group"], "segment": spot["segment"],
                           "peers": spot["peers"], "share": spot["share"]})  # fmt: skip
        try:
            with transaction.atomic():
                _enter_new(deal, None)
        except ApiProblem:
            continue  # другой процесс создал сделку раньше
        record("deals.created", obj=deal,
               data={"funnel": "growth", "client": client_id, "owner": owner_id,
                     "white_spot": spot["group"]})  # fmt: skip
        given[owner_id] = given.get(owner_id, 0) + 1
        made.append(deal.pk)
    return made


# ---------- Цепочки шагов раздела «Кампании» (S103, D-190) ----------


def opened_since(funnel: str, since) -> list[dict]:
    """Открытые сделки воронки, созданные после since: запуск цепочки."""
    rows = Deal.objects.filter(funnel=funnel, result=Deal.Result.OPEN, created_at__gt=since)
    return list(rows.order_by("id").values("id", "client_id", "owner_id", "created_at"))


def deal_result(deal_id: int) -> str | None:
    """Итог сделки: «open», «won», «lost». Сделки нет — None."""
    return Deal.objects.filter(pk=deal_id).values_list("result", flat=True).first()


def chain_task(deal_id: int, title: str, *, to_head: bool = False) -> int | None:
    """Задача шага цепочки: ответственному сделки или РОП, срок — 1 рабочий день.

    Сделка закрыта — задачи нет. Нет ответственного или он уже не работает — задача РОП."""
    deal = Deal.objects.filter(pk=deal_id, result=Deal.Result.OPEN).first()
    if deal is None:
        return None
    assignee = _doer(deal.owner, to_head=to_head)
    task = Task.objects.create(deal=deal, assignee=assignee, title=short_title(title),
                               due_at=timezone.now() + timedelta(days=1))  # fmt: skip
    record("deals.task_added", obj=deal, data={"task": task.pk, "by": "chain"})
    return task.pk
