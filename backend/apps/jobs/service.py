"""Фоновые задания: постановка в очередь и исполнение.

Модуль ставит задание вызовом enqueue. Служба worker (команда runjobs) берёт задание и зовёт
обработчик. Обработчик объявляет декоратор handler в файле service.py своего модуля.

Данные задания — только номера записей. Текст клиентов и ключи в задание не идут.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, time, timedelta

from django.db import IntegrityError, transaction
from django.db.models import Count, Exists, F, Max, Min, OuterRef, Q
from django.utils import timezone

from .models import Beat, Gap, Job

log = logging.getLogger(__name__)

State = Job.State
LIVE = (State.QUEUED, State.RUNNING)
# Задание «идёт» дольше этого времени: служба упала посреди работы.
STALE = timedelta(minutes=10)
# Пауза до повтора после ошибки обработчика: 1-й повтор, 2-й повтор, все следующие.
BACKOFF = (30, 120, 600)
# Обработчик переносит задание (Later) не больше этого числа раз.
MAX_WAITS = 200
# Служба отмечается раз в несколько секунд. Отметка старше — служба не работает.
BEAT_LIMIT = timedelta(seconds=60)
KEEP_DONE = timedelta(days=7)
KEEP_FAILED = timedelta(days=30)
# Где искать упавшие задания: самый редкий период — сутки, беда — 2 срока подряд.
FAILING_DAYS = timedelta(days=3)
# Отметки не было дольше — CRM стояла: ПК спал, был выключен или стояли её службы (T102, D-371).
# Обновление и перезапуск короче.
STOOD = timedelta(minutes=10)
# «Мой день» говорит о простое сутки. Простой ночью никого не задел: с 8:00 до 20:00.
STOOD_FRESH = timedelta(days=1)
DAY_FROM, DAY_TO = time(8, 0), time(20, 0)
KEEP_STOOD = timedelta(days=30)
STOOD_SHOWN = 10


class Later(Exception):
    """Обработчик просит запустить задание позже. Попытка не считается."""

    def __init__(self, at: datetime):
        super().__init__("later")
        self.at = at


class Retry(Exception):
    """Обработчик просит повтор с паузой. Код ошибки идёт в задание вместо вида исключения."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class Failed(Exception):
    """Обработчик закрывает задание с кодом ошибки. Повтора нет."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Handler:
    run: Callable[[dict], None]
    attempts: int
    every: int | None
    failed: Callable[[dict, str], None] | None


HANDLERS: dict[str, Handler] = {}


def handler(kind: str, *, attempts: int = 3, every: int | None = None, failed=None):
    """Объявляет обработчик вида заданий.

    attempts — сколько раз система запускает задание при ошибке обработчика.
    every — период в секундах: система сама ставит такое задание снова и снова.
    failed — функция (данные, код): система зовёт её, когда закрывает задание с ошибкой.
    """

    def register(function):
        if kind in HANDLERS:
            raise ValueError(f"Вид заданий {kind} уже имеет обработчик")
        HANDLERS[kind] = Handler(function, attempts, every, failed)
        return function

    return register


def enqueue(
    kind: str,
    payload: dict | None = None,
    *,
    lane: str = "",
    key: str = "",
    run_at: datetime | None = None,
) -> Job:
    """Новое задание. Живое задание с тем же ключом система возвращает без копии."""
    for _ in range(3):
        if key:
            alive = Job.objects.filter(key=key, state__in=LIVE).first()
            if alive is not None:
                return alive
        try:
            with transaction.atomic():
                return Job.objects.create(
                    kind=kind,
                    payload=payload or {},
                    lane=lane,
                    key=key,
                    run_at=run_at or timezone.now(),
                )
        except IntegrityError:
            continue  # другой запрос поставил задание с этим ключом между проверкой и записью
    raise RuntimeError("Задание не поставлено: ключ занят и свободен попеременно")


def cancel(job_id: int) -> bool:
    """Отмена задания в очереди. Начатое задание система не отменяет."""
    done = Job.objects.filter(pk=job_id, state=State.QUEUED).update(
        state=State.CANCELLED, finished_at=timezone.now()
    )
    return done == 1


def drop(kind: str) -> int:
    """Все живые задания вида уходят из очереди. Зовётся, пока служба заданий стоит (D-361)."""
    return Job.objects.filter(kind=kind, state__in=LIVE).update(
        state=State.CANCELLED, finished_at=timezone.now()
    )


def alive_keys(keys: list[str]) -> set[str]:
    """Ключи из списка, по которым есть живое задание."""
    if not keys:
        return set()
    return set(Job.objects.filter(key__in=keys, state__in=LIVE).values_list("key", flat=True))


def alive_jobs(keys: list[str]) -> list[Job]:
    """Живые задания с ключами из списка."""
    if not keys:
        return []
    return list(Job.objects.filter(key__in=keys, state__in=LIVE))


def take(now: datetime | None = None) -> Job | None:
    """Берёт готовое задание и отмечает его «идёт». Полоса отдаёт самое старое, по 1 за раз."""
    now = now or timezone.now()
    running = Job.objects.filter(lane=OuterRef("lane"), state=State.RUNNING)
    older = Job.objects.filter(lane=OuterRef("lane"), state=State.QUEUED, pk__lt=OuterRef("pk"))
    free = Q(lane="") | (Q(~Exists(running)) & Q(~Exists(older)))
    with transaction.atomic():
        job = (
            Job.objects.select_for_update(skip_locked=True)
            .filter(free, state=State.QUEUED, run_at__lte=now)
            .order_by("run_at", "pk")
            .first()
        )
        if job is None:
            return None
        job.state, job.started_at, job.attempts = State.RUNNING, now, job.attempts + 1
        job.save(update_fields=["state", "started_at", "attempts"])
    return job


def _close(job: Job, state: str, error: str = "") -> None:
    Job.objects.filter(pk=job.pk).update(state=state, error=error, finished_at=timezone.now())
    spec = HANDLERS.get(job.kind)
    if state == State.FAILED and spec is not None and spec.failed is not None:
        try:
            spec.failed(job.payload, error)
        except Exception as problem:  # ошибка уборки не роняет службу
            log.error("jobs: уборка %s упала: %s", job.kind, type(problem).__name__)


def _requeue(job: Job, at: datetime, **changes) -> None:
    Job.objects.filter(pk=job.pk).update(state=State.QUEUED, run_at=at, started_at=None, **changes)


def run(job: Job) -> None:
    """Исполняет взятое задание и записывает итог."""
    spec = HANDLERS.get(job.kind)
    if spec is None:
        return _close(job, State.FAILED, "unknown_kind")
    try:
        spec.run(job.payload)
    except Later as wait:
        if job.waits >= MAX_WAITS:
            return _close(job, State.FAILED, "waited_too_long")
        return _requeue(job, wait.at, attempts=F("attempts") - 1, waits=F("waits") + 1)
    except Failed as stop:
        return _close(job, State.FAILED, stop.code[:60])
    except Exception as problem:
        # В журнал идёт вид ошибки. Текст ошибки может нести данные клиента.
        name = (problem.code if isinstance(problem, Retry) else type(problem).__name__)[:60]
        log.error("jobs: %s #%s упало: %s", job.kind, job.pk, name)
        if job.attempts >= spec.attempts:
            return _close(job, State.FAILED, name)
        pause = BACKOFF[min(job.attempts, len(BACKOFF)) - 1]
        return _requeue(job, timezone.now() + timedelta(seconds=pause), error=name)
    return _close(job, State.DONE)


def work_once(now: datetime | None = None) -> bool:
    """Берёт и исполняет 1 задание. False: готовых заданий нет."""
    job = take(now)
    if job is None:
        return False
    run(job)
    return True


def recover(now: datetime | None = None, *, started: bool = False) -> int:
    """Задание «идёт» дольше STALE: служба упала. Оно идёт в очередь или закрывается с ошибкой.

    started — служба только поднялась: всё, что «идёт», оборвано вместе с прежней службой. Ждать
    STALE нельзя: оборванное задание держит свою полосу, номер WhatsApp молчит 10 минут."""
    now = now or timezone.now()
    count = 0
    rows = Job.objects.filter(state=State.RUNNING)
    for job in rows if started else rows.filter(started_at__lt=now - STALE):
        spec = HANDLERS.get(job.kind)
        if spec is None or job.attempts >= spec.attempts:
            _close(job, State.FAILED, "stale")
        else:
            _requeue(job, now, error="stale")
        count += 1
    return count


def _period_key(kind: str) -> str:
    return f"every:{kind}"


def plan(now: datetime | None = None) -> list[Job]:
    """Ставит задания с периодом: 1 живое задание на вид. Срок: конец прошлого запуска + период."""
    now = now or timezone.now()
    made = []
    for kind, spec in HANDLERS.items():
        if spec.every is None:
            continue
        key = _period_key(kind)
        if Job.objects.filter(key=key, state__in=LIVE).exists():
            continue
        last = (
            Job.objects.filter(key=key, finished_at__isnull=False).order_by("-finished_at").first()
        )
        due = last.finished_at + timedelta(seconds=spec.every) if last else now
        made.append(enqueue(kind, key=key, run_at=max(due, now)))
    return made


def beat(now: datetime | None = None) -> None:
    """Отметка службы. Прошлая отметка старая — между ними CRM стояла: простой идёт в запись."""
    now = now or timezone.now()
    with transaction.atomic():
        row = Beat.objects.filter(pk=1).first()
        if row is not None and now - row.seen_at > STOOD:
            Gap.objects.create(since=row.seen_at, until=now)
        Beat.objects.update_or_create(pk=1, defaults={"seen_at": now})


def forget_beat() -> None:
    """База восстановлена из копии: отметка в ней — время копии, а не начало простоя."""
    Beat.objects.all().delete()


def _day_part(gap: Gap) -> timedelta:
    """Сколько простоя пришлось на дневные часы. Дольше 2 суток — это всегда целый день."""
    since, until = timezone.localtime(gap.since), timezone.localtime(gap.until)
    if (until.date() - since.date()).days > 1:
        return until - since
    part = timedelta()
    for day in {since.date(), until.date()}:
        start = timezone.make_aware(datetime.combine(day, DAY_FROM))
        end = timezone.make_aware(datetime.combine(day, DAY_TO))
        part += max(min(until, end) - max(since, start), timedelta())
    return part


def _stood(now: datetime) -> list[dict]:
    """CRM стояла днём и поднялась: клиенты писали, а ответить было некому. 1 строка — о последнем
    таком простое, остальные называет консоль."""
    for gap in Gap.objects.filter(until__gte=now - STOOD_FRESH):
        if _day_part(gap) > STOOD:
            return [{"kind": "stood", "free": None, "at": gap.since, "until": gap.until}]
    return []


def alive(now: datetime | None = None) -> bool:
    """Служба worker отмечалась не позже BEAT_LIMIT назад."""
    row = Beat.objects.filter(pk=1).first()
    return row is not None and (now or timezone.now()) - row.seen_at <= BEAT_LIMIT


def troubles(now: datetime | None = None) -> list[dict]:
    """Беда для «Моего дня» владельца: служба заданий молчит (D-246). Консоль открывают редко."""
    now = now or timezone.now()
    if alive(now):
        return [*_stood(now), *_failing(now)]
    row = Beat.objects.filter(pk=1).first()
    return [{"kind": "jobs", "free": None, "at": row.seen_at if row else None}]


def _failing(now: datetime) -> list[dict]:
    """Служба жива, а задание с периодом падает 2 срока подряд и не меньше часа (T62): оплаты 1С
    не читаются, резерв не снимается. Число «Ошибок за сутки» стояло только в консоли."""
    failed = Job.objects.filter(state=State.FAILED, finished_at__gte=now - FAILING_DAYS)
    names, since = [], []
    for kind in failed.order_by("kind").values_list("kind", flat=True).distinct():
        spec = HANDLERS.get(kind)
        if spec is None or spec.every is None:
            continue
        runs = Job.objects.filter(key=_period_key(kind))
        good = runs.filter(state=State.DONE).aggregate(last=Max("finished_at"))["last"]
        bad = runs.filter(state=State.FAILED).aggregate(
            first=Min("finished_at"), last=Max("finished_at")
        )
        if bad["last"] is None or (good and good > bad["last"]):
            continue
        start = good or bad["first"]
        if now - start >= timedelta(seconds=max(3600, 2 * spec.every)):
            names.append(kind)
            since.append(start)
    return [{"kind": "job_fails", "free": None, "at": min(since), "jobs": names}] if names else []


def tick(now: datetime | None = None) -> None:
    """Шаг службы: отметка, возврат зависших заданий, задания с периодом."""
    beat(now)
    recover(now)
    plan(now)


def overview(now: datetime | None = None) -> dict:
    """Состояние очереди для консоли платформы. Данные заданий консоль не показывает."""
    now = now or timezone.now()
    row = Beat.objects.filter(pk=1).first()
    counts = dict(Job.objects.filter(state__in=LIVE).values_list("state").annotate(n=Count("pk")))
    day = now - timedelta(days=1)
    failed = Job.objects.filter(state=State.FAILED, finished_at__gte=day)
    return {
        "worker_alive": alive(now),
        "worker_seen_at": row.seen_at if row else None,
        "queued": counts.get(State.QUEUED, 0),
        "running": counts.get(State.RUNNING, 0),
        "failed_day": failed.count(),
        "last_failed": [
            {"kind": job.kind, "error": job.error, "finished_at": job.finished_at}
            for job in failed.order_by("-finished_at")[:10]
        ],
        "stood": list(
            Gap.objects.filter(until__gte=now - KEEP_STOOD).values("since", "until")[:STOOD_SHOWN]
        ),
    }


@handler("jobs.prune", every=3600)
def prune(payload: dict) -> None:
    """Очередь не растёт без границы: закрытые задания живут 7 дней, ошибки и простои — 30 дней."""
    now = timezone.now()
    Job.objects.filter(
        state__in=(State.DONE, State.CANCELLED), finished_at__lt=now - KEEP_DONE
    ).delete()
    Job.objects.filter(state=State.FAILED, finished_at__lt=now - KEEP_FAILED).delete()
    Gap.objects.filter(until__lt=now - KEEP_STOOD).delete()
