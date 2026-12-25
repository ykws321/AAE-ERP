"""Когда и куда везти заказ (T75): менеджер называет день и место, склад собирает по ним."""

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.clients.models import Client
from apps.orders import render, service
from apps.orders.models import Order

from . import test_channels as chat
from .conftest import post_json
from .test_orders import API, cafe, confirmed, kinds, new_order, people, shop  # noqa: F401
from .test_printing import pages, paper

STOCK = "/api/v1/stock/orders"


def put(client, number, on=None, way="delivery", place="Абая 5"):
    body = {"ship_on": str(on) if on else None, "way": way, "place": place}
    return post_json(client, f"{API}/{number}/shipping", body)


@pytest.fixture
def today(db):
    return timezone.localdate()


def test_manager_names_the_day_and_the_place(client, people, kinds, shop, cafe, today):  # noqa: F811
    """Меняет тот, кто ведёт заказ, пока товар не уехал."""
    order = confirmed(client, people, kinds, shop, cafe)
    number = order["id"]
    assert (order["ship_on"], order["ship_way"], order["ship_to"]) == (None, "", "")
    assert "shipping" in order["actions"]
    saved = put(client, number, today, place="  Алматы,\n Абая 5 ").json()
    assert (saved["ship_on"], saved["ship_way"], saved["ship_to"]) == (
        str(today), "delivery", "Алматы, Абая 5")  # fmt: skip
    log = AuditLog.objects.get(action="orders.shipping_set")
    assert log.data == {"on": str(today), "way": "delivery"}  # адреса в журнале нет
    assert saved["history"][0]["action"] == "orders.shipping_set"

    refused = {
        "no_place": put(client, number, today, place="  "),
        "bad_way": put(client, number, today, way="fly"),
        "too_long": put(client, number, today, place="А" * 301),
        "bad_ship_date": put(client, number, today - timedelta(days=1)),
    }
    assert {code: answer.json()["error"] for code, answer in refused.items()} == {
        code: code for code in refused
    }
    far = today + timedelta(days=service.SHIP_AHEAD_DAYS)
    assert put(client, number, far + timedelta(days=1)).json() == {"error": "bad_ship_date"}
    assert put(client, number, far).json()["ship_on"] == str(far)
    # Дата прошла, а поменялся только адрес: прежнюю дату CRM не переспрашивает.
    late = today - timedelta(days=3)
    Order.objects.filter(pk=number).update(ship_on=late)
    assert put(client, number, late, place="Сатпаева 1").json()["ship_to"] == "Сатпаева 1"
    # Самовывоз: прежний адрес не остаётся.
    taken = put(client, number, today, way="pickup").json()
    assert (taken["ship_way"], taken["ship_to"]) == ("pickup", "")

    # Чужой менеджер и склад дату не меняют, РОП меняет.
    chat.login(client, people["other"])
    assert put(client, number, today).status_code in (403, 404)
    Client.objects.filter(pk=cafe.pk).update(address="Абая 5")
    chat.login(client, people["storekeeper"])
    assert put(client, number, today).status_code == 403
    seen = client.get(f"{API}/{number}").json()
    assert "shipping" not in seen["actions"] and seen["places"] == []
    chat.login(client, people["head"])
    assert put(client, number, today).status_code == 200
    # Товар уехал: менять нечего.
    Order.objects.filter(pk=number).update(shipped_at=timezone.now())
    assert put(client, number, today).json() == {"error": "bad_stage"}
    assert "shipping" not in client.get(f"{API}/{number}").json()["actions"]
    Order.objects.filter(pk=number).update(shipped_at=None, stage="cancelled")
    assert put(client, number, today).json() == {"error": "bad_stage"}
    assert "shipping" not in client.get(f"{API}/{number}").json()["actions"]


