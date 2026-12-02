"""Состояние обмена с 1С для экрана бухгалтера (S47): ok, late, broken, never."""

from datetime import timedelta

from django.utils import timezone

from apps.onec import service
from apps.onec.models import SyncRun


def run(name, *, started_hours, finished_hours=None):
    now = timezone.now()
    SyncRun.objects.create(run=name)
    finished = now - timedelta(hours=finished_hours) if finished_hours is not None else None
    SyncRun.objects.filter(run=name).update(started_at=now - timedelta(hours=started_hours),
                                            finished_at=finished)  # fmt: skip
    return SyncRun.objects.get(run=name)


def test_exchange_state_follows_last_run(db):
    assert service.exchange_state() == {"state": "never", "at": None}
    # Идёт первый прогон: законченных нет.
    run("r0", started_hours=0.1)
    assert service.exchange_state()["state"] == "never"
    SyncRun.objects.all().delete()
    done = run("r1", started_hours=30, finished_hours=29)
    assert service.exchange_state() == {"state": "late", "at": done.finished_at}
    fresh = run("r2", started_hours=3, finished_hours=2)
    assert service.exchange_state() == {"state": "ok", "at": fresh.finished_at}
    # Идёт новый прогон: состояние — по последнему законченному.
    run("r3", started_hours=0.2)
    assert service.exchange_state() == {"state": "ok", "at": fresh.finished_at}
    # Последний прогон без конца дольше часа: обмен прервался.
    SyncRun.objects.filter(run="r3").delete()
    stuck = run("r4", started_hours=1.5)
    assert service.exchange_state() == {"state": "broken", "at": stuck.started_at}
