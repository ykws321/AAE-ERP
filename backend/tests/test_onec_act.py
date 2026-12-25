"""Акт сверки по запросу менеджера (A-031, D-165): кнопка в карточке, задание коннектору, PDF."""

import base64
from datetime import date, datetime, timedelta

import pytest
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.clients.models import Client
from apps.ledger.models import Counterparty
from apps.onec.models import ActTask

from . import test_channels as chat
from .conftest import post_json
from .test_onec_sale import TASKS, connector, key  # noqa: F401
from .test_orders import cafe, people  # noqa: F401

REF = "d6ebc096-ee57-11f1-9c1a-b047e9c3b29c"
PDF = b"%PDF-1.4 act of reconciliation"


def acts(client_row):
    return f"/api/v1/clients/{client_row.pk}/acts"


def act_state(client_row):
    return f"/api/v1/clients/{client_row.pk}/act-state"


@pytest.fixture
def linked(cafe):  # noqa: F811
    cafe.onec_ref = REF
    cafe.save()
    return cafe


def period(days=30):
    today = timezone.localdate()
    return {"start": (today - timedelta(days=days)).isoformat(), "end": today.isoformat()}


def answer_pdf(client, key, act_id, data=PDF):  # noqa: F811
    body = {"number": "00000000001", "name": "Акт сверки.pdf",
            "data": base64.b64encode(data).decode("ascii")}  # fmt: skip
    return connector(client, key, f"/api/v1/onec/acts/{act_id}", body)


def test_manager_asks_for_the_act_and_downloads_the_pdf_from_1c(client, key, people, linked):  # noqa: F811
    chat.login(client, people["manager"])
    asked = post_json(client, acts(linked), period())
    assert asked.status_code == 200, asked.content
    act = asked.json()
    assert act["status"] == "queued"
    # 2 нажатия подряд: тот же акт, второго документа в 1С нет.
    assert post_json(client, acts(linked), period()).json()["id"] == act["id"]

    got = [row for row in connector(client, key, TASKS).json()["tasks"] if row["kind"] == "act"]
    assert got == [{"id": act["id"], "kind": "act", "client": REF, **period()}]
    assert [row for row in connector(client, key, TASKS).json()["tasks"]
            if row["kind"] == "act"] == []  # взятый акт второй раз не выдаётся  # fmt: skip

    done = answer_pdf(client, key, act["id"])
    assert done.status_code == 200, done.content
    assert answer_pdf(client, key, act["id"]).status_code == 200  # повтор ответа
    assert client.get(act_state(linked)).json()["in_onec"] is True
    listed = client.get(act_state(linked)).json()["items"]
    assert [(row["status"], row["number"]) for row in listed] == [("done", "00000000001")]
    pdf = client.get(f"{acts(linked)}/{act['id']}/file")
    assert pdf.status_code == 200
    assert b"".join(pdf.streaming_content) == PDF
    actions = set(AuditLog.objects.values_list("action", flat=True))
    assert {"onec.act_queued", "onec.act_done"} <= actions


def test_act_needs_a_1c_client_and_a_real_period(client, people, cafe):  # noqa: F811
    chat.login(client, people["manager"])
    # Экран знает это до нажатия: форма акта у карточки без покупателя 1С не показывается.
    assert client.get(act_state(cafe)).json() == {
        "in_onec": False, "items": [], "buyers": []}  # fmt: skip
    assert post_json(client, acts(cafe), period()).json() == {"error": "client_not_in_onec"}
    # Покупателя нашёл обмен по БИН: ссылка в самой карточке ещё пустая.
    party = Counterparty.objects.create(onec_ref="p1", name="Проба", client=cafe)
    assert client.get(act_state(cafe)).json()["in_onec"] is True
    party.delete()
    cafe.onec_ref = REF
    cafe.save()
    today = timezone.localdate()
    future = {"start": today.isoformat(), "end": (today + timedelta(days=1)).isoformat()}
    assert post_json(client, acts(cafe), future).json() == {"error": "bad_period"}
    backwards = {"start": today.isoformat(), "end": (today - timedelta(days=1)).isoformat()}
    assert post_json(client, acts(cafe), backwards).json() == {"error": "bad_period"}
    assert post_json(client, acts(cafe), period(days=2 * 366 + 1)).json() == {"error": "bad_period"}
    assert post_json(client, acts(cafe), period(days=2 * 365 - 5)).status_code == 200
    assert ActTask.objects.count() == 1


def test_act_is_for_the_sales_team_and_the_file_only_for_its_client(client, key, people, linked):  # noqa: F811
    chat.login(client, people["marketer"])  # раздел «Клиенты» есть, акта нет
    assert post_json(client, acts(linked), period()).status_code == 403
    assert client.get(act_state(linked)).status_code == 403
    chat.login(client, people["manager"])
    act = post_json(client, acts(linked), period()).json()
    connector(client, key, TASKS)
    answer_pdf(client, key, act["id"])
    other = Client.objects.create(name="Чужой", name_key="чужой")
    assert client.get(f"{acts(other)}/{act['id']}/file").status_code == 404


