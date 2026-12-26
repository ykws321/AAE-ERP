"""Фоновые задания: очередь, полосы, ключи, повторы, зависшие задания, задания с периодом."""

import signal
import threading
from datetime import datetime, timedelta

import pytest
from django.core.management import call_command
from django.db import OperationalError, close_old_connections
from django.utils import timezone

from apps.jobs import service
from apps.jobs.management.commands import runjobs
from apps.jobs.models import Beat, Gap, Job

State = Job.State


@pytest.fixture
def kinds(monkeypatch):
    """Обработчики теста: вид → функция. Настоящие обработчики тест не трогает."""
    calls = []

    def add(kind, function=None, **options):
        def run(payload):
            calls.append((kind, payload))
            if function is not None:
                function(payload)

        spec = service.Handler(
            run, options.get("attempts", 3), options.get("every"), options.get("failed")
        )
        monkeypatch.setitem(service.HANDLERS, kind, spec)

    add.calls = calls
    return add


def state(job):
    return Job.objects.get(pk=job.pk)


@pytest.fixture
def worker(monkeypatch):
    """Настоящая служба: заданий с периодом нет, шаги короткие, сигналы вернутся на место."""
    for kind in list(service.HANDLERS):
        monkeypatch.delitem(service.HANDLERS, kind)
    monkeypatch.setattr(runjobs, "TICK", 0.05)
    monkeypatch.setattr(runjobs, "IDLE", 0.05)
    keep = {name: signal.getsignal(name) for name in (signal.SIGTERM, signal.SIGINT)}
    # Служба, которая не взяла задание, иначе работала бы вечно: тест обязан упасть, а не висеть.
    guard = threading.Timer(15, signal.raise_signal, [signal.SIGTERM])
    guard.start()
    yield lambda threads: call_command("runjobs", threads=threads)
    guard.cancel()
    for name, old in keep.items():
        signal.signal(name, old)


@pytest.mark.django_db
def test_job_runs_once_and_closes(kinds):
    kinds("t.ok")
    job = service.enqueue("t.ok", {"message": 7})
    assert (job.state, job.attempts, job.lane, job.key) == (State.QUEUED, 0, "", "")
    assert service.work_once() is True
    done = state(job)
    assert (done.state, done.attempts, done.error) == (State.DONE, 1, "")
    assert done.started_at is not None and done.finished_at is not None
    assert kinds.calls == [("t.ok", {"message": 7})]
    assert service.work_once() is False and len(kinds.calls) == 1


@pytest.mark.django_db
def test_jobs_without_a_lane_run_side_by_side(kinds):
    kinds("t.ok")
    first, second = service.enqueue("t.ok"), service.enqueue("t.ok")
    assert service.take().pk == first.pk
    assert service.take().pk == second.pk  # 1-е задание ещё идёт: пустая полоса не очередь


@pytest.mark.django_db
def test_job_waits_for_its_time(kinds):
    kinds("t.ok")
    now = timezone.now()
    job = service.enqueue("t.ok", run_at=now + timedelta(seconds=30))
    assert service.take(now + timedelta(seconds=29)) is None
    taken = service.take(now + timedelta(seconds=30))
    assert taken.pk == job.pk and taken.state == State.RUNNING and taken.attempts == 1


@pytest.mark.django_db
def test_one_live_job_per_key(kinds):
    kinds("t.ok")
    first = service.enqueue("t.ok", key="transcribe:5")
    assert service.enqueue("t.ok", key="transcribe:5").pk == first.pk  # в очереди
    service.take()
    assert service.enqueue("t.ok", key="transcribe:5").pk == first.pk  # идёт
    assert service.alive_keys(["transcribe:5", "transcribe:6"]) == {"transcribe:5"}
    service.run(first)
    assert service.alive_keys(["transcribe:5"]) == set() and service.alive_keys([]) == set()
    second = service.enqueue("t.ok", key="transcribe:5")  # прошлое закрыто: новое задание
    assert second.pk != first.pk
    assert service.enqueue("t.ok").pk != service.enqueue("t.ok").pk  # без ключа копии разрешены


