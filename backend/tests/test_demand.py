"""Замены, лист ожидания и упущенный спрос (S35, D-141)."""

from decimal import Decimal

import pytest
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.campaigns import service as campaigns
from apps.catalog.models import StockLine, Warehouse
from apps.deals.models import Deal, Task
from apps.demand import service as demand
from apps.demand.models import Lost, Waiting
from apps.onec.models import ConnectorToken, SyncRun
from apps.orders import service as orders
from apps.today import service as today

from . import test_channels as chat
from .conftest import post_json
from .test_orders import cafe, change, item, kinds, new_order, people, shop, terms  # noqa: F401

DEMAND = "/api/v1/demand"
PRODUCTS = "/api/v1/products"


@pytest.fixture
def stock(shop):  # noqa: F811
    """Срез 1С: глазури 5 кг, соли 0 кг, сахара 30 кг на складе «с документами»."""
    Warehouse.objects.create(onec_ref="w1", name="Основной", docs="with")
    sugar = item("Проба сахар", "P-9")
    for product, value in ((shop["glaze"], "5"), (shop["salt"], "0"), (sugar, "30")):
        StockLine.objects.create(product=product, warehouse_ref="w1", quantity=Decimal(value))
    token = ConnectorToken.objects.create(name="pc", token_hash="x" * 64)
    SyncRun.objects.create(run="r1", token=token, finished_at=timezone.now())
    return {**shop, "sugar": sugar}


def test_two_people_edit_substitutes_and_none_are_lost(client, people, stock):  # noqa: F811
    """Окно открыто с утра, коллега за это время добавил замену: запись её не стирает (D-351)."""
    glaze, salt, sugar = stock["glaze"], stock["salt"], stock["sugar"]
    cocoa, gone = item("Проба какао", "P-10"), item("Проба соль 2", "P-11")
    url = f"{PRODUCTS}/{glaze.pk}/substitutes"
    chat.login(client, people["head"])
    glaze.substitutes.set([salt, gone])
    glaze.substitutes.add(sugar)  # коллега, пока окно было открыто
    seen = [salt.pk, gone.pk]
    answer = post_json(client, url, {"ids": [salt.pk, cocoa.pk], "was": seen})
    assert [row["name"] for row in answer.json()] == ["Проба какао", "Проба сахар", "Проба соль"]
    log = AuditLog.objects.get(action="catalog.substitutes_set")
    assert log.data["after"] == sorted([salt.pk, sugar.pk, cocoa.pk])
    # Предел считается по итогу: 3 стоят, 8 новых — уже 11.
    many = [item(f"Проба {n}", f"M-{n}").pk for n in range(8)]
    body = {"ids": [salt.pk, *many], "was": [salt.pk]}
    assert post_json(client, url, body).json() == {"error": "too_many_substitutes"}
    assert glaze.substitutes.count() == 3


def test_substitute_switched_off_in_onec_comes_back(client, people, stock):  # noqa: F811
    """Замену временно отключили в 1С: окно её не показывает, а запись не стирает (D-351)."""
    glaze, salt, sugar = stock["glaze"], stock["salt"], stock["sugar"]
    off = item("Проба какао", "P-10", is_active=False)
    glaze.substitutes.set([salt, off])
    chat.login(client, people["head"])
    url = f"{PRODUCTS}/{glaze.pk}/substitutes"
    answer = post_json(client, url, {"ids": [salt.pk, sugar.pk], "was": [salt.pk]})
    assert [row["name"] for row in answer.json()] == ["Проба сахар", "Проба соль"]
    # Соль отключили, пока окно было открыто: список с ней записывается, а не отказывает.
    type(salt).objects.filter(pk=salt.pk).update(is_active=False)
    seen = [salt.pk, sugar.pk]
    assert post_json(client, url, {"ids": [salt.pk], "was": seen}).json() == []
    # Невидимые замены не занимают место: 10 новых встают.
    many = [item(f"Проба {n}", f"M-{n}").pk for n in range(10)]
    assert len(post_json(client, url, {"ids": many, "was": []}).json()) == 10
    type(salt).objects.filter(pk__in=[salt.pk, off.pk]).update(is_active=True)
    assert {salt, off} <= set(glaze.substitutes.all())
    # Новой заменой отключённый товар не станет.
    type(salt).objects.filter(pk=off.pk).update(is_active=False)
    answer = post_json(client, f"{PRODUCTS}/{sugar.pk}/substitutes", {"ids": [off.pk], "was": []})
    assert answer.json() == {"error": "bad_substitute"}


