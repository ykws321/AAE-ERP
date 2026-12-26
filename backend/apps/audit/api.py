"""Раздел «Журнал действий»: записи с фильтрами и список сотрудников журнала."""

from collections import defaultdict
from datetime import datetime

from django.db.models import F, Q
from ninja import Query, Router, Schema

from apps.accounts.models import Role
from apps.accounts.permissions import require_section
from config.clock import Day
from config.text import alphabet, either, record_number

from . import service
from .models import AuditLog

router = Router(tags=["audit"])

# Область журнала по вкладке «Роли и экраны»: менеджер, кассир (T32) и менеджер по закупу
# (T37, D-172) — свои действия, руководитель группы и РОП — действия отдела продаж, директор
# и владелец платформы — все. Другая роль с журналом по правам — только свои действия.
SALES = (Role.MANAGER, Role.TEAM_LEAD, Role.SALES_HEAD)
ALL = (Role.DIRECTOR, Role.PLATFORM_OWNER)

# Обмен с 1С идёт каждые 5 минут: за 3 дня 874 записи против 9 действий людей (T62). «Все
# действия» их не показывают, у обмена своё представление. Поиск находит и их.
ROUTINE = ("onec.sync_finished", "onec.tables_rebuilt")

PHONE_DIGITS = 7

# Номер в подробностях записи — чей он. «модуль.поле» важнее общего поля: «to» у сделки —
# сотрудник, у заказа — этап. Числа без вида (заказ, строка, размер) остаются числами.
KEYS = {
    "client": "clients.client",
    "absorbed": "clients.client",
    "restored": "clients.client",
    "low": "clients.client",
    "high": "clients.client",
    "owner": "accounts.user",
    "user": "accounts.user",
    "members": "accounts.user",
    "deals.from": "accounts.user",
    "deals.to": "accounts.user",
    "deals.task": "deals.task",
    "deal": "deals.deal",
    "dialog": "channels.dialog",
    "channel": "channels.channel",
    "product": "catalog.product",
    "other": "catalog.product",
    "catalog.before": "catalog.product",
    "catalog.after": "catalog.product",
    "price_type_id": "catalog.pricetype",
    "library.file": "library.libraryfile",
    "orders.file": "orders.file",
    "plans.from": "plans.grid",
    "prices.list": "pricelists.pricelist",
    "prices.industries": "pricelists.industry",
    "agent.launch": "agent.launch",
    "agent.lesson": "agent.lesson",
    "summary.recipient": "summary.recipient",
}


def _scope(rows, user):
    if user.role in ALL:
        return rows
    if user.role in (Role.TEAM_LEAD, Role.SALES_HEAD):
        return rows.filter(actor__role__in=SALES)
    return rows.filter(actor=user)


class AuditOut(Schema):
    id: int
    created_at: datetime
    actor_email: str
    actor_name: str
    action: str
    object_type: str
    object_id: str
    # Имя объекта и имена вместо номеров в data. Записи уже нет — пусто, экран покажет номер.
    object_name: str
    names: dict[str, str]
    data: dict
    ip: str | None


class AuditFilter(Schema):
    before: int | None = None
    limit: int = Query(50, ge=1, le=100)
    # Группа: модули через запятую, например «orders,chat».
    groups: str = ""
    actor: str = ""
    q: str = ""
    # Коды действий, чьи русские подписи подошли под q: слова действий знает только экран.
    actions: str = ""
    day_from: Day | None = None
    day_to: Day | None = None


def _ids(value) -> list[int]:
    items = value if isinstance(value, list) else [value]
    return items if all(type(item) is int for item in items) else []


def _kind(action: str, key: str) -> str:
    return KEYS.get(f"{action.split('.')[0]}.{key}") or KEYS.get(key, "")


def _numbers(row: AuditLog):
    """Номера подробностей: путь поля, вид записи, номера. Условия клиента лежат внутри поля."""
    for key, value in row.data.items():
        inner = value.items() if isinstance(value, dict) else ()
        for path, name, item in [(key, key, value), *((f"{key}.{k}", k, v) for k, v in inner)]:
            kind, ids = _kind(row.action, name), _ids(item)
            if kind and ids:
                yield path, kind, ids


