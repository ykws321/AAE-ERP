"""Учётные записи: первый запуск, профиль и раздел «Доступы».

Правило: пароль не попадает в журнал действий и в ответ сервера.
"""

import base64
import hmac
import io
from collections import Counter
from datetime import timedelta

import segno
from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from apps.audit.service import EVERYONE, events, named, record
from apps.vault import service as vault
from config.errors import ApiProblem
from config.text import alphabet

from . import sessions, totp, viewing
from .models import Role, RoleGrant, User, normalize_email
from .permissions import (
    beyond,
    grants_of,
    has_action,
    role_sections,
    sections_of,
    totp_required,
)
from .roles import (
    ACTIONS,
    ALL_SECTIONS,
    LEADS,
    LOCKED_ACTIONS,
    LOCKED_SECTIONS,
    SECTIONS,
    editable_roles,
)

# Чем журнал действий называет записи модуля (D-238).
named(User, "first_name", "last_name", instead=("email",), sep=" ", seen=EVERYONE)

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


# --- Обучение на экране (T103, D-381) -------------------------------------------------

# Главы обучения. start — знакомство при первом входе, остальные идут при первом открытии окна.
GUIDE_CHAPTERS = ("start", "dialog", "client", "deal", "order")
GUIDE_ENDS = ("done", "skipped")


def mark_guide(user: User, *, chapter: str, state: str, request=None) -> dict:
    """Где человек в обучении. state — «done», «skipped», «again» или шаг, на котором он встал.
    Вторая вкладка и второе устройство не стирают чужую главу: пишем по свежей строке."""
    if chapter not in GUIDE_CHAPTERS:
        raise ApiProblem(400, "bad_request")
    with transaction.atomic():
        fresh = User.objects.select_for_update().get(pk=user.pk)
        if state == "again":  # «Пройти обучение» в профиле: всё с начала, вместе с подсказками окон
            fresh.guide = {}
            fresh.save(update_fields=["guide"])
            return {}
        was = fresh.guide.get(chapter)
        # Пройденное не становится начатым: старая вкладка дослала свой шаг.
        if was in GUIDE_ENDS and state not in GUIDE_ENDS:
            return fresh.guide
        fresh.guide = {**fresh.guide, chapter: state}
        if state == "skipped" and chapter == "start":
            # Человек отказался от обучения: подсказки окон его тоже не останавливают.
            fresh.guide = {name: "skipped" for name in GUIDE_CHAPTERS} | {
                name: end for name, end in fresh.guide.items() if end == "done"
            }
        fresh.save(update_fields=["guide"])
        if chapter == "start" and was != state:
            if state == "done":
                record("account.guide_done", actor=user, request=request)
            elif state == "skipped":
                record("account.guide_skipped", actor=user, request=request)
    user.guide = fresh.guide
    return fresh.guide


# --- Раздел «Доступы» ----------------------------------------------------------------


def roles_for(actor: User) -> list[str]:
    """Роли, которые этот человек может выдать. Владельца и агента выдаёт только владелец.
    РОП в «Доступах» настраивает права ролей (T37, D-172), сотрудников не заводит."""
    if actor.role == OWNER:
        return list(Role.values)
    if actor.role == Role.SALES_HEAD:
        return []
    return [role for role in Role.values if role not in (OWNER, Role.AGENT)]


def list_users() -> list[User]:
    """Сотрудники «Доступов»: сначала те, кто работает, дальше по имени; без имени — в конце своих.
    На экране первым стоит имя, а порядок шёл по почте: имена стояли вперемешку (T62, круг 143)."""

    def place(user: User):
        name = user.get_full_name()
        return not user.is_active, not name, alphabet(name), user.email

    return sorted(User.objects.all(), key=place)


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


def _not_beyond(actor: User, user: User) -> None:
    """Раздел, убранный у руководителя лично (S97), и раздел или действие, снятые у его роли
    (T37), он не получает через чужую учётную запись: не создаёт такого сотрудника, не меняет
    ему роль, не включает его, не ставит пароль и не сбрасывает код."""
    if beyond(actor, user):
        raise ApiProblem(403, "section_not_yours")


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
    _not_beyond(actor, user)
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
        # После смены роли: разделы считаются по новой. Отключить сотрудника можно всегда.
        if "role" in done or (active and not user.is_active):
            _not_beyond(actor, user)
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
        if done.get("is_active") is False:
            sessions.end(user)  # вернули сотрудника — старые входы не оживают
    if done:
        record("access.user_updated", actor=actor, request=request, obj=user, data=done)
    return user


