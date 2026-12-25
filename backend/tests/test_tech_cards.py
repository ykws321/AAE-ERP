"""Экономика клиента (S61, D-107): техкарта изделия, себестоимость по ценам 1С, закуп у нас."""

from datetime import date
from decimal import Decimal

import pytest

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.catalog import service as catalog
from apps.catalog.models import Product
from apps.clients.models import Client
from apps.pricelists import service
from apps.pricelists.models import Industry, TechCard
from config.errors import ApiProblem

from . import test_channels as chat
from .conftest import post_json
from .test_prices import item, kinds, shop  # noqa: F401

API = "/api/v1/prices/cards"
D = Decimal


def make_card(shop, **values):  # noqa: F811
    data = {"name": "Проба торт", "sale_price": D("1500"), "units_per_day": D("10"),
            "other_share": D("20"), "extra_cost": D("50"),
            "lines": [{"product_id": shop["glaze"].pk, "qty": "0.5"},
                      {"product_id": shop["filling"].pk, "qty": "0.3"}]}  # fmt: skip
    data.update(values)
    return TechCard.objects.create(**data)


def economics(card):
    products = service.catalog.order_products(line["product_id"] for line in card.lines)
    return service.card_economics(card, products, service._card_type(card))


def test_card_economics_with_a_missing_price(shop, kinds):  # noqa: F811
    # Тип цен не выбран: первый активный по названию — «Опт». У начинки нет цены «Опт».
    found = economics(make_card(shop))
    assert found["price_type"] == "Опт"
    glaze, filling = found["lines"]
    assert (glaze["price"], glaze["cost"], glaze["month_qty"], glaze["month_sum"]) == (
        D("900"), D("450.00"), D("152.000"), D("136800.00"))  # fmt: skip
    assert (filling["price"], filling["cost"], filling["month_sum"]) == (None, None, None)
    assert found["missing"] == 1
    # Себестоимость 50 + 450, прочие 20 % от 1500, маржа 1500 − 500 − 300.
    assert (found["unit_cost"], found["unit_other"], found["unit_margin"],
            found["margin_share"]) == (D("500.00"), D("300.00"), D("700.00"),
                                       D("46.7"))  # fmt: skip
    # Месяц: 10 в день × 30,4 = 304 изделия.
    assert (found["month_units"], found["month_revenue"], found["month_profit"],
            found["month_ours"]) == (D("304.000"), D("456000.00"), D("212800.00"),
                                     D("136800.00"))  # fmt: skip


def test_card_economics_with_a_chosen_and_a_switched_off_type(shop, kinds):  # noqa: F811
    found = economics(make_card(shop, price_type_id=kinds["retail"].pk))
    assert found["price_type"] == "Розница"
    glaze, filling = found["lines"]
    assert (glaze["cost"], filling["cost"], found["missing"]) == (D("500.00"), D("100.00"), 0)
    assert (found["unit_cost"], found["unit_margin"]) == (D("650.00"), D("550.00"))
    assert found["month_ours"] == D("152000.00") + D("30399.70")
    # Тип цен выключен в 1С: расчёт идёт по первому активному типу.
    off = economics(make_card(shop, price_type_id=kinds["old"].pk))
    assert off["price_type"] == "Опт"
    # Маржа ниже нуля: изделие убыточно, доля тоже ниже нуля.
    loss = economics(make_card(shop, sale_price=D("400"), other_share=D("0")))
    assert (loss["unit_margin"], loss["margin_share"]) == (D("-100.00"), D("-25.0"))


@pytest.mark.parametrize(
    ("name", "size", "pack", "found"),
    [
        ("Сливки 500гр*24шт", "500", "г", (1, "шт")),  # цена за пачку или за коробку — не понять
        ("Пудра 6х1кг", "1", "кг", (1, "шт")),
        ("Пудра 6 x 1 кг", "1", "кг", (1, "шт")),
        ("Пудра 1кг (коробка 6шт)", "1", "кг", (1, "шт")),
        ("Сливки 500гр*24", "500", "г", (1, "шт")),
        ("Мука 10кг хлебная", "10", "кг", (10, "кг")),  # «х» после веса — слово, а не «умножить»
        ("Сахар экстра 25кг", "25", "кг", (25, "кг")),
        ("Пудра Х5 10кг", "10", "кг", (10, "кг")),
    ],
)
def test_price_of_a_box_with_several_packs_is_not_divided(name, size, pack, found):
    row = Product(name=name, unit="шт", pack_size=D(size), pack_unit=pack)
    assert catalog.measure(row) == found


