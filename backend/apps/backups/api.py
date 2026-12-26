"""Маршрут раздела «Консоль платформы»: состояние резервных копий (T03, D-068)."""

from datetime import date, datetime

from ninja import Router, Schema

from apps.accounts.permissions import require_section

from . import service

router = Router(tags=["console"])


class DiskOut(Schema):
    free: int
    total: int
    low: bool


class BackupOut(Schema):
    state: str
    finished_at: datetime | None
    error: str
    last_ok_at: datetime | None
    last_ok_name: str
    size: int
    copies: int
    oldest_on: date | None = None
    keep: int
    disk: DiskOut | None


@router.get("/backup", response=BackupOut)
@require_section("console")
def backup(request):
    """Последняя копия цела или нет, когда она сделана, сколько копий хранится."""
    return service.overview()
