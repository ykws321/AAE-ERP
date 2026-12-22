"""Входы сотрудников (S95): продление, блокировка после простоя, «Где вы вошли», закрытие."""

from datetime import timedelta

import pytest
from django.test import Client
from django.utils import timezone

from apps.accounts import totp
from apps.accounts.models import LoginSession, Role, User
from apps.accounts.sessions import device_name
from apps.audit.models import AuditLog

from .conftest import EMAIL, PASSWORD, TOTP_SECRET, do_login, post_json

ME = "/api/v1/me"
ALIVE = "/api/auth/alive"
UNLOCK = "/api/auth/unlock"
MINE = "/api/v1/account/logins"
PHONE = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 19_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/19.0 Mobile/15E148 Safari/604.1"
)


@pytest.fixture
def clock(monkeypatch):
    """Часы теста: clock(hours=4) — прошло 4 часа."""
    real, shift = timezone.now, {"by": timedelta()}
    monkeypatch.setattr(timezone, "now", lambda: real() + shift["by"])

    def go(**by):
        shift["by"] += timedelta(**by)

    return go


@pytest.fixture
def manager(make_user):
    return make_user(first_name="Дана")


def code_now(user):
    User.objects.filter(pk=user.pk).update(totp_step=0)
    return totp.code_at(TOTP_SECRET, totp.step_of(timezone.now()))


# ---------- Продление и блокировка ----------


def test_work_prolongs_the_session_for_the_whole_day(client, manager, clock):
    do_login(client)
    for _ in range(8):  # 24 часа работы с перерывами по 3 часа
        clock(hours=3)
        assert post_json(client, ALIVE).status_code == 200
    assert client.get(ME).status_code == 200


def test_screen_locks_after_four_hours_without_actions(client, manager, clock):
    do_login(client)
    clock(hours=3, minutes=59)
    # Экран сам обновляется всё время простоя: это не действие человека.
    assert client.get(ME).status_code == 200
    clock(minutes=2)
    for _ in range(2):
        answer = client.get(ME)
        assert (answer.status_code, answer.json()) == (423, {"error": "locked"})
    assert client.get("/api/v1/orders/list").status_code == 423
    assert AuditLog.objects.filter(action="auth.locked").count() == 1  # запись 1, не на запрос


def test_locked_screen_is_not_opened_by_an_action(client, manager, clock):
    do_login(client)
    clock(hours=4)
    assert post_json(client, ALIVE).status_code == 423
    assert client.get(ME).status_code == 423


def test_password_opens_the_screen_of_a_person_without_the_code(client, manager, clock):
    do_login(client)
    clock(hours=4)
    assert client.get("/api/auth/lock").json() == {
        "name": "Дана", "email": EMAIL, "factor": "password",
    }  # fmt: skip
    wrong = post_json(client, UNLOCK, {"secret": "ne-tot-parol"})
    assert (wrong.status_code, wrong.json()) == (401, {"error": "wrong_password"})
    assert client.get(ME).status_code == 423
    answer = post_json(client, UNLOCK, {"secret": PASSWORD})
    assert (answer.status_code, answer.json()["email"]) == (200, EMAIL)
    assert client.get(ME).status_code == 200
    assert AuditLog.objects.filter(action="auth.unlocked").count() == 1


def test_only_the_code_opens_the_screen_of_the_director(client, make_user, clock):
    boss = make_user(email="boss@example.kz", role=Role.DIRECTOR)
    do_login(client, "boss@example.kz")
    clock(hours=5)
    assert client.get("/api/auth/lock").json()["factor"] == "code"
    refused = post_json(client, UNLOCK, {"secret": PASSWORD})
    assert (refused.status_code, refused.json()) == (401, {"error": "bad_code"})
    assert post_json(client, UNLOCK, {"secret": code_now(boss)}).status_code == 200
    assert client.get(ME).status_code == 200


def test_five_wrong_answers_end_the_session(client, manager, clock):
    do_login(client)
    clock(hours=4)
    codes = [post_json(client, UNLOCK, {"secret": "ne-tot-parol"}).json() for _ in range(5)]
    assert codes == [{"error": "wrong_password"}] * 4 + [{"error": "unauthorized"}]
    assert client.get(ME).status_code == 401
    assert post_json(client, UNLOCK, {"secret": PASSWORD}).status_code == 401
    # Попытки идут в общий лимит входа: новый вход тоже ждёт.
    assert do_login(client).status_code == 429


def test_night_ends_the_session_completely(client, manager, clock):
    """12 часов без действий — вход заново: пароль и код, не 1 код."""
    do_login(client)
    clock(hours=12, minutes=1)
    assert client.get(ME).status_code == 401
    assert post_json(client, UNLOCK, {"secret": PASSWORD}).status_code == 401


def test_open_screen_needs_no_unlock(client, manager):
    do_login(client)
    assert post_json(client, UNLOCK, {"secret": "x"}).status_code == 200
    assert not AuditLog.objects.filter(action="auth.unlocked").exists()


def test_closed_browser_forgets_the_session(client, manager):
    """Cookie без срока: закрыл приложение — вход заново."""
    do_login(client)
    assert client.cookies["sessionid"]["max-age"] == ""
    assert client.cookies["sessionid"]["expires"] == ""


@pytest.mark.parametrize("url", [ALIVE, UNLOCK])
def test_nobody_is_not_a_session(client, db, url):
    assert post_json(client, url, {"secret": "x"}).status_code == 401
    assert client.get("/api/auth/lock").status_code == 401


# ---------- «Где вы вошли» ----------