def _names(rows: list[AuditLog], user) -> dict[str, dict[int, str]]:
    """Имена всех записей страницы: 1 запрос на вид, а не на строку."""
    wanted = defaultdict(set)
    for row in rows:
        if row.object_id.isdecimal():
            wanted[row.object_type].add(int(row.object_id))
        for _, kind, ids in _numbers(row):
            wanted[kind].update(ids)
    return {kind: service.names(kind, ids, user) for kind, ids in wanted.items()}


def _said(row: AuditLog, names: dict) -> dict[str, str]:
    said = {}
    for path, kind, ids in _numbers(row):
        known = names[kind]
        if any(pk in known for pk in ids):
            said[path] = ", ".join(known.get(pk, str(pk)) for pk in ids)
    return said


def _search(text: str, actions: str, user) -> Q:
    """Слово человека: подпись действия, сотрудник, имя клиента или товара, номер, подробности."""
    number = record_number(text)
    if number:
        # «327» — это номер, а не кусок размера файла «132700».
        found = Q(object_id=number) | Q(data__iregex=rf"\m{number}\M")
        # Телефон: им назван диалог без имени. Короткое число в именах — вес и размер товара.
        known = len(number) >= PHONE_DIGITS
        return found | service.matching(number, user) if known else found
    return (
        Q(action__in=[code for code in actions.split(",") if code])
        | Q(action__icontains=text)
        | Q(actor_email__icontains=text)
        | Q(data__icontains=text)
        | either(text, lambda said: service.matching(said, user))
    )


def _out(row: AuditLog, names: dict) -> dict:
    person = row.actor
    name = f"{person.first_name} {person.last_name}".strip() if person else ""
    return {
        "id": row.pk,
        "created_at": row.created_at,
        "actor_email": row.actor_email,
        "actor_name": name or row.actor_email,
        "action": row.action,
        "object_type": row.object_type,
        "object_id": row.object_id,
        "object_name": names.get(row.object_type, {}).get(int(row.object_id), "")
        if row.object_id.isdecimal()
        else "",
        "names": _said(row, names),
        "data": row.data,
        "ip": row.ip,
    }


@router.get("", response=list[AuditOut])
@require_section("audit")
def list_audit(request, filters: Query[AuditFilter]):
    """Записи журнала от новых к старым. Параметр before листает назад по id."""
    rows = _scope(AuditLog.objects.select_related("actor"), request.user).order_by("-id")
    if filters.before is not None:
        rows = rows.filter(id__lt=filters.before)
    modules = [name.strip() for name in filters.groups.split(",") if name.strip()]
    if modules:
        group = Q()
        for name in modules:
            group |= Q(action__startswith=f"{name}.")
        rows = rows.filter(group)
    if filters.actor:
        rows = rows.filter(actor_email=filters.actor)
    text = " ".join(filters.q.split())
    if text:
        rows = rows.filter(_search(text, filters.actions, request.user))
    elif not modules:
        rows = rows.exclude(action__in=ROUTINE)
    if filters.day_from:
        rows = rows.filter(created_at__date__gte=filters.day_from)
    if filters.day_to:
        rows = rows.filter(created_at__date__lte=filters.day_to)
    page = list(rows[: filters.limit])
    names = _names(page, request.user)
    return [_out(row, names) for row in page]


class PersonOut(Schema):
    email: str
    name: str


@router.get("/people", response=list[PersonOut])
@require_section("audit")
def people(request):
    """Сотрудники, которые есть в журнале: список для фильтра. Имя — как в строке журнала."""
    rows = _scope(AuditLog.objects.exclude(actor_email=""), request.user)
    # Почту удалённого сотрудника занял новый: имя берётся у того, кто есть.
    order = F("actor").asc(nulls_first=True)
    pairs = rows.order_by("actor_email", order).values_list("actor_email", "actor").distinct()
    found = dict(pairs)
    names = service.names(service.USER, {pk for pk in found.values() if pk}, request.user)
    listed = [{"email": email, "name": names.get(pk, email)} for email, pk in found.items()]
    return sorted(listed, key=lambda person: (alphabet(person["name"]), person["email"]))
