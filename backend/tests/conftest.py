import json
from datetime import datetime, time, timedelta

import pytest
from django.utils import timezone

from apps.accounts import totp
from apps.accounts.models import Role, User
from apps.vault import service as vault

PASSWORD = "Correct-Horse-9"
EMAIL = "manager@example.kz"
LOGIN_URL = "/api/auth/login"
LOGOUT_URL = "/api/auth/logout"


def post_json(client, url, body=None, **extra):
    return client.post(url, data=json.dumps(body or {}), content_type="application/json", **extra)


# Ключ приложения кодов пробных директора и владельца платформы (T12).
TOTP_SECRET = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"
CODE_URL = "/api/auth/login/code"


def do_login(client, email=EMAIL, password=PASSWORD):
    """Вход. Второй фактор включён — helper вводит код приложения, как сотрудник."""
    answer = post_json(client, LOGIN_URL, {"email": email, "password": password})
    if answer.status_code != 200 or not answer.json().get("second_factor"):
        return answer
    # Тесты входят много раз за 30 секунд: шаг последнего кода сбрасывается, как после паузы.
    User.objects.filter(email__iexact=email).update(totp_step=0)
    code = totp.code_at(TOTP_SECRET, totp.step_of(timezone.now()))
    return post_json(client, CODE_URL, {"code": code})


@pytest.fixture
def make_user(db, settings):
    def _make(email=EMAIL, role=Role.MANAGER, **extra):
        if role in settings.SECOND_FACTOR_ROLES and "totp_on" not in extra:
            # Директор и владелец платформы входят с кодом: второй фактор уже настроен.
            extra.update(totp_token=vault.seal(TOTP_SECRET), totp_on=timezone.now())
        return User.objects.create_user(email=email, password=PASSWORD, role=role, **extra)

    return _make


@pytest.fixture
def at_noon(monkeypatch):
    """Часы теста идут от 12:00 по времени сервера.

    Тест списков дня не зависит от близости полуночи: задача «через 15 минут» остаётся сегодня.
    """
    real = timezone.now
    local = timezone.localtime(real())
    shift = local.replace(hour=12, minute=0, second=0, microsecond=0) - local
    monkeypatch.setattr(timezone, "now", lambda: real() + shift)


@pytest.fixture
def noon():
    """Среда 12:00 через неделю и больше: часы теста не зависят от сегодняшней даты."""
    day = timezone.localdate() + timedelta(days=7)
    day += timedelta(days=(2 - day.weekday()) % 7)
    return timezone.make_aware(datetime.combine(day, time(12, 0)))
