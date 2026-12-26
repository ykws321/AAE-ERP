"""Первый запуск, профиль и раздел «Доступы»."""

import pytest
from django.test import override_settings

from apps.accounts.models import Role, User
from apps.audit.models import AuditLog

from .conftest import EMAIL, PASSWORD, do_login, post_json

SETUP_STATE = "/api/auth/setup-state"
SETUP = "/api/auth/setup"
ACCOUNT = "/api/v1/account"
USERS = "/api/v1/users"
NEW_PASSWORD = "Fresh-Tulip-42"
OWNER = "owner@example.kz"


# --- Первый запуск ---------------------------------------------------------------


def test_setup_is_open_only_while_there_are_no_users(client, make_user):
    assert client.get(SETUP_STATE).json() == {"needed": True, "code": False}
    make_user()
    assert client.get(SETUP_STATE).json() == {"needed": False, "code": False}
    response = post_json(client, SETUP, {"email": OWNER, "password": NEW_PASSWORD})
    assert (response.status_code, response.json()) == (409, {"error": "setup_done"})
    assert User.objects.count() == 1


def test_setup_creates_the_platform_owner_and_logs_in(client, db):
    response = post_json(client, SETUP, {"email": " Owner@Example.KZ ", "password": NEW_PASSWORD})
    assert response.status_code == 200
    assert (response.json()["email"], response.json()["role"]) == (OWNER, "platform_owner")
    owner = User.objects.get()
    assert (owner.is_staff, owner.is_superuser, owner.check_password(NEW_PASSWORD)) == (True,) * 3
    assert client.get("/api/v1/me").json()["email"] == OWNER  # сессия открыта
    actions = set(AuditLog.objects.values_list("action", flat=True))
    assert actions == {"auth.setup", "auth.login"}
    assert NEW_PASSWORD not in str(list(AuditLog.objects.values_list("data", flat=True)))
    client.logout()
    assert do_login(client, email=OWNER, password=NEW_PASSWORD).status_code == 200


@pytest.mark.parametrize(
    ("body", "status", "code"),
    [
        ({"email": "not-a-mail", "password": NEW_PASSWORD}, 422, "bad_email"),
        ({"email": OWNER, "password": "short"}, 422, "weak_password"),
        ({"email": OWNER, "password": "1234567890123"}, 422, "weak_password"),
        ({"email": OWNER, "password": "owner@example.kz"}, 422, "weak_password"),
        ({"email": OWNER, "password": ""}, 400, "bad_request"),
        ({"email": OWNER}, 400, "bad_request"),
        ({"email": 5, "password": NEW_PASSWORD}, 400, "bad_request"),
    ],
)
def test_bad_setup_is_refused(client, db, body, status, code):
    response = post_json(client, SETUP, body)
    assert (response.status_code, response.json()) == (status, {"error": code})
    assert User.objects.count() == 0


def test_a_control_character_never_reaches_the_owner_address(client, db):
    """Знак вставки из консоли глазами не виден: с ним адрес записан, а войти с ним нельзя.
    Раньше CRM отказывала, с круга 111 T62 знак убирает разбор запроса."""
    response = post_json(client, SETUP, {"email": f"{OWNER}\b", "password": NEW_PASSWORD})
    assert (response.status_code, response.json()["email"]) == (200, OWNER)
    assert User.objects.get().email == OWNER
    client.logout()
    assert do_login(client, email=OWNER, password=NEW_PASSWORD).status_code == 200


def test_setup_needs_a_csrf_token(db):
    from django.test import Client

    strict = Client(enforce_csrf_checks=True)
    response = post_json(strict, SETUP, {"email": OWNER, "password": NEW_PASSWORD})
    assert response.status_code == 403
    assert User.objects.count() == 0


@override_settings(APP_ENV="prod", SETUP_CODE="")
def test_setup_is_closed_on_a_work_server_without_a_code(client, db):
    assert client.get(SETUP_STATE).json() == {"needed": False, "code": False}
    response = post_json(client, SETUP, {"email": OWNER, "password": NEW_PASSWORD})
    assert (response.status_code, response.json()) == (409, {"error": "setup_done"})
    assert User.objects.count() == 0