@pytest.mark.django_db
def test_lane_gives_the_oldest_job_one_at_a_time(kinds):
    kinds("t.ok")
    now = timezone.now()
    first = service.enqueue("t.ok", lane="wa1", run_at=now + timedelta(seconds=60))
    second = service.enqueue("t.ok", lane="wa1", run_at=now)
    other = service.enqueue("t.ok", lane="wa2", run_at=now)
    free = service.enqueue("t.ok", run_at=now)
    # 2-е задание полосы ждёт 1-е, хотя его время пришло. Другая полоса и задание без полосы идут.
    assert [service.take(now).pk, service.take(now).pk] == [other.pk, free.pk]
    assert service.take(now) is None
    later = now + timedelta(seconds=60)
    assert service.take(later).pk == first.pk
    assert service.take(later) is None  # 1-е задание идёт: полоса занята
    service.run(state(first))
    assert service.take(later).pk == second.pk


@pytest.mark.django_db
def test_closed_jobs_do_not_block_the_lane(kinds):
    kinds("t.ok")
    old = service.enqueue("t.ok", lane="wa1")
    assert service.cancel(old.pk) is True and state(old).state == State.CANCELLED
    assert service.cancel(old.pk) is False  # отмена только из очереди
    new = service.enqueue("t.ok", lane="wa1")
    taken = service.take()
    assert taken.pk == new.pk
    assert service.cancel(new.pk) is False and state(new).state == State.RUNNING


@pytest.mark.django_db
def test_later_moves_the_job_without_an_attempt(kinds, monkeypatch):
    at = timezone.now() + timedelta(minutes=5)

    def busy(payload):
        raise service.Later(at)

    kinds("t.later", busy)
    job = service.enqueue("t.later")
    service.work_once()
    moved = state(job)
    assert (moved.state, moved.run_at, moved.attempts, moved.waits) == (State.QUEUED, at, 0, 1)
    assert moved.started_at is None and service.take() is None
    monkeypatch.setattr(service, "MAX_WAITS", 1)
    service.work_once(at)  # перенос сверх границы закрывает задание
    assert (state(job).state, state(job).error) == (State.FAILED, "waited_too_long")


@pytest.mark.django_db
def test_failed_closes_the_job_and_calls_cleanup(kinds):
    seen = []

    def stop(payload):
        raise service.Failed("voice_empty")

    kinds("t.fail", stop, failed=lambda payload, code: seen.append((payload, code)))
    job = service.enqueue("t.fail", {"message": 3})
    service.work_once()
    closed = state(job)
    assert (closed.state, closed.error, closed.attempts) == (State.FAILED, "voice_empty", 1)
    assert seen == [({"message": 3}, "voice_empty")] and service.take() is None
    kinds("t.fine", failed=lambda payload, code: seen.append("лишний вызов"))
    service.enqueue("t.fine")
    service.work_once()
    assert len(seen) == 1  # уборка идёт только после ошибки


@pytest.mark.django_db
def test_error_repeats_with_a_pause_then_fails(kinds):
    seen = []

    def broken(payload):
        raise ConnectionError("секретный текст клиента")

    kinds("t.err", broken, attempts=2, failed=lambda payload, code: seen.append(code))
    job = service.enqueue("t.err")
    before = timezone.now()
    service.work_once()
    first = state(job)
    assert (first.state, first.attempts, first.error) == (State.QUEUED, 1, "ConnectionError")
    pause = (first.run_at - before).total_seconds()
    assert service.BACKOFF[0] <= pause <= service.BACKOFF[0] + 5 and seen == []
    assert service.take() is None  # пауза ещё идёт
    service.work_once(first.run_at)
    last = state(job)
    assert (last.state, last.attempts, last.error) == (State.FAILED, 2, "ConnectionError")
    assert seen == ["ConnectionError"]  # текст ошибки в задание не попал


@pytest.mark.django_db
def test_retry_keeps_the_code_of_the_handler(kinds):
    def down(payload):
        raise service.Retry("transcriber_down")

    kinds("t.retry", down, attempts=2)
    job = service.enqueue("t.retry")
    service.work_once()
    assert (state(job).state, state(job).error) == (State.QUEUED, "transcriber_down")
    service.work_once(state(job).run_at)
    assert (state(job).state, state(job).error) == (State.FAILED, "transcriber_down")


