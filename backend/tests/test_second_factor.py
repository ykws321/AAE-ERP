"""Второй фактор входа (T12): код приложения для директора и владельца платформы."""

from datetime import UTC, datetime, timedelta

import pytest
from django.core.management import call_command
from django.utils import timezone

from apps.accounts import service, totp
from apps.accounts.models import Role, User
from apps.audit.models import AuditLog

from .conftest import CODE_URL, LOGIN_URL, LOGOUT_URL, PASSWORD, TOTP_SECRET, do_login, post_json

# Ключ из RFC 6238, приложение B: «12345678901234567890» в base32.
RFC = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"


@pytest.mark.parametrize(
    ("seconds", "code"),
    [(59, "287082"), (1111111109, "081804"), (1234567890, "005924"), (2000000000, "279037")],
)
def test_codes_match_rfc_6238(seconds, code):
    moment = datetime.fromtimestamp(seconds, tz=UTC)
    assert totp.code_at(RFC, totp.step_of(moment)) == code


def test_match_allows_1_step_of_drift_and_no_replay():
    now = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
    step = totp.step_of(now)
    for shift in (-1, 0, 1):
        assert totp.match(RFC, totp.code_at(RFC, step + shift), now, 0) == step + shift
    assert totp.match(RFC, totp.code_at(RFC, step + 2), now, 0) is None
    assert totp.match(RFC, totp.code_at(RFC, step), now, step) is None  # код уже шёл
    assert totp.match(RFC, " " + totp.code_at(RFC, step)[:3] + " " + totp.code_at(RFC, step)[3:],
                      now, 0) == step  # fmt: skip
    assert totp.match(RFC, "12345a", now, 0) is None and totp.match(RFC, "1234", now, 0) is None
    # Цифры полной ширины и арабские приводятся к 0–9; «²» не цифра: кода нет, ошибки 500 нет.
    wide = "".join(chr(0xFF10 + int(sign)) for sign in totp.code_at(RFC, step))
    assert totp.match(RFC, wide, now, 0) == step
    assert totp.match(RFC, "²" * 6, now, 0) is None and totp.match(RFC, "١" * 7, now, 0) is None
    assert len(totp.new_secret()) == 32
    link = totp.uri("ABC", "boss@example.kz", "AAE CRM")
    assert link.startswith("otpauth://totp/AAE%20CRM%3Aboss%40example.kz?secret=ABC&issuer=AAE")


def code(secret=TOTP_SECRET, shift=0):
    return totp.code_at(secret, totp.step_of(timezone.now()) + shift)


def wrong_code():
    """Код, который не совпадает ни с одним кодом окна ±1 шаг: тест не зависит от случая."""
    window = {code(shift=shift) for shift in (-1, 0, 1)}
    return next(f"{n:06d}" for n in range(10**6) if f"{n:06d}" not in window)


def test_owner_sets_up_the_code_before_any_section(client, make_user):
    owner = make_user(email="owner@example.kz", role=Role.PLATFORM_OWNER, totp_on=None)
    me = do_login(client, owner.email).json()
    assert (me["second_factor"], me["second_factor_setup"]) == (False, True)
    assert client.get("/api/v1/users").json() == {"error": "second_factor_setup"}
    started = post_json(client, "/api/v1/account/totp/start").json()
    assert (
        started["qr"].startswith("data:image/png;base64,") and started["secret"] in started["uri"]
    )
    assert post_json(client, "/api/v1/account/totp/confirm", {"code": "000000"}).json() == {
        "error": "bad_code"
    }  # fmt: skip
    me = post_json(client, "/api/v1/account/totp/confirm", {"code": code(started["secret"])})
    assert (me.json()["second_factor"], me.json()["second_factor_setup"]) == (True, False)
    assert client.get("/api/v1/users").status_code == 200
    assert AuditLog.objects.filter(action="account.totp_on").count() == 1
    assert started["secret"] not in str(list(AuditLog.objects.values_list("data", flat=True)))
    # Обязательный код не выключается.
    off = post_json(client, "/api/v1/account/totp/off", {"password": PASSWORD})
    assert off.json() == {"error": "totp_required"}


def test_login_asks_for_the_code_after_the_password(client, make_user):
    owner = make_user(email="owner@example.kz", role=Role.PLATFORM_OWNER)
    first = post_json(client, LOGIN_URL, {"email": owner.email, "password": PASSWORD})
    assert first.json() == {"second_factor": True}
    assert client.get("/api/v1/me").status_code == 401  # пароль без кода не входит
    answer = post_json(client, CODE_URL, {"code": wrong_code()})
    assert (answer.status_code, answer.json()) == (401, {"error": "bad_code"})
    failed = AuditLog.objects.get(action="auth.login_failed")
    assert failed.data == {"email": owner.email, "reason": "code"}
    good = code()
    me = post_json(client, CODE_URL, {"code": good})
    assert me.status_code == 200 and me.json()["second_factor"] is True
    assert AuditLog.objects.get(action="auth.login").data == {"factor": "code"}
    post_json(client, LOGOUT_URL)
    # Тот же код второй раз не входит.
    post_json(client, LOGIN_URL, {"email": owner.email, "password": PASSWORD})
    assert post_json(client, CODE_URL, {"code": good}).json() == {"error": "bad_code"}


