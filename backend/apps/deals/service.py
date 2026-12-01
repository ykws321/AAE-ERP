"""Сделки и задачи: лид, этапы воронки, отказ, успех. Другие модули зовут только этот файл."""

from datetime import datetime, timedelta

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import Count, Exists, OuterRef
from django.utils import timezone

from apps.accounts.models import Role
from apps.accounts.permissions import has_action
from apps.audit.service import history, record
from apps.clients import service as clients
from config.errors import ApiProblem

from . import funnels
from .models import Deal, Task

User = get_user_model()
# Роли, за которыми закрепляют сделку.
OWNER_ROLES = (Role.MANAGER, Role.TEAM_LEAD, Role.SALES_HEAD)
LIST_LIMIT = 50


def people() -> list:
    """Сотрудники, за которыми можно закрепить сделку."""
    return list(
        User.objects.filter(is_active=True, role__in=OWNER_ROLES).order_by(
            "first_name", "last_name", "email"
        )
    )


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


def _enter(deal: Deal, stage: str, *, actor):
    """Вход в этап: срок этапа и задача этапа. Старую задачу этапа система снимает."""
    now = timezone.now()
    span = funnels.minutes(deal.funnel, stage)
    deal.stage, deal.stage_at = stage, now
    deal.due_at = now + timedelta(minutes=span) if span else None
    deal.tasks.filter(state=Task.State.OPEN).exclude(kind="").update(
        state=Task.State.CANCELLED, done_at=now
    )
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
    return owner