def test_bag_price_is_divided_by_the_pack(kinds):  # noqa: F811
    opt = kinds["opt"]
    day = date(2026, 11, 20)
    bag = item("Проба мука (25кг)", "Проба Бакалея", "P-21", {opt: ("12500", day)}, unit="шт",
               pack_size=D("25"), pack_unit="кг")  # fmt: skip
    kilo = item("Проба сахар (25кг)", "Проба Бакалея", "P-22", {opt: ("400", day)}, unit="кг.",
                pack_size=D("25"), pack_unit="кг")  # fmt: skip
    piece = item("Проба коробка торта", "Проба Упаковка", "P-23", {opt: ("120", day)},
                 unit="шт")  # fmt: skip
    plain = item("Проба ваниль (1кг)", "Проба Специи", "P-24", {opt: ("3000", day)},
                 pack_size=D("1"), pack_unit="кг")  # fmt: skip
    cups = item("Проба стаканы (100шт)", "Проба Упаковка", "P-25", unit="шт",
                pack_size=D("100"), pack_unit="шт")  # fmt: skip
    jar = item("Проба ароматизатор (70г)", "Проба Специи", "P-26", unit="шт",
               pack_size=D("70"), pack_unit="г")  # fmt: skip
    assert [catalog.measure(row) for row in (bag, kilo, piece, plain, cups, jar)] == [
        (D("25"), "кг"), (D(1), "кг."), (D(1), "шт"), (D(1), ""), (D(1), "шт"),
        (D("70"), "г")]  # fmt: skip
    card = TechCard.objects.create(
        name="Проба хлеб", sale_price=D("300"), units_per_day=D("100"),
        lines=[{"product_id": bag.pk, "qty": "0.4"}, {"product_id": kilo.pk, "qty": "0.02"},
               {"product_id": piece.pk, "qty": "1"}])  # fmt: skip
    found = economics(card)
    # Мешок 12 500 за 25 кг = 500 за кг; 0,4 кг на буханку = 200. Сахар 400 за кг × 0,02 = 8.
    assert [(row["unit"], row["price"], row["cost"]) for row in found["lines"]] == [
        ("кг", D("500.00"), D("200.00")), ("кг.", D("400.00"), D("8.00")),
        ("шт", D("120.00"), D("120.00"))]  # fmt: skip
    assert found["lines"][0]["month_sum"] == D("608000.00")  # 0,4 × 500 × 3040 буханок


def test_card_stops_counting_when_the_measure_changed(shop, kinds):  # noqa: F811
    """Расход 0,02 введён в «шт», затем фасовка стала известна: себестоимость молча считалась
    как за 0,02 кг — в 25 раз меньше (круг 86)."""
    price = {kinds["opt"]: ("12500", date(2026, 11, 28))}
    bag = item("Проба мука", "Проба Бакалея", "P-31", price, unit="шт")
    raw = {"product_id": bag.pk, "qty": "0.02"}
    lines = service.clean_card(good(shop, lines=[raw]))["lines"]
    assert lines == [{"product_id": bag.pk, "qty": "0.02", "unit": "шт"}]
    card = make_card(shop, lines=lines)
    row = economics(card)["lines"][0]
    assert (row["cost"], row["unit"], row["unit_now"]) == (D("250.00"), "шт", None)
    Product.objects.filter(pk=bag.pk).update(pack_size=D("25"), pack_unit="кг")
    found = economics(card)
    row = found["lines"][0]
    assert (row["cost"], row["price"], row["unit"], row["unit_now"]) == (None, None, "шт", "кг")
    assert found["missing"] == 1
    # Окно открыто с прежней мерой: число остаётся в ней. Ввели заново — считаем за кг.
    assert service.clean_card(good(shop, lines=[{**raw, "unit": "шт"}]))["lines"] == lines
    card.lines = service.clean_card(good(shop, lines=[{**raw, "qty": "0.5"}]))["lines"]
    row = economics(card)["lines"][0]
    assert (row["cost"], row["unit"], row["unit_now"]) == (D("250.00"), "кг", None)
    # Карта, записанная до круга 86, меры не знает: считается по нынешней.
    card.lines = [{"product_id": bag.pk, "qty": "0.5"}]
    assert economics(card)["lines"][0]["cost"] == D("250.00")


def good(shop, **values):  # noqa: F811
    data = {"name": "  Проба   торт ", "sale_price": "1 500,5", "units_per_day": "10",
            "other_share": "20", "extra_cost": "",
            "lines": [{"product_id": shop["glaze"].pk, "qty": "0,5"}]}  # fmt: skip
    data.update(values)
    return data


def problem(data):
    with pytest.raises(ApiProblem) as caught:
        service.clean_card(data)
    return caught.value.code


