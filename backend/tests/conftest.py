import json

import pytest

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
