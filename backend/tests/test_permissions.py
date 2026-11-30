import pytest

from apps.accounts.models import Role
from apps.accounts.permissions import require_section
from apps.audit.service import record
from config.api import api

from .conftest import do_login

URL = "/api/v1/audit"
# Маршруты без раздела. Каждый новый пункт списка — решение в governance/decisions.csv.
OPEN_ROUTES = {"/health", "/me"}


def test_anonymous_gets_401(client, db):
    response = client.get(URL)
    assert response.status_code == 401
    assert response.json() == {"error": "unauthorized"}


def test_role_without_the_section_gets_403(client, make_user):
    make_user(role=Role.MANAGER)
    do_login(client)
    response = client.get(URL)
    assert response.status_code == 403
    assert response.json() == {"error": "forbidden"}


def test_owner_reads_the_journal_new_first(client, make_user):
    make_user(role=Role.PLATFORM_OWNER)
    do_login(client)
    for number in range(3):
        record("test.event", data={"n": number})
    rows = client.get(URL, {"limit": 2}).json()
    assert [row["data"] for row in rows] == [{"n": 2}, {"n": 1}]
    older = client.get(URL, {"limit": 2, "before": rows[-1]["id"]}).json()
    assert older[0]["data"] == {"n": 0}
    assert older[1]["action"] == "auth.login"


@pytest.mark.parametrize("limit", [0, 101, "many"])
def test_bad_limit_is_refused(client, make_user, limit):
    make_user(role=Role.PLATFORM_OWNER)
    do_login(client)
    response = client.get(URL, {"limit": limit})
    assert response.status_code == 422
    assert response.json() == {"error": "bad_request"}


def test_unknown_section_is_refused_when_the_code_loads():
    with pytest.raises(ValueError):
        require_section("no_such_section")


def test_every_route_names_its_section():
    """Новый маршрут без require_section роняет этот тест."""
    checked = 0
    for prefix, router in api._routers:
        for path, path_view in router.path_operations.items():
            for operation in path_view.operations:
                full = f"{prefix}{path}".rstrip("/") or "/"
                checked += 1
                if full in OPEN_ROUTES:
                    continue
                assert getattr(operation.view_func, "section", None), f"{full} has no section"
    assert checked >= 3