@pytest.mark.django_db
def test_backoff_grows_and_stops_at_the_last_step(kinds):
    def broken(payload):
        raise ValueError

    kinds("t.err", broken, attempts=5)
    job = service.enqueue("t.err")
    pauses = []
    for _ in range(4):
        before = timezone.now()
        service.work_once(timezone.now() + timedelta(days=1))
        pauses.append(round((state(job).run_at - before).total_seconds()))
    assert pauses == [30, 120, 600, 600]


@pytest.mark.django_db
def test_unknown_kind_and_broken_cleanup(kinds):
    job = service.enqueue("t.nobody")
    service.work_once()
    assert (state(job).state, state(job).error) == (State.FAILED, "unknown_kind")

    def stop(payload):
        raise service.Failed("x" * 80)

    def cleanup(payload, code):
        raise RuntimeError("уборка упала")

    kinds("t.fail", stop, failed=cleanup)
    job = service.enqueue("t.fail")
    assert service.work_once() is True  # ошибка уборки не роняет службу
    assert state(job).state == State.FAILED and len(state(job).error) == 60


@pytest.mark.django_db
def test_stale_job_returns_or_fails(kinds):
    seen = []
    kinds("t.safe", attempts=3)
    kinds("t.once", attempts=1, failed=lambda payload, code: seen.append(code))
    now = timezone.now()
    safe, once, fresh = (
        service.enqueue("t.safe"),
        service.enqueue("t.once"),
        service.enqueue("t.safe"),
    )
    old = now - service.STALE - timedelta(seconds=1)
    Job.objects.filter(pk__in=(safe.pk, once.pk)).update(
        state=State.RUNNING, started_at=old, attempts=1
    )
    Job.objects.filter(pk=fresh.pk).update(
        state=State.RUNNING, started_at=now - service.STALE + timedelta(seconds=5), attempts=1
    )
    assert service.recover(now) == 2
    back = state(safe)
    assert (back.state, back.error, back.run_at, back.started_at) == (
        State.QUEUED,
        "stale",
        now,
        None,
    )
    assert (state(once).state, state(once).error) == (State.FAILED, "stale")  # повтор опасен
    assert seen == ["stale"] and state(fresh).state == State.RUNNING
    assert service.recover(now) == 0
    # Служба поднялась заново: оборванное минуту назад задание не держит полосу 10 минут.
    assert service.recover(now, started=True) == 1 and state(fresh).state == State.QUEUED


@pytest.mark.django_db
def test_periodic_job_has_one_live_copy(kinds, monkeypatch):
    for kind in list(service.HANDLERS):
        monkeypatch.delitem(service.HANDLERS, kind)
    kinds("t.tick", every=300)
    kinds("t.ok")
    now = timezone.now()
    made = service.plan(now)
    assert [(job.kind, job.key, job.run_at) for job in made] == [("t.tick", "every:t.tick", now)]
    assert service.plan(now) == []  # живое задание есть
    service.work_once(now)
    done = Job.objects.get(kind="t.tick")
    again = service.plan(now)
    assert len(again) == 1 and again[0].pk != done.pk
    assert again[0].run_at == done.finished_at + timedelta(seconds=300)
    late = done.finished_at + timedelta(hours=2)
    Job.objects.filter(pk=again[0].pk).delete()
    assert service.plan(late)[0].run_at == late  # срок давно прошёл: задание идёт сейчас


@pytest.mark.django_db
def test_prune_keeps_fresh_and_live_jobs(kinds):
    kinds("t.ok")
    now = timezone.now()

    def make(state_, age):
        job = service.enqueue("t.ok")
        Job.objects.filter(pk=job.pk).update(state=state_, finished_at=now - age)
        return job.pk

    day = timedelta(days=1)
    gone = {
        make(State.DONE, service.KEEP_DONE + day),
        make(State.CANCELLED, service.KEEP_DONE + day),
        make(State.FAILED, service.KEEP_FAILED + day),
    }
    kept = {
        make(State.DONE, service.KEEP_DONE - day),
        make(State.FAILED, service.KEEP_DONE + day),
        make(State.FAILED, service.KEEP_FAILED - day),
        make(State.QUEUED, service.KEEP_FAILED + day),
        make(State.RUNNING, service.KEEP_FAILED + day),
    }
    service.prune({})
    left = set(Job.objects.values_list("pk", flat=True))
    assert left == kept and not left & gone
    assert service.HANDLERS["jobs.prune"].every == 3600