def create_deal(data: dict, *, actor, request=None) -> Deal:
    """Новый лид или новая сделка клиента.

    С client_id сделка идёт к этому клиенту. Без него система ищет клиента по телефону.
    Клиента нет — система создаёт карточку. Так лид из любого канала не даёт дубль.
    """
    funnel = data.get("funnel") or "new_client"
    if funnel not in funnels.FUNNELS:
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
        deal = Deal(client=client, funnel=funnel, owner=owner, source=source, title=title,
                    created_by=actor)  # fmt: skip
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

    У клиента уже есть открытая сделка в этой воронке — функция отдаёт её.
    """
    known = Deal.objects.filter(client=client, funnel="new_client", result=Deal.Result.OPEN).first()
    if known is not None:
        return known
    deal = Deal(client=client, funnel="new_client", owner=owner,
                source=source if source in funnels.SOURCES else "")  # fmt: skip
    with transaction.atomic():
        _enter_new(deal, None)
    record("deals.created", obj=deal,
           data={"funnel": deal.funnel, "client": client.pk,
                 "owner": owner.pk if owner else None, "source": deal.source})  # fmt: skip
    return deal


def _enter_new(deal: Deal, actor):
    first = funnels.stages(deal.funnel)[0]
    deal.stage, deal.stage_at = first, timezone.now()
    try:
        with transaction.atomic():
            deal.save()
    except IntegrityError:
        raise ApiProblem(409, "deal_exists") from None
    _enter(deal, first, actor=actor)
    deal.save(update_fields=["stage", "stage_at", "due_at"])


def set_facts(user, deal_id: int, facts: dict, *, request=None) -> Deal:
    """Поля квалификации. В запросе только те поля, которые человек меняет."""
    with transaction.atomic():
        deal = get_deal(user, deal_id, lock=True)
        _open(deal)
        changed = []
        for name in funnels.FACTS:
            if name not in facts:
                continue
            text = " ".join(str(facts[name] or "").split())
            if len(text) > 255:
                raise ApiProblem(422, "too_long")
            if deal.facts.get(name, "") != text:
                deal.facts[name] = text
                changed.append(name)
        if changed:
            deal.save(update_fields=["facts", "updated_at"])
    if changed:
        record("deals.facts_changed", actor=user, request=request, obj=deal,
               data={"fields": changed})  # fmt: skip
    return deal


def move(user, deal_id: int, stage: str, *, request=None) -> Deal:
    """Переход на этап: на 1 шаг вперёд, через разрешённые этапы или назад."""
    with transaction.atomic():
        deal = get_deal(user, deal_id, lock=True)
        _open(deal)
        order = funnels.stages(deal.funnel)
        if stage not in order:
            raise ApiProblem(422, "bad_stage")
        now_at, to = order.index(deal.stage), order.index(stage)
        skip = funnels.SKIPS.get((deal.funnel, deal.stage))
        if to == now_at or (to > now_at + 1 and stage != skip):
            raise ApiProblem(422, "bad_stage")
        if to > now_at:
            if (deal.funnel, deal.stage) == funnels.FACTS_STAGE and not (
                all(deal.facts.get(name) for name in funnels.FACTS) and deal.client.city
            ):
                raise ApiProblem(422, "facts_required")
            if (deal.funnel, stage) in funnels.APPROVAL and not has_action(user, "deals.approve"):
                raise ApiProblem(403, "approval_required")
        before = deal.stage
        _enter(deal, stage, actor=user)
        deal.save(update_fields=["stage", "stage_at", "due_at", "updated_at"])
    record("deals.stage_changed", actor=user, request=request, obj=deal,
           data={"from": before, "to": stage})  # fmt: skip
    return deal


def _close(deal: Deal, result: str):
    now = timezone.now()
    deal.result, deal.closed_at, deal.due_at = result, now, None
    deal.tasks.filter(state=Task.State.OPEN).update(state=Task.State.CANCELLED, done_at=now)


def close_lost(user, deal_id: int, reason: str, note: str = "", *, request=None) -> Deal:
    """Отказ. Система требует причину из списка."""
    if reason not in funnels.LOST_REASONS:
        raise ApiProblem(422, "bad_reason")
    note = " ".join(str(note or "").split())
    if len(note) > 255:
        raise ApiProblem(422, "too_long")
    with transaction.atomic():
        deal = get_deal(user, deal_id, lock=True)
        _open(deal)
        deal.lost_reason, deal.lost_note = reason, note
        _close(deal, Deal.Result.LOST)
        deal.save()
    record("deals.lost", actor=user, request=request, obj=deal,
           data={"stage": deal.stage, "reason": reason})  # fmt: skip
    return deal


def close_won(user, deal_id: int, *, request=None) -> Deal:
    """Успех. Сделка закрывается только с последнего этапа воронки."""
    with transaction.atomic():
        deal = get_deal(user, deal_id, lock=True)
        _open(deal)
        if deal.stage != funnels.stages(deal.funnel)[-1]:
            raise ApiProblem(422, "bad_stage")
        _close(deal, Deal.Result.WON)
        deal.save()
    record("deals.won", actor=user, request=request, obj=deal, data={"funnel": deal.funnel})
    return deal


def first_order_closed(client_id: int) -> Deal | None:
    """Заказ клиента отгружен и оплачен (воронка 2). Сделка «Новый клиент» на этапе
    «Первый заказ» получает успех: условие перехода из документа проекта выполнено.
    """
    last = funnels.stages("new_client")[-1]
    with transaction.atomic():
        deal = (
            Deal.objects.select_for_update()
            .filter(client_id=client_id, funnel="new_client", result=Deal.Result.OPEN, stage=last)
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
        deal.owner = owner
        deal.save(update_fields=["owner", "updated_at"])
        deal.tasks.filter(state=Task.State.OPEN).update(assignee=owner)
    record("deals.reassigned", actor=user, request=request, obj=deal,
           data={"from": before, "to": owner.pk})  # fmt: skip
    return deal


def _parse_due(value) -> datetime:
    try:
        due = datetime.fromisoformat(str(value))
    except ValueError:
        raise ApiProblem(422, "bad_date") from None
    return timezone.make_aware(due) if timezone.is_naive(due) else due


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


def agent_task(
    client_id: int | None, title: str, *, minutes: int = 30, to_head=False, fallback=None
) -> Task | None:
    """Задача от агента общения: он передал диалог человеку.

    Задача идёт сотруднику открытой сделки клиента, иначе fallback (сотрудник номера).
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
    assignee = deal.owner or fallback
    if to_head:
        head = User.objects.filter(is_active=True, role=Role.SALES_HEAD).order_by("id").first()
        assignee = head or assignee
    task = Task.objects.create(deal=deal, assignee=assignee, title=" ".join(title.split())[:200],
                               due_at=timezone.now() + timedelta(minutes=minutes))  # fmt: skip
    record("deals.task_added", obj=deal, data={"task": task.pk, "by": "agent"})
    return task


