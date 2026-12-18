"""Раздел «1С» консоли платформы (S63): прогоны, нагрузка на 1С, ключи коннектора."""

import json
from datetime import timedelta

from django.utils import timezone

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.onec import service
from apps.onec.models import ConnectorToken, SyncRun
from tests.conftest import do_login, post_json

OVERVIEW = "/api/v1/console/onec"
TOKENS = "/api/v1/console/onec/tokens"
FINISH = "/api/v1/onec/finish"
READ = {
    "mode": "changes",
    "requests": 12,
    "seconds": 3.4,
    "slowest": 0.9,
    "limit": 5,
    "records": 40,
}


def owner(client, make_user):
    make_user(email="boss@example.kz", role=Role.PLATFORM_OWNER)
    assert do_login(client, email="boss@example.kz").status_code == 200


def run(name, *, started_minutes, finished=True, read=None, changes=0):
    now = timezone.now()
    SyncRun.objects.create(run=name, changes=changes, stats={"read": read} if read else {})
    SyncRun.objects.filter(run=name).update(
        started_at=now - timedelta(minutes=started_minutes),
        finished_at=now - timedelta(minutes=started_minutes - 1) if finished else None,
    )


def test_finish_keeps_the_read_numbers_of_the_connector(client, db):
    key = service.issue_token("office-pc")
    auth = {"HTTP_AUTHORIZATION": f"Bearer {key}"}
    body = {"run": "run-0001", "complete": [], "read": READ}
    answer = client.post(FINISH, data=json.dumps(body), content_type="application/json", **auth)
    assert answer.status_code == 200, answer.content
    assert SyncRun.objects.get(run="run-0001").stats["read"] == READ
    # Старый коннектор поле не шлёт: прогон закрывается, чисел чтения нет.
    old = {"run": "run-0002", "complete": []}
    answer = client.post(FINISH, data=json.dumps(old), content_type="application/json", **auth)
    assert answer.status_code == 200
    assert "read" not in SyncRun.objects.get(run="run-0002").stats
    # Число вне предела — 422, прогон не закрыт.
    bad = {"run": "run-0003", "complete": [], "read": {**READ, "requests": -1}}
    answer = client.post(FINISH, data=json.dumps(bad), content_type="application/json", **auth)
    assert answer.status_code == 422
    assert not SyncRun.objects.filter(run="run-0003").exists()


def test_overview_shows_runs_interval_and_load_without_keys(client, make_user):
    owner(client, make_user)
    service.issue_token("office-pc")
    run("a", started_minutes=95, read=READ)
    run("b", started_minutes=80, read={**READ, "slowest": 2.5})
    run("c", started_minutes=65, read=READ, changes=3)
    run("old", started_minutes=60 * 24 * 3, read={**READ, "slowest": 4.0})
    run("live", started_minutes=2, finished=False)
    data = client.get(OVERVIEW).json()
    # Последний законченный прогон — 64 минуты назад: обмен стоит (D-187, порог 15 минут).
    assert data["state"] == "late"
    # Прогоны раз в 15 минут: интервал по законченным прогонам.
    assert data["interval_minutes"] == 15
    assert data["slow_limit"] == 5
    assert [row["run"] for row in data["runs"]][:4] == ["live", "c", "b", "a"]
    assert data["runs"][0]["state"] == "running"
    assert data["runs"][1]["changes"] == 3 and data["runs"][1]["requests"] == 12
    # Сутки: 3 прогона, самый долгий ответ 2,5 с; неделя видит и прогон 3 дня назад.
    assert data["day"] == {"runs": 3, "measured": 3, "requests": 36, "read_seconds": 10.2,
                           "slowest": 2.5}  # fmt: skip
    assert data["week"]["runs"] == 4 and data["week"]["slowest"] == 4.0
    assert [token["name"] for token in data["tokens"]] == ["office-pc"]
    text = json.dumps(data)
    assert "token_hash" not in text and "key" not in data["tokens"][0]