def reset_password(actor: User, user_id: int, *, password: str, request=None) -> None:
    """Руководитель задаёт сотруднику новый пароль. Свой пароль человек меняет в профиле."""
    with transaction.atomic():
        user = _target(actor, user_id)
        if user.pk == actor.pk:
            raise ApiProblem(409, "own_account")
        _not_beyond(actor, user)
        _check_password(password, user)
        user.set_password(password)
        user.save(update_fields=["password"])
        sessions.end(user)
    record("access.password_reset", actor=actor, request=request, obj=user,
           data={"email": user.email})  # fmt: skip


# ---------- Лимиты входа: адрес и почта (T08, D-362) ----------

# Человек помог войти: снял блок, задал новый пароль, сбросил код. Счёт неверных попыток идёт
# заново для обоих лимитов: иначе верный новый пароль ещё 15 минут не входит (D-362).
LOGIN_RESETS = ("auth.email_unlocked", "access.password_reset", "access.totp_reset")
LOGIN_ACTIONS = ("auth.login", "auth.login_failed", "auth.email_locked", *LOGIN_RESETS)
ALERT_HOURS = 24


def _login_state(email: str, rows: list[dict], now) -> dict:
    """Неверные попытки почты после последнего входа или помощи человека (LOGIN_RESETS).

    rows — записи окна лимита по порядку. held — адреса, закрытые для этой почты."""
    window = now - timedelta(minutes=settings.LOGIN_EMAIL_WINDOW_MINUTES)
    reset = window
    failures = []
    for row in rows:
        if row["action"] == "auth.login" and row["actor_email"] == email:
            reset, failures = max(reset, row["created_at"]), []
        elif row["action"] in LOGIN_RESETS and row["data"].get("email") == email:
            reset, failures = max(reset, row["created_at"]), []
        elif row["action"] == "auth.login_failed" and row["data"].get("email") == email:
            failures.append(row)
    fresh = now - timedelta(minutes=settings.LOGIN_FAILURE_WINDOW_MINUTES)
    near = Counter(row["ip"] for row in failures if row["created_at"] > fresh)
    return {
        "failures": failures,
        "reset": reset,
        "locked": len(failures) >= settings.LOGIN_EMAIL_FAILURE_LIMIT,
        "held": {ip for ip, count in near.items() if count >= settings.LOGIN_FAILURE_LIMIT},
    }


def email_locked(email: str, *, request=None) -> bool:
    """Почта закрыта для входа со всех адресов."""
    return login_block(email, None, request=request) == "email_locked"


def login_block(email: str, ip: str | None, *, request=None) -> str | None:
    """Почему эта почта сейчас не входит с этого адреса: код ошибки. Входит — None.
    Первый блок почты в окне пишется в журнал."""
    now = timezone.now()
    since = now - timedelta(minutes=settings.LOGIN_EMAIL_WINDOW_MINUTES)
    rows = events(LOGIN_ACTIONS, since)
    state = _login_state(email, rows, now)
    if not state["locked"]:
        return "too_many_attempts" if ip in state["held"] else None
    # 1 запись «почта закрыта» на 1 блок: после входа или снятия блока — новая.
    noted = any(row["action"] == "auth.email_locked" and row["data"].get("email") == email
                and row["created_at"] > state["reset"] for row in rows)  # fmt: skip
    if not noted:
        record("auth.email_locked", request=request,
               data={"email": email, "failures": len(state["failures"])})  # fmt: skip
    return "email_locked"


def login_alerts() -> dict:
    """Почты с неверными паролями за 24 часа: число попыток, адресов, блок. Экран консоли."""
    now = timezone.now()
    rows = events(LOGIN_ACTIONS, now - timedelta(hours=ALERT_HOURS))
    failures = [row for row in rows if row["action"] == "auth.login_failed"]
    window = now - timedelta(minutes=settings.LOGIN_EMAIL_WINDOW_MINUTES)
    recent = [row for row in rows if row["created_at"] > window]
    items = []
    for email in sorted({row["data"].get("email") or "" for row in failures} - {""}):
        failed = [row for row in failures if row["data"].get("email") == email]
        state = _login_state(email, recent, now)
        items.append({
            "email": email,
            "failures": len(failed),
            "addresses": len({row["ip"] for row in failed}),
            "last_at": failed[-1]["created_at"],
            "locked": state["locked"],
            "held": bool(state["held"]),
        })  # fmt: skip
    items.sort(key=lambda row: (not row["locked"], not row["held"], -row["failures"], row["email"]))
    return {"items": items[:50], "limit": settings.LOGIN_EMAIL_FAILURE_LIMIT,
            "window": settings.LOGIN_EMAIL_WINDOW_MINUTES, "hours": ALERT_HOURS}  # fmt: skip


