"""Входы сотрудников (S95, D-195): где открыт, когда человек работал, блокировка после простоя.

Каждый вход — строка LoginSession, её номер лежит в сессии. Закрыть вход значит закрыть строку:
следующий запрос с того устройства получит 401. Блокирует и открывает экран сервер, а не
браузер: заблокированная сессия не отдаёт данные, даже если её cookie взяли."""

import re
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import logout
from django.contrib.auth.signals import user_logged_in
from django.dispatch import receiver
from django.http import HttpResponseRedirect, JsonResponse
from django.utils import timezone

from apps.audit.service import client_ip, record
from config.errors import ApiProblem

from . import once, viewing
from .models import LoginSession

KEY = "login_session"
KEEP_DAYS = 30  # закрытые и забытые входы дальше не храним: история входов — в журнале
# Что работает при закрытом экране: сам вход и выход, проверка здоровья.
OPEN = ("/api/auth/", "/api/v1/health")

# Порядок важен: Edge, Opera и Яндекс называют себя и Chrome, Chrome называет себя и Safari.
BROWSERS = (
    ("Edg", "Edge"), ("OPR", "Opera"), ("YaBrowser", "Яндекс Браузер"),
    ("SamsungBrowser", "Samsung Internet"), ("Firefox", "Firefox"), ("FxiOS", "Firefox"),
    ("CriOS", "Chrome"), ("Chrome", "Chrome"), ("Safari", "Safari"),
)  # fmt: skip
SYSTEMS = (
    ("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Windows", "Windows"),
    ("Macintosh", "Mac"), ("Linux", "Linux"),
)  # fmt: skip


def device_name(agent: str) -> str:
    """«Chrome, Windows» по заголовку User-Agent. Незнакомое устройство — пустая строка."""

    def first(names) -> str:
        return next((name for mark, name in names if re.search(rf"\b{mark}\b", agent)), "")

    return ", ".join(part for part in (first(BROWSERS), first(SYSTEMS)) if part)


@receiver(user_logged_in, dispatch_uid="accounts.login_session")
def _opened(sender, request, user, **kwargs) -> None:
    """Вход: новая строка. Старые строки человека убираются: таблица не растёт без предела."""
    now = timezone.now()
    LoginSession.objects.filter(user=user, active_at__lt=now - timedelta(days=KEEP_DAYS)).delete()
    once.forget_old()
    row = LoginSession.objects.create(
        user=user,
        device=device_name(request.META.get("HTTP_USER_AGENT", ""))[:80],
        ip=client_ip(request),
        active_at=now,
    )
    request.session[KEY] = row.pk
    viewing.close_overdue()


def _alive(rows):
    """Входы, которые ещё действуют: не закрыты, и срок сессии не вышел."""
    since = timezone.now() - timedelta(seconds=settings.SESSION_COOKIE_AGE)
    return rows.filter(ended_at=None, active_at__gt=since)


def _current(request) -> LoginSession | None:
    rows = LoginSession.objects.filter(user=request.user, pk=request.session.get(KEY))
    return _alive(rows.select_related("view__viewer", "view__target")).first()


def is_locked(row: LoginSession) -> bool:
    """Экран закрыт после простоя. Время действия закрытого входа меняет только unlock."""
    return timezone.now() - row.active_at >= timedelta(minutes=settings.IDLE_LOCK_MINUTES)


