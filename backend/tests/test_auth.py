from datetime import timedelta

import pytest
from django.db import DatabaseError, IntegrityError
from django.test import Client
from django.utils import timezone

from apps.accounts.models import Role, User
from apps.accounts.roles import ACTIONS, ALL_SECTIONS, MENU
from apps.audit.models import AuditLog

from .conftest import EMAIL, LOGIN_URL, LOGOUT_URL, PASSWORD, do_login, post_json


def test_health_needs_no_login(client, db):
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_reports_a_lost_database(client, db, monkeypatch):
    class LostConnection:
        def cursor(self):
            raise DatabaseError("no connection")

    monkeypatch.setattr("config.api.connection", LostConnection())
    response = client.get("/api/v1/health")
    assert response.status_code == 503
    assert response.json() == {"status": "database_unavailable"}


def test_me_requires_login(client, db):
    assert client.get("/api/v1/me").status_code == 401


def test_login_returns_role_and_menu(client, make_user):
    make_user(role=Role.SALES_HEAD)
    response = do_login(client)
    assert response.status_code == 200
    body = response.json()
    assert body["role"] == "sales_head"
    assert "campaigns" in body["menu"]
    assert "console" not in body["menu"]
    me = client.get("/api/v1/me")
    assert me.status_code == 200
    assert me.json() == body
    assert AuditLog.objects.filter(action="auth.login", actor_email=EMAIL).count() == 1


def test_login_ignores_email_case(client, make_user):
    make_user()
    assert do_login(client, email="  Manager@Example.KZ ").status_code == 200


def test_wrong_password_is_refused_and_logged(client, make_user):
    make_user()
    response = do_login(client, password="wrong-password")
    assert response.status_code == 401
    assert response.json() == {"error": "invalid_credentials"}
    assert client.get("/api/v1/me").status_code == 401
    log = AuditLog.objects.get(action="auth.login_failed")
    assert log.data == {"email": EMAIL}
    assert log.ip == "127.0.0.1"


def test_unknown_email_gets_the_same_answer(client, db):
    response = do_login(client, email="nobody@example.kz")
    assert response.status_code == 401
    assert response.json() == {"error": "invalid_credentials"}


def test_inactive_user_cannot_login(client, make_user):
    make_user(is_active=False)
    assert do_login(client).status_code == 401


def test_agent_role_cannot_login(client, make_user):
    make_user(role=Role.AGENT)
    response = do_login(client)
    assert response.status_code == 403
    assert response.json() == {"error": "role_cannot_login"}
    assert client.get("/api/v1/me").status_code == 401
    assert AuditLog.objects.filter(action="auth.login_denied").count() == 1


def test_login_requires_csrf_token(make_user):
    make_user()
    strict = Client(enforce_csrf_checks=True)
    assert do_login(strict).status_code == 403
    assert strict.get("/api/auth/csrf").status_code == 200
    token = strict.cookies["csrftoken"].value
    response = post_json(
        strict, LOGIN_URL, {"email": EMAIL, "password": PASSWORD}, HTTP_X_CSRFTOKEN=token
    )
    assert response.status_code == 200


def test_4_failures_do_not_lock(client, make_user):
    make_user()
    for _ in range(4):
        assert do_login(client, password="wrong-password").status_code == 401
    assert do_login(client).status_code == 200


def test_5_failures_lock_the_right_password_too(client, make_user):
    make_user()
    for _ in range(5):
        assert do_login(client, password="wrong-password").status_code == 401
    response = do_login(client)
    assert response.status_code == 429
    assert response.json() == {"error": "too_many_attempts"}
    assert AuditLog.objects.filter(action="auth.login_blocked").count() == 1
    assert AuditLog.objects.filter(action="auth.login").count() == 0


def test_old_failures_do_not_lock(client, make_user, settings):
    make_user()
    for _ in range(5):
        do_login(client, password="wrong-password")
    age = timedelta(minutes=settings.LOGIN_FAILURE_WINDOW_MINUTES + 1)
    AuditLog.objects.filter(action="auth.login_failed").update(created_at=timezone.now() - age)
    assert do_login(client).status_code == 200


def test_success_resets_the_failure_count(client, make_user):
    make_user()
    for _ in range(4):
        do_login(client, password="wrong-password")
    assert do_login(client).status_code == 200
    post_json(client, LOGOUT_URL)
    for _ in range(4):
        do_login(client, password="wrong-password")
    assert do_login(client).status_code == 200


def test_lock_is_for_1_email_only(client, make_user):
    make_user()
    make_user(email="other@example.kz")
    for _ in range(5):
        do_login(client, password="wrong-password")
    assert do_login(client, email="other@example.kz").status_code == 200


def test_lock_is_for_1_address_only(client, make_user):
    make_user()
    body = {"email": EMAIL, "password": "wrong-password"}
    for _ in range(5):
        post_json(client, LOGIN_URL, body, REMOTE_ADDR="10.0.0.1")
    good = {"email": EMAIL, "password": PASSWORD}
    assert post_json(client, LOGIN_URL, good, REMOTE_ADDR="10.0.0.1").status_code == 429
    assert post_json(client, LOGIN_URL, good, REMOTE_ADDR="10.0.0.2").status_code == 200