def unlock_email(actor: User, email: str, *, request=None) -> dict:
    """Владелец платформы снимает блок входа: счёт неверных попыток идёт заново."""
    email = normalize_email(email)
    if not email:
        raise ApiProblem(422, "bad_email")
    record("auth.email_unlocked", actor=actor, request=request, data={"email": email})
    return login_alerts()


# ---------- Второй фактор (T12) ----------

TOTP_ISSUER = "AAE CRM"


def active_user(user_id) -> User | None:
    return User.objects.filter(pk=user_id, is_active=True).first()


def working(user_ids, *, since) -> set[int]:
    """Кто из этих людей работает в CRM сейчас: последнее действие позже since (T67)."""
    return sessions.active(user_ids, since)


def totp_start(user: User) -> dict:
    """Новый ключ для приложения кодов. Ключ работает после первого верного кода."""
    secret = totp.new_secret()
    user.totp_pending = vault.seal(secret)
    user.save(update_fields=["totp_pending"])
    link = totp.uri(secret, user.email, TOTP_ISSUER)
    picture = io.BytesIO()
    segno.make(link, error="m").save(picture, kind="png", scale=6, border=2)
    return {
        "secret": secret,
        "uri": link,
        "qr": "data:image/png;base64," + base64.b64encode(picture.getvalue()).decode(),
    }


def check_code(user: User, code: str, *, pending: bool = False) -> bool:
    """Код приложения верен и ещё не шёл. Шаг кода пишется: тот же код второй раз не войдёт."""
    with transaction.atomic():
        fresh = User.objects.select_for_update().get(pk=user.pk)
        token = fresh.totp_pending if pending else fresh.totp_token
        secret = vault.unseal(token) if token else None
        if not secret:
            return False
        step = totp.match(secret, str(code or ""), timezone.now(), fresh.totp_step)
        if step is None:
            return False
        fresh.totp_step = step
        fresh.save(update_fields=["totp_step"])
    user.totp_step = step
    return True


def totp_confirm(user: User, code: str, *, request=None) -> None:
    """Первый верный код включает второй фактор."""
    if not check_code(user, code, pending=True):
        raise ApiProblem(422, "bad_code")
    with transaction.atomic():
        fresh = User.objects.select_for_update().get(pk=user.pk)
        fresh.totp_token, fresh.totp_pending, fresh.totp_on = fresh.totp_pending, "", timezone.now()
        fresh.save(update_fields=["totp_token", "totp_pending", "totp_on"])
    user.totp_token, user.totp_pending, user.totp_on = fresh.totp_token, "", fresh.totp_on
    record("account.totp_on", actor=user, request=request)


def totp_off(user: User, password: str, *, request=None) -> None:
    """Сотрудник выключает второй фактор паролем. Роли с обязательным кодом выключить не могут."""
    if totp_required(user):
        raise ApiProblem(409, "totp_required")
    if not user.check_password(password or ""):
        raise ApiProblem(403, "wrong_password")
    drop_totp(user)
    record("account.totp_off", actor=user, request=request)


def drop_totp(user: User) -> None:
    user.totp_token, user.totp_pending, user.totp_on = "", "", None
    user.save(update_fields=["totp_token", "totp_pending", "totp_on"])


def totp_reset(actor: User, user_id: int, *, current_id=None, request=None) -> User:
    """Сброс второго фактора: телефон потерян. Сотрудник настраивает код заново при входе.
    Входы закрываются: на потерянном телефоне CRM могла остаться открытой."""
    with transaction.atomic():
        user = _target(actor, user_id)
        _not_beyond(actor, user)
        drop_totp(user)
        sessions.end(user, keep=current_id)
    record("access.totp_reset", actor=actor, request=request, obj=user,
           data={"email": user.email})  # fmt: skip
    return user


# --- Права ролей (T37, D-172) ---------------------------------------------------------------


def _default(role: str, kind: str, code: str) -> bool:
    if kind == RoleGrant.Kind.SECTION:
        return code in SECTIONS.get(role, ())
    return role in ACTIONS[code]


def _locked(kind: str, code: str) -> bool:
    return code in (LOCKED_SECTIONS if kind == RoleGrant.Kind.SECTION else LOCKED_ACTIONS)