def test_run_without_end_for_an_hour_is_broken(client, make_user):
    owner(client, make_user)
    run("stuck", started_minutes=90, finished=False)
    data = client.get(OVERVIEW).json()
    assert data["state"] == "broken"
    assert data["runs"][0]["state"] == "broken"
    assert data["interval_minutes"] is None
    assert data["day"]["slowest"] is None


def test_owner_issues_a_key_once_and_switches_it_off(client, make_user):
    owner(client, make_user)
    answer = post_json(client, TOKENS, {"name": " office-pc "})
    assert answer.status_code == 200
    key = answer.json()["key"]
    assert answer.json()["name"] == "office-pc" and len(key) >= 32
    token = ConnectorToken.objects.get(name="office-pc")
    assert service.check_token(key) == token
    # Журнал пишет имя ключа, а не сам ключ.
    log = AuditLog.objects.get(action="onec.token_issued")
    assert log.data == {"name": "office-pc", "base": "main"} and key not in json.dumps(log.data)
    assert token.base == "main" and client.get(OVERVIEW).json()["tokens"][0]["base"] == "main"
    assert post_json(client, TOKENS, {"name": "office-pc"}).json() == {
        "error": "connector_name_taken"
    }
    assert post_json(client, TOKENS, {"name": "   "}).json() == {"error": "connector_name_required"}
    answer = post_json(client, f"{TOKENS}/{token.id}/off")
    assert answer.status_code == 200
    assert answer.json()["tokens"][0]["is_active"] is False
    assert service.check_token(key) is None
    assert AuditLog.objects.filter(action="onec.token_off").count() == 1
    # Повтор ничего не меняет и журнал не растит.
    post_json(client, f"{TOKENS}/{token.id}/off")
    assert AuditLog.objects.filter(action="onec.token_off").count() == 1
    assert post_json(client, f"{TOKENS}/999999/off").json() == {"error": "not_found"}


def test_only_the_owner_sees_the_section(client, make_user):
    make_user(email="dir@example.kz", role=Role.DIRECTOR)
    assert do_login(client, email="dir@example.kz").status_code == 200
    assert client.get(OVERVIEW).status_code == 403
    assert post_json(client, TOKENS, {"name": "x"}).status_code == 403
    assert not ConnectorToken.objects.exists()


def test_owner_sets_the_docs_mode_of_a_warehouse(client, make_user):
    """Склады 1С в консоли (S35, D-113): режим документов задаёт владелец платформы."""
    from apps.catalog.models import StockLine, Warehouse

    owner(client, make_user)

    store = Warehouse.objects.create(onec_ref="w1", name="Основной")
    Warehouse.objects.create(onec_ref="w0", name="Старый", is_active=False)
    page = client.get("/api/v1/console/onec").json()
    assert page["warehouses"] == [
        {"id": store.pk, "name": "Основной", "base": "main", "docs": "", "lines": 0}
    ]
    url = f"/api/v1/console/onec/warehouses/{store.pk}"
    answer = post_json(client, url, {"docs": "with"})
    assert answer.status_code == 200 and answer.json()["warehouses"][0]["docs"] == "with"
    log = AuditLog.objects.get(action="onec.warehouse_docs")
    assert log.data == {"name": "Основной", "docs": "with"}
    assert post_json(client, url, {"docs": "maybe"}).status_code == 422
    assert post_json(client, "/api/v1/console/onec/warehouses/999", {"docs": ""}).json() == {
        "error": "not_found"
    }
    assert StockLine.objects.count() == 0
    client.logout()
    make_user(email="dir@example.kz", role=Role.DIRECTOR)
    assert do_login(client, email="dir@example.kz").status_code == 200
    assert post_json(client, url, {"docs": "without"}).status_code == 403
    assert Warehouse.objects.get(pk=store.pk).docs == "with"
