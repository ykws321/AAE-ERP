"""Маршруты профиля (каждая роль) и раздела «Доступы»."""

from datetime import datetime
from typing import Literal

from django.contrib.auth import update_session_auth_hash
from ninja import Router, Schema
from pydantic import Field

from config.api import me_payload

from . import service, sessions, viewing
from .permissions import require_section

account = Router(tags=["account"])
users = Router(tags=["access"])


class PasswordIn(Schema):
    current: str = Field(max_length=200)
    new: str = Field(max_length=200)


class EmailIn(Schema):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


class UserOut(Schema):
    id: int
    email: str
    first_name: str
    last_name: str
    role: str
    is_active: bool
    last_login: datetime | None
    totp_on: datetime | None
    # Обучение при первом входе: «done», «skipped», шаг или пусто (T103).
    guide: str

    @staticmethod
    def resolve_guide(user) -> str:
        return user.guide.get("start", "")


class UsersOut(Schema):
    roles: list[str]
    me: int
    items: list[UserOut]


class UserIn(Schema):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)
    role: str
    first_name: str = Field("", max_length=150)
    last_name: str = Field("", max_length=150)


class UserChange(Schema):
    role: str | None = None
    is_active: bool | None = None
    first_name: str | None = Field(None, max_length=150)
    last_name: str | None = Field(None, max_length=150)


class NewPasswordIn(Schema):
    password: str = Field(max_length=200)


@account.post("/password")
def change_password(request, body: PasswordIn):
    """Человек меняет свой пароль. Нужен текущий пароль."""
    service.change_own_password(request.user, current=body.current, new=body.new, request=request)
    # Сессия этого окна остаётся. Сессии на других устройствах закрываются.
    update_session_auth_hash(request, request.user)
    sessions.end(request.user, keep=request.login_session.pk)
    return {"ok": True}


class LoginOut(Schema):
    id: int
    device: str
    ip: str | None
    created_at: datetime
    active_at: datetime
    current: bool
    locked: bool


class LoginCloseIn(Schema):
    # Без номера — все входы, кроме текущего.
    id: int | None = None


@account.get("/logins", response=list[LoginOut])
def my_logins(request):
    """«Где вы вошли» (S95): свои открытые входы."""
    return sessions.logins(request.user, request.login_session.pk)


class ViewOut(Schema):
    viewer: str
    started_at: datetime
    ended_at: datetime | None


@account.get("/views", response=list[ViewOut])
def my_views(request):
    """Кто смотрел мой экран (S96)."""
    return viewing.seen(request.user)


@account.post("/logins/close", response=list[LoginOut])
def close_my_logins(request, body: LoginCloseIn):
    current = request.login_session.pk
    sessions.close(
        request.user, request.user, login_id=body.id, current_id=current, request=request
    )
    return sessions.logins(request.user, current)


@account.post("/email")
def change_email(request, body: EmailIn):
    """Человек меняет свою почту. Нужен текущий пароль."""
    service.change_own_email(
        request.user, email=body.email, password=body.password, request=request
    )
    return {"email": request.user.email}


class GuideIn(Schema):
    chapter: str = Field(max_length=32)
    # «done», «skipped», «again» или имя шага: слово с буквы. «__proto__» ломал экран «Доступов».
    state: str = Field(max_length=40, pattern=r"^[a-z][a-z0-9_]*$")


@account.post("/guide")
def mark_guide(request, body: GuideIn):
    """Обучение на экране (T103): человек прошёл главу, пропустил её или встал на шаге."""
    return service.mark_guide(request.user, chapter=body.chapter, state=body.state, request=request)


class TotpStartOut(Schema):
    secret: str
    uri: str
    qr: str


class CodeIn(Schema):
    code: str


class TotpOffIn(Schema):
    password: str


@account.post("/totp/start", response=TotpStartOut)
def totp_start(request):
    """Новый ключ приложения кодов: QR-код и ключ текстом. Ключ работает после 1 верного кода."""
    return service.totp_start(request.user)


@account.post("/totp/confirm")
def totp_confirm(request, body: CodeIn):
    service.totp_confirm(request.user, body.code, request=request)
    return me_payload(request.user)


@account.post("/totp/off")
def totp_off(request, body: TotpOffIn):
    service.totp_off(request.user, body.password, request=request)
    return me_payload(request.user)


@users.get("", response=UsersOut)
@require_section("access")
def list_users(request):
    return {
        "roles": service.roles_for(request.user),
        "me": request.user.id,
        "items": service.list_users(),
    }


