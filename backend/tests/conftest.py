import json
from datetime import datetime, time, timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import Role, User

PASSWORD = "Correct-Horse-9"
EMAIL = "manager@example.kz"
LOGIN_URL = "/api/auth/login"
LOGOUT_URL = "/api/auth/logout"


def post_json(client, url, body=None, **extra):
    return client.post(url, data=json.dumps(body or {}), content_type="application/json", **extra)


def do_login(client, email=EMAIL, password=PASSWORD):
    return post_json(client, LOGIN_URL, {"email": email, "password": password})


@pytest.fixture
def make_user(db):
    def _make(email=EMAIL, role=Role.MANAGER, **extra):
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
