"""Покупатели 1С без карточки CRM (T72): список, «Это он», «Карточка не нужна», «Вернуть».

БИН есть у 1 клиента из 90: без связи CRM не видит прошлых покупок и считает клиента новым."""

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.clients.models import Client, Contact
from apps.deals.models import Rhythm
from apps.ledger import service as ledger
from apps.ledger.models import Counterparty
from apps.orders import service as orders
from config.bases import Base

from . import test_channels as chat
from .test_before_crm import card, party, sold, tiles
from .test_channels import gw, staff  # noqa: F401
from .test_ledger import DEBTS, PARTIES
from .test_ledger import party as onec_party
from .test_reports import get

URL = "/api/v1/clients/buyers"
BIN, OTHER_BIN = "990140000384", "123456789013"  # верные контрольные цифры


@pytest.fixture
def today(db):
    return timezone.localdate()


def buyer(name, day, total, code="", **extra):
    row = party(name)
    Counterparty.objects.filter(pk=row.pk).update(bin=code, **extra)
    sold(row, day, total)
    row.refresh_from_db()
    return row


def answer(client, row, body=None, step=""):
    path = f"{URL}/{row.pk}{step}"
    return client.post(path, body or {}, content_type="application/json")


def names(client, **query):
    return [row["name"] for row in client.get(URL, query).json()["items"]]


def test_codes_in_the_tests_are_real():
    from apps.clients.service import bin_checked

    assert bin_checked(BIN) and bin_checked(OTHER_BIN)


def test_heads_see_buyers_of_the_year_big_ones_first(client, staff, gw, today):  # noqa: F811
    small = buyer("ИП Мелкий", today - timedelta(days=3), 100, BIN)
    big = buyer("ТОО Крупный", today - timedelta(days=9), 900)
    sold(big, today - timedelta(days=30), 600)
    sold(big, today - timedelta(days=400), 5000)  # раньше года в сумму не идёт
    sold(big, today, -300, kind="return")
    buyer("Давний", today - timedelta(days=365), 7000)
    buyer("Удалён в 1С", today, 7000, is_active=False)
    buyer("Уже с карточкой", today, 7000, client=card("Уже с карточкой"))
    party("Поставщик")
    chat.login(client, staff["m1"])
    assert client.get(URL).status_code == 403
    assert answer(client, big).status_code == 403
    assert answer(client, big, step="/reopen").status_code == 403
    chat.login(client, staff["head"])
    data = client.get(URL).json()
    assert data["total"] == 2
    rows = [(row["name"], row["sum"], row["sales"], row["last_on"]) for row in data["items"]]
    assert rows == [
        ("ТОО Крупный", "1500.00", 2, str(today - timedelta(days=9))),
        ("ИП Мелкий", "100.00", 1, str(today - timedelta(days=3))),
    ]
    assert names(client, limit=1, offset=1) == [small.name]
    chat.login(client, staff["boss"])
    assert tiles(get(client, "quality").json())["buyers_loose"] == 2


def test_the_list_offers_cards_with_the_same_or_similar_name(client, staff, gw, today):  # noqa: F811
    same = Client.objects.create(name="Сладкий дом", name_key="сладкий дом", city="Алматы")
    near = Client.objects.create(name="Сладкий дом Астана", name_key="сладкий дом астана")
    for name in ("Пекарня", "Другой дом"):
        Client.objects.create(name=name, name_key=name.lower())
    buyer("ТОО «Сладкий дом»", today, 900)
    buyer("ИП Пекарня", today, 500)  # название-род ничего не говорит
    chat.login(client, staff["head"])
    sweet, bakery = client.get(URL).json()["items"]
    found = [(row["client"]["id"], row["reason"]) for row in sweet["cards"]]
    assert found == [(same.pk, "same_name"), (near.pk, "similar_name")]
    assert sweet["cards"][0]["client"]["city"] == "Алматы"
    assert bakery["cards"] == []