def test_logout_ends_the_session(client, make_user):
    make_user()
    do_login(client)
    assert post_json(client, LOGOUT_URL).status_code == 200
    assert client.get("/api/v1/me").status_code == 401
    assert AuditLog.objects.filter(action="auth.logout", actor_email=EMAIL).count() == 1


def test_logout_without_session_is_ok(client, db):
    assert post_json(client, LOGOUT_URL).status_code == 200
    assert AuditLog.objects.count() == 0


@pytest.mark.parametrize(
    "raw",
    [
        "{",
        "[]",
        '{"email": 5, "password": "x"}',
        '{"email": "a@b.kz"}',
        '{"email": "", "password": "x"}',
    ],
)
def test_bad_body_is_refused(client, db, raw):
    response = client.post(LOGIN_URL, data=raw, content_type="application/json")
    assert response.status_code == 400
    assert response.json() == {"error": "bad_request"}


def test_login_refuses_get(client, db):
    assert client.get(LOGIN_URL).status_code == 405


def test_email_is_unique_without_case(make_user):
    make_user(email="a@example.kz")
    with pytest.raises(IntegrityError):
        make_user(email="A@Example.kz")


def test_database_refuses_a_case_duplicate(make_user):
    make_user(email="a@example.kz")
    # bulk_create не вызывает save(). Дубль должна остановить сама база.
    with pytest.raises(IntegrityError):
        User.objects.bulk_create([User(email="A@EXAMPLE.KZ", password="!")])


def test_every_role_has_a_menu_from_known_sections():
    assert set(MENU) == set(Role.values)
    for sections in MENU.values():
        assert set(sections) <= set(ALL_SECTIONS)
    assert MENU[Role.AGENT] == []
    assert set(MENU[Role.PLATFORM_OWNER]) == set(ALL_SECTIONS)


def test_menu_starts_with_the_home_screen_then_follows_one_order():
    """S62: главный экран роли первым (вкладка «Роли и экраны»), остальное — общим порядком."""
    homes = {Role.PLATFORM_OWNER: "console", Role.CATALOG_KEEPER: "catalog_queue",
             Role.STOREKEEPER: "stock", Role.TECHNOLOGIST: "samples", Role.MARKETER: "campaigns",
             Role.MANAGER: "my_day", Role.DIRECTOR: "my_day"}  # fmt: skip
    for role, home in homes.items():
        assert MENU[role][0] == home, role
    for role, sections in MENU.items():
        rest = sections[1:]
        assert rest == sorted(rest, key=ALL_SECTIONS.index), role
    assert MENU[Role.SALES_HEAD][:4] == ["my_day", "chat", "clients", "orders"]


# Главный экран раздела требует право: роль с разделом в меню имеет это право.
# Иначе раздел открывается с ошибкой 403 (технолог в «Сообщениях», нашла проба T04).
SECTION_ACTION = {"chat": "chat.work", "stock": "orders.ship"}


def test_every_menu_section_opens_for_its_role():
    for role, sections in MENU.items():
        for section, action in SECTION_ACTION.items():
            if section in sections:
                assert role in ACTIONS[action], (role, section)


def guess(client, address, password="wrong-password", email=EMAIL):
    body = {"email": email, "password": password}
    return post_json(client, LOGIN_URL, body, REMOTE_ADDR=address)


def test_20_failures_from_many_addresses_lock_the_email(client, make_user):
    make_user()
    make_user(email="owner@example.kz", role=Role.PLATFORM_OWNER)
    for number in range(19):
        assert guess(client, f"10.0.1.{number}").status_code == 401
    assert guess(client, "10.0.2.1", PASSWORD).status_code == 200  # 19 — ещё не блок
    post_json(client, LOGOUT_URL)
    for number in range(20):
        guess(client, f"10.0.3.{number}")
    # С нового адреса и с верным паролем: почта закрыта. Другая почта входит.
    # Блок почты держится до часа: у него свой код, «через 15 минут» было бы неправдой (D-362).
    answer = guess(client, "10.0.4.1", PASSWORD)
    assert (answer.status_code, answer.json()) == (429, {"error": "email_locked"})
    guess(client, "10.0.4.2", PASSWORD)
    assert AuditLog.objects.filter(action="auth.email_locked").count() == 1  # 1 запись на блок
    assert AuditLog.objects.get(action="auth.email_locked").data == {"email": EMAIL, "failures": 20}
    # Владелец платформы видит почту в консоли и снимает блок.
    assert do_login(client, "owner@example.kz").status_code == 200
    shown = client.get("/api/v1/console/logins").json()
    assert (shown["limit"], shown["window"]) == (20, 60)
    row = shown["items"][0]
    assert (row["email"], row["failures"], row["addresses"], row["locked"]) == (
        EMAIL,
        39,
        39,
        True,
    )
    after = post_json(client, "/api/v1/console/logins/unlock", {"email": EMAIL.upper()}).json()
    assert after["items"][0]["locked"] is False
    post_json(client, LOGOUT_URL)
    assert guess(client, "10.0.6.1", PASSWORD).status_code == 200


