"""Обучение при первом входе (T103, D-381): что помнит сервер."""

import pytest

from apps.accounts.models import Role, User
from apps.accounts.service import GUIDE_CHAPTERS
from apps.audit.models import AuditLog

from .conftest import do_login, post_json

URL = "/api/v1/account/guide"


@pytest.fixture
def manager(make_user):
    return make_user()


@pytest.fixture
def manager_client(client, manager):
    do_login(client, manager.email)
    return client


def mark(client, chapter, state):
    return post_json(client, URL, {"chapter": chapter, "state": state})


@pytest.mark.django_db
def test_new_person_has_not_seen_it_and_the_place_is_kept(manager_client, manager):
    assert manager_client.get("/api/v1/me").json()["guide"] == {}
    assert mark(manager_client, "start", "orders").json() == {"start": "orders"}
    assert manager_client.get("/api/v1/me").json()["guide"] == {"start": "orders"}
    assert not AuditLog.objects.filter(action__startswith="account.guide").exists()

    assert mark(manager_client, "start", "done").json() == {"start": "done"}
    assert mark(manager_client, "order", "done").json() == {"start": "done", "order": "done"}
    # Старая вкладка дослала свой шаг: пройденное остаётся пройденным.
    assert mark(manager_client, "start", "orders").json()["start"] == "done"
    mark(manager_client, "start", "done")
    assert AuditLog.objects.filter(action="account.guide_done", actor=manager).count() == 1


@pytest.mark.django_db
def test_skipping_it_also_silences_the_hints_of_windows(manager_client, manager):
    mark(manager_client, "deal", "done")
    answer = mark(manager_client, "start", "skipped").json()
    assert set(answer) == set(GUIDE_CHAPTERS)
    assert answer["deal"] == "done" and answer["start"] == answer["order"] == "skipped"
    assert AuditLog.objects.filter(action="account.guide_skipped", actor=manager).count() == 1
    # «Пройти обучение» в профиле: всё с начала.
    assert mark(manager_client, "start", "again").json() == {}
    manager.refresh_from_db()
    assert manager.guide == {}


@pytest.mark.django_db
@pytest.mark.parametrize(
    "chapter, state",
    [
        ("money", "done"),
        ("start", ""),
        ("start", "<b>"),
        ("start", "x" * 41),
        ("start", "__proto__"),
    ],
)
def test_unknown_words_are_refused(manager_client, manager, chapter, state):
    assert mark(manager_client, chapter, state).status_code in (400, 422)
    manager.refresh_from_db()
    assert manager.guide == {}


@pytest.mark.django_db
def test_two_devices_do_not_erase_each_other(manager_client, manager):
    from apps.accounts import service

    stale = User.objects.get(pk=manager.pk)
    mark(manager_client, "client", "done")
    assert service.mark_guide(stale, chapter="order", state="done") == {
        "client": "done",
        "order": "done",
    }


@pytest.mark.django_db
def test_the_owner_sees_who_has_passed_it(client, make_user, manager):
    do_login(client, make_user(email="owner@example.kz", role=Role.PLATFORM_OWNER).email)
    manager.guide = {"start": "skipped"}
    manager.save(update_fields=["guide"])
    rows = client.get("/api/v1/users").json()["items"]
    states = {row["role"]: row["guide"] for row in rows}
    assert states[Role.MANAGER] == "skipped" and states[Role.PLATFORM_OWNER] == ""