@pytest.mark.django_db
def test_beat_overview_and_check(kinds):
    kinds("t.ok")
    now = timezone.now()
    assert service.alive(now) is False and service.overview(now)["worker_seen_at"] is None
    assert service.troubles(now) == [{"kind": "jobs", "free": None, "at": None}]
    service.beat(now)
    service.beat(now)
    assert Beat.objects.count() == 1
    assert service.alive(now + service.BEAT_LIMIT) is True
    late = now + service.BEAT_LIMIT + timedelta(seconds=1)
    assert service.alive(late) is False
    # Владелец узнаёт об этом в «Моём дне», с временем последней отметки (D-246).
    assert service.troubles(now + service.BEAT_LIMIT) == []
    assert service.troubles(late) == [{"kind": "jobs", "free": None, "at": now}]
    queued, running = service.enqueue("t.ok"), service.enqueue("t.ok")
    Job.objects.filter(pk=running.pk).update(state=State.RUNNING)
    bad = [service.enqueue("t.ok", {"message": 1}) for _ in range(2)]
    Job.objects.filter(pk=bad[0].pk).update(
        state=State.FAILED, error="gateway_down", finished_at=now - timedelta(hours=1)
    )
    Job.objects.filter(pk=bad[1].pk).update(
        state=State.FAILED, error="old", finished_at=now - timedelta(days=2)
    )
    view = service.overview(now)
    assert (view["worker_alive"], view["worker_seen_at"]) == (True, now)
    assert (view["queued"], view["running"], view["failed_day"]) == (1, 1, 1)
    assert view["last_failed"] == [
        {"kind": "t.ok", "error": "gateway_down", "finished_at": now - timedelta(hours=1)}
    ]
    assert queued.pk  # данные задания консоль не получает: ключа payload в ответе нет

    with pytest.raises(SystemExit) as exit_:
        call_command("runjobs", check=True)
    assert exit_.value.code == 0
    Beat.objects.update(seen_at=now - service.BEAT_LIMIT - timedelta(seconds=5))
    with pytest.raises(SystemExit) as exit_:
        call_command("runjobs", check=True)
    assert exit_.value.code == 1


@pytest.mark.django_db
def test_command_once_runs_due_jobs(kinds):
    kinds("t.ok")
    now = timezone.now()
    due = [service.enqueue("t.ok", {"n": n}) for n in range(3)]
    wait = service.enqueue("t.ok", run_at=now + timedelta(hours=1))
    call_command("runjobs", once=True)
    assert [state(job).state for job in due] == [State.DONE] * 3
    assert state(wait).state == State.QUEUED and service.alive() is True


@pytest.mark.django_db(transaction=True)
def test_new_worker_takes_the_broken_job_and_finishes_it_on_stop(worker, kinds, monkeypatch):
    """Обновление CRM посреди отправки: прежняя служба убита, новая берёт её задание сразу, а сама
    при остановке заканчивает начатое и нового не берёт."""
    seen = []

    def work(payload):
        seen.append(("начал", payload["n"]))
        signal.raise_signal(signal.SIGTERM)
        threading.Event().wait(0.3)
        seen.append(("закончил", payload["n"]))

    kinds("t.lane", work)
    broken, after = (service.enqueue("t.lane", {"n": n}, lane="wa1") for n in (1, 2))
    Job.objects.filter(pk=broken.pk).update(
        state=State.RUNNING, started_at=timezone.now(), attempts=1
    )
    real, calls = service.recover, []

    def recover(*args, **how):
        calls.append(how)
        if len(calls) == 1:
            raise OperationalError("база ещё поднимается")
        return real(*args, **how)

    monkeypatch.setattr(service, "recover", recover)
    worker(2)
    assert calls[:2] == [{"started": True}] * 2
    assert seen == [("начал", 1), ("закончил", 1)]
    assert (state(broken).state, state(broken).attempts) == (State.DONE, 2)
    assert (state(after).state, state(after).attempts) == (State.QUEUED, 0)


