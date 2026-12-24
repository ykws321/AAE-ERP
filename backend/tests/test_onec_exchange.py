"""Состояние обмена с 1С (S47, D-187): ok, late, broken, never — по каждой базе."""

from datetime import timedelta

from django.utils import timezone

from apps.onec import service
from apps.onec.models import ConnectorToken, SyncRun

from .conftest import do_login


def run(name, *, started_min, finished_min=None, token=None):
    """Прогон: начат и закончен столько-то минут назад."""
    now = timezone.now()
    SyncRun.objects.create(run=name, token=token)
    finished = now - timedelta(minutes=finished_min) if finished_min is not None else None
    SyncRun.objects.filter(run=name).update(started_at=now - timedelta(minutes=started_min),
                                            finished_at=finished)  # fmt: skip
    return SyncRun.objects.get(run=name)


def token(name, base):
    service.issue_token(name, base)
    return ConnectorToken.objects.get(name=name)


def test_exchange_state_follows_last_run(db):
    assert service.exchange_state() == {"state": "never", "at": None, "base": None}
    # Идёт первый прогон: законченных нет.
    run("r0", started_min=6)
    assert service.exchange_state()["state"] == "never"
    SyncRun.objects.all().delete()
    # Задание идёт каждые 5 минут: 18 минут без законченного прогона — обмен стоит.
    done = run("r1", started_min=20, finished_min=18)
    assert service.exchange_state() == {"state": "late", "at": done.finished_at, "base": "main"}
    fresh = run("r2", started_min=8, finished_min=7)
    assert service.exchange_state() == {"state": "ok", "at": fresh.finished_at, "base": "main"}
    # Идёт новый прогон: состояние — по последнему законченному.
    run("r3", started_min=2)
    assert service.exchange_state()["state"] == "ok"
    # Последний прогон без конца дольше часа: обмен прервался.
    SyncRun.objects.all().delete()
    run("r4", started_min=80, finished_min=79)
    stuck = run("r5", started_min=70)
    assert service.exchange_state() == {"state": "broken", "at": stuck.started_at, "base": "main"}


def test_a_silent_second_base_makes_the_exchange_late(db):
    main, second = token("office-pc", "main"), token("office-pc-2", "second")
    run("m1", started_min=4, finished_min=3, token=main)
    quiet = run("s1", started_min=42, finished_min=40, token=second)
    # Официальная читается, вторая база молчит 40 минут: экран говорит «стоит» про вторую.
    assert service.exchange_state() == {"state": "late", "at": quiet.finished_at, "base": "second"}
    fresh = run("s2", started_min=5, finished_min=4, token=second)
    assert service.exchange_state() == {"state": "ok", "at": fresh.finished_at, "base": "second"}
    # Ключ второй базы отключён: её прогоны больше не считаются.
    run("s3", started_min=50, finished_min=49, token=second)
    SyncRun.objects.filter(run="s2").delete()
    ConnectorToken.objects.filter(pk=second.pk).update(is_active=False)
    assert service.exchange_state()["base"] == "main"


def test_stock_time_is_the_time_of_the_base_read_earlier(db):
    """Остаток второй базы стоял под временем официальной: «Остатки 1С на 12:45» было неправдой."""
    assert service.last_read_at() is None and service.silent_since() is None
    main, second = token("office-pc", "main"), token("office-pc-2", "second")
    fresh = run("m1", started_min=4, finished_min=3, token=main)
    assert service.last_read_at() == fresh.finished_at  # вторую ещё не читали
    assert service.silent_since() is None
    old = run("s1", started_min=42, finished_min=40, token=second)
    assert service.last_read_at() == service.silent_since() == old.finished_at
    # Прогон прервался: CRM знает 1С по последнему законченному, а не по началу прерванного.
    SyncRun.objects.filter(run="s1").delete()
    done = run("s2", started_min=95, finished_min=94, token=second)
    run("s3", started_min=80, token=second)
    assert service.silent_since() == done.finished_at


def test_known_day_stops_with_the_exchange(db):
    today = timezone.localdate()
    assert service.known_day() == today  # 1С не подключали: дни идут
    run("r1", started_min=5, finished_min=4)
    assert service.known_day() == today
    SyncRun.objects.all().delete()
    run("r2", started_min=3 * 24 * 60 + 5, finished_min=3 * 24 * 60)
    assert service.known_day() == today - timedelta(days=3)


def test_every_screen_with_1c_data_can_ask_if_the_exchange_stands(client, make_user):
    url = "/api/v1/exchange/late"
    old = run("r1", started_min=42, finished_min=40)
    for role in ("manager", "accountant", "storekeeper", "marketer", "cashier", "purchaser"):
        do_login(client, make_user(f"{role}@example.kz", role=role).email)
        answer = client.get(url)
        assert answer.status_code == 200, role
        assert answer.json()["since"][:19] == old.finished_at.isoformat()[:19]
    client.logout()
    assert client.get(url).status_code == 401
    run("r2", started_min=5, finished_min=4)
    do_login(client, "manager@example.kz")
    assert client.get(url).json() == {"since": None}
