"""Маршрут раздела «Консоль платформы»: состояние очереди фоновых заданий."""

from datetime import datetime

from ninja import Router, Schema

from apps.accounts.permissions import require_section

from . import service

router = Router(tags=["console"])


class FailedOut(Schema):
    kind: str
    error: str
    finished_at: datetime


class StoodOut(Schema):
    since: datetime
    until: datetime


class JobsOut(Schema):
    worker_alive: bool
    worker_seen_at: datetime | None
    queued: int
    running: int
    failed_day: int
    last_failed: list[FailedOut]
    stood: list[StoodOut]


@router.get("/jobs", response=JobsOut)
@require_section("console")
def jobs(request):
    """Служба заданий жива или нет, длина очереди, последние ошибки. Данных заданий в ответе нет."""
    return service.overview()
