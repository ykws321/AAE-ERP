"""Клиент отказался — и вернулся (T62, круг 94, D-313): отказ снимают, новое сообщение даёт новую
сделку прежнему менеджеру, РОП видит, кто и почему отказался, заказ ведёт сделку сам."""

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.channels.models import Stop
from apps.clients.models import Client, Contact
from apps.deals import service as deals
from apps.deals.models import Deal, Task
from apps.orders import service as orders
from apps.orders.models import Order
from apps.reports import metrics
from apps.reports import service as reports
from apps.samples.models import SampleRequest
from apps.website import service as website
from config.errors import ApiProblem

from .conftest import post_json
from .test_channels import (  # noqa: F401
    JID,
    gateway_settings,
    gw,
    hook,
    login,
    make_channel,
    staff,
    upsert,
)
from .test_orders import API as ORDERS
from .test_orders import cafe, confirmed, kinds, people, shop  # noqa: F401

DEALS = "/api/v1/deals"
FACTS = {"production": "Пекарня", "volume": "2 т", "groups": "Мука", "supplier": "Рынок"}


def ago(days):
    return timezone.now() - timedelta(days=days)


def refused(client_row, owner, *, days=10, reason="price", **extra):
    """Сделка «Новый клиент», закрытая отказом days дней назад."""
    values = {"funnel": "new_client", "stage": "offer", "facts": {**FACTS}, "source": "site"}
    deal = Deal.objects.create(client=client_row, owner=owner, result="lost", lost_reason=reason,
                               stage_at=ago(days), closed_at=ago(days),
                               **{**values, **extra})  # fmt: skip
    return deal


@pytest.fixture
def known(staff):  # noqa: F811
    """Клиент с телефоном, с которого пишут в WhatsApp."""
    row = Client.objects.create(name="Пекарня Колос", name_key="пекарня колос", city="Алматы")
    Contact.objects.create(client=row, phone="+" + JID.split("@")[0], is_primary=True)
    return row


def newest():
    return Deal.objects.order_by("-pk").first()


# ---------- Клиент написал после отказа ----------


def test_a_message_after_the_refusal_is_a_new_lead_of_the_same_manager(client, staff, gw, known):  # noqa: F811
    """Клиент писал снова, а CRM молчала: сделки нет, срока ответа нет, в отчёте его нет."""
    channel = make_channel(staff, owner="m1")
    old = refused(known, staff["m2"], lost_note="Дорого")
    assert hook(client, upsert(channel.code, "IN-1")).status_code == 200
    deal = newest()
    assert deal.pk != old.pk and deal.client == known
    # Прежний менеджер, а не ответственный за номер. Квалификация уже известна.
    assert (deal.stage, deal.owner, deal.facts) == ("new", staff["m2"], FACTS)
    assert deal.source == "whatsapp"
    assert Task.objects.get(deal=deal).kind == "new"
    log = AuditLog.objects.get(action="deals.created", object_id=str(deal.pk))
    assert log.data["by"] == "comeback"
    # 2-е сообщение вторую сделку не заводит.
    hook(client, upsert(channel.code, "IN-2", stamp=1764500100))
    assert Deal.objects.count() == 2

    login(client, staff["m2"])
    card = client.get(f"{DEALS}/board", {"funnel": "new_client"}).json()["stages"][0]["deals"][0]
    assert (card["id"], card["back"]) == (deal.pk, True)
    day = client.get(f"{DEALS}/my-day").json()
    assert [row["back"] for row in day["leads"]] == [True]
    full = client.get(f"{DEALS}/{deal.pk}").json()
    seen = {"reason": "price", "note": "Дорого", "owner": "Алия"}
    assert {name: full["before"][name] for name in seen} == seen
    assert client.get(f"{DEALS}/{old.pk}").json()["before"] is None
    # Сделку передали: новый менеджер знает, когда и почему, а слова чужой сделки не читает.
    Deal.objects.filter(pk=deal.pk).update(owner=staff["m1"])
    login(client, staff["m1"])
    seen = client.get(f"{DEALS}/{deal.pk}").json()["before"]
    assert (seen["reason"], seen["note"], seen["owner"]) == ("price", "", "")
    assert client.get(f"{DEALS}/{old.pk}").status_code == 404