@override_settings(APP_ENV="prod", SETUP_CODE="install-code-7")
def test_setup_on_a_work_server_needs_the_code(client, db):
    assert client.get(SETUP_STATE).json() == {"needed": True, "code": True}
    for code in ("", "install-code-8"):
        body = {"email": OWNER, "password": NEW_PASSWORD, "code": code}
        response = post_json(client, SETUP, body)
        assert (response.status_code, response.json()) == (403, {"error": "bad_setup_code"})
    assert User.objects.count() == 0
    body = {"email": OWNER, "password": NEW_PASSWORD, "code": "install-code-7"}
    assert post_json(client, SETUP, body).status_code == 200


# --- Профиль -----------------------------------------------------------------------


@pytest.fixture
def manager(client, make_user):
    user = make_user(role=Role.MANAGER)
    do_login(client)
    return user


def test_profile_routes_need_a_login(client, db):
    assert post_json(client, f"{ACCOUNT}/password", {"current": "a", "new": "b"}).status_code == 401
    assert (
        post_json(client, f"{ACCOUNT}/email", {"email": "a@b.kz", "password": "b"}).status_code
        == 401
    )


def test_person_changes_the_own_password(client, manager):
    body = {"current": PASSWORD, "new": NEW_PASSWORD}
    assert post_json(client, f"{ACCOUNT}/password", body).json() == {"ok": True}
    assert client.get("/api/v1/me").status_code == 200  # это окно остаётся в системе
    client.logout()
    assert do_login(client).status_code == 401  # старый пароль не работает
    assert do_login(client, password=NEW_PASSWORD).status_code == 200
    assert AuditLog.objects.filter(action="account.password_changed").count() == 1
    assert NEW_PASSWORD not in str(list(AuditLog.objects.values_list("data", flat=True)))


def test_other_sessions_close_after_a_password_change(client, manager):
    from django.test import Client

    second = Client()
    do_login(second)
    post_json(client, f"{ACCOUNT}/password", {"current": PASSWORD, "new": NEW_PASSWORD})
    assert second.get("/api/v1/me").status_code == 401


@pytest.mark.parametrize(
    ("body", "status", "code"),
    [
        ({"current": "Wrong-Horse-9", "new": NEW_PASSWORD}, 403, "wrong_password"),
        ({"current": PASSWORD, "new": "short"}, 422, "weak_password"),
        ({"current": PASSWORD, "new": "manager@example.kz"}, 422, "weak_password"),
        ({"current": PASSWORD}, 422, "bad_request"),
    ],
)
def test_bad_password_change_is_refused(client, manager, body, status, code):
    response = post_json(client, f"{ACCOUNT}/password", body)
    assert (response.status_code, response.json()) == (status, {"error": code})
    manager.refresh_from_db()
    assert manager.check_password(PASSWORD)


def test_person_changes_the_own_email(client, manager, make_user):
    make_user(email="taken@example.kz")
    url = f"{ACCOUNT}/email"
    wrong = post_json(client, url, {"email": "new@example.kz", "password": "Wrong-Horse-9"})
    assert (wrong.status_code, wrong.json()) == (403, {"error": "wrong_password"})
    taken = post_json(client, url, {"email": "Taken@example.kz", "password": PASSWORD})
    assert (taken.status_code, taken.json()) == (409, {"error": "email_taken"})
    bad = post_json(client, url, {"email": "not-a-mail", "password": PASSWORD})
    assert (bad.status_code, bad.json()) == (422, {"error": "bad_email"})
    manager.refresh_from_db()
    assert manager.email == EMAIL
    done = post_json(client, url, {"email": " New@Example.kz ", "password": PASSWORD})
    assert done.json() == {"email": "new@example.kz"}
    assert client.get("/api/v1/me").json()["email"] == "new@example.kz"
    log = AuditLog.objects.get(action="account.email_changed")
    assert log.data == {"old": EMAIL, "new": "new@example.kz"}
    client.logout()
    assert do_login(client, email="new@example.kz").status_code == 200


# --- Раздел «Доступы» ----------------------------------------------------------------


@pytest.fixture
def owner(client, make_user):
    user = make_user(email=OWNER, role=Role.PLATFORM_OWNER, is_staff=True, is_superuser=True)
    do_login(client, email=OWNER)
    return user


def add(client, **extra):
    body = {"email": "new@example.kz", "password": NEW_PASSWORD, "role": "manager", **extra}
    return post_json(client, USERS, body)