def test_link_gives_the_card_its_history_and_bin(client, staff, gw, today):  # noqa: F811
    cafe = card("Кафе")
    row = buyer("ТОО Кафе", today - timedelta(days=20), 900, BIN)
    for days in (10, 5, 1):
        sold(row, today - timedelta(days=days), 100)
    twin = Counterparty.objects.create(base=Base.SECOND, onec_ref=row.onec_ref, name="ТОО Кафе")
    chat.login(client, staff["head"])
    assert answer(client, row, {"client_id": cafe.pk}).json() == {"ok": True}
    cafe.refresh_from_db()
    assert cafe.bin == BIN
    assert orders.first_shipments()[cafe.pk] == today - timedelta(days=20)
    assert Rhythm.objects.filter(client=cafe).exists()  # ритм знает прошлые покупки сразу
    twin.refresh_from_db()
    assert twin.client_id == cafe.pk  # вторая база — копия: ссылка та же
    assert names(client) == []
    log = AuditLog.objects.get(action="clients.buyer_linked")
    assert (log.object_id, log.data) == (str(cafe.pk), {"buyer": "ТОО Кафе", "fields": ["bin"]})
    again = answer(client, row, {"client_id": card("Другое").pk})
    assert (again.status_code, again.json()) == (409, {"error": "buyer_closed"})


@pytest.mark.parametrize("own, code", [(OTHER_BIN, BIN), ("", "123"), ("", "")])
def test_link_does_not_spoil_the_bin_of_the_card(client, staff, gw, today, own, code):  # noqa: F811
    cafe = card("Кафе")
    Client.objects.filter(pk=cafe.pk).update(bin=own)
    row = buyer("ИП Кафе", today, 900, code)
    chat.login(client, staff["head"])
    assert answer(client, row, {"client_id": cafe.pk}).status_code == 200
    cafe.refresh_from_db()
    row.refresh_from_db()
    assert (cafe.bin, row.client_id, row.filled_bin) == (own, cafe.pk, False)
    assert AuditLog.objects.get(action="clients.buyer_linked").data["fields"] == []


def test_bin_of_another_card_is_not_written_twice(client, staff, gw, today):  # noqa: F811
    cafe, twin = card("Кафе"), card("Кафе, старая карточка")
    row = buyer("ТОО Кафе", today, 900, BIN)
    Client.objects.filter(pk=twin.pk).update(bin=BIN)  # обмена после этого ещё не было
    chat.login(client, staff["head"])
    assert answer(client, row, {"client_id": cafe.pk}).status_code == 200
    cafe.refresh_from_db()
    assert cafe.bin == ""


def test_exchange_keeps_the_answer_of_a_person(client, staff, gw, today):  # noqa: F811
    cafe, stranger = card("Кафе"), card("Чужая")
    row, other = buyer("ИП Кафе", today, 900), buyer("Лишний", today, 100)
    chat.login(client, staff["head"])
    answer(client, row, {"client_id": cafe.pk})
    answer(client, other)
    Client.objects.filter(pk=stranger.pk).update(bin=BIN)
    rows = [onec_party(row.onec_ref, "ИП Кафе", BIN), onec_party(other.onec_ref, "Лишний")]
    fresh = onec_party("новый", "По БИН", BIN)
    ledger._parties(lambda entity: {PARTIES: [*rows, fresh], DEBTS: []}[entity], Base.MAIN)
    row.refresh_from_db()
    assert row.client_id == cafe.pk  # человек сказал своё: БИН другой карточки связь не меняет
    assert Counterparty.objects.get(onec_ref="новый").client_id == stranger.pk
    assert names(client) == []  # «не нужна» обмен тоже не отменяет


def test_undo_returns_the_question_and_the_empty_bin(client, staff, gw, today):  # noqa: F811
    cafe = card("Кафе")
    row = buyer("ТОО Кафе", today, 900, BIN)
    chat.login(client, staff["head"])
    answer(client, row, {"client_id": cafe.pk})
    chat.login(client, staff["boss"])
    assert answer(client, row, step="/reopen").json() == {"error": "undo_late"}  # чужой ответ
    chat.login(client, staff["head"])
    assert answer(client, row, step="/reopen").status_code == 200
    cafe.refresh_from_db()
    row.refresh_from_db()
    assert (cafe.bin, row.client_id, row.decision, row.filled_bin) == ("", None, "", False)
    assert names(client) == ["ТОО Кафе"]
    assert answer(client, row, step="/reopen").json() == {"error": "undo_gone"}
    log = AuditLog.objects.get(action="clients.buyer_reopened")
    assert (log.object_type, log.object_id) == ("ledger.counterparty", str(row.pk))
    # БИН, который человек вписал сам, «Вернуть» не снимает.
    answer(client, row, {"client_id": cafe.pk})
    Client.objects.filter(pk=cafe.pk).update(bin=OTHER_BIN)
    answer(client, row, step="/reopen")
    cafe.refresh_from_db()
    assert cafe.bin == OTHER_BIN