def second_device(email=EMAIL):
    phone = Client(HTTP_USER_AGENT=PHONE)
    assert do_login(phone, email).status_code == 200
    return phone


def test_person_sees_his_devices_and_closes_one(client, manager):
    do_login(client)
    phone = second_device()
    rows = client.get(MINE).json()
    assert [row["current"] for row in rows] == [True, False]
    assert rows[1]["device"] == "Safari, iPhone"
    left = post_json(client, f"{MINE}/close", {"id": rows[1]["id"]}).json()
    assert [row["id"] for row in left] == [rows[0]["id"]]
    assert phone.get(ME).status_code == 401
    assert client.get(ME).status_code == 200
    assert AuditLog.objects.get(action="auth.session_closed").data["device"] == "Safari, iPhone"
    own = post_json(client, f"{MINE}/close", {"id": rows[0]["id"]})
    assert (own.status_code, own.json()) == (409, {"error": "own_login"})


def test_close_all_keeps_the_current_one(client, manager):
    do_login(client)
    phones = [second_device(), second_device()]
    assert len(post_json(client, f"{MINE}/close").json()) == 1
    assert [phone.get(ME).status_code for phone in phones] == [401, 401]
    assert client.get(ME).status_code == 200


def test_stranger_login_is_not_closed_by_its_number(client, manager, make_user):
    make_user(email="other@example.kz")
    other = second_device("other@example.kz")
    row = LoginSession.objects.get()
    do_login(client)
    assert post_json(client, f"{MINE}/close", {"id": row.pk}).status_code == 404
    assert other.get(ME).status_code == 200
    assert [item["id"] for item in client.get(MINE).json()] != [row.pk]


def test_owner_closes_the_logins_of_an_employee(client, manager, make_user):
    make_user(email="owner@example.kz", role=Role.PLATFORM_OWNER)
    phone = second_device()
    do_login(client, "owner@example.kz")
    url = f"/api/v1/users/{manager.pk}/logins"
    assert [row["device"] for row in client.get(url).json()] == ["Safari, iPhone"]
    assert post_json(client, f"{url}/close").json() == []
    assert phone.get(ME).status_code == 401
    assert client.get(ME).status_code == 200


@pytest.mark.parametrize("role", [Role.DIRECTOR, Role.SALES_HEAD])
def test_only_the_owner_sees_the_logins_of_others(client, manager, make_user, role):
    make_user(email="boss@example.kz", role=role)
    phone = second_device()
    do_login(client, "boss@example.kz")
    url = f"/api/v1/users/{manager.pk}/logins"
    assert client.get(url).status_code == 403
    assert post_json(client, f"{url}/close").status_code == 403
    assert phone.get(ME).status_code == 200


def test_new_password_closes_other_logins(client, manager, make_user):
    do_login(client)
    phone = second_device()
    body = {"current": PASSWORD, "new": "Sovsem-Drugoi-7"}
    assert post_json(client, "/api/v1/account/password", body).status_code == 200
    assert phone.get(ME).status_code == 401
    assert [row["current"] for row in client.get(MINE).json()] == [True]
    # Пароль задал владелец платформы: закрыты все входы.
    owner = Client()
    make_user(email="owner@example.kz", role=Role.PLATFORM_OWNER)
    do_login(owner, "owner@example.kz")
    url = f"/api/v1/users/{manager.pk}"
    assert post_json(owner, f"{url}/password", {"password": "Tretii-Parol-5"}).status_code == 200
    assert owner.get(f"{url}/logins").json() == []
    assert client.get(ME).status_code == 401


def test_switched_off_employee_loses_all_logins(client, manager, make_user):
    make_user(email="owner@example.kz", role=Role.PLATFORM_OWNER)
    phone = second_device()
    do_login(client, "owner@example.kz")
    url = f"/api/v1/users/{manager.pk}"
    assert post_json(client, url, {"is_active": False}).status_code == 200
    assert client.get(f"{url}/logins").json() == []
    # Сотрудника вернули — старый вход не ожил.
    assert post_json(client, url, {"is_active": True}).status_code == 200
    assert phone.get(ME).status_code == 401


def test_lost_phone_loses_its_login_with_the_code(client, make_user):
    boss = make_user(email="boss@example.kz", role=Role.DIRECTOR)
    make_user(email="owner@example.kz", role=Role.PLATFORM_OWNER)
    phone = second_device("boss@example.kz")
    do_login(client, "owner@example.kz")
    assert post_json(client, f"/api/v1/users/{boss.pk}/second-factor").status_code == 200
    assert phone.get(ME).status_code == 401
    assert client.get(ME).status_code == 200


def test_logout_closes_the_row(client, manager):
    do_login(client)
    phone = second_device()
    post_json(phone, "/api/auth/logout")
    assert len(client.get(MINE).json()) == 1


def test_old_rows_are_removed(client, manager, clock):
    do_login(client)
    clock(days=31)
    do_login(client)
    assert LoginSession.objects.count() == 1


@pytest.mark.parametrize(
    ("agent", "name"),
    [
        (PHONE, "Safari, iPhone"),
        ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
         "Chrome/143.0.0.0 Safari/537.36 Edg/143.0.0.0", "Edge, Windows"),
        ("Mozilla/5.0 (Linux; Android 16; SM-S931B) AppleWebKit/537.36 (KHTML, like Gecko) "
         "Chrome/143.0.0.0 Mobile Safari/537.36", "Chrome, Android"),
        ("curl/8.9", ""),
        ("", ""),
    ],
)  # fmt: skip
def test_device_name(agent, name):
    assert device_name(agent) == name
