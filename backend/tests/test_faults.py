"""Сбои экрана (T92, D-365): владелец платформы узнаёт о них без снимка от сотрудника."""

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.faults import service
from apps.faults.models import ScreenFault

from .conftest import do_login

SEND = "/api/v1/account/faults"
LIST = "/api/v1/console/faults"
BUILD = "/assets/index-a1.css /assets/index-b2_.js"
CAUSE = "Cannot read properties of undefined (reading 'name')"


def send(client, place="clients/list", cause=CAUSE, build=BUILD):
    body = {"place": place, "cause": cause, "build": build}
    return client.post(SEND, body, content_type="application/json")


def test_a_fault_of_an_employee_reaches_the_console_as_1_row(client, make_user):
    make_user(email="m@example.kz", role=Role.MANAGER, first_name="Тимур", last_name="Проба")
    make_user(email="boss@example.kz", role=Role.PLATFORM_OWNER)
    assert send(client).status_code == 401  # без входа сообщить нельзя
    do_login(client, email="m@example.kz")
    assert client.get(LIST).status_code == 403
    assert [send(client).status_code for _ in range(3)] == [200, 200, 200]
    assert send(client, place="order").json() == {"ok": True}
    client.logout()
    do_login(client, email="boss@example.kz")
    rows = client.get(LIST).json()["items"]
    assert [(row["place"], row["times"]) for row in rows] == [("order", 1), ("clients/list", 3)]
    assert rows[1]["cause"] == CAUSE and rows[1]["build"] == BUILD
    assert rows[1]["last_by"] == "Тимур Проба"


def test_the_last_fault_names_the_person_the_version_and_the_time(make_user):
    first, second = make_user(email="a@example.kz"), make_user(email="b@example.kz")
    start = timezone.now()
    service.report(first, "stock/pick", "x is not a function", "old", start)
    service.report(second, "stock/pick", "x is not a function", "new", start + timedelta(hours=1))
    row = ScreenFault.objects.get()
    assert (row.times, row.build, row.last_by) == (2, "new", second)
    assert (row.first_at, row.last_at) == (start, start + timedelta(hours=1))
    # Первой стоит строка, которая падала последней, а не та, что появилась позже.
    service.report(first, "order", "y", "new", start + timedelta(minutes=30))
    assert [row["place"] for row in service.overview()["items"]] == ["stock/pick", "order"]
    assert service.troubles(start + timedelta(hours=2))[0]["at"] == start + timedelta(hours=1)
    second.delete()
    assert service.overview()["items"][0]["last_by"] == ""


@pytest.mark.parametrize(
    ("cause", "kept"),
    [
        (CAUSE, CAUSE),
        ("can't access property \"name\", row is undefined",
         "can't access property \"name\", row is undefined"),
        ("can't read 'name' of row", "can't read 'name' of row"),
        ("Unexpected token 'А', \"Айгуль Проба\"... is not valid JSON",
         "Unexpected token '…', \"…\"... is not valid JSON"),
        ('Invalid client "Ivan Petrov"', 'Invalid client "…"'),
        ("Нет клиента Проба Клиент 5", "… 5"),
        ("bad phone +7 (700) 000-00-00 here", "bad phone N here"),
        ("bad sum 1250000 of 12", "bad sum N of 12"),
        ("mail proba@example.kz lost", "mail … lost"),
        ("a\n  b\tc", "a b c"),
        ("", ""),
        ("x" * 400, "x" * 300),
    ],
)  # fmt: skip
def test_the_cause_keeps_the_words_of_the_browser_and_no_data_of_clients(cause, kept):
    assert service.clean(cause) == kept


def test_a_strange_place_or_version_does_not_lose_the_fault(client, make_user):
    make_user(email="m@example.kz", role=Role.MANAGER)
    do_login(client, email="m@example.kz")
    for place, build in [("Клиенты", "<b>"), ("a/b/c", "x" * 121), ("clients/", "я")]:
        assert send(client, place=place, build=build).status_code == 200
    row = ScreenFault.objects.get()
    assert (row.place, row.build, row.times) == ("", "", 3)
    assert send(client, cause="x" * 2001).status_code == 422


def test_old_faults_leave_and_the_list_has_a_limit(make_user, monkeypatch):
    user, now = make_user(), timezone.now()
    service.report(user, "a", "old", "", now - timedelta(days=31))
    service.report(user, "a", "month", "", now - timedelta(days=29))
    assert [row["cause"] for row in service.overview(now)["items"]] == ["month"]
    service.report(user, "a", "fresh", "", now)
    assert set(ScreenFault.objects.values_list("cause", flat=True)) == {"month", "fresh"}
    monkeypatch.setattr(service, "MAX_ROWS", 3)
    for step in range(5):
        service.report(user, "a", f"new{step}", "", now + timedelta(minutes=step + 1))
    causes = list(ScreenFault.objects.values_list("cause", flat=True))
    assert causes == ["new4", "new3", "new2"]
    monkeypatch.setattr(service, "SHOWN", 2)
    assert len(service.overview(now)["items"]) == 2


def test_the_owner_sees_a_fresh_fault_on_the_day_screen(client, make_user):
    boss = make_user(email="boss@example.kz", role=Role.PLATFORM_OWNER)
    now = timezone.now()
    assert service.troubles(now) == []
    service.report(boss, "orders/all", "x", "", now)
    assert service.troubles(now + timedelta(hours=23)) == [
        {"kind": "screens", "free": None, "at": now}
    ]
    assert service.troubles(now + timedelta(hours=25)) == []
    do_login(client, email="boss@example.kz")
    kinds = [row["kind"] for row in client.get("/api/v1/today").json()["troubles"]]
    assert "screens" in kinds
