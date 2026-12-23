"""Вход и выход. Сессия хранится в cookie. Каждый POST требует токен CSRF."""

from datetime import datetime, timedelta

from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST

from apps.audit import service as audit
from apps.audit.models import AuditLog
from config import net
from config.api import me_payload
from config.errors import ApiProblem

from . import service, sessions, viewing
from .models import Role, normalize_email


@require_GET
@ensure_csrf_cookie
def csrf(request):
    """Выдаёт cookie с токеном CSRF. Веб-приложение вызывает этот адрес перед входом."""
    return JsonResponse({"ok": True})


def _too_many_failures(email: str, ip: str | None) -> bool:
    """Считает неверные попытки для пары «почта и адрес» после последнего успешного входа."""
    since = timezone.now() - timedelta(minutes=settings.LOGIN_FAILURE_WINDOW_MINUTES)
    last_success = (
        AuditLog.objects.filter(action="auth.login", actor_email=email, created_at__gte=since)
        .order_by("-created_at")
        .values_list("created_at", flat=True)
        .first()
    )
    if last_success:
        since = last_success
    failures = AuditLog.objects.filter(
        action="auth.login_failed", data__email=email, created_at__gt=since
    )
    failures = failures.filter(ip__isnull=True) if ip is None else failures.filter(ip=ip)
    return failures.count() >= settings.LOGIN_FAILURE_LIMIT


@require_POST
@csrf_protect
def login_view(request):
    try:
        payload = net.parse(request.body or b"{}")
    except ValueError, UnicodeDecodeError:
        return JsonResponse({"error": "bad_request"}, status=400)
    if not isinstance(payload, dict):
        return JsonResponse({"error": "bad_request"}, status=400)

    email = payload.get("email")
    password = payload.get("password")
    if not isinstance(email, str) or not isinstance(password, str):
        return JsonResponse({"error": "bad_request"}, status=400)
    email = normalize_email(email)[:254]
    if not email or not password:
        return JsonResponse({"error": "bad_request"}, status=400)

    if _too_many_failures(email, audit.client_ip(request)) or service.email_locked(
        email, request=request
    ):
        audit.record("auth.login_blocked", request=request, data={"email": email})
        return JsonResponse({"error": "too_many_attempts"}, status=429)

    user = authenticate(request, username=email, password=password)
    if user is None:
        audit.record("auth.login_failed", request=request, data={"email": email})
        return JsonResponse({"error": "invalid_credentials"}, status=401)

    if user.role == Role.AGENT:
        # Агент — служебный пользователь. Он не входит через экран входа.
        audit.record("auth.login_denied", actor=user, request=request, data={"reason": "agent"})
        return JsonResponse({"error": "role_cannot_login"}, status=403)

    if user.totp_on is not None:
        # Пароль верен. Вход — после кода приложения (второй фактор, T12).
        request.session.cycle_key()
        request.session[PENDING] = {"user": user.pk, "at": timezone.now().isoformat(), "tries": 0}
        return JsonResponse({"second_factor": True})

    login(request, user)
    audit.record("auth.login", actor=user, request=request)
    return JsonResponse(me_payload(user))


PENDING = "second_factor"
CODE_TRIES = 5


@require_POST
@csrf_protect
def login_code_view(request):
    """Второй шаг входа: код приложения. 5 неверных кодов — вход начинается с пароля."""
    try:
        payload = net.parse(request.body or b"{}")
    except ValueError, UnicodeDecodeError:
        return JsonResponse({"error": "bad_request"}, status=400)
    code = payload.get("code") if isinstance(payload, dict) else None
    if not isinstance(code, str):
        return JsonResponse({"error": "bad_request"}, status=400)
    pending = request.session.get(PENDING)
    if not pending:
        return JsonResponse({"error": "code_expired"}, status=401)
    started = datetime.fromisoformat(pending["at"])
    user = service.active_user(pending["user"])
    expired = timezone.now() - started > timedelta(minutes=settings.SECOND_FACTOR_MINUTES)
    if user is None or expired:
        request.session.pop(PENDING, None)
        return JsonResponse({"error": "code_expired"}, status=401)
    if not service.check_code(user, code):
        # Неверный код считается неверной попыткой входа: лимиты адреса и почты действуют.
        audit.record("auth.login_failed", request=request,
                     data={"email": user.email, "reason": "code"})  # fmt: skip
        pending["tries"] += 1
        if pending["tries"] >= CODE_TRIES:
            request.session.pop(PENDING, None)
            return JsonResponse({"error": "code_expired"}, status=401)
        request.session[PENDING] = pending
        return JsonResponse({"error": "bad_code"}, status=401)
    request.session.pop(PENDING, None)
    login(request, user)
    audit.record("auth.login", actor=user, request=request, data={"factor": "code"})
    return JsonResponse(me_payload(user))


