"""Раздел «Журнал действий»: записи с фильтрами и список сотрудников журнала."""

from datetime import date, datetime

from django.db.models import Q
from ninja import Query, Router, Schema

from apps.accounts.models import Role
from apps.accounts.permissions import require_section

from .models import AuditLog

router = Router(tags=["audit"])

# Область журнала по вкладке «Роли и экраны»: менеджер, кассир (T32) и менеджер по закупу
# (T37, D-172) — свои действия, руководитель группы и РОП — действия отдела продаж, директор
# и владелец платформы — все. Другая роль с журналом по правам — только свои действия.
SALES = (Role.MANAGER, Role.TEAM_LEAD, Role.SALES_HEAD)
ALL = (Role.DIRECTOR, Role.PLATFORM_OWNER)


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
    data: dict
    ip: str | None


class AuditFilter(Schema):
    before: int | None = None
    limit: int = Query(50, ge=1, le=100)
    # Группа: модули через запятую, например «orders,chat».
    groups: str = ""
    actor: str = ""
    q: str = ""
    day_from: date | None = None
    day_to: date | None = None


def _out(row: AuditLog) -> dict:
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
        rows = rows.filter(
            Q(action__icontains=text) | Q(actor_email__icontains=text) | Q(data__icontains=text)
        )
    if filters.day_from:
        rows = rows.filter(created_at__date__gte=filters.day_from)
    if filters.day_to:
        rows = rows.filter(created_at__date__lte=filters.day_to)
    return [_out(row) for row in rows[: filters.limit]]


@router.get("/actors", response=list[str])
@require_section("audit")
def actors(request):
    """Почты сотрудников, которые есть в журнале: список для фильтра."""
    rows = _scope(AuditLog.objects.exclude(actor_email=""), request.user).values_list(
        "actor_email", flat=True
    )
    return sorted(set(rows.distinct()))