@pytest.mark.parametrize(
    ("reason", "days", "comes"),
    [
        ("price", 4, True),
        ("price", 2, False),  # «жаль, спасибо» — ещё не новое обращение
        ("no_contact", 0, True),  # «нет связи» опровергло само сообщение
        ("not_target", 90, False),
    ],
)
def test_which_message_is_a_comeback(client, staff, gw, known, reason, days, comes):  # noqa: F811
    channel = make_channel(staff, owner="m1")
    refused(known, staff["m1"], days=days, reason=reason)
    hook(client, upsert(channel.code, "IN-1"))
    assert (Deal.objects.count() == 2) is comes


def test_who_is_not_a_comeback(client, staff, gw, known, monkeypatch):  # noqa: F811
    channel = make_channel(staff, owner="m1")
    old = refused(known, staff["m1"])
    # Просит не писать — новый лид ему не нужен.
    hook(client, upsert(channel.code, "IN-1", message={"conversation": "стоп"}))
    assert Stop.objects.exists() and Deal.objects.count() == 1
    # Покупатель: он уже клиент, а не лид.
    monkeypatch.setattr(orders, "purchases", lambda pk: [{"day": None}])
    hook(client, upsert(channel.code, "IN-2", stamp=1764500100))
    assert Deal.objects.count() == 1
    monkeypatch.undo()
    # Последняя сделка — успех: отказ до неё уже ничего не значит.
    Deal.objects.create(client=known, funnel="new_client", stage="first_order", result="won",
                        stage_at=ago(9), closed_at=ago(9))  # fmt: skip
    assert deals._came_back(known.pk) is None
    Deal.objects.filter(result="won").delete()
    # Другая воронка отказа лида не отменяет.
    Deal.objects.create(client=known, funnel="growth", stage="idea", stage_at=ago(1))
    assert deals._came_back(known.pk).pk != old.pk


def test_the_lead_goes_to_the_number_when_the_manager_left(client, staff, gw, known):  # noqa: F811
    channel = make_channel(staff, owner="m1")
    refused(known, staff["m2"])
    staff["m2"].is_active = False
    staff["m2"].save()
    hook(client, upsert(channel.code, "IN-1"))
    assert newest().owner == staff["m1"]
    # Номер лид никому не отдал: РОП раздаёт его и видит, что клиент вернулся.
    Deal.objects.filter(pk=newest().pk).update(owner=None)
    login(client, staff["head"])
    assert [row["back"] for row in client.get(f"{DEALS}/my-day").json()["free"]] == [True]
    # Прошлая сделка закончилась покупкой, а не отказом: метки нет.
    Deal.objects.filter(result="lost").update(result="won")
    assert [row["back"] for row in client.get(f"{DEALS}/my-day").json()["free"]] == [False]


def test_the_lead_goes_to_the_one_who_covers(client, staff, gw, known, monkeypatch):  # noqa: F811
    make_channel(staff, owner="m1")
    refused(known, staff["m2"])
    monkeypatch.setattr(deals, "away", lambda: {staff["m2"].pk: staff["m1"].pk})
    assert deals._came_back(known.pk).owner == staff["m1"]


def test_two_messages_at_once_open_one_deal(staff, known, monkeypatch):  # noqa: F811
    refused(known, staff["m1"])
    problem = ApiProblem(409, "deal_exists")
    monkeypatch.setattr(deals, "_enter_new", lambda *args: (_ for _ in ()).throw(problem))
    assert deals._came_back(known.pk) is None


def test_a_site_lead_of_a_known_client_has_his_manager(staff, known):  # noqa: F811
    """Заявка с сайта от знакомого клиента вставала в «Без менеджера»."""
    refused(known, staff["m2"])
    lead = website._take({"id": "s1", "name": "Айгуль", "phone": "+" + JID.split("@")[0]})
    assert (lead.deal.owner, lead.deal.facts, lead.deal.source) == (staff["m2"], FACTS, "site")
    # Незнакомый клиент менеджера ещё не имеет.
    other = website._take({"id": "s2", "name": "Новый", "phone": "+77010000099"})
    assert (other.deal.owner, other.deal.facts) == (None, {})
    assert "by" not in AuditLog.objects.filter(action="deals.created").latest("pk").data


