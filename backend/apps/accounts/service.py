"""Учётные записи: первый запуск, профиль и раздел «Доступы».

Правило: пароль не попадает в журнал действий и в ответ сервера.
"""

import hmac

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import connection, transaction

from apps.audit.service import record
from config.errors import ApiProblem

from .models import Role, User, normalize_email

SETUP_LOCK = 7301  # номер замка базы на время первого запуска
OWNER = Role.PLATFORM_OWNER


def _clean_email(email: str) -> str:
    email = normalize_email(email)[:254]
    try:
        validate_email(email)
    except ValidationError as problem:
        raise ApiProblem(422, "bad_email") from problem
    return email


def _check_password(password: str, user: User | None = None) -> None:
    try:
        validate_password(password, user)
    except ValidationError as problem:
        raise ApiProblem(422, "weak_password") from problem


# --- Первый запуск ---------------------------------------------------------------


def setup_state() -> dict:
    """Экран первого запуска открыт, пока в системе нет ни 1 пользователя.

    В среде prod экран требует код из переменной SETUP_CODE. Без кода экран закрыт:
    первый посетитель сайта не должен стать владельцем платформы.
    """
    code = bool(settings.SETUP_CODE)
    open_here = settings.APP_ENV != "prod" or code
    return {"needed": open_here and not User.objects.exists(), "code": code}


def setup(*, email: str, password: str, code: str = "", request=None) -> User:
    """Создаёт первого пользователя: владельца платформы."""
    with transaction.atomic():
        # Замок: 2 запроса первого запуска не создают 2 владельцев.
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [SETUP_LOCK])
        if not setup_state()["needed"]:
            raise ApiProblem(409, "setup_done")
        if settings.SETUP_CODE and not hmac.compare_digest(
            code.encode(), settings.SETUP_CODE.encode()
        ):
            raise ApiProblem(403, "bad_setup_code")
        email = _clean_email(email)
        _check_password(password, User(email=email))
        user = User.objects.create_superuser(email=email, password=password)
    record("auth.setup", actor=user, request=request, obj=user)
    return user


# --- Профиль -----------------------------------------------------------------------


def change_own_password(user: User, *, current: str, new: str, request=None) -> None:
    if not user.check_password(current):
        record("account.password_refused", actor=user, request=request)
        raise ApiProblem(403, "wrong_password")
    _check_password(new, user)
    user.set_password(new)
    user.save(update_fields=["password"])
    record("account.password_changed", actor=user, request=request)


def change_own_email(user: User, *, email: str, password: str, request=None) -> None:
    if not user.check_password(password):
        record("account.email_refused", actor=user, request=request)
        raise ApiProblem(403, "wrong_password")
    email = _clean_email(email)
    if User.objects.filter(email=email).exclude(pk=user.pk).exists():
        raise ApiProblem(409, "email_taken")
    old = user.email
    user.email = email
    user.save(update_fields=["email"])
    record("account.email_changed", actor=user, request=request, data={"old": old, "new": email})


# --- Раздел «Доступы» ----------------------------------------------------------------


def roles_for(actor: User) -> list[str]:
    """Роли, которые этот человек может выдать. Владельца и агента выдаёт только владелец."""
    if actor.role == OWNER:
        return list(Role.values)
    return [role for role in Role.values if role not in (OWNER, Role.AGENT)]


def list_users() -> list[User]:
    return list(User.objects.order_by("-is_active", "email"))


def _target(actor: User, user_id: int) -> User:
    """Сотрудник, которого actor может менять. Владельца платформы меняет только владелец.

    Замок на строках владельцев: 2 владельца не отключают друг друга в 1 момент.
    После замка право actor читается из базы заново.
    """
    owners = list(User.objects.select_for_update().filter(role=OWNER).order_by("pk"))
    user = User.objects.select_for_update().filter(pk=user_id).first()
    if user is None:
        raise ApiProblem(404, "not_found")
    fresh = next((owner for owner in owners if owner.pk == actor.pk), None)
    if actor.role == OWNER and (fresh is None or not fresh.is_active):
        raise ApiProblem(403, "forbidden")  # право владельца сняли, пока шёл запрос
    if user.role not in roles_for(actor):
        raise ApiProblem(403, "forbidden")
    return user


def _apply_role(user: User, role: str) -> None:
    user.role = role
    # Владелец платформы входит в консоль /admin/. Другие роли не входят.
    user.is_staff = user.is_superuser = role == OWNER


def create_user(actor: User, *, email: str, password: str, role: str, first_name="", last_name="",
                request=None) -> User:  # fmt: skip
    if role not in Role.values:
        raise ApiProblem(422, "bad_role")
    if role not in roles_for(actor):
        raise ApiProblem(403, "forbidden")
    email = _clean_email(email)
    user = User(email=email, first_name=first_name.strip()[:150], last_name=last_name.strip()[:150])
    _apply_role(user, role)
    _check_password(password, user)
    with transaction.atomic():
        if User.objects.filter(email=email).exists():
            raise ApiProblem(409, "email_taken")
        user.set_password(password)
        user.save()
    record("access.user_created", actor=actor, request=request, obj=user,
           data={"email": email, "role": role})  # fmt: skip
    return user


def update_user(actor: User, user_id: int, *, changes: dict, request=None) -> User:
    """Меняет имя, роль и признак «работает». Свою роль и свой доступ человек не меняет."""
    with transaction.atomic():
        user = _target(actor, user_id)
        done = {}
        role = changes.get("role")
        active = changes.get("is_active")
        if role is not None and role != user.role:
            if role not in Role.values:
                raise ApiProblem(422, "bad_role")
            if role not in roles_for(actor):
                raise ApiProblem(403, "forbidden")
        # Свою роль и свой доступ человек не меняет. Владельца меняет только другой владелец.
        # Поэтому в системе всегда остаётся работающий владелец: тот, кто делает правку.
        if user.pk == actor.pk and ((role is not None and role != user.role) or active is False):
            raise ApiProblem(409, "own_account")
        if role is not None and role != user.role:
            done["role"] = [user.role, role]
            _apply_role(user, role)
        if active is not None and active != user.is_active:
            done["is_active"] = active
            user.is_active = active
        for name in ("first_name", "last_name"):
            value = changes.get(name)
            if value is not None and value.strip()[:150] != getattr(user, name):
                setattr(user, name, value.strip()[:150])
                done[name] = True
        if done:
            user.save()
    if done:
        record("access.user_updated", actor=actor, request=request, obj=user, data=done)
    return user


def reset_password(actor: User, user_id: int, *, password: str, request=None) -> None:
    """Руководитель задаёт сотруднику новый пароль. Свой пароль человек меняет в профиле."""
    with transaction.atomic():
        user = _target(actor, user_id)
        if user.pk == actor.pk:
            raise ApiProblem(409, "own_account")
        _check_password(password, user)
        user.set_password(password)
        user.save(update_fields=["password"])
    record("access.password_reset", actor=actor, request=request, obj=user)
