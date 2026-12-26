"""Первые месяцы CRM: история покупок лежит в 1С, в CRM заказов мало (T62, круг 69, D-248).

До первого заказа клиента в CRM его покупки — реализации 1С, дальше — заказы CRM. Двойного счёта
нет, старый покупатель 1С не становится новым клиентом."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.catalog.models import Product
from apps.clients.models import Client
from apps.ledger import service as ledger
from apps.ledger.models import Counterparty, Sale, SaleLine
from apps.onec.models import WriteTask
from apps.orders import service as orders
from apps.orders.models import Line, Order
from apps.reports import service as reports
from config.bases import Base

from . import test_channels as chat
from .test_channels import gw, staff  # noqa: F401
from .test_reports import at, get

START = date(2026, 11, 10)  # день первого заказа CRM
PERIOD = {"day_from": "2026-11-01", "day_to": "2026-11-30"}


def goods(name, group):
    return Product.objects.create(onec_ref=f"p-{name}", name=name, unit="кг", group_name=group,
                                  synced_at=timezone.now())  # fmt: skip


@pytest.fixture
def glaze(db):
    return goods("Глазурь белая", "Глазури")


def party(name, card=None, base=Base.MAIN):
    return Counterparty.objects.create(base=base, onec_ref=f"c-{base}-{name}", name=name,
                                       client=card)  # fmt: skip


def sold(buyer, day, total, product=None, quantity=1, base=Base.MAIN, kind="sale"):
    """Реализация 1С: сумма с НДС 12 % внутри."""
    total = Decimal(total)
    count = Sale.objects.count()
    sale = Sale.objects.create(base=base, onec_ref=f"s-{count}", kind=kind, day=day,
                               number=str(count), counterparty=buyer, total=total,
                               digest="x")  # fmt: skip
    vat = (total * 12 / 112).quantize(Decimal("0.01"))
    SaleLine.objects.create(sale=sale, line=1, product_ref="p", product=product, vat=vat,
                            quantity=quantity, revenue=total - vat, cost=0)  # fmt: skip
    return sale


def ordered(card, owner, day, total, product=None, docs="with", quantity=1, created=None):
    order = Order.objects.create(client=card, owner=owner, stage="payment", stage_at=at(day),
                                 docs=docs, total=Decimal(total), shipped_at=at(day))  # fmt: skip
    Order.objects.filter(pk=order.pk).update(created_at=at(created or day))
    if product:
        Line.objects.create(order=order, position=1, product=product, name=product.name,
                            quantity=quantity, price=Decimal(total),
                            amount=Decimal(total))  # fmt: skip
    return order


def card(name):
    return Client.objects.create(name=name, name_key=name.lower())


def tiles(data):
    return {tile["key"]: tile["value"] for tile in data["tiles"]}


def test_buyer_from_1c_is_not_new_and_nothing_is_counted_twice(client, staff, gw, glaze):  # noqa: F811
    old, fresh, still = card("Старый"), card("Новый"), card("Только 1С")
    known = party("Старый", old)
    sold(known, date(2024, 5, 3), 5000)
    sold(known, date(2026, 11, 3), 700)  # до CRM: счёт 1С
    sold(known, START, 1000)  # накладная заказа CRM: второй раз не считается
    sold(known, date(2026, 11, 20), 400)  # после первого заказа CRM считает CRM
    sold(known, date(2026, 11, 4), -90, kind="return")  # возврат — не покупка
    ordered(old, staff["m1"], START, 1000)
    ordered(fresh, staff["m1"], date(2026, 11, 12), 500)
    sold(party("Только 1С", still), date(2026, 11, 25), 300)  # в CRM ещё не покупал
    alone = party("Без карточки")
    sold(alone, date(2026, 11, 9), 200)
    sold(alone, date(2026, 11, 10), 9000)  # CRM уже работает: чей это заказ, неизвестно

    chat.login(client, staff["head"])
    sales = get(client, "sales", **PERIOD).json()
    found = tiles(sales)
    assert (found["shipped_sum"], found["shipped_orders"]) == ("2700.00", 5)
    # Новые: «Новый», «Только 1С» и «Без карточки». «Старый» покупал с 2024 года.
    assert found["new_clients"] == 3
    assert found["active_base"] == 4
    rows = {row["owner"]: row for row in sales["tables"][0]["rows"]}
    mine = rows[next(name for name in rows if name)]
    assert (mine["shipped_orders"], mine["shipped_sum"], mine["new_clients"]) == (2, "1500.00", 1)
    assert (rows[""]["shipped_orders"], rows[""]["shipped_sum"]) == (3, "1200.00")

    top = get(client, "clients", **PERIOD).json()["tables"][0]["rows"]
    assert [(row["client"], row["client_id"], row["shipped_sum"]) for row in top] == [
        ("Старый", old.pk, "1700.00"),
        ("Новый", fresh.pk, "500.00"),
        ("Только 1С", still.pk, "300.00"),
        ("Без карточки", None, "200.00"),  # карточки нет — ссылки нет
    ]
    # 1 метрика — 1 число на всех экранах.
    plan = tiles(get(client, "plan", **PERIOD).json())
    assert plan["shipped_sum"] == "2700.00"
    chat.login(client, staff["boss"])
    company = tiles(get(client, "company", **PERIOD).json())
    assert {key: company[key] for key in ("shipped_sum", "new_clients", "active_base")} == {
        "shipped_sum": "2700.00", "new_clients": 3, "active_base": 4}  # fmt: skip


def test_before_the_first_order_all_history_is_1c(staff, gw):  # noqa: F811
    sold(party("Без карточки"), date(2026, 11, 9), 200)
    rows = orders.shipped_between(date(2026, 11, 1), date(2026, 11, 30))
    assert [(row["client"], row["total"], row["owner_id"]) for row in rows] == [
        ("Без карточки", Decimal(200), None)
    ]
    # Отменённый и неотгруженный заказ границу не двигают.
    lead = card("Лид")
    ordered(lead, staff["m1"], date(2026, 11, 2), 100)
    Order.objects.update(stage="cancelled")
    Order.objects.create(client=lead, owner=staff["m1"], stage="reserve", stage_at=at(START))
    assert len(orders.shipped_between(date(2026, 11, 1), date(2026, 11, 30))) == 1


def test_first_purchase_is_the_earliest_one_and_not_the_invoice_of_the_order(staff, gw):  # noqa: F811
    fresh, old, back = card("Новый"), card("Два контрагента"), card("Только возврат")
    # Накладную заказа провели раньше отгрузки: клиент новый со дня отгрузки, продажа не двоится.
    ordered(fresh, staff["m1"], START, 100, created=date(2026, 11, 8))
    sold(party("Новый", fresh), date(2026, 11, 9), 100)
    for name, day in (("а", date(2026, 3, 1)), ("б", date(2025, 3, 1)), ("в", date(2026, 5, 1))):
        sold(party(name, old), day, 50)
    sold(party("Только возврат", back), date(2026, 1, 5), -10, kind="return")
    sold(party("г"), date(2026, 11, 2), 10)
    sold(party("д"), date(2026, 11, 3), 10)
    found = orders.first_shipments()
    assert found.pop(fresh.pk) == START
    assert found.pop(old.pk) == date(2025, 3, 1)
    assert back.pk not in found
    assert sorted(found.values()) == [date(2026, 11, 2), date(2026, 11, 3)]  # 2 разных покупателя
    rows = orders.shipped_between(date(2026, 11, 1), date(2026, 11, 30))
    assert [row["total"] for row in rows] == [10, 10, 100]


def test_documents_filter_keeps_the_book_of_1c(staff, gw):  # noqa: F811
    old, pure = card("Старый"), card("С документами")
    sold(party("Старый", old), date(2026, 10, 1), 100)
    sold(party("С документами", pure), date(2026, 10, 2), 100)
    ordered(old, staff["m1"], START, 1000, docs="without")
    period = (date(2026, 10, 1), date(2026, 11, 30))
    assert [row["total"] for row in orders.shipped_between(*period, docs="without")] == [1000]
    assert [row["total"] for row in orders.shipped_between(*period, docs="with")] == [100, 100]
    # Клиент не новый и в отборе «без документов»: он уже покупал. Чужих отбору клиентов нет.
    assert orders.first_shipments(docs="without") == {old.pk: date(2026, 10, 1)}
    assert orders.first_shipments(docs="with") == {old.pk: date(2026, 10, 1),
                                                   pure.pk: date(2026, 10, 2)}  # fmt: skip


def test_documents_filter_reads_first_purchases_from_its_own_base(client, staff, gw):  # noqa: F811
    """База с продажами вторая: «все» читает её, «с документами» — официальную (круг 147)."""
    known, half = card("Клиент 2 баз"), card("Связан в 1 базе")
    for base, day in ((Base.MAIN, date(2026, 10, 2)), (Base.SECOND, date(2026, 9, 1))):
        sold(party("Клиент 2 баз", known, base), day, 100, base=base)
        sold(party("Без карточки", base=base), day, 100, base=base)
    sold(party("Связан в 1 базе", half), date(2026, 10, 3), 100)
    ordered(half, staff["m1"], START, 1000)
    # Клиент с карточкой покупал и раньше, без документов: он не новый. У покупателя без карточки
    # в 2 базах 2 номера: его первый день — по базе отбора.
    found = orders.first_shipments(docs="with")
    assert (found.pop(known.pk), found.pop(half.pk)) == (date(2026, 9, 1), date(2026, 10, 3))
    assert list(found.values()) == [date(2026, 10, 2)] and min(found) < 0
    period = {"day_from": "2026-10-01", "day_to": "2026-11-30", "docs": "with"}
    chat.login(client, staff["head"])
    data = get(client, "sales", **period).json()
    assert (tiles(data)["shipped_orders"], tiles(data)["new_clients"]) == (4, 2)


def test_goods_demand_and_forecast_start_from_1c(client, staff, gw, glaze, monkeypatch):  # noqa: F811
    today = timezone.localdate()
    other = goods("Орех", "Орехи")
    buyer = party("Без карточки")
    for week in range(1, 13):
        sold(buyer, today - timedelta(days=7 * week), 1120, glaze, quantity=14)
    sold(buyer, today - timedelta(days=200), 560, other, quantity=5)
    sold(buyer, today - timedelta(days=3), 999, None, quantity=5)  # товара нет в каталоге
    sold(buyer, today - timedelta(days=2), -1120, glaze, quantity=-14, kind="return")
    chat.login(client, staff["head"])
    rows = get(client, "purchase").json()["tables"][0]["rows"]
    assert [(row["product"], row["week_qty"], row["order_qty"]) for row in rows] == [
        ("Глазурь белая", "14.0", "74")
    ]
    forecast = tiles(get(client, "forecast").json())
    assert Decimal(forecast["forecast_error"]) < 30
    lines = orders.shipped_lines(today - timedelta(days=8), today)
    assert [(row["amount"], row["quantity"], row["list_price"]) for row in lines] == [
        (Decimal("1120.00"), Decimal(14), None)  # сумма с НДС, как в заказе CRM
    ]
    # Товар без движения: последняя продажа была в 1С. Поздняя отгрузка CRM её обновляет.
    last = orders.last_shipments(today - timedelta(days=364), today)
    assert last[other.pk] == {"product": "Орех", "group": "Орехи",
                              "last": today - timedelta(days=200)}  # fmt: skip
    # Ранняя отгрузка CRM другому клиенту позднюю продажу 1С не прячет.
    ordered(card("Ранний"), staff["m1"], today - timedelta(days=300), 100, other)
    Counterparty.objects.filter(pk=buyer.pk).update(client=card("С карточкой"))
    last = orders.last_shipments(today - timedelta(days=364), today)
    assert last[other.pk]["last"] == today - timedelta(days=200)
    ordered(card("Лид"), staff["m1"], today, 100, other)
    assert orders.last_shipments(today - timedelta(days=364), today)[other.pk]["last"] == today


def test_class_a_segment_knows_1c_buyers(staff, gw):  # noqa: F811
    big = card("Крупный")
    day = timezone.localdate() - timedelta(days=100)
    sold(party("Крупный", big), day, 900)
    sold(party("Без карточки"), day, 5000)  # без карточки в рассылку не попадает
    assert reports.grade_clients("A", 365) == set()  # 80 % суммы дал покупатель без карточки
    sold(Counterparty.objects.get(name="Крупный"), day, 90000)
    assert reports.grade_clients("A", 365) == {big.pk}


def test_messages_after_first_and_third_purchase_count_1c(staff, gw):  # noqa: F811
    now = timezone.now()
    day = timezone.localdate() - timedelta(days=5)
    old, second, fresh = card("Старый"), card("Две в 1С"), card("Новый")
    for name, who, count in (("Старый", old, 5), ("Две в 1С", second, 2)):
        buyer = party(name, who)
        for step in range(count):
            sold(buyer, day - timedelta(days=30 + step), 100)
    for who in (old, second, fresh):
        ordered(who, staff["m1"], day, 100)

    sold(party("Новый", fresh), day, 100)  # накладная этого же заказа — не прошлая покупка
    assert {row["client_id"] for row in ledger.sales_between(client_ids=[old.pk])} == {old.pk}

    def got(fact):
        since = now - timedelta(days=10)
        return [row["client_id"] for row in orders.order_facts(fact, since, now)]

    assert got("first_shipped") == [fresh.pk]  # знакомство — только новому
    assert got("third_shipped") == [second.pk]


def test_bonus_for_a_new_client_ignores_1c_buyers(staff, gw):  # noqa: F811
    old, fresh = card("Старый"), card("Новый")
    sold(party("Старый", old), date(2026, 10, 1), 100)
    sold(party("Без карточки"), date(2026, 11, 2), 7000)
    ordered(old, staff["m1"], START, 1000)
    ordered(fresh, staff["m1"], START, 500)
    source = reports._crm_source(date(2026, 11, 1), date(2026, 11, 30))
    # База бонуса — только заказы CRM.
    assert [row["amount"] for row in source["rows"]["shipped"]] == [1000, 500]
    assert source["first"][("c", old.pk)] == date(2026, 10, 1)
    assert source["first"][("c", fresh.pk)] == START
    numbers = {row["client"][1]: source["seq"][row["doc"]] for row in source["rows"]["shipped"]}
    assert numbers == {old.pk: 2, fresh.pk: 1}


def test_rhythm_with_two_bases_counts_a_plain_order_once(staff, gw):  # noqa: F811
    today = timezone.localdate()
    cafe = card("Проба")
    ordered(cafe, staff["m1"], today - timedelta(days=20), 100, docs="without")
    ordered(cafe, staff["m1"], today - timedelta(days=2), 100, docs="without")
    main = party("Проба", cafe)
    sold(main, today - timedelta(days=60), 50)

    def days():
        return [(today - row["day"]).days for row in orders.purchases(cafe.pk)]

    assert days() == [60, 20, 2]  # 1 база: заказ «без документов» в 1С не идёт
    # Вторая база ведёт все продажи: накладная заказа записана днём позже отгрузки.
    second = party("Проба", cafe, base=Base.SECOND)
    sold(second, today - timedelta(days=60), 50, base=Base.SECOND)
    sold(second, today - timedelta(days=19), 100, base=Base.SECOND)
    assert days() == [60, 19, 2]


def test_card_shows_the_class_and_the_goods_of_1c(client, staff, gw, glaze):  # noqa: F811
    today = timezone.localdate()
    nut, salt = goods("Орех", "Орехи"), goods("Соль", "Соль")
    old, small, gone, lead = card("Старый"), card("Мелкий"), card("Давно"), card("Лид")
    known = party("Старый", old)
    first = today - timedelta(days=700)
    sold(known, first, 50, salt)  # больше года назад: в «Часто берёт» не идёт
    for ago in (90, 60, 30):
        sold(known, today - timedelta(days=ago), 1000, glaze, quantity=ago)
    sold(known, today - timedelta(days=20), 10, nut, quantity=3)
    sold(known, today - timedelta(days=20), -10, nut, quantity=-3, kind="return")
    sold(party("Мелкий", small), today - timedelta(days=9), 100, salt)  # чужой товар
    sold(party("Давно", gone), today - timedelta(days=500), 100)
    ordered(old, staff["m1"], today - timedelta(days=5), 500, nut, quantity=7)
    sold(known, today - timedelta(days=5), 500, nut, quantity=7)  # накладная того же заказа
    chat.login(client, staff["head"])

    def summary(who):
        return client.get(f"/api/v1/orders/clients/{who.pk}").json()

    assert summary(old)["value"] == {"grade": "A", "sum": "3510.00", "since": str(first)}
    assert summary(small)["value"]["grade"] == "C"
    assert summary(gone)["value"] == {"grade": None, "sum": "0",
                                      "since": str(today - timedelta(days=500))}  # fmt: skip
    assert summary(lead)["value"] is None
    # Чаще берёт — выше; количество — из последней покупки.
    assert [(row["name"], row["orders"], row["quantity"]) for row in summary(old)["frequent"]] == [
        ("Глазурь белая", 3, "30.000"), ("Орех", 2, "7.000")]  # fmt: skip
    # Класс в карточке и в отчёте один и тот же.
    period = {"day_from": str(today - timedelta(days=364)), "day_to": str(today)}
    rows = get(client, "clients", **period).json()["tables"][0]["rows"]
    assert {row["client"]: row["grade"] for row in rows} == {"Старый": "A", "Мелкий": "C"}


def test_reconcile_names_1c_sales_past_crm(client, staff, gw):  # noqa: F811
    today = timezone.localdate()
    day = today - timedelta(days=40)
    cafe, alien = card("Кафе"), card("Не в CRM")
    known = party("Кафе", cafe)
    sold(known, day - timedelta(days=5), 70)  # до CRM: продажа в отчётах, не мимо
    sold(party("Не в CRM", alien), today, 80)  # клиент в CRM ещё не покупал: тоже в отчётах
    first = ordered(cafe, staff["m1"], day, 1000)
    ordered(cafe, staff["m1"], day + timedelta(days=1), 500)
    draft = ordered(cafe, staff["m1"], day, 333)
    Order.objects.filter(pk=draft.pk).update(stage="draft", shipped_at=None)
    made = sold(known, day, 990)  # накладная из CRM: сумма другая, но заказ известен
    WriteTask.objects.create(
        order_id=first.pk, base="main", status="done", onec_ref=made.onec_ref, payload={}
    )
    sold(known, day + timedelta(days=2), 500)  # провела бухгалтерия: тот же клиент и сумма
    apart = sold(known, day + timedelta(days=9), 500)  # второй раз ту же сумму заказ не закрывает
    draft_like = sold(known, day + timedelta(days=9), 333)  # черновик — не заказ
    ordered(card("Чужой"), staff["m1"], day, 333)  # заказ другого клиента на ту же сумму
    alone = party("Без карточки")
    lone = sold(alone, day + timedelta(days=3), 1000)  # заказ на 1000 уже занят накладной из CRM
    ordered(cafe, staff["m1"], today, 640)
    sold(alone, today, 640)  # без карточки: заказ нашёлся по сумме
    chat.login(client, staff["head"])
    data = get(client, "reconcile").json()
    assert tiles(data)["sales_apart"] == 3
    table = next(part for part in data["tables"] if part["key"] == "reconcile_apart")
    assert [(row["client_name"], row["number"], row["onec_sum"]) for row in table["rows"]] == [
        ("Кафе", draft_like.number, "333.00"),  # свежие сверху
        ("Кафе", apart.number, "500.00"),
        ("Без карточки", lone.number, "1000.00"),
    ]