def test_a_new_deal_by_hand_keeps_the_answers(client, staff, known):  # noqa: F811
    refused(known, staff["m1"])
    login(client, staff["m1"])
    body = {"client_id": known.pk, "funnel": "growth"}
    assert post_json(client, DEALS, body).json()["facts"] == {}  # в «Развитии» своих вопросов нет
    body["funnel"] = "new_client"
    assert post_json(client, DEALS, body).json()["facts"] == FACTS


def test_a_new_deal_does_not_show_the_answers_of_an_alien_one(client, staff, known):  # noqa: F811
    """Чужую сделку менеджер не видит — и через новую сделку этого клиента тоже."""
    refused(known, staff["m2"])
    body = {"client_id": known.pk, "funnel": "new_client"}
    login(client, staff["m1"])
    deal = post_json(client, DEALS, body).json()
    assert deal["facts"] == {}
    # РОП видит все сделки: ответы клиента идут за ним.
    Deal.objects.filter(pk=deal["id"]).delete()
    login(client, staff["head"])
    body["owner_id"] = staff["m1"].pk
    assert post_json(client, DEALS, body).json()["facts"] == FACTS


# ---------- Отказ нажали по ошибке ----------


def test_the_refusal_is_taken_back_with_everything_it_closed(client, staff, known):  # noqa: F811
    login(client, staff["m1"])
    deal = Deal.objects.create(client=known, funnel="new_client", stage="samples",
                               owner=staff["m1"], stage_at=ago(1))  # fmt: skip
    call = Task.objects.create(deal=deal, assignee=staff["m1"], title="Позвонить",
                               due_at=timezone.now() + timedelta(days=9))  # fmt: skip
    dropped = Task.objects.create(deal=deal, assignee=staff["m1"], title="Старое",
                                  state="cancelled", due_at=ago(3), done_at=ago(2))  # fmt: skip
    Task.objects.create(deal=deal, kind="samples", assignee=staff["m1"], due_at=ago(1))
    asked = SampleRequest.objects.create(client=known, deal=deal, owner=staff["m1"])
    before = SampleRequest.objects.create(client=known, deal=deal, owner=staff["m1"],
                                          status="cancelled", cancelled_at=ago(1))  # fmt: skip
    url = f"{DEALS}/{deal.pk}"
    lost = post_json(client, f"{url}/lost", {"reason": "price", "note": "Дорого"}).json()
    assert (lost["result"], lost["can_return"]) == ("lost", True)
    back = post_json(client, f"{url}/reopen").json()
    assert (back["result"], back["stage"], back["closed_at"]) == ("open", "samples", None)
    assert (back["lost_reason"], back["lost_note"], back["can_return"]) == ("", "", False)
    call.refresh_from_db()
    dropped.refresh_from_db()
    asked.refresh_from_db()
    before.refresh_from_db()
    assert (call.state, call.done_at, dropped.state) == ("open", None, "cancelled")
    assert (asked.status, asked.cancelled_at) == ("requested", None)
    assert before.status == "cancelled"  # её отменил человек, а не отказ
    # У этапа снова своя задача со сроком.
    task = Task.objects.get(deal=deal, kind="samples", state="open")
    assert task.assignee == staff["m1"] and task.due_at > timezone.now()
    log = AuditLog.objects.get(action="deals.reopened")
    assert (log.actor, log.data) == (staff["m1"], {"stage": "samples"})
    logs = AuditLog.objects.filter(action="samples.requested")
    assert [row.data for row in logs] == [{"by": "deal_back"}]
    # Второй раз снимать нечего.
    again = post_json(client, f"{url}/reopen")
    assert (again.status_code, again.json()) == (409, {"error": "deal_stays_closed"})