def rights_view(actor: User) -> dict:
    """Права ролей, которые человек настраивает: по каждому разделу и действию — включено ли,
    умолчание, можно ли менять этому человеку. Порядок разделов — порядок меню."""
    roles = []
    for role in editable_roles(actor.role):
        grants = grants_of(role)
        items = []
        for kind, codes in (
            (RoleGrant.Kind.SECTION, ALL_SECTIONS),
            (RoleGrant.Kind.ACTION, ACTIONS),
        ):
            for code in codes:
                default = _default(role, kind, code)
                allowed = grants.get((kind, code), default)
                items.append({"kind": kind, "code": code, "allowed": allowed, "default": default,
                              "editable": _may_set(actor, kind, code, not allowed),
                              "locked": _locked(kind, code)})  # fmt: skip
        roles.append({"role": role, "items": items})
    return {"roles": roles}


def _may_set(actor: User, kind: str, code: str, allowed: bool) -> bool:
    """Может ли человек поставить это значение. Опасное право — только владелец платформы.
    Руководитель выдаёт только то, что есть у него самого; выключить может любое не опасное."""
    if actor.role == OWNER:
        return True
    if actor.role not in LEADS or _locked(kind, code):
        return False
    if not allowed:
        return True
    if kind == RoleGrant.Kind.SECTION:
        return code in sections_of(actor)
    return has_action(actor, code)


def set_grant(actor: User, *, role: str, kind: str, code: str, allowed: bool | None,
              request=None) -> dict:  # fmt: skip
    """Включает или выключает раздел или действие роли. allowed=None — вернуть умолчание.

    Значение, равное умолчанию, строку не хранит. Изменение идёт в журнал действий."""
    if kind not in RoleGrant.Kind.values:
        raise ApiProblem(422, "bad_right")
    if code not in (ALL_SECTIONS if kind == RoleGrant.Kind.SECTION else ACTIONS):
        raise ApiProblem(422, "bad_right")
    if role not in editable_roles(actor.role):
        raise ApiProblem(403, "forbidden")
    default = _default(role, kind, code)
    wanted = default if allowed is None else bool(allowed)
    if _locked(kind, code) and actor.role != OWNER:
        raise ApiProblem(403, "right_locked")
    with transaction.atomic():
        row = RoleGrant.objects.select_for_update().filter(role=role, kind=kind, code=code).first()
        was = row.allowed if row is not None else default
        if wanted != was and not _may_set(actor, kind, code, wanted):
            raise ApiProblem(403, "right_not_yours")
        if wanted == default:
            if row is not None:
                row.delete()
        elif row is None:
            RoleGrant.objects.create(role=role, kind=kind, code=code, allowed=wanted,
                                     changed_by=actor)  # fmt: skip
        else:
            row.allowed, row.changed_by = wanted, actor
            row.save(update_fields=["allowed", "changed_by", "changed_at"])
    if wanted != was:
        data = {"role": role, "kind": kind, "code": code, "allowed": wanted, "was": was}
        record("access.right_changed", actor=actor, request=request, data=data)
    return rights_view(actor)


# --- Разделы человека (S97) -----------------------------------------------------------------


def _person_sections(user: User) -> dict:
    """Разделы роли человека в порядке меню: виден раздел ему или убран."""
    off = set(user.sections_off.values_list("code", flat=True))
    most = role_sections(user)
    return {"items": [{"code": code, "allowed": code not in off}
                      for code in ALL_SECTIONS if code in most]}  # fmt: skip


def _section_target(actor: User, user_id: int) -> User:
    """Разделы человека ведёт только владелец платформы. Владельцев и агента не ограничивают:
    иначе в системе не останется человека, который вернёт доступ."""
    if actor.role != OWNER:
        raise ApiProblem(403, "forbidden")
    user = _target(actor, user_id)
    if user.role in (OWNER, Role.AGENT):
        raise ApiProblem(409, "sections_not_for_role")
    return user


def person_sections(actor: User, user_id: int) -> dict:
    with transaction.atomic():
        return _person_sections(_section_target(actor, user_id))


def set_person_section(actor: User, user_id: int, *, code: str, allowed: bool,
                       request=None) -> dict:  # fmt: skip
    """Убирает раздел у человека или возвращает его. Раздел вне роли дать нельзя: роль —
    максимум. Последний раздел не убирают: для закрытия доступа есть «Работает»."""
    if code not in ALL_SECTIONS:
        raise ApiProblem(422, "bad_right")
    with transaction.atomic():
        user = _section_target(actor, user_id)
        most = role_sections(user)
        if code not in most:
            raise ApiProblem(409, "section_not_in_role")
        off = set(user.sections_off.values_list("code", flat=True))
        changed = (code in off) == allowed
        if changed and allowed:
            user.sections_off.filter(code=code).delete()
        elif changed:
            if not most - off - {code}:
                raise ApiProblem(409, "last_section")
            user.sections_off.create(code=code, changed_by=actor)
        view = _person_sections(user)
    if changed:
        record("access.section_changed", actor=actor, request=request, obj=user,
               data={"code": code, "allowed": allowed})  # fmt: skip
    return view