def test_5_wrong_codes_end_the_attempt_and_count_as_failures(client, make_user):
    owner = make_user(email="owner@example.kz", role=Role.PLATFORM_OWNER)
    post_json(client, LOGIN_URL, {"email": owner.email, "password": PASSWORD})
    for _ in range(4):
        assert post_json(client, CODE_URL, {"code": wrong_code()}).json() == {"error": "bad_code"}
    # 5-й отказ говорит, сколько ждать. «Время вышло» было неправдой (D-362).
    last = post_json(client, CODE_URL, {"code": wrong_code()})
    assert (last.status_code, last.json()) == (429, {"error": "too_many_attempts"})
    assert post_json(client, CODE_URL, {"code": code()}).json() == {"error": "code_expired"}
    assert post_json(client, CODE_URL, {}).json() == {"error": "bad_request"}
    # 5 неверных кодов — 5 неверных попыток входа: лимит адреса закрывает и пароль.
    again = post_json(client, LOGIN_URL, {"email": owner.email, "password": PASSWORD})
    assert (again.status_code, again.json()) == (429, {"error": "too_many_attempts"})


def test_code_step_ends_after_5_minutes(client, make_user, monkeypatch):
    owner = make_user(email="owner@example.kz", role=Role.PLATFORM_OWNER)
    first = post_json(client, LOGIN_URL, {"email": owner.email, "password": PASSWORD})
    assert first.json() == {"second_factor": True}
    real = timezone.now
    monkeypatch.setattr(timezone, "now", lambda: real() + timedelta(minutes=6))
    assert post_json(client, CODE_URL, {"code": code()}).json() == {"error": "code_expired"}
    monkeypatch.setattr(timezone, "now", real)
    # Попытка закрыта: и верный код теперь не входит.
    assert post_json(client, CODE_URL, {"code": code()}).json() == {"error": "code_expired"}
    second = post_json(client, LOGIN_URL, {"email": owner.email, "password": PASSWORD})
    assert second.json() == {"second_factor": True}
    monkeypatch.setattr(timezone, "now", lambda: real() + timedelta(minutes=4))
    assert post_json(client, CODE_URL, {"code": code()}).status_code == 200


def test_blocked_user_cannot_finish_the_code_step(client, make_user):
    owner = make_user(email="owner@example.kz", role=Role.PLATFORM_OWNER)
    assert post_json(client, LOGIN_URL, {"email": owner.email, "password": PASSWORD}).json() == {
        "second_factor": True
    }
    User.objects.filter(pk=owner.pk).update(is_active=False)
    assert post_json(client, CODE_URL, {"code": code()}).json() == {"error": "code_expired"}
    assert client.get("/api/v1/me").status_code == 401


def test_manager_turns_the_code_on_and_off(client, make_user):
    make_user()
    me = do_login(client).json()
    assert (me["second_factor"], me["second_factor_setup"]) == (False, False)
    started = post_json(client, "/api/v1/account/totp/start").json()
    post_json(client, "/api/v1/account/totp/confirm", {"code": code(started["secret"])})
    off = post_json(client, "/api/v1/account/totp/off", {"password": "wrong"})
    assert off.json() == {"error": "wrong_password"}
    me = post_json(client, "/api/v1/account/totp/off", {"password": PASSWORD}).json()
    assert me["second_factor"] is False
    assert AuditLog.objects.filter(action="account.totp_off").count() == 1
    assert post_json(client, LOGIN_URL, {"email": me["email"], "password": PASSWORD}).json()[
        "email"
    ] == me["email"]  # fmt: skip


def test_lost_phone_reset_by_the_owner_or_on_the_server(client, make_user):
    owner = make_user(email="owner@example.kz", role=Role.PLATFORM_OWNER)
    boss = make_user(email="boss@example.kz", role=Role.DIRECTOR)
    do_login(client, boss.email)
    assert post_json(client, f"/api/v1/users/{owner.pk}/second-factor").status_code == 403
    do_login(client, owner.email)
    row = post_json(client, f"/api/v1/users/{boss.pk}/second-factor").json()
    assert row["totp_on"] is None
    assert AuditLog.objects.filter(action="access.totp_reset").count() == 1
    assert do_login(client, boss.email).json()["second_factor_setup"] is True
    call_command("reset_second_factor", owner.email.upper())
    owner.refresh_from_db()
    assert owner.totp_on is None and owner.totp_token == ""
    assert AuditLog.objects.filter(action="access.totp_reset").count() == 2


def test_code_reset_opens_the_login_at_once(client, make_user):
    """5 неверных кодов закрыли вход. Код сбросили — человек входит сразу, а не через 15 минут."""
    owner = make_user(email="owner@example.kz", role=Role.PLATFORM_OWNER)
    boss = make_user(email="boss@example.kz", role=Role.DIRECTOR)
    for person in (boss, owner):
        post_json(client, LOGIN_URL, {"email": person.email, "password": PASSWORD})
        for _ in range(5):
            post_json(client, CODE_URL, {"code": wrong_code()})
        assert do_login(client, person.email).status_code == 429
    call_command("reset_second_factor", owner.email)
    assert do_login(client, owner.email).status_code == 200
    # Владелец без кода сначала настраивает свой: сброс делаем от его имени напрямую.
    service.totp_reset(owner, boss.pk)
    assert do_login(client, boss.email).json()["second_factor_setup"] is True


def test_manager_without_the_code_works_as_before(client, make_user, settings):
    make_user()
    assert do_login(client).json()["second_factor_setup"] is False
    assert client.get("/api/v1/clients").status_code == 200
    # Роли кода задаёт настройка: без директора директор работает без кода.
    settings.SECOND_FACTOR_ROLES = ("platform_owner",)
    make_user(email="boss@example.kz", role=Role.DIRECTOR)
    assert User.objects.get(email="boss@example.kz").totp_on is None
    assert do_login(client, "boss@example.kz").json()["second_factor_setup"] is False