@require_POST
@csrf_protect
def logout_view(request):
    if request.user.is_authenticated:
        audit.record("auth.logout", actor=request.user, request=request)
        sessions.end(request.user, only=request.login_session.pk)
        logout(request)
    return JsonResponse({"ok": True})


def _problem(problem: ApiProblem) -> JsonResponse:
    return JsonResponse({"error": problem.code}, status=problem.status)


@require_POST
@csrf_protect
def alive_view(request):
    """Человек работает: срок сессии и простоя начинается заново (S95)."""
    try:
        sessions.touch(request)
    except ApiProblem as problem:
        return _problem(problem)
    return JsonResponse({"ok": True})


@require_GET
@ensure_csrf_cookie
def lock_view(request):
    """Экран блокировки: чей он и чем открывается."""
    try:
        return JsonResponse(sessions.lock_state(request))
    except ApiProblem as problem:
        return _problem(problem)


@require_POST
@csrf_protect
def view_end_view(request):
    """Закончить «Смотреть как» (S96): человек снова под собой."""
    if not request.user.is_authenticated:
        return JsonResponse({"error": "unauthorized"}, status=401)
    viewing.finish(request.login_session, request=request)
    return JsonResponse({"ok": True})


UNLOCK_TRIES = "unlock_tries"


@require_POST
@csrf_protect
def unlock_view(request):
    """Открывает экран после простоя: код приложения, без него — пароль. 5 неверных ответов —
    вход начинается с пароля. Неверный ответ идёт в общий лимит входа."""
    try:
        payload = net.parse(request.body or b"{}")
    except ValueError, UnicodeDecodeError:
        return JsonResponse({"error": "bad_request"}, status=400)
    secret = payload.get("secret") if isinstance(payload, dict) else None
    if not isinstance(secret, str):
        return JsonResponse({"error": "bad_request"}, status=400)
    try:
        locked = sessions.locked(request)
    except ApiProblem as problem:
        return _problem(problem)
    user = request.user
    if not locked:
        return JsonResponse(me_payload(user))
    if service.email_locked(user.email, request=request):
        return JsonResponse({"error": "too_many_attempts"}, status=429)
    by_code = user.totp_on is not None
    if service.check_code(user, secret) if by_code else user.check_password(secret[:200]):
        request.session.pop(UNLOCK_TRIES, None)
        sessions.opened(request)
        return JsonResponse(me_payload(user))
    audit.record("auth.login_failed", request=request,
                 data={"email": user.email, "reason": "unlock"})  # fmt: skip
    tries = request.session.get(UNLOCK_TRIES, 0) + 1
    if tries >= CODE_TRIES:
        sessions.end(user, only=request.login_session.pk)
        logout(request)
        return JsonResponse({"error": "unauthorized"}, status=401)
    request.session[UNLOCK_TRIES] = tries
    return JsonResponse({"error": "bad_code" if by_code else "wrong_password"}, status=401)


@require_GET
@ensure_csrf_cookie
def setup_state(request):
    """Нужен ли экран первого запуска. Адрес открыт: пользователей ещё нет."""
    return JsonResponse(service.setup_state())


@require_POST
@csrf_protect
def setup_view(request):
    """Первый запуск: создаёт владельца платформы и входит под ним."""
    try:
        payload = net.parse(request.body or b"{}")
    except ValueError, UnicodeDecodeError:
        return JsonResponse({"error": "bad_request"}, status=400)
    if not isinstance(payload, dict):
        return JsonResponse({"error": "bad_request"}, status=400)
    email, password, code = payload.get("email"), payload.get("password"), payload.get("code", "")
    if not all(isinstance(value, str) for value in (email, password, code)) or not password:
        return JsonResponse({"error": "bad_request"}, status=400)
    try:
        user = service.setup(email=email, password=password[:200], code=code[:200], request=request)
    except ApiProblem as problem:
        return JsonResponse({"error": problem.code}, status=problem.status)
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    audit.record("auth.login", actor=user, request=request)
    return JsonResponse(me_payload(user))