@pytest.mark.django_db(transaction=True)
def test_stop_has_one_deadline_for_all_threads(worker, kinds, monkeypatch):
    """Docker ждёт 40 секунд. 4 долгих дела по 30 секунд подряд — служба убита, не остановлена."""
    free, busy = threading.Event(), threading.Barrier(4)

    def hang(payload):
        if busy.wait(20) == 0:
            signal.raise_signal(signal.SIGTERM)
        free.wait(30)

    kinds("t.hang", hang)
    waits = []

    class Clock:
        now = 100.0

        @classmethod
        def monotonic(cls):
            return cls.now

    class Thread(threading.Thread):
        def join(self, timeout=None):
            if timeout is None:
                return super().join(20)
            waits.append(timeout)
            Clock.now += timeout  # поток не закончил: срок прошёл

    monkeypatch.setattr(runjobs, "time", Clock)
    monkeypatch.setattr(runjobs.threading, "Thread", Thread)
    for _ in range(4):
        service.enqueue("t.hang")
    before = set(threading.enumerate())
    try:
        worker(4)
    finally:
        free.set()
        for thread in set(threading.enumerate()) - before:
            thread.join()
    assert waits == [runjobs.FINISH, 0, 0, 0]


def test_handler_kind_has_one_function():
    with pytest.raises(ValueError, match="jobs.prune"):
        service.handler("jobs.prune")(lambda payload: None)
    assert service.HANDLERS["jobs.prune"].run is service.prune


@pytest.mark.django_db(transaction=True)
def test_two_workers_never_take_one_lane_together(kinds):
    """Настоящая гонка: 4 потока берут задания 1 полосы. В работе всегда не больше 1 задания."""
    active, peak, order = [], [], []
    guard = threading.Lock()

    def slow(payload):
        with guard:
            active.append(payload["n"])
            peak.append(len(active))
            order.append(payload["n"])
        threading.Event().wait(0.02)
        with guard:
            active.remove(payload["n"])

    kinds("t.lane", slow)
    for n in range(8):
        service.enqueue("t.lane", {"n": n}, lane="wa1")

    def worker():
        try:
            for _ in range(60):
                if (
                    not service.work_once()
                    and not Job.objects.filter(state__in=service.LIVE).exists()
                ):
                    return
                threading.Event().wait(0.005)
        finally:
            close_old_connections()

    pool = [threading.Thread(target=worker) for _ in range(4)]
    for thread in pool:
        thread.start()
    for thread in pool:
        thread.join(timeout=30)
    assert order == list(range(8)) and max(peak) == 1
    assert Job.objects.filter(state=State.DONE).count() == 8


@pytest.mark.django_db
def test_periodic_job_that_keeps_failing_becomes_a_trouble(kinds):
    """Служба жива, а задание падает каждый раз: оплаты 1С не читались бы молча (T62)."""
    kinds("t.fast", every=60)
    kinds("t.slow", every=6 * 3600)
    kinds("t.hand", every=60)
    kinds("t.once")
    now = timezone.now()
    service.beat(now)

    def close(kind, state, hours, key=None):
        key = f"every:{kind}" if key is None else key
        at = now - timedelta(hours=hours)
        return Job.objects.create(kind=kind, key=key, state=state, finished_at=at, run_at=at)

    def found():
        rows = service.troubles(now)
        return [(row["jobs"], (now - row["at"]) / timedelta(hours=1)) for row in rows]

    close("t.once", State.FAILED, 2, key="")  # разовое задание говорит о себе само
    close("t.once", State.FAILED, 2)  # раньше шло по сроку, теперь — нет
    close("t.hand", State.FAILED, 2, key="")  # запуск вручную: отказ видит тот, кто нажал
    close("t.gone", State.FAILED, 2)  # вида больше нет
    good = close("t.fast", State.DONE, 0.9)
    close("t.fast", State.FAILED, 0.5)
    assert found() == []  # меньше часа: следующий запуск может пройти
    Job.objects.filter(pk=good.pk).update(finished_at=now - timedelta(hours=1.5))
    assert found() == [(["t.fast"], 1.5)]
    # Редкое задание: беда — 2 срока подряд, а не 1.
    slow = close("t.slow", State.DONE, 11)
    close("t.slow", State.FAILED, 1)
    assert found() == [(["t.fast"], 1.5)]
    Job.objects.filter(pk=slow.pk).update(finished_at=now - timedelta(hours=13))
    assert found() == [(["t.fast", "t.slow"], 13)]
    # Ни одного удачного запуска: время — от первого отказа.
    slow.delete()
    close("t.slow", State.FAILED, 20)
    assert found() == [(["t.fast", "t.slow"], 20)]
    # После отказа задание прошло: беды нет, даже если компьютер потом стоял выключенным.
    close("t.slow", State.DONE, 0.8)
    assert found() == [(["t.fast"], 1.5)]
    close("t.fast", State.DONE, 0.1)
    assert found() == []
    # Компьютер стоял выключенным: последний запуск прошёл, новых ещё не было.
    Job.objects.filter(kind="t.fast", state=State.DONE).delete()
    Job.objects.filter(kind="t.fast").update(finished_at=now - timedelta(hours=5))
    close("t.fast", State.DONE, 4)
    assert found() == []
    # Служба молчит: 1 строка, а не 2 об одном.
    Job.objects.filter(kind="t.fast", state=State.DONE).delete()
    close("t.fast", State.FAILED, 2)
    assert [row["kind"] for row in service.troubles(now)] == ["job_fails"]
    late = now + service.BEAT_LIMIT + timedelta(seconds=1)
    assert [row["kind"] for row in service.troubles(late)] == ["jobs"]