def finish_task(user, task_id: int, *, request=None) -> Task:
    with transaction.atomic():
        task = Task.objects.select_for_update().select_related("deal").filter(pk=task_id).first()
        if task is None or not visible(user).filter(pk=task.deal_id).exists():
            raise ApiProblem(404, "not_found")
        if task.state != Task.State.OPEN:
            raise ApiProblem(409, "task_closed")
        task.state, task.done_at, task.done_by = Task.State.DONE, timezone.now(), user
        task.save(update_fields=["state", "done_at", "done_by"])
    record("deals.task_done", actor=user, request=request, obj=task.deal, data={"task": task.pk})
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
    return Exists(Task.objects.filter(deal=OuterRef("pk"), state=Task.State.OPEN))


def my_day(user, scope: str = "mine") -> dict:
    """Списки дня: просроченные задачи, задачи на сегодня, новые лиды, сделки без задачи."""
    deals = _scope(user, scope).filter(result=Deal.Result.OPEN)
    tasks = (
        Task.objects.filter(state=Task.State.OPEN, deal__in=deals)
        .select_related("deal__client", "assignee")
        .order_by("due_at", "id")
    )
    now = timezone.now()
    end = timezone.make_aware(
        datetime.combine(timezone.localdate() + timedelta(days=1), datetime.min.time())
    )
    first = {name: order[0][0] for name, order in funnels.FUNNELS.items()}
    leads = deals.filter(funnel="new_client", stage=first["new_client"])
    idle = deals.annotate(has_task=_with_task()).filter(has_task=False)
    rows = deals.select_related("client", "owner")
    return {
        "overdue": list(tasks.filter(due_at__lt=now)[:LIST_LIMIT]),
        "today": list(tasks.filter(due_at__gte=now, due_at__lt=end)[:LIST_LIMIT]),
        "later": tasks.filter(due_at__gte=end).count(),
        "leads": list(rows.filter(pk__in=leads).order_by("stage_at")[:LIST_LIMIT]),
        "idle": list(rows.filter(pk__in=idle.values("pk")).order_by("stage_at")[:LIST_LIMIT]),
        "open": deals.count(),
    }


def board(user, funnel: str, scope: str = "mine") -> dict:
    """Воронка: открытые сделки по этапам и итог за 30 дней."""
    if funnel not in funnels.FUNNELS:
        raise ApiProblem(422, "bad_funnel")
    base = _scope(user, scope).filter(funnel=funnel)
    live = base.filter(result=Deal.Result.OPEN).select_related("client", "owner")
    counts = dict(live.values_list("stage").annotate(total=Count("id")))
    since = timezone.now() - timedelta(days=30)
    closed = base.filter(closed_at__gte=since)
    return {
        "stages": [
            {
                "code": code,
                "total": counts.get(code, 0),
                "deals": list(
                    live.filter(stage=code)
                    .annotate(has_task=_with_task())
                    .order_by("due_at", "stage_at")[:LIST_LIMIT]
                ),
            }
            for code in funnels.stages(funnel)
        ],
        "won": closed.filter(result=Deal.Result.WON).count(),
        "lost": closed.filter(result=Deal.Result.LOST).count(),
    }


def client_deals(user, client_id: int) -> list[Deal]:
    clients.get_client(client_id)
    return list(visible(user).filter(client_id=client_id).order_by("-id")[:LIST_LIMIT])


def lead_facts(client_id: int | None) -> dict:
    """Этап и поля квалификации открытой сделки клиента в воронке «Новый клиент». Для агента."""
    deal = (
        Deal.objects.filter(
            client_id=client_id, funnel="new_client", result=Deal.Result.OPEN
        ).first()
        if client_id
        else None
    )
    return {"stage": deal.stage, **deal.facts} if deal else {}


def timeline(deal: Deal) -> list:
    return history(deal)


def tasks_of(deal: Deal) -> list[Task]:
    """Открытые задачи сделки и 5 последних закрытых."""
    rows = deal.tasks.select_related("assignee")
    closed = rows.exclude(state=Task.State.OPEN).order_by("-done_at")[:5]
    return [*rows.filter(state=Task.State.OPEN), *closed]