def test_clean_card_reads_numbers_and_refuses_bad_input(shop, kinds):  # noqa: F811
    clean = service.clean_card(good(shop))
    assert (clean["name"], clean["sale_price"], clean["extra_cost"], clean["lines"]) == (
        "Проба торт", D("1500.50"), D("0.00"),
        [{"product_id": shop["glaze"].pk, "qty": "0.5", "unit": ""}])  # fmt: skip
    glaze, copy = shop["glaze"].pk, shop["copy"].pk
    bakery = Industry.objects.create(name="Проба пекарни", archived_at="2026-01-01T00:00:00Z")
    cases = {
        "card_name_required": good(shop, name="   "),
        "too_long": good(shop, name="т" * 121),
        "bad_card_number": good(shop, sale_price="abc"),
        "card_lines_required": good(shop, lines=[]),
        "too_many_card_lines": good(shop, lines=[{"product_id": glaze, "qty": "1"}] * 31),
        "card_line_twice": good(
            shop, lines=[{"product_id": glaze, "qty": "1"}, {"product_id": glaze, "qty": "2"}]
        ),  # fmt: skip
        "product_not_found": good(shop, lines=[{"product_id": copy, "qty": "1"}]),
        "price_type_not_found": good(shop, price_type_id=kinds["old"].pk),
        "industry_not_found": good(shop, industry_id=bakery.pk),
    }
    for code, data in cases.items():
        assert problem(data) == code, code
    for field, value in [("sale_price", "0"), ("sale_price", "0.001"), ("units_per_day", "-1"),
                         ("other_share", "100.01"), ("extra_cost", "NaN"),
                         ("sale_price", "100000000.01"), ("sale_price", "12.500"),
                         ("extra_cost", "12.500")]:  # fmt: skip
        assert problem(good(shop, **{field: value})) == "bad_card_number", (field, value)
    # 3 знака нельзя только сумме: выпуск в день и доля — дробные числа (T62, круг 110).
    assert service.clean_card(good(shop, units_per_day="0.333"))["units_per_day"] == D("0.33")
    assert problem(good(shop, lines=[{"product_id": glaze, "qty": "0.0000004"}])) == (
        "bad_card_number")  # fmt: skip
    assert problem(good(shop, lines=[{"product_id": True, "qty": "1"}])) == "bad_card_number"
    assert problem(good(shop, industry_id=True)) == "industry_not_found"
    assert problem(good(shop, industry_id="1")) == "industry_not_found"
    assert service.clean_card(good(shop, other_share="100"))["other_share"] == D("100.00")


def test_cards_api_rights_segment_and_journal(client, shop, make_user):  # noqa: F811
    Industry.objects.all().delete()  # стартовые индустрии миграции: слова свои
    bakery = Industry.objects.create(name="Проба пекарни", keywords="пекар")
    for name, activity in [("Проба пекарня 1", "Пекарня"), ("Проба пекарня 2", "пекарня"),
                           ("Проба сервис", "автосервис")]:  # fmt: skip
        Client.objects.create(name=name, name_key=name.lower(), activity=activity)
    manager = make_user(email="mgr@example.kz", role=Role.MANAGER)
    marketer = make_user(email="mark@example.kz", role=Role.MARKETER)
    chat.login(client, manager)
    # Поиск товара отдаёт единицу расхода: у мешка 25 кг расход пишут в кг.
    item("Проба мука высший сорт (25кг)", "Проба Бакалея", "P-9", unit="шт",
         pack_size=D("25"), pack_unit="кг")  # fmt: skip
    assert client.get("/api/v1/prices/products", {"q": "мука"}).json() == [
        {"id": Product.objects.get(code="P-9").pk, "code": "P-9",
         "name": "Проба мука высший сорт (25кг)", "group": "Проба Бакалея",
         "measure": "кг"}]  # fmt: skip
    doc = client.get(API).json()
    assert (doc["items"], doc["can_edit"]) == ([], False)
    body = good(shop, industry_id=bakery.pk)
    assert post_json(client, API, body).status_code == 403
    chat.login(client, marketer)
    doc = post_json(client, API, body).json()
    assert doc["can_edit"] is True
    [row] = doc["items"]
    # Глазурь «Опт» 900 × 0,5 × 304 изделия = 136 800 в месяц у 1 клиента; в сегменте 2 клиента.
    assert (row["name"], row["industry"], row["clients"], row["month_ours"],
            row["segment_month"]) == ("Проба торт", "Проба пекарни", 2, "136800.00",
                                      "273600.00")  # fmt: skip
    card_id = row["id"]
    doc = post_json(client, f"{API}/{card_id}", {**body, "units_per_day": "20"}).json()
    assert doc["items"][0]["month_units"] == "608.000"
    # Индустрия в архиве: техкарта остаётся, но без сегмента.
    bakery.archived_at = "2026-01-01T00:00:00Z"
    bakery.save()
    [row] = client.get(API).json()["items"]
    assert (row["industry_id"], row["industry"], row["clients"], row["segment_month"]) == (
        None, "", 0, "0.00")  # fmt: skip
    assert post_json(client, f"{API}/{card_id}/archive", {}).json()["items"] == []
    assert post_json(client, f"{API}/{card_id}/archive", {}).status_code == 404
    assert post_json(client, f"{API}/{card_id}", body).status_code == 404
    actions = list(AuditLog.objects.filter(action__startswith="prices.card").order_by("pk")
                   .values_list("action", flat=True))  # fmt: skip
    assert actions == ["prices.card_created", "prices.card_changed", "prices.card_archived"]
    store = make_user(email="store@example.kz", role=Role.STOREKEEPER)
    chat.login(client, store)
    assert client.get(API).status_code == 403