def test_short_line_shows_substitutes_with_free_stock(client, people, kinds, stock, cafe):  # noqa: F811
    glaze, salt, sugar = stock["glaze"], stock["salt"], stock["sugar"]
    url = f"{PRODUCTS}/{glaze.pk}/substitutes"
    # Замены задаёт закуп (РОП, справочник). Менеджер — нет.
    chat.login(client, people["manager"])
    assert post_json(client, url, {"ids": [salt.pk]}).status_code == 403
    chat.login(client, people["head"])
    assert post_json(client, url, {"ids": [glaze.pk]}).json() == {"error": "bad_substitute"}
    copy = item("Проба сахар копия", "P-9-2", duplicate_of=sugar)
    assert post_json(client, url, {"ids": [copy.pk]}).json() == {"error": "bad_substitute"}
    many = [item(f"Проба {n}", f"M-{n}").pk for n in range(11)]
    assert post_json(client, url, {"ids": many}).json() == {"error": "too_many_substitutes"}
    answer = post_json(client, url, {"ids": [sugar.pk, salt.pk, sugar.pk]})
    assert [row["name"] for row in answer.json()] == ["Проба сахар", "Проба соль"]
    log = AuditLog.objects.get(action="catalog.substitutes_set")
    assert log.data == {"before": [], "after": sorted([salt.pk, sugar.pk])}
    listed = client.get(PRODUCTS, {"q": "глазурь"}).json()["items"][0]
    assert [row["id"] for row in listed["substitutes"]] == [sugar.pk, salt.pk]

    # Глазури нужно 52 кг, свободно 5: форма показывает замену со свободным остатком.
    terms(cafe, kinds["opt"])
    chat.login(client, people["manager"])
    order = new_order(client, cafe)
    line = change(client, order["id"], {"lines": [{"product_id": glaze.pk, "packs": "4"}]}).json()[
        "lines_items"
    ][0]
    assert line["free"] == "5.000"
    assert [(row["product_id"], row["free"]) for row in line["substitutes"]] == [
        (sugar.pk, "30.000")
    ]  # соль: свободно 0 — не замена
    # Хватает — замен нет.
    enough = {"lines": [{"product_id": glaze.pk, "quantity": "5"}]}
    line = change(client, order["id"], enough).json()["lines_items"][0]
    assert line["substitutes"] == []


def test_waiting_keeps_the_unit_the_client_asked_in(client, people, kinds, stock, cafe):  # noqa: F811
    """Клиент ждёт 100 кг, 1С сменила единицу на «шт»: CRM предлагала клиенту 100 шт (круг 86)."""
    glaze = stock["glaze"]
    chat.login(client, people["manager"])
    order = new_order(client, cafe)
    body = {"order_id": order["id"], "product_id": glaze.pk, "quantity": "100"}
    assert post_json(client, f"{DEMAND}/waiting", {**body, "quantity": "1.5"}).status_code == 200
    assert post_json(client, f"{DEMAND}/waiting", body).json()["unit"] == "кг"
    type(glaze).objects.filter(pk=glaze.pk).update(unit="шт")
    row = client.get(f"{DEMAND}/waiting").json()[0]
    assert (row["quantity"], row["unit"]) == ("100.000", "кг")
    # 100 кг и 5 шт не сравнить: остаток есть — товар пришёл. Остатка нет — ждём.
    StockLine.objects.filter(product=glaze).update(quantity=Decimal(0))
    demand._arrivals_job({})
    assert Waiting.objects.get().state == "waiting"
    StockLine.objects.filter(product=glaze).update(quantity=Decimal(50))
    demand._arrivals_job({})
    assert Waiting.objects.get().state == "arrived"
    # Штуки — целые: и ожидание, и отказ клиента.
    half = {**body, "quantity": "1.5"}
    lost = {**half, "reason": "price"}
    assert post_json(client, f"{DEMAND}/waiting", half).json() == {"error": "whole_pieces"}
    assert post_json(client, f"{DEMAND}/lost", lost).json() == {"error": "whole_pieces"}
    again = post_json(client, f"{DEMAND}/waiting", {**body, "quantity": "4"}).json()
    assert (again["quantity"], again["unit"]) == ("4.000", "шт")
    # Слияние карточек: 100 кг не больше 4 шт. В 1 единице остаётся большее число.
    twin = type(cafe).objects.create(name="Проба двойник", name_key="проба двойник")
    for count, was, left in (("100", "кг", "4.000"), ("9", "шт", "9.000")):
        Waiting.objects.create(client=twin, product=glaze, docs="with", quantity=Decimal(count),
                               unit=was)  # fmt: skip
        assert len(demand.join_clients(twin.pk, cafe.pk)) == 1
        assert client.get(f"{DEMAND}/waiting").json()[0]["quantity"] == left