def test_new_order_takes_the_place_of_the_last_one(client, people, cafe, today):  # noqa: F811
    chat.login(client, people["manager"])
    Client.objects.filter(pk=cafe.pk).update(address="Абая 5")
    first = new_order(client, cafe)
    assert (first["ship_way"], first["ship_to"]) == ("", "")
    # Адрес из карточки — с городом: «Абая 5» есть в каждом.
    assert first["places"] == ["Алматы, Абая 5"]
    put(client, first["id"], today, place="Склад на Рыскулова 12")
    second = new_order(client, cafe)
    assert (second["ship_on"], second["ship_way"], second["ship_to"]) == (
        None, "delivery", "Склад на Рыскулова 12")  # fmt: skip
    assert second["places"] == ["Склад на Рыскулова 12", "Алматы, Абая 5"]
    put(client, second["id"], today, way="pickup")
    assert new_order(client, cafe)["ship_way"] == "pickup"
    # Повтор берёт место своего заказа, а не последнего.
    again = new_order(client, cafe, repeat_of=first["id"])
    assert (again["ship_way"], again["ship_to"]) == ("delivery", "Склад на Рыскулова 12")
    # Заказ без места, даже последний, ничего не говорит: место берётся у того, где оно есть.
    Order.objects.filter(pk=again["id"]).update(ship_way="", ship_to="")
    assert new_order(client, cafe, repeat_of=again["id"])["ship_way"] == "pickup"
    # Чужой заказ менеджеру закрыт: его адрес не приходит и через новый заказ. РОП видит все.
    chat.login(client, people["other"])
    foreign = new_order(client, cafe)
    assert (foreign["ship_way"], foreign["places"]) == ("", ["Алматы, Абая 5"])
    chat.login(client, people["head"])
    assert "Склад на Рыскулова 12" in new_order(client, cafe)["places"]
    chat.login(client, people["manager"])
    # Отменённый заказ места не даёт.
    Order.objects.update(stage="cancelled")
    assert new_order(client, cafe)["ship_way"] == ""
    Client.objects.filter(pk=cafe.pk).update(address="г. Алматы, Абая 5")
    assert "г. Алматы, Абая 5" in new_order(client, cafe)["places"]


def test_places_are_short_and_without_repeats(client, people, cafe):  # noqa: F811
    chat.login(client, people["manager"])
    Client.objects.filter(pk=cafe.pk).update(address="Алматы, Абая 5")
    order = new_order(client, cafe)
    for place in ("Алматы, Абая 5", "Сатпаева 1"):
        Order.objects.create(client=cafe, owner=people["manager"], ship_way="delivery",
                             stage_at=timezone.now(), ship_to=place)  # fmt: skip
    seen = client.get(f"{API}/{order['id']}").json()["places"]
    assert seen == ["Сатпаева 1", "Алматы, Абая 5"]
    for number in range(service.PLACES):
        Order.objects.create(client=cafe, owner=people["manager"], ship_way="delivery",
                             stage_at=timezone.now(), ship_to=f"Точка {number}")  # fmt: skip
    seen = client.get(f"{API}/{order['id']}").json()["places"]
    assert seen == [f"Точка {number}" for number in reversed(range(service.PLACES))]


def test_warehouse_goes_by_the_day(client, people, cafe, today):  # noqa: F811
    """Ближайшая отгрузка сверху, без даты — после них. Просрочку видит и менеджер."""

    def order(on, hours, **more):
        moment = timezone.now() - timedelta(hours=hours)
        return Order.objects.create(
            client=cafe, owner=people["manager"], stage_at=moment, ship_on=on,
            **{"stage": "reserve", "ship_way": "delivery", "ship_to": "Абая 5", **more},
        ).pk  # fmt: skip

    free_old, free_new = order(None, 50), order(None, 5)
    soon, late = order(today, 1), order(today - timedelta(days=1), 1)
    # Уехал с отсрочкой: заказ ещё ждёт оплату, а обещание по дню выполнено.
    gone = order(today - timedelta(days=1), 1, stage="payment", shipped_at=timezone.now())
    chat.login(client, people["storekeeper"])
    rows = client.get(STOCK, {"view": "pick"}).json()["items"]
    assert [row["id"] for row in rows] == [late, soon, free_old, free_new]
    assert (rows[1]["ship_on"], rows[1]["ship_way"], rows[1]["ship_to"]) == (
        str(today), "delivery", "Абая 5")  # fmt: skip
    waits = client.get(f"{API}/attention").json()
    assert [row["id"] for row in waits] == [late, soon, free_old, free_new]
    Order.objects.filter(pk__in=[soon, free_old]).update(stage="shipment")
    rows = client.get(STOCK, {"view": "ship"}).json()["items"]
    assert [row["id"] for row in rows] == [soon, free_old]
    chat.login(client, people["manager"])
    reasons = {row["id"]: row["reasons"] for row in client.get(f"{API}/attention").json()}
    assert reasons[late] == ["make_documents", "ship_late"]
    assert "ship_late" not in reasons.get(soon, []) + reasons.get(gone, [])
    # Торопит тот, кто ведёт заказ: в «Ждут вас» у РОП чужих просрочек отгрузки нет.
    chat.login(client, people["head"])
    waits = client.get(f"{API}/attention").json()
    assert not [row["id"] for row in waits if "ship_late" in row["reasons"]]


def test_papers_name_the_day_and_the_place(today):
    more = {"ship_on": today, "ship_way": "delivery", "ship_to": "Алматы, Абая 5"}
    line = f"Отгрузка: {today:%d.%m.%Y}. Доставка: Алматы, Абая 5"
    for made in (render.picking_pdf, render.order_pdf):
        assert line in pages(made(paper(2, **more)))[0]
        assert "Самовывоз" in pages(made(paper(2, ship_way="pickup")))[0]
        text = pages(made(paper(2)))[0]
        assert "Отгрузка:" not in text and "Доставка" not in text