@users.post("", response=UserOut)
@require_section("access")
def create_user(request, body: UserIn):
    return service.create_user(request.user, request=request, **body.dict())


@users.post("/{user_id}", response=UserOut)
@require_section("access")
def update_user(request, user_id: int, body: UserChange):
    return service.update_user(
        request.user, user_id, changes=body.dict(exclude_unset=True), request=request
    )


@users.post("/{user_id}/second-factor", response=UserOut)
@require_section("access")
def reset_second_factor(request, user_id: int):
    """Сброс второго фактора: сотрудник потерял телефон и настроит код заново."""
    return service.totp_reset(
        request.user, user_id, current_id=request.login_session.pk, request=request
    )


@users.get("/{user_id}/logins", response=list[LoginOut])
@require_section("access")
def person_logins(request, user_id: int):
    """Входы сотрудника (S95). Видит и закрывает только владелец платформы."""
    return service.person_logins(request.user, user_id, request.login_session.pk)


@users.post("/{user_id}/logins/close", response=list[LoginOut])
@require_section("access")
def close_person_logins(request, user_id: int, body: LoginCloseIn):
    current = request.login_session.pk
    return service.close_logins(
        request.user, user_id, login_id=body.id, current_id=current, request=request
    )


@users.post("/{user_id}/view")
@require_section("access")
def view_as(request, user_id: int, body: CodeIn):
    """«Смотреть как» (S96): экран сотрудника, только чтение. Право — viewing.may()."""
    service.view_as(request.user, user_id, body.code, request.login_session, request=request)
    return {"ok": True}


@users.post("/{user_id}/password")
@require_section("access")
def reset_password(request, user_id: int, body: NewPasswordIn):
    service.reset_password(request.user, user_id, password=body.password, request=request)
    return {"ok": True}


# ---------- Разделы человека (S97) ----------


class PersonSectionOut(Schema):
    code: str
    allowed: bool


class PersonSectionsOut(Schema):
    items: list[PersonSectionOut]


class PersonSectionIn(Schema):
    code: str = Field(max_length=64)
    allowed: bool


@users.get("/{user_id}/sections", response=PersonSectionsOut)
@require_section("access")
def list_person_sections(request, user_id: int):
    """Разделы роли человека: виден раздел ему или убран. Только владельцу платформы."""
    return service.person_sections(request.user, user_id)


@users.post("/{user_id}/sections", response=PersonSectionsOut)
@require_section("access")
def set_person_section(request, user_id: int, body: PersonSectionIn):
    return service.set_person_section(
        request.user, user_id, code=body.code, allowed=body.allowed, request=request
    )


# ---------- Права ролей (T37, D-172) ----------

rights = Router(tags=["access"])


class RightOut(Schema):
    kind: Literal["section", "action"]
    code: str
    allowed: bool
    default: bool
    editable: bool
    locked: bool


class RoleRightsOut(Schema):
    role: str
    items: list[RightOut]


class RightsOut(Schema):
    roles: list[RoleRightsOut]


class RightIn(Schema):
    role: str = Field(max_length=32)
    kind: Literal["section", "action"]
    code: str = Field(max_length=64)
    # null — вернуть умолчание роли.
    allowed: bool | None = None


@rights.get("", response=RightsOut)
@require_section("access")
def list_rights(request):
    """Права ролей, которые человек настраивает: владелец — всех, директор и РОП — менеджеров,
    руководителей групп и закупа."""
    return service.rights_view(request.user)


@rights.post("", response=RightsOut)
@require_section("access")
def set_right(request, body: RightIn):
    return service.set_grant(
        request.user, role=body.role, kind=body.kind, code=body.code, allowed=body.allowed,
        request=request,
    )  # fmt: skip


# ---------- Консоль платформы: попытки входа (T08) ----------

logins = Router(tags=["console"])


class LoginAlertOut(Schema):
    email: str
    failures: int
    addresses: int
    last_at: datetime
    locked: bool
    held: bool


class LoginAlertsOut(Schema):
    items: list[LoginAlertOut]
    limit: int
    window: int
    hours: int


class UnlockIn(Schema):
    email: str


@logins.get("/logins", response=LoginAlertsOut)
@require_section("console")
def login_alerts(request):
    """Почты с неверными паролями за 24 часа и блоки входа: почта, адрес."""
    return service.login_alerts()


@logins.post("/logins/unlock", response=LoginAlertsOut)
@require_section("console")
def unlock(request, body: UnlockIn):
    """Снять блок входа: и общий блок почты, и блок адреса (5 попыток, 15 минут)."""
    return service.unlock_email(request.user, body.email, request=request)