@pytest.mark.parametrize("role", [Role.MANAGER, Role.SALES_HEAD, Role.ACCOUNTANT])
def test_role_without_user_management_cannot_touch_users(client, make_user, role):
    target = make_user(email="target@example.kz")
    make_user(role=role)
    do_login(client)
    # РОП видит «Доступы» ради прав ролей (T37, D-172): список без ролей для выдачи.
    if role == Role.SALES_HEAD:
        assert client.get(USERS).json()["roles"] == []
    else:
        assert client.get(USERS).json() == {"error": "forbidden"}
    assert add(client).status_code == 403
    assert post_json(client, f"{USERS}/{target.id}", {"role": "director"}).status_code == 403
    assert (
        post_json(client, f"{USERS}/{target.id}/password", {"password": NEW_PASSWORD}).status_code
        == 403
    )
    assert User.objects.count() == 2
    target.refresh_from_db()
    assert (target.role, target.check_password(PASSWORD)) == ("manager", True)


def test_owner_lists_and_creates_users(client, owner):
    body = add(client, email=" Aigul@Example.kz ", first_name=" Айгуль ", role="sales_head").json()
    assert (body["email"], body["first_name"], body["role"]) == (
        "aigul@example.kz",
        "Айгуль",
        "sales_head",
    )
    assert "password" not in body
    listed = client.get(USERS).json()
    assert (listed["me"], len(listed["roles"])) == (owner.id, 13)  # 12 ролей людей и агент
    assert [item["email"] for item in listed["items"]] == ["aigul@example.kz", OWNER]
    user = User.objects.get(email="aigul@example.kz")
    assert (user.is_staff, user.is_superuser, user.check_password(NEW_PASSWORD)) == (
        False,
        False,
        True,
    )
    log = AuditLog.objects.get(action="access.user_created")
    assert (log.actor_email, log.data) == (
        OWNER,
        {"email": "aigul@example.kz", "role": "sales_head"},
    )
    client.logout()
    assert do_login(client, email="aigul@example.kz", password=NEW_PASSWORD).status_code == 200


@pytest.mark.parametrize(
    ("extra", "status", "code"),
    [
        ({"email": OWNER}, 409, "email_taken"),
        ({"email": "bad"}, 422, "bad_email"),
        ({"password": "short"}, 422, "weak_password"),
        ({"password": "new@example.kz"}, 422, "weak_password"),
        ({"role": "king"}, 422, "bad_role"),
    ],
)
def test_bad_user_is_refused(client, owner, extra, status, code):
    response = add(client, **extra)
    assert (response.status_code, response.json()) == (status, {"error": code})
    assert User.objects.count() == 1


def test_director_manages_employees_but_not_owners(client, make_user, owner):
    client.logout()
    director = make_user(email="director@example.kz", role=Role.DIRECTOR)
    do_login(client, email="director@example.kz")
    assert "platform_owner" not in client.get(USERS).json()["roles"]
    assert "agent" not in client.get(USERS).json()["roles"]
    assert add(client).status_code == 200
    # Директор не выдаёт роль владельца и не меняет владельца.
    assert add(client, email="x@example.kz", role="platform_owner").json() == {"error": "forbidden"}
    assert add(client, email="x@example.kz", role="agent").json() == {"error": "forbidden"}
    employee = User.objects.get(email="new@example.kz")
    raise_role = post_json(client, f"{USERS}/{employee.id}", {"role": "platform_owner"})
    assert (raise_role.status_code, raise_role.json()) == (403, {"error": "forbidden"})
    assert post_json(client, f"{USERS}/{owner.id}", {"is_active": False}).status_code == 403
    assert (
        post_json(client, f"{USERS}/{owner.id}/password", {"password": NEW_PASSWORD}).status_code
        == 403
    )
    owner.refresh_from_db()
    employee.refresh_from_db()
    assert (owner.is_active, owner.check_password(PASSWORD), employee.role) == (
        True,
        True,
        "manager",
    )
    assert director.role == "director"


def test_owner_changes_role_name_and_access(client, owner, make_user):
    employee = make_user()
    url = f"{USERS}/{employee.id}"
    body = post_json(client, url, {"role": "team_lead", "first_name": "Тимур"}).json()
    assert (body["role"], body["first_name"], body["is_active"]) == ("team_lead", "Тимур", True)
    assert AuditLog.objects.get(action="access.user_updated").data == {
        "role": ["manager", "team_lead"],
        "first_name": True,
    }
    assert post_json(client, url, {"role": "team_lead"}).status_code == 200  # без изменений
    assert AuditLog.objects.filter(action="access.user_updated").count() == 1
    assert post_json(client, url, {"role": "king"}).json() == {"error": "bad_role"}
    assert post_json(client, f"{USERS}/999999", {"role": "manager"}).json() == {
        "error": "not_found"
    }