# --- Входы сотрудника (S95) -----------------------------------------------------------------


def _login_target(actor: User, user_id: int) -> User:
    """Входы других людей видит и закрывает только владелец платформы."""
    if actor.role != OWNER:
        raise ApiProblem(403, "forbidden")
    with transaction.atomic():
        return _target(actor, user_id)


def person_logins(actor: User, user_id: int, current_id: int) -> list[dict]:
    return sessions.logins(_login_target(actor, user_id), current_id)


def close_logins(actor: User, user_id: int, *, login_id, current_id: int, request) -> list[dict]:
    user = _login_target(actor, user_id)
    sessions.close(actor, user, login_id=login_id, current_id=current_id, request=request)
    return sessions.logins(user, current_id)


# --- «Смотреть как» (S96) -------------------------------------------------------------------


def view_as(actor: User, user_id: int, code: str, login, *, request) -> None:
    """Начинает просмотр экрана сотрудника. Код приложения вводит тот, кто смотрит."""
    if actor.role not in viewing.VIEWERS:
        raise ApiProblem(403, "forbidden")
    with transaction.atomic():
        user = _target(actor, user_id)
    if not viewing.may(actor, user):
        raise ApiProblem(409, "view_not_allowed")
    if actor.totp_on is None:
        raise ApiProblem(409, "view_needs_code")
    if email_locked(actor.email, request=request):
        raise ApiProblem(429, "email_locked")
    if not check_code(actor, code):
        record("auth.login_failed", request=request,
               data={"email": actor.email, "reason": "view"})  # fmt: skip
        raise ApiProblem(403, "bad_code")
    viewing.start(actor, user, login, request=request)


def person_name(user: User | None) -> str:
    """Имя человека на экране. Имени нет — почта. Человека нет — пусто."""
    return (user.get_full_name() or user.email) if user else ""


def person_names(user_ids=None) -> dict[int, str]:
    """Имена людей по id: 1 запрос на список. Без списка — все, и те, кто уже не работает."""
    rows = User.objects.all() if user_ids is None else User.objects.filter(pk__in=list(user_ids))
    return {user.pk: person_name(user) for user in rows}


# Продавцы для плана месяца (S53): менеджеры и руководители групп, кто сейчас работает.
SELLER_ROLES = (Role.MANAGER, Role.TEAM_LEAD)


def sellers(extra_ids=()) -> list[dict]:
    """Активные продавцы и люди из списка extra_ids (уже в плане): номер и имя."""
    rows = User.objects.filter(Q(is_active=True, role__in=SELLER_ROLES) | Q(pk__in=list(extra_ids)))
    return [{"id": user.pk, "name": user.get_full_name() or user.email, "active": user.is_active}
            for user in rows.distinct().order_by("first_name", "email")]  # fmt: skip


def staff(extra_ids=()) -> list[dict]:
    """Сотрудники, кто сейчас работает: люди, без учётной записи агента. Номер и имя (S56).
    extra_ids — люди, которые уже стоят в записи: отключённого видно, и его можно убрать."""
    rows = User.objects.filter(Q(is_active=True) | Q(pk__in=list(extra_ids)))
    return [{"id": user.pk, "name": user.get_full_name() or user.email, "active": user.is_active}
            for user in rows.exclude(role=Role.AGENT).order_by("first_name", "email")]  # fmt: skip


def staff_ids() -> set[int]:
    """Номера всех, кто работает или работал, без агента."""
    return set(User.objects.exclude(role=Role.AGENT).values_list("pk", flat=True))


def is_staff_member(user_id) -> bool:
    """Человек — работающий сотрудник, не агент."""
    return User.objects.filter(pk=user_id, is_active=True).exclude(role=Role.AGENT).exists()


def staff_named(text: str, path: str = "") -> Q:
    """Условие «сотрудника зовут так»: каждое слово — в имени или фамилии. path — «owner__»."""
    words = text.split()
    if not words:
        return Q(pk__in=[])
    found = Q()
    for word in words:
        found &= Q(**{f"{path}first_name__folded": word}) | Q(**{f"{path}last_name__folded": word})
    return found