def test_waiting_arrival_gives_a_task(client, people, kinds, stock, cafe,  # noqa: F811
                                       monkeypatch):  # fmt: skip
    glaze = stock["glaze"]
    terms(cafe, kinds["opt"])
    deal = Deal.objects.create(client=cafe, funnel="new_client", stage="new",
                               stage_at=timezone.now(), owner=people["manager"])  # fmt: skip
    chat.login(client, people["manager"])
    order = new_order(client, cafe)
    change(client, order["id"], {"lines": [{"product_id": glaze.pk, "packs": "4"}]})
    body = {"order_id": order["id"], "product_id": glaze.pk, "quantity": "52"}
    first = post_json(client, f"{DEMAND}/waiting", body).json()
    assert (first["client_id"], first["docs"], first["state"]) == (cafe.pk, "with", "waiting")
    # Повтор на тот же товар меняет число, новой записи нет.
    again = post_json(client, f"{DEMAND}/waiting", {**body, "quantity": "20"}).json()
    assert (again["id"], again["quantity"]) == (first["id"], "20.000")
    assert Waiting.objects.count() == 1
    assert post_json(client, f"{DEMAND}/waiting", {**body, "quantity": "0"}).json() == {
        "error": "bad_quantity"
    }
    assert cafe.pk in demand.waiting_clients(30, glaze.pk)
    # Сегмент кампаний «Лист ожидания» берёт и записи листа ожидания.
    target = {"segment": "waitlist", "city": "", "product_id": glaze.pk, "group": "",
              "group_without": ""}  # fmt: skip
    assert cafe.pk in campaigns.segment_clients(target)

    # Свободно 5 из 20: прихода нет.
    demand._arrivals_job({})
    assert Waiting.objects.get().state == "waiting" and not Task.objects.exists()
    # Запись сняли, пока задание считало остатки: прихода и задачи нет.
    StockLine.objects.filter(product=glaze).update(quantity=Decimal("100"))
    real = demand.orders.stock_view

    def cancelled_meanwhile(*args, **kwargs):
        Waiting.objects.update(state="cancelled")
        return real(*args, **kwargs)

    monkeypatch.setattr(demand.orders, "stock_view", cancelled_meanwhile)
    demand._arrivals_job({})
    assert not Task.objects.exists()
    monkeypatch.undo()
    Waiting.objects.update(state="waiting")
    # Новый срез 1С: 100 кг — товар пришёл, менеджер получает задачу по сделке клиента.
    demand._arrivals_job({})
    row = Waiting.objects.get()
    assert row.state == "arrived" and row.arrived_at is not None
    task = Task.objects.get()
    assert (task.deal_id, task.assignee) == (deal.pk, people["manager"])
    assert "Проба глазурь" in task.title
    demand._arrivals_job({})  # повтор не ставит 2-ю задачу
    assert Task.objects.count() == 1
    assert today.day(people["manager"])["arrived"] == 1
    mine = client.get(f"{DEMAND}/waiting").json()
    assert [(item["id"], item["state"]) for item in mine] == [(row.pk, "arrived")]

    # Чужую запись менеджер не закрывает. Своя закрывается 1 раз.
    chat.login(client, people["other"])
    assert post_json(client, f"{DEMAND}/waiting/{row.pk}/done").json() == {"error": "not_found"}
    assert client.get(f"{DEMAND}/waiting").json() == []
    chat.login(client, people["manager"])
    assert post_json(client, f"{DEMAND}/waiting/{row.pk}/done").json()["state"] == "done"
    assert post_json(client, f"{DEMAND}/waiting/{row.pk}/done").json() == {
        "error": "waiting_closed"
    }
    assert cafe.pk not in demand.waiting_clients(30, glaze.pk)
    assert today.day(people["manager"])["arrived"] == 0
    actions = set(AuditLog.objects.values_list("action", flat=True))
    assert {"demand.waiting_added", "demand.arrived", "demand.waiting_closed"} <= actions