def test_which_refusal_stays(client, staff, known):  # noqa: F811
    login(client, staff["m1"])

    def answer(deal):
        shown = client.get(f"{DEALS}/{deal.pk}").json()["can_return"]
        code = post_json(client, f"{DEALS}/{deal.pk}/reopen").status_code
        assert shown is (code == 200)
        return code

    old = refused(known, staff["m1"], days=31)
    assert answer(old) == 409  # старый отказ: заводят новую сделку
    fresh = refused(known, staff["m1"], days=29)
    # Сделка другой воронки возврату не мешает.
    Deal.objects.create(client=known, funnel="growth", stage="idea", stage_at=ago(1))
    assert answer(fresh) == 200
    Deal.objects.filter(pk=fresh.pk).update(result="lost", closed_at=ago(29))
    # После слияния карточек открытая сделка бывает старше отказа: 2 открытых не бывает.
    Deal.objects.filter(pk=old.pk).update(result="open", closed_at=None)
    assert answer(fresh) == 409
    Deal.objects.filter(pk=old.pk).update(result="lost", closed_at=ago(31))
    # После отказа у клиента была другая сделка этой воронки.
    later = refused(known, staff["m1"], days=1)
    assert (answer(fresh), answer(later)) == (409, 200)
    # Претензию ведёт раздел «Претензии», успех не снимают.
    claim = refused(known, staff["m1"], days=1, funnel="complaint", stage="check")
    won = Deal.objects.create(client=known, funnel="growth", stage="regular", result="won",
                              owner=staff["m1"], stage_at=ago(1), closed_at=ago(1))  # fmt: skip
    assert (answer(claim), answer(won)) == (409, 409)
    # Чужую сделку менеджер не видит.
    alien = refused(known, staff["m2"], days=1, funnel="export", stage="offer")
    assert post_json(client, f"{DEALS}/{alien.pk}/reopen").status_code == 404
    # РОП снимает отказ ушедшего менеджера: сделка идёт к нему.
    staff["m2"].is_active = False
    staff["m2"].save()
    login(client, staff["head"])
    assert post_json(client, f"{DEALS}/{alien.pk}/reopen").json()["owner_id"] == staff["head"].pk


# ---------- Кто и почему отказался ----------


def test_the_head_sees_who_refused_and_why(client, staff, known):  # noqa: F811
    others = [Client.objects.create(name=f"К{n}", name_key=f"к{n}") for n in range(4)]
    refused(others[0], staff["m1"], days=5, lost_note="Дорого")
    refused(others[1], staff["m2"], days=3)
    refused(others[2], staff["m2"], days=4, reason="no_product")
    refused(others[3], staff["m2"], days=31)  # раньше 30 дней
    refused(known, staff["m2"], days=1, funnel="growth", stage="idea")
    login(client, staff["head"])

    def lost(**query):
        return client.get(f"{DEALS}/lost", query).json()

    found = lost(scope="all")
    assert found["total"] == 3
    assert found["reasons"] == [{"code": "price", "total": 2}, {"code": "no_product", "total": 1}]
    assert [row["client"] for row in found["deals"]] == ["К1", "К2", "К0"]  # свежие сверху
    assert found["deals"][2]["lost_note"] == "Дорого"
    assert [row["client"] for row in lost(scope="all", limit=1)["deals"]] == ["К1"]
    assert lost(scope="all", funnel="growth")["total"] == 1
    board = client.get(f"{DEALS}/board", {"scope": "all"}).json()
    assert board["lost"] == found["total"]  # число в воронке и список говорят одно
    login(client, staff["m1"])
    assert [row["client"] for row in lost()["deals"]] == ["К0"]
    assert client.get(f"{DEALS}/lost", {"funnel": "x"}).status_code == 422


