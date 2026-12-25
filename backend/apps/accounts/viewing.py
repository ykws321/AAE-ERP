"""«Смотреть как» (S96, D-196): владелец платформы и директор видят экран сотрудника.

Только чтение, и держит его база: запрос идёт в транзакции READ ONLY. Начало подтверждает код
приложения того, кто смотрит. Начало и конец пишутся в журнал, сотрудник видит их в профиле."""

from datetime import timedelta

from django.db import InternalError, connection, transaction
from django.http import JsonResponse
from django.utils import timezone

from apps.audit.service import record

from .models import LoginSession, Role, User, ViewAs
from .permissions import beyond

VIEWERS = (Role.PLATFORM_OWNER, Role.DIRECTOR)
MINUTES = 60  # просмотр кончается сам: забытое окно не остаётся открытым на чужом экране
KEEP_DAYS = 365
SHOWN = 20
READ = ("GET", "HEAD", "OPTIONS")
# Расчёт по составу из тела запроса: ничего не пишет и никуда не шлёт. Предпросмотра сайта здесь
# нет: он отправляет черновик на сайт, а транзакция READ ONLY чужую службу не остановит.
COUNTS = ("/api/v1/prices/preview", "/api/v1/campaigns/preview")
# Профиль сотрудника — его личное: входы, Telegram, код. В просмотре он закрыт и на чтение.
CLOSED = "/api/v1/account/"


def may(viewer: User, target: User) -> bool:
    """Кто кого смотрит. Раздел, снятый у руководителя, он не увидит и чужими глазами (S97)."""
    return (
        viewer.role in VIEWERS
        and viewer.pk != target.pk
        and target.is_active
        and target.role not in (Role.PLATFORM_OWNER, Role.AGENT)
        and not beyond(viewer, target)
    )


def start(actor: User, target: User, login: LoginSession, *, request) -> None:
    """Начинает просмотр: код actor уже проверен, may() уже ответил «да»."""
    now = timezone.now()
    close_overdue()
    ViewAs.objects.filter(started_at__lt=now - timedelta(days=KEEP_DAYS)).delete()
    with transaction.atomic():
        login.view = ViewAs.objects.create(viewer=actor, target=target, started_at=now)
        login.save(update_fields=["view"])
        record("access.view_started", actor=actor, request=request, obj=target,
               data={"email": target.email})  # fmt: skip


def _until(view: ViewAs):
    return view.started_at + timedelta(minutes=MINUTES)


def _end(view: ViewAs, *, request=None) -> None:
    """Конец пишется 1 раз. Забытый просмотр кончился по своему сроку, а не сейчас."""
    ended = min(timezone.now(), _until(view))
    if ViewAs.objects.filter(pk=view.pk, ended_at=None).update(ended_at=ended):
        record("access.view_ended", actor=view.viewer, request=request, obj=view.target,
               data={"email": view.target.email})  # fmt: skip


def finish(login: LoginSession, *, request=None) -> None:
    """Конец просмотра: кнопка, срок, выход, блокировка, закрытый вход, снятое право."""
    if login.view is not None:
        view, login.view = login.view, None
        LoginSession.objects.filter(pk=login.pk).update(view=None)
        _end(view, request=request)


def close_overdue() -> None:
    """Браузер закрыли, не закончив просмотр: конец пишется при следующем входе любого человека."""
    since = timezone.now() - timedelta(minutes=MINUTES)
    rows = ViewAs.objects.filter(ended_at=None, started_at__lte=since)
    for view in rows.select_related("viewer", "target"):
        LoginSession.objects.filter(view=view).update(view=None)
        _end(view)


def _over(view: ViewAs) -> bool:
    """Срок вышел или право изменилось во время просмотра."""
    return timezone.now() >= _until(view) or not may(view.viewer, view.target)


def respond(request, login: LoginSession, get_response):
    """Запрос в просмотре: человек запроса — сотрудник, запись закрыта базой."""
    if _over(login.view):
        finish(login, request=request)
        return JsonResponse({"error": "view_over"}, status=409)
    reads = request.method in READ or (request.method == "POST" and request.path in COUNTS)
    if not reads or request.path.startswith(CLOSED):
        return _refuse()
    viewer, target = login.view.viewer, login.view.target
    request.user = target
    target.viewed = True  # второй фактор уже прошёл тот, кто смотрит
    target.view_log = []
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION READ ONLY")
        response = get_response(request)
        transaction.set_rollback(True)  # записей нет: сохранять нечего
    for row in target.view_log:
        row["data"] = {**row["data"], "viewed_as": target.email}
        record(**row, actor=viewer, request=request)
    return response


def _refuse() -> JsonResponse:
    return JsonResponse({"error": "view_only"}, status=403)


def on_exception(problem: Exception) -> JsonResponse | None:
    """База отказала в записи: «cannot execute … in a read-only transaction», код 25006."""
    refused = getattr(problem.__cause__, "sqlstate", "") == "25006"
    return _refuse() if isinstance(problem, InternalError) and refused else None


def seen(user: User) -> list[dict]:
    """Кто смотрел экран этого человека: свежие сверху."""
    now = timezone.now()
    rows = ViewAs.objects.filter(target=user).select_related("viewer").order_by("-id")[:SHOWN]
    return [
        {
            "viewer": row.viewer.get_full_name() or row.viewer.email,
            "started_at": row.started_at,
            "ended_at": row.ended_at or (_until(row) if _until(row) <= now else None),
        }
        for row in rows
    ]