def test_connector_failure_shows_the_reason_and_a_new_act_can_be_asked(client, key, people, linked):  # noqa: F811
    chat.login(client, people["manager"])
    act = post_json(client, acts(linked), period()).json()
    connector(client, key, TASKS)
    bad = connector(client, key, f"/api/v1/onec/acts/{act['id']}", {"error": "made_up"})
    assert bad.json() == {"error": "unknown_error"}
    not_pdf = answer_pdf(client, key, act["id"], data=b"<html>")
    assert not_pdf.json() == {"error": "attachment_type"}
    failed = connector(client, key, f"/api/v1/onec/acts/{act['id']}",
                       {"error": "closed_period", "text": "Период закрыт"})  # fmt: skip
    assert failed.status_code == 200
    assert client.get(act_state(linked)).json()["items"][0]["error"] == "closed_period"
    again = post_json(client, acts(linked), period()).json()
    assert again["id"] != act["id"] and again["status"] == "queued"


def test_forgotten_act_is_given_to_the_connector_again(client, key, people, linked):  # noqa: F811
    chat.login(client, people["manager"])
    act = post_json(client, acts(linked), period()).json()
    connector(client, key, TASKS)
    ActTask.objects.filter(pk=act["id"]).update(taken_at=timezone.now() - timedelta(hours=1))
    got = connector(client, key, TASKS).json()["tasks"]
    assert [row["id"] for row in got if row["kind"] == "act"] == [act["id"]]


def news(client):
    return client.get("/api/v1/today").json()["acts"]


def test_answer_of_1c_waits_on_the_day_screen_of_the_one_who_asked(client, key, people, linked):  # noqa: F811
    """Акт приходит через 5–15 минут: карточка закрыта, а клиент акта ждёт (T62)."""
    chat.login(client, people["manager"])
    act = post_json(client, acts(linked), period()).json()
    assert act["fresh"] is False and news(client) == []  # 1С ещё не ответила
    connector(client, key, TASKS)
    answer_pdf(client, key, act["id"])
    row = {"id": act["id"], "client_id": linked.pk, "client": linked.name, "status": "done",
           "number": "00000000001", "error": ""}  # fmt: skip
    assert news(client) == [row]
    assert client.get(act_state(linked)).json()["items"][0]["fresh"] is True
    assert news(client) == [row]  # чтение карточки строку не убирает: её убирает отметка

    # Другой человек открыл ту же карточку: его строки нет, чужая остаётся.
    chat.login(client, people["head"])
    assert news(client) == []
    assert client.get(act_state(linked)).json()["items"][0]["fresh"] is False
    assert post_json(client, f"{acts(linked)}/seen").json() == {"seen": True}
    chat.login(client, people["manager"])
    assert news(client) == [row]

    # Отметка другого клиента эту строку не трогает.
    other = Client.objects.create(name="Чужой", name_key="чужой")
    assert post_json(client, f"{acts(other)}/seen").status_code == 200
    assert news(client) == [row]
    # Следующий акт того же клиента ещё в 1С: отметка его не касается, ответ придёт потом.
    second = post_json(client, acts(linked), period(days=5)).json()
    assert post_json(client, f"{acts(linked)}/seen").json() == {"seen": True}
    assert news(client) == []
    assert client.get(act_state(linked)).json()["items"][1]["fresh"] is False
    connector(client, key, TASKS)
    connector(client, key, f"/api/v1/onec/acts/{second['id']}", {"error": "closed_period"})
    assert [(row["status"], row["error"]) for row in news(client)] == [("failed", "closed_period")]
    # Через 2 недели строка уже не новость.
    ActTask.objects.update(done_at=timezone.now() - timedelta(days=15))
    assert news(client) == []

    chat.login(client, people["marketer"])
    assert post_json(client, f"{acts(linked)}/seen").status_code == 403


def test_act_period_ends_on_the_29th_of_february(client, people, linked, monkeypatch):  # noqa: F811
    """В обычном году 29 февраля нет: сервер отвечал отказом 500 (T62)."""
    noon = timezone.make_aware(datetime(2028, 3, 1, 12, 0))
    monkeypatch.setattr(timezone, "now", lambda: noon)
    monkeypatch.setattr(timezone, "localdate", lambda *args: date(2028, 3, 1))
    ask = {"start": "2026-02-27", "end": "2028-02-29"}
    chat.login(client, people["manager"])
    assert post_json(client, acts(linked), ask).json() == {"error": "bad_period"}
    assert post_json(client, acts(linked), {**ask, "start": "2026-02-28"}).status_code == 200