def almaty(day: int, hour: int, minute: int = 0) -> datetime:
    return timezone.make_aware(datetime(2026, 12, day, hour, minute))


@pytest.mark.django_db
def test_crm_records_how_long_it_stood():
    """20.12 ПК с CRM спал 8 часов, 8 сообщений клиентов ждали, и никто об этом не узнал (T102)."""
    service.beat(almaty(20, 9))
    service.beat(almaty(20, 9) + service.STOOD)  # обновление и перезапуск — не простой
    assert Gap.objects.count() == 0
    slept, woke = almaty(20, 9) + service.STOOD, almaty(20, 17, 34)
    service.beat(woke)
    service.beat(woke + timedelta(seconds=5))
    now = woke + timedelta(seconds=5)
    assert service.troubles(now) == [{"kind": "stood", "free": None, "at": slept, "until": woke}]
    assert service.overview(now)["stood"] == [{"since": slept, "until": woke}]
    # Сутки спустя «Мой день» молчит, консоль помнит 30 дней.
    later = woke + service.STOOD_FRESH + timedelta(minutes=1)
    Beat.objects.update(seen_at=later)
    assert service.troubles(later) == [] and len(service.overview(later)["stood"]) == 1
    Gap.objects.update(until=timezone.now() - service.KEEP_STOOD - timedelta(minutes=1))
    service.prune({})
    assert Gap.objects.count() == 0


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("since", "until", "shown"),
    [
        (almaty(20, 20), almaty(21, 8), False),  # ночь
        (almaty(20, 19, 50), almaty(21, 8), False),  # ПК выключили за 10 минут до конца дня
        (almaty(20, 19, 49), almaty(21, 8), True),
        (almaty(20, 23), almaty(21, 8, 11), True),  # утром включили поздно
        (almaty(20, 1), almaty(20, 7), False),
        (almaty(20, 19, 54), almaty(20, 20, 30), False),  # днём — 6 минут, 1 раз
        (almaty(18, 21), almaty(20, 7), True),  # прошёл целый день
        (almaty(20, 12), almaty(20, 12, 30), True),
    ],
)
def test_night_without_crm_is_not_a_trouble(since, until, shown):
    service.beat(since)
    service.beat(until)
    assert [row["kind"] for row in service.troubles(until)] == ["stood"] * shown
    assert len(service.overview(until)["stood"]) == 1  # консоль называет все простои


@pytest.mark.django_db
def test_a_short_night_does_not_hide_the_day_before():
    for hour in (10, 14, 23):
        service.beat(almaty(20, hour))
    service.beat(almaty(21, 2))
    assert Gap.objects.count() == 3
    row = service.troubles(almaty(21, 2))[0]
    assert (row["at"], row["until"]) == (almaty(20, 14), almaty(20, 23))