def test_second_answer_does_not_take_the_undo_away(client, staff, gw, today):  # noqa: F811
    cafe = card("Кафе")
    row = buyer("ТОО Кафе", today, 900, BIN)
    chat.login(client, staff["head"])
    answer(client, row, {"client_id": cafe.pk})
    chat.login(client, staff["boss"])
    again = answer(client, row, {"client_id": cafe.pk})
    assert (again.status_code, again.json()) == (409, {"error": "buyer_closed"})
    row.refresh_from_db()
    assert (row.decided_by, row.filled_bin) == (staff["head"], True)
    assert AuditLog.objects.filter(action="clients.buyer_linked").count() == 1
    chat.login(client, staff["head"])
    assert answer(client, row, step="/reopen").status_code == 200
    cafe.refresh_from_db()
    assert cafe.bin == ""


def test_buyer_who_needs_no_card_leaves_the_list(client, staff, gw, today):  # noqa: F811
    row = buyer("Розничный покупатель", today, 900)
    chat.login(client, staff["head"])
    assert answer(client, row).status_code == 200
    assert names(client) == []
    assert answer(client, row).json() == {"error": "buyer_closed"}
    assert answer(client, row, {"client_id": card("Кафе").pk}).json() == {"error": "buyer_closed"}
    skipped = [r for r in client.get("/api/v1/audit").json() if r["action"].endswith("skipped")]
    assert [item["object_name"] for item in skipped] == ["Розничный покупатель"]
    assert answer(client, row, step="/reopen").status_code == 200
    assert names(client) == ["Розничный покупатель"]


def test_unknown_buyer_or_card_is_an_error(client, staff, gw, today):  # noqa: F811
    row = buyer("ТОО Кафе", today, 900)
    chat.login(client, staff["head"])
    assert answer(client, row, {"client_id": 999999}).status_code == 404
    row.pk = 999999
    assert answer(client, row).status_code == 404
    assert answer(client, row, step="/reopen").status_code == 404


def test_deleted_card_returns_its_buyer_to_the_list(client, staff, gw, today):  # noqa: F811
    cafe = card("Кафе")
    row = buyer("ТОО Кафе", today, 900)
    chat.login(client, staff["head"])
    answer(client, row, {"client_id": cafe.pk})
    cafe.delete()
    assert names(client) == ["ТОО Кафе"]
    assert answer(client, row, {"client_id": card("Кафе 2").pk}).status_code == 200


def test_bin_in_the_card_links_the_buyer_at_once(client, staff, gw, today):  # noqa: F811
    row, hand = buyer("ТОО Кафе", today, 900, BIN), buyer("ИП Кафе", today, 100)
    chat.login(client, staff["head"])
    body = {"name": "Кафе «Арай»", "bin": BIN, "contacts": []}
    made = client.post("/api/v1/clients", body, content_type="application/json").json()
    assert names(client) == ["ИП Кафе"]
    # Окно шлёт ответ и после новой карточки: связь по БИН уже есть, это не ошибка.
    assert answer(client, row, {"client_id": made["id"]}).status_code == 200
    # БИН человек вписал сам: «Вернуть» его не снимает.
    assert answer(client, row, step="/reopen").status_code == 200
    assert Client.objects.get(pk=made["id"]).bin == BIN
    ledger.follow_bin(made["id"], BIN)
    answer(client, hand, {"client_id": made["id"]})
    path = f"/api/v1/clients/{made['id']}"
    client.post(path, {"city": "Алматы"}, content_type="application/json")
    row.refresh_from_db()
    assert row.client_id == made["id"]  # правка другого поля связь не трогает
    client.post(path, {"bin": ""}, content_type="application/json")
    row.refresh_from_db()
    hand.refresh_from_db()
    assert (row.client_id, hand.client_id) == (None, made["id"])  # ответ человека остаётся


def test_invoice_goes_to_the_buyer_with_the_bin_of_the_card(staff, gw, today):  # noqa: F811
    cafe = card("Кафе")
    first = buyer("ИП Кафе", today, 100, client=cafe, decision="link")
    assert ledger.client_onec_ref(cafe.pk) == first.onec_ref
    second = buyer("ТОО Кафе", today, 100, BIN, client=cafe)
    Client.objects.filter(pk=cafe.pk).update(bin=BIN)
    assert ledger.client_onec_ref(cafe.pk) == second.onec_ref
    Contact.objects.create(client=cafe, phone="+77000000001")
    assert ledger.client_onec_ref(cafe.pk, Base.SECOND) == ""