class SessionGuard:
    """После AuthenticationMiddleware: закрытый вход выходит, заблокированный данных не отдаёт."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:
            row = request.login_session = _current(request)
            if row is None:
                logout(request)
            elif is_locked(row) and not request.path.startswith(OPEN):
                _lock(row, request)
                if request.path.startswith("/api/"):
                    return JsonResponse({"error": "locked"}, status=423)
                return HttpResponseRedirect("/")
            elif row.view is not None and not request.path.startswith(OPEN):
                return viewing.respond(request, row, self.get_response)
        return self.get_response(request)

    def process_exception(self, request, exception):
        """Просмотр экрана сотрудника (S96): база не дала записать — отказ, а не сбой."""
        return viewing.on_exception(exception)


def _lock(row: LoginSession, request) -> None:
    """Блокировка пишется 1 раз: параллельные запросы экрана не дают копий в журнале."""
    now = timezone.now()
    if LoginSession.objects.filter(pk=row.pk, locked_at=None).update(locked_at=now):
        record("auth.locked", actor=request.user, request=request, data={"device": row.device})
    viewing.finish(row, request=request)


def _need(request) -> LoginSession:
    row = getattr(request, "login_session", None) if request.user.is_authenticated else None
    if row is None:
        raise ApiProblem(401, "unauthorized")
    return row


def touch(request) -> None:
    """Человек работает: срок сессии и простоя начинается заново. Закрытый экран не продлить."""
    row = _need(request)
    if is_locked(row):
        _lock(row, request)
        raise ApiProblem(423, "locked")
    LoginSession.objects.filter(pk=row.pk).update(active_at=timezone.now())
    request.session.modified = True  # срок сессии на сервере считается от последней записи


def locked(request) -> bool:
    return is_locked(_need(request))


def lock_state(request) -> dict:
    """Чей экран закрыт и чем он открывается: кодом приложения, без него — паролем."""
    _need(request)
    user = request.user
    factor = "code" if user.totp_on is not None else "password"
    return {"name": user.get_full_name(), "email": user.email, "factor": factor}


def opened(request) -> None:
    """Код или пароль верны: экран открыт."""
    row = _need(request)
    LoginSession.objects.filter(pk=row.pk).update(locked_at=None, active_at=timezone.now())
    request.session.modified = True
    record("auth.unlocked", actor=request.user, request=request, data={"device": row.device})


def logins(user, current_id: int | None = None) -> list[dict]:
    """Открытые входы человека: текущий первым, затем свежие."""
    rows = sorted(
        _alive(LoginSession.objects.filter(user=user)),
        key=lambda row: (row.pk != current_id, -row.active_at.timestamp()),
    )
    return [
        {
            "id": row.pk,
            "device": row.device,
            "ip": row.ip,
            "created_at": row.created_at,
            "active_at": row.active_at,
            "current": row.pk == current_id,
            "locked": is_locked(row),
        }
        for row in rows
    ]


def active(user_ids, since) -> set[int]:
    """Люди, у которых есть действие в CRM позже since — на любом устройстве."""
    rows = LoginSession.objects.filter(user__in=user_ids, ended_at=None, active_at__gt=since)
    return set(rows.values_list("user_id", flat=True))


def end(user, *, only: int | None = None, keep: int | None = None) -> list[LoginSession]:
    """Закрывает 1 вход человека или все, кроме keep. Возвращает закрытые, которые ещё действовали.

    Вход, срок которого вышел сам, тоже получает отметку: данных он не отдаёт, но уведомления на
    то устройство ещё шли бы (T67)."""
    rows = LoginSession.objects.filter(user=user, ended_at=None).exclude(pk=keep)
    if only is not None:
        rows = rows.filter(pk=only)
    closed = list(_alive(rows).select_related("view__viewer", "view__target"))
    for row in closed:
        viewing.finish(row)
    rows.update(ended_at=timezone.now())
    return closed


def close(actor, user, *, login_id: int | None, current_id: int | None, request) -> None:
    """«Закрыть» и «Закрыть все» в списке входов. Текущий вход закрывает кнопка «Выйти»."""
    if login_id is not None and login_id == current_id:
        raise ApiProblem(409, "own_login")
    closed = end(user, only=login_id, keep=current_id)
    if login_id is not None and not closed:
        raise ApiProblem(404, "not_found")
    for row in closed:
        record("auth.session_closed", actor=actor, request=request, obj=user,
               data={"email": user.email, "device": row.device})  # fmt: skip
