"""Ключи и токены: шифр в базе, значение не возвращается, доступ только у владельца платформы."""

import json

import pytest
from django.db import connection

from apps.accounts.models import Role, User
from apps.audit.models import AuditLog
from apps.vault import service
from apps.vault.models import Secret

from .conftest import TOTP_SECRET, do_login, post_json

URL = "/api/v1/console/secrets"
VALUE = "sk-test-0123456789-very-secret-value"


@pytest.fixture
def boss(client, make_user):
    user = make_user(email="boss@example.kz", role=Role.PLATFORM_OWNER, first_name="Ерасыл")
    do_login(client, email=user.email)
    return user


def row(body, name):
    return next(item for item in body["items"] if item["name"] == name)


def test_owner_sets_replaces_and_clears_a_key(client, boss):
    start = client.get(URL).json()
    assert [item["name"] for item in start["items"]] == list(service.NAMES)
    assert all(not item["is_set"] and item["updated_at"] is None for item in start["items"])
    assert service.get("ai_key") == ""

    answer = post_json(client, f"{URL}/ai_key", {"value": f"  {VALUE}\n"})
    assert answer.status_code == 200
    item = row(answer.json(), "ai_key")
    assert item["is_set"] and item["readable"] and item["updated_by"] == "Ерасыл"
    assert item["updated_at"] is not None
    assert not row(answer.json(), "meta_page_token")["is_set"]
    assert service.get("ai_key") == VALUE  # пробелы по краям система убирает

    post_json(client, f"{URL}/ai_key", {"value": "second-value"})
    assert service.get("ai_key") == "second-value" and Secret.objects.count() == 1
    logs = list(AuditLog.objects.filter(action="console.secret_set").order_by("id"))
    assert [log.data for log in logs] == [
        {"name": "ai_key", "replaced": False},
        {"name": "ai_key", "replaced": True},
    ]
    assert logs[0].actor == boss

    cleared = post_json(client, f"{URL}/ai_key/clear")
    assert not row(cleared.json(), "ai_key")["is_set"] and service.get("ai_key") == ""
    assert AuditLog.objects.get(action="console.secret_cleared").data == {"name": "ai_key"}
    post_json(client, f"{URL}/ai_key/clear")  # ключа уже нет: записи в журнале нет
    assert AuditLog.objects.filter(action="console.secret_cleared").count() == 1


def test_value_stays_out_of_answers_journal_and_plain_storage(client, boss):
    answer = post_json(client, f"{URL}/ai_key", {"value": VALUE})
    assert VALUE not in answer.content.decode()
    assert VALUE not in client.get(URL).content.decode()
    assert VALUE not in json.dumps(list(AuditLog.objects.values("data", "object_id")), default=str)
    with connection.cursor() as cursor:
        cursor.execute("SELECT token FROM vault_secret")
        stored = cursor.fetchone()[0]
    assert VALUE not in stored and len(stored) > len(VALUE)
    # 2 записи одного значения дают разный шифр.
    post_json(client, f"{URL}/meta_page_token", {"value": VALUE})
    tokens = set(Secret.objects.values_list("token", flat=True))
    assert len(tokens) == 2


@pytest.mark.parametrize(
    ("name", "value", "status", "code"),
    [
        ("ai_key", "   ", 422, "value_required"),
        ("ai_key", "x" * (service.MAX_LENGTH + 1), 422, "too_long"),
        ("no_such_key", "value", 404, "not_found"),
    ],
)
def test_bad_values_and_names_are_refused(client, boss, name, value, status, code):
    answer = post_json(client, f"{URL}/{name}", {"value": value})
    assert (answer.status_code, answer.json()) == (status, {"error": code})
    assert not Secret.objects.exists()
    assert post_json(client, f"{URL}/no_such_key/clear").status_code == 404


@pytest.mark.parametrize("role", [r for r in Role.values if r != Role.PLATFORM_OWNER])
def test_only_platform_owner_reaches_the_keys(client, make_user, role):
    Secret.objects.create(name="ai_key", token="x")
    make_user(role=role)
    do_login(client)
    assert client.get(URL).status_code in (401, 403)
    assert post_json(client, f"{URL}/ai_key", {"value": VALUE}).status_code in (401, 403)
    assert post_json(client, f"{URL}/ai_key/clear").status_code in (401, 403)
    assert Secret.objects.get().token == "x"
    assert "console.secrets" not in (client.get("/api/v1/me").json().get("actions") or [])


def test_key_written_with_another_secret_key_is_marked_unreadable(client, boss, settings):
    post_json(client, f"{URL}/ai_key", {"value": VALUE})
    settings.SECRET_KEY = "another-secret-key-for-this-test"
    # Новый SECRET_KEY закрывает и ключ второго фактора: владелец сбрасывает его командой
    # reset_second_factor и настраивает заново (runbook, часть 28).
    User.objects.filter(pk=boss.pk).update(totp_token=service.seal(TOTP_SECRET))
    do_login(client, email=boss.email)  # новый SECRET_KEY закрывает старые сеансы
    item = row(client.get(URL).json(), "ai_key")
    assert item["is_set"] and not item["readable"]
    assert service.get("ai_key") == ""
    post_json(client, f"{URL}/ai_key", {"value": "new-value"})  # владелец вводит ключ заново
    assert service.get("ai_key") == "new-value"
    assert row(client.get(URL).json(), "ai_key")["readable"]
    Secret.objects.filter(name="ai_key").update(token="not a token")
    assert service.get("ai_key") == "" and not row(client.get(URL).json(), "ai_key")["readable"]