def test_reports_name_the_reasons(staff, known):  # noqa: F811
    today = timezone.localdate()
    refused(known, staff["m1"], days=0)
    other = Client.objects.create(name="Б", name_key="б")
    refused(other, staff["m1"], days=0, reason="no_product")
    refused(other, staff["m1"], days=0)
    refused(other, staff["m1"], days=40, reason="quality")  # закрыта до периода
    Deal.objects.create(client=other, funnel="new_client", stage="first_order", result="won",
                        stage_at=ago(0), closed_at=ago(0))  # fmt: skip
    for panel in (reports._sales(today, today, None), reports._marketing(today, today)):
        [table] = [table for table in panel["tables"] if table["key"] == "lead_losses"]
        rows = [(row["reason"], row["lost_leads"], round(row["share"])) for row in table["rows"]]
        assert rows == [("price", 2, 67), ("no_product", 1, 33)]
    assert metrics.losses([], today, today) == []


# ---------- Заказ ведёт сделку ----------


@pytest.mark.parametrize("stage", ["new", "first_order"])
def test_a_confirmed_order_moves_the_deal(client, people, kinds, shop, cafe, stage):  # noqa: F811
    """CRM просила «Ответить клиенту» и «Оформить первый заказ» у того, кто его оформил."""
    manager = people["manager"]
    deal = Deal.objects.create(client=cafe, funnel="new_client", stage=stage, owner=manager,
                               stage_at=ago(2), due_at=ago(1), client_turn=True)  # fmt: skip
    task = Task.objects.create(deal=deal, kind=stage, assignee=manager, due_at=ago(1))
    call = Task.objects.create(deal=deal, title="Позвонить", assignee=manager, due_at=ago(1))
    number = confirmed(client, people, kinds, shop, cafe)["id"]
    deal.refresh_from_db()
    task.refresh_from_db()
    call.refresh_from_db()
    assert (deal.stage, deal.due_at, deal.client_turn) == ("first_order", None, False)
    assert (task.state, task.done_by, call.state) == ("done", manager, "open")
    moved = AuditLog.objects.filter(action="deals.stage_changed")
    if stage == "new":
        assert moved.get().data == {"from": "new", "to": "first_order", "by": "order"}
        assert timezone.now() - deal.stage_at < timedelta(minutes=1)
    else:
        assert not moved.exists() and deal.stage_at < ago(1)

    def seen():
        day = client.get(f"{DEALS}/my-day").json()
        return client.get(f"{DEALS}/{deal.pk}").json()["placed"], [row["id"] for row in day["idle"]]

    # Дальше ведёт заказ: сделка без задачи забытой не считается.
    call.delete()
    assert seen() == (True, [])
    # «Отказ» нажали по ошибке и сняли: оформлять тот же заказ CRM не просит.
    post_json(client, f"{DEALS}/{deal.pk}/lost", {"reason": "price"})
    back = post_json(client, f"{DEALS}/{deal.pk}/reopen").json()
    assert (back["stage"], back["due_at"], back["placed"]) == ("first_order", None, True)
    assert seen() == (True, [])
    # Заказ отменили — решает менеджер.
    Order.objects.filter(pk=number).update(stage="cancelled")
    assert seen() == (False, [deal.pk])


def test_an_order_of_a_refused_client_is_a_won_lead(client, people, kinds, shop, cafe):  # noqa: F811
    """Клиент отказался, потом позвонил и заказал: в отчёте оставался отказ."""
    refused(cafe, people["manager"], days=1, reason="not_target")
    number = confirmed(client, people, kinds, shop, cafe)["id"]
    deal = newest()
    assert (deal.result, deal.stage, deal.source) == ("open", "first_order", "site")
    assert not Task.objects.filter(deal=deal, state="open").exists()
    login(client, people["accountant"])
    post_json(client, f"{ORDERS}/{number}/paid")
    Order.objects.filter(pk=number).update(stage="shipment")
    login(client, people["storekeeper"])
    post_json(client, f"{ORDERS}/{number}/shipped")
    deal.refresh_from_db()
    assert deal.result == "won"
    # Продажа 1С сделку лида не заводит: этот клиент уже покупатель.
    Deal.objects.all().delete()
    refused(cafe, people["manager"])
    deals.order_placed(cafe.pk, by="sale")
    assert Deal.objects.count() == 1
    # И этап открытой сделки двигает только заказ в CRM.
    Deal.objects.update(result="open", stage="new")
    deals.order_placed(cafe.pk, by="sale")
    assert Deal.objects.get().stage == "new"