def test_lost_demand_goes_to_the_goods_report_by_reason(client, people, kinds, stock, cafe):  # noqa: F811
    glaze = stock["glaze"]
    terms(cafe, kinds["opt"])
    chat.login(client, people["manager"])
    order = new_order(client, cafe)
    url = f"{DEMAND}/lost"
    price = {"order_id": order["id"], "product_id": glaze.pk, "quantity": "10", "reason": "price"}
    assert post_json(client, url, price).json()["reason"] == "price"
    other = {"client_id": cafe.pk, "name": " Кокосовая  стружка ", "quantity": "5",
             "reason": "not_in_range", "docs": "without"}  # fmt: skip
    assert post_json(client, url, other).json()["name"] == "Кокосовая стружка"
    post_json(client, url, {**other, "name": "Ваниль", "quantity": "2"})
    for bad, code in (
        ({**other, "reason": "price"}, "bad_product"),  # без товара — только «нет в ассортименте»
        ({**other, "name": "  "}, "lost_name_required"),
        ({**other, "reason": "weather"}, "bad_reason"),
        ({**other, "docs": "maybe"}, "bad_docs"),
        ({**price, "quantity": "-1"}, "bad_quantity"),
    ):
        assert post_json(client, url, bad).json() == {"error": code}
    rows = {row.reason: row for row in Lost.objects.order_by("-id")}
    assert (rows["price"].price, rows["price"].docs) == (Decimal("1000.00"), "with")
    assert rows["not_in_range"].price is None and rows["not_in_range"].product is None

    # Склад без права «orders.work» отказ не пишет.
    chat.login(client, people["storekeeper"])
    assert post_json(client, url, price).status_code == 403

    found = demand.lost_between(timezone.localdate(), timezone.localdate())
    assert [(row["product"], row["amount"]) for row in found] == [
        ("Проба глазурь (13кг)", Decimal("10000.00")),
        ("Кокосовая стружка", None),
        ("Ваниль", None),
    ]
    # Сумма отказа считается как строка заказа: половина тиына — вверх.
    line = Lost.objects.filter(pk=rows["price"].pk)
    line.update(price=Decimal("1000.01"), quantity=Decimal("0.5"))
    found = demand.lost_between(timezone.localdate(), timezone.localdate())
    assert found[0]["amount"] == Decimal("500.01") == orders.line_amount(
        Decimal("0.5"), Decimal("1000.01"))  # fmt: skip
    line.update(price=rows["price"].price, quantity=rows["price"].quantity)
    chat.login(client, people["head"])
    day = str(timezone.localdate())
    data = client.get("/api/v1/reports/products", {"day_from": day, "day_to": day}).json()
    tables = {table["key"]: table["rows"] for table in data["tables"]}
    # Товары вне каталога — по названию: 2 разных названия — 2 строки.
    names = {"Проба глазурь (13кг)", "Кокосовая стружка", "Ваниль"}
    assert {row["product"] for row in tables["lost"]} == names
    assert [(row["reason"], row["lost_sum"]) for row in tables["lost_reasons"]] == [
        ("price", "10000.00"),
        ("not_in_range", "0"),
    ]
    only = client.get("/api/v1/reports/products", {"day_from": day, "day_to": day,
                                                   "docs": "without"}).json()  # fmt: skip
    reasons = next(table for table in only["tables"] if table["key"] == "lost_reasons")
    assert [row["reason"] for row in reasons["rows"]] == ["not_in_range"]