def test_a_product_off_sale_keeps_its_name_in_the_card(shop, kinds):  # noqa: F811
    """T62: строка снятого с продажи товара показывала «№ 4459» вместо имени."""
    make_card(shop)
    Product.objects.filter(pk=shop["filling"].pk).update(is_active=False)
    [card] = service.cards()
    # Строка помечена: карту с таким товаром сервер не сохраняет (круг 60).
    assert [(line["name"], line["price"] is None, line["gone"]) for line in card["lines"]] == [
        (shop["glaze"].name, False, False),
        (shop["filling"].name, True, True),
    ]


# ---------- Рецепт: на сколько изделий и с какой точностью (T62, круг 116) ----------


def test_grams_of_spice_are_not_rounded(shop, kinds):  # noqa: F811
    """1,4 г на булочку становились 1 г, а 0,4 г CRM не принимала: «расход больше нуля»."""
    glaze, filling = shop["glaze"].pk, shop["filling"].pk
    clean = service.clean_card(
        good(
            shop,
            lines=[
                {"product_id": glaze, "qty": "0,0014"},
                {"product_id": filling, "qty": "0.0004"},
            ],
        )
    )
    assert [line["qty"] for line in clean["lines"]] == ["0.0014", "0.0004"]
    found = economics(make_card(shop, lines=clean["lines"], price_type_id=kinds["retail"].pk))
    row = found["lines"][0]
    # Глазурь 1000 ₸ за кг × 0,0014 = 1,40 ₸; за месяц 0,0014 × 304 = 0,426 кг.
    assert (row["unit_qty"], row["cost"], row["month_qty"]) == (
        D("0.001400"), D("1.40"), D("0.426"))  # fmt: skip


def test_recipe_for_a_batch_gives_the_same_item(shop, kinds):  # noqa: F811
    retail = kinds["retail"].pk
    single = economics(make_card(shop, price_type_id=retail))
    batch = economics(make_card(
        shop, price_type_id=retail, batch=40, extra_cost=D("2000"),
        lines=[{"product_id": shop["glaze"].pk, "qty": "20"},
               {"product_id": shop["filling"].pk, "qty": "12"}]))  # fmt: skip
    for name in ("unit_cost", "unit_margin", "margin_share", "month_profit", "month_ours"):
        assert batch[name] == single[name], name
    assert (batch["unit_extra"], single["unit_extra"]) == (D("50.00"), D("50.00"))
    row = batch["lines"][0]
    assert (row["qty"], row["unit_qty"], row["cost"]) == (D("20"), D("0.500000"), D("500.00"))
    assert row["month_qty"] == single["lines"][0]["month_qty"] == D("152.000")


def test_size_of_the_recipe_is_a_whole_number(client, shop, make_user):  # noqa: F811
    for bad in (0, -1, 100_001, True, "10", 1.5, None):
        assert problem(good(shop, batch=bad)) == "bad_card_number", bad
    assert service.clean_card(good(shop))["batch"] == 1
    assert service.clean_card(good(shop, batch=100_000))["batch"] == 100_000
    # Круглый расход пишем цифрами: «2E+1» поле окна не прочитает.
    [line] = service.clean_card(good(shop, lines=[{"product_id": shop["glaze"].pk, "qty": "20"}]))[
        "lines"
    ]
    assert line["qty"] == "20"
    chat.login(client, make_user(email="mark@example.kz", role=Role.MARKETER))
    [row] = post_json(client, API, good(shop, batch=50)).json()["items"]
    assert (row["batch"], row["extra_cost"], row["unit_extra"]) == (50, "0.00", "0.00")
    assert (row["lines"][0]["qty"], row["lines"][0]["unit_qty"]) == ("0.5", "0.010000")