def test_switched_off_employee_cannot_log_in_and_loses_the_session(client, owner, make_user):
    from django.test import Client

    employee = make_user()
    session = Client()
    do_login(session)
    assert session.get("/api/v1/me").status_code == 200
    post_json(client, f"{USERS}/{employee.id}", {"is_active": False})
    assert session.get("/api/v1/me").status_code == 401
    assert do_login(Client()).status_code == 401
    post_json(client, f"{USERS}/{employee.id}", {"is_active": True})
    assert do_login(Client()).status_code == 200


def test_promotion_to_owner_opens_the_console_and_demotion_closes_it(client, owner, make_user):
    employee = make_user()
    post_json(client, f"{USERS}/{employee.id}", {"role": "platform_owner"})
    employee.refresh_from_db()
    assert (employee.is_staff, employee.is_superuser) == (True, True)
    post_json(client, f"{USERS}/{employee.id}", {"role": "manager"})
    employee.refresh_from_db()
    assert (employee.is_staff, employee.is_superuser) == (False, False)


def test_person_cannot_change_the_own_role_access_or_password_here(client, owner):
    me = f"{USERS}/{owner.id}"
    for body in ({"role": "manager"}, {"is_active": False}):
        response = post_json(client, me, body)
        assert (response.status_code, response.json()) == (409, {"error": "own_account"})
    own_password = post_json(client, f"{me}/password", {"password": NEW_PASSWORD})
    assert (own_password.status_code, own_password.json()) == (409, {"error": "own_account"})
    assert (
        post_json(client, me, {"first_name": "Ерасыл", "role": "platform_owner"}).status_code == 200
    )
    owner.refresh_from_db()
    assert (owner.role, owner.is_active, owner.first_name) == ("platform_owner", True, "Ерасыл")
    assert owner.check_password(PASSWORD)


def test_owner_removes_another_owner_and_1_owner_always_stays(client, owner, make_user):
    second = make_user(email="second@example.kz", role=Role.PLATFORM_OWNER, is_staff=True)
    assert post_json(client, f"{USERS}/{second.id}", {"is_active": False}).status_code == 200
    second.refresh_from_db()
    assert second.is_active is False
    assert User.objects.filter(role="platform_owner", is_active=True).count() == 1


def test_owner_who_lost_the_right_during_the_request_changes_nothing(owner, make_user):
    # 2 владельца отключают друг друга в 1 момент. Второй запрос видит, что его право уже снято.
    from apps.accounts import service
    from config.errors import ApiProblem

    second = make_user(email="second@example.kz", role=Role.PLATFORM_OWNER, is_staff=True)
    stale = User.objects.get(pk=second.pk)  # копия второго владельца до правки
    service.update_user(owner, second.id, changes={"is_active": False})
    with pytest.raises(ApiProblem) as caught:
        service.update_user(stale, owner.id, changes={"is_active": False})
    assert caught.value.code == "forbidden"
    with pytest.raises(ApiProblem):
        service.reset_password(stale, owner.id, password=NEW_PASSWORD)
    owner.refresh_from_db()
    assert (owner.is_active, owner.check_password(PASSWORD)) == (True, True)


def test_owner_sets_a_new_password_for_an_employee(client, owner, make_user):
    from django.test import Client

    employee = make_user()
    session = Client()
    do_login(session)
    weak = post_json(client, f"{USERS}/{employee.id}/password", {"password": "short"})
    assert (weak.status_code, weak.json()) == (422, {"error": "weak_password"})
    done = post_json(client, f"{USERS}/{employee.id}/password", {"password": NEW_PASSWORD})
    assert done.json() == {"ok": True}
    assert session.get("/api/v1/me").status_code == 401  # старые сессии сотрудника закрыты
    assert do_login(Client()).status_code == 401
    assert do_login(Client(), password=NEW_PASSWORD).status_code == 200
    log = AuditLog.objects.get(action="access.password_reset")
    assert (log.actor_email, log.object_id, log.data) == (
        OWNER,
        str(employee.id),
        {"email": employee.email},
    )
