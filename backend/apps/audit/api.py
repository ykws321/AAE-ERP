"""Чтение журнала действий. Образец маршрута: вход, право на раздел, схема ответа."""

from datetime import datetime

from ninja import Query, Router, Schema

from apps.accounts.permissions import require_section

from .models import AuditLog

router = Router(tags=["audit"])


class AuditOut(Schema):
    id: int
    created_at: datetime
    actor_email: str
    action: str
    object_type: str
    object_id: str
    data: dict
    ip: str | None


@router.get("", response=list[AuditOut])
@require_section("audit")
def list_audit(request, before: int | None = None, limit: int = Query(50, ge=1, le=100)):
    """Записи журнала от новых к старым. Параметр before листает назад по id."""
    rows = AuditLog.objects.order_by("-id")
    if before is not None:
        rows = rows.filter(id__lt=before)
    return list(rows[:limit])