def shut(client, tries=5, email=EMAIL):
    """Человек tries раз ошибся паролем со своего компьютера."""
    for _ in range(tries):
        assert do_login(client, email, "wrong-password").status_code == 401


def test_new_password_opens_the_login_at_once(client, make_user):
    """Человек 5 раз ошибся и пошёл к директору. Новый пароль входит сразу, не через 15 минут."""
    worker = make_user()
    make_user(email="other@example.kz")
    boss = make_user(email="boss@example.kz", role=Role.DIRECTOR)
    shut(client)
    shut(client, email="other@example.kz")
    assert do_login(client).status_code == 429
    do_login(client, boss.email)
    fresh = "Novyi-parol-2027"
    assert post_json(client, f"/api/v1/users/{worker.pk}/password", {"password": fresh}).json() == {
        "ok": True
    }
    assert AuditLog.objects.get(action="access.password_reset").data == {"email": EMAIL}
    post_json(client, LOGOUT_URL)
    assert do_login(client, password=fresh).status_code == 200
    # Чужая почта от этого не открылась.
    assert do_login(client, "other@example.kz").status_code == 429


def test_owner_sees_and_lifts_the_block_of_1_address(client, make_user):
    """«Снять блок» снимал только блок почты, а блок адреса консоль не показывала (D-362)."""
    make_user()
    make_user(email="calm@example.kz")
    make_user(email="owner@example.kz", role=Role.PLATFORM_OWNER)
    shut(client)
    shut(client, 4, "calm@example.kz")
    shut(client, 1, "another@example.kz")
    do_login(client, "owner@example.kz")
    rows = client.get("/api/v1/console/logins").json()["items"]
    assert [(row["email"], row["locked"], row["held"]) for row in rows] == [
        (EMAIL, False, True),
        ("calm@example.kz", False, False),
        ("another@example.kz", False, False),
    ]
    after = post_json(client, "/api/v1/console/logins/unlock", {"email": EMAIL}).json()["items"]
    assert [row["held"] for row in after] == [False, False, False]
    post_json(client, LOGOUT_URL)
    assert do_login(client).status_code == 200


def test_held_address_goes_first_in_the_console(client, make_user):
    """Закрытый вход стоит выше открытого, у которого ошибок больше."""
    make_user(email="owner@example.kz", role=Role.PLATFORM_OWNER)
    for number in range(9):
        guess(client, f"10.0.1.{number}", email="many@example.kz")
    shut(client)
    do_login(client, "owner@example.kz")
    rows = client.get("/api/v1/console/logins").json()["items"]
    assert [(row["email"], row["failures"], row["held"]) for row in rows] == [
        (EMAIL, 5, True),
        ("many@example.kz", 9, False),
    ]


def test_locked_email_says_so_on_the_lock_screen_and_in_view_as(client, make_user, monkeypatch):
    """Почта закрыта до часа: те же слова под замком и в «Смотреть как», не «через 15 минут»."""
    worker = make_user()
    boss = make_user(email="boss@example.kz", role=Role.DIRECTOR)
    do_login(client, boss.email)
    for number in range(20):
        guess(Client(), f"10.0.1.{number}", email=boss.email)
    body = {"code": "000000"}
    answer = post_json(client, f"/api/v1/users/{worker.pk}/view", body)
    assert (answer.status_code, answer.json()) == (429, {"error": "email_locked"})
    monkeypatch.setattr("apps.accounts.sessions.locked", lambda request: True)
    answer = post_json(client, "/api/auth/unlock", {"secret": "000000"})
    assert (answer.status_code, answer.json()) == (429, {"error": "email_locked"})


def test_1_address_block_does_not_close_the_lock_screen(client, make_user, monkeypatch):
    """5 чужих ошибок с 1 адреса не закрывают экран тому, кто уже работает."""
    make_user()
    do_login(client)
    for _ in range(5):
        guess(Client(), "10.0.1.1")
    monkeypatch.setattr("apps.accounts.sessions.locked", lambda request: True)
    assert post_json(client, "/api/auth/unlock", {"secret": PASSWORD}).status_code == 200


def test_email_lock_ends_with_the_window(client, make_user, settings):
    make_user()
    for number in range(20):
        guess(client, f"10.0.1.{number}")
    age = timedelta(minutes=settings.LOGIN_EMAIL_WINDOW_MINUTES + 1)
    AuditLog.objects.filter(action="auth.login_failed").update(created_at=timezone.now() - age)
    assert guess(client, "10.0.2.1", PASSWORD).status_code == 200


def test_only_the_owner_sees_login_alerts(client, make_user):
    make_user(role=Role.SALES_HEAD)
    do_login(client)
    assert client.get("/api/v1/console/logins").status_code == 403
    assert post_json(client, "/api/v1/console/logins/unlock", {"email": EMAIL}).status_code == 403
