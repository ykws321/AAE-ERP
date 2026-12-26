"""Цена 1С не в тенге (D-353, T62, круг 126). CRM считает в тенге: заказ, счёт 1С, сайт, техкарта и
рассылка брали число без валюты, и 23 доллара стали бы 23 тенге. В прайс-лист такая цена идёт со
своим знаком."""

from datetime import date
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.agent import service as agent
from apps.catalog import service as catalog
from apps.catalog.models import Price, PriceType, Product
from apps.orders import render
from apps.orders import service as orders
from apps.orders.models import Line, Order
from apps.pricelists import service as pricelists
from apps.website import service as website
from apps.website.models import Site

from .conftest import do_login, post_json
from .test_orders import cafe, kinds, people, shop, terms  # noqa: F401
from .test_printing import pages
from .test_tech_cards import economics, make_card

API = "/api/v1/orders"


@pytest.fixture
def dollars(kinds, shop):  # noqa: F811
    """Тип цен в долларах: у глазури 23 $."""
    kind = PriceType.objects.create(onec_ref="pt-usd", name="Импорт", currency="USD", use="sale")
    Price.objects.create(product=shop["glaze"], price_type=kind, value=Decimal("23"),
                         currency="USD", period=date(2026, 12, 1))  # fmt: skip
    return kind


def loaded(product):
    return catalog.order_products([product.pk])[product.pk]


def test_currency_is_known_by_the_code_of_1c(db):
    """Валюту в 1С назвали «тенге» и «Доллар США»: код классификатора у них прежний."""
    rows = {
        catalog.CURRENCIES: [
            {"Ref_Key": "t", "Code": "398", "Description": "тенге"},
            {"Ref_Key": "d", "Code": "840", "Description": "Доллар США"},
            {"Ref_Key": "u", "Code": "860", "Description": "UZS"},
        ],
        catalog.PRICE_TYPES: [
            {"Ref_Key": key, "Description": key, "ВалютаЦены_Key": key} for key in ("t", "d", "u")
        ],
        catalog.PRODUCTS: [{"Ref_Key": "p", "Description": "Какао 1 кг", "Code": "1"}],
        catalog.PRICES: [
            {"Номенклатура_Key": "p", "ТипЦен_Key": "t", "Валюта_Key": "d", "Цена": 23,
             "Period": "2026-12-01T00:00:00"},
        ],
    }  # fmt: skip
    catalog.rebuild(lambda name, base="main": rows.get(name, []) if base == "main" else [])
    known = dict(PriceType.objects.values_list("onec_ref", "currency"))
    assert known == {"t": "KZT", "d": "USD", "u": "UZS"}
    # У типа тенге, а у самой цены доллары: это цена в долларах.
    price = Price.objects.get()
    assert price.currency == "USD"
    assert catalog.price_of(loaded(Product.objects.get()), price.price_type_id) == (None, None)


def test_price_is_taken_only_in_tenge(shop, kinds, dollars):  # noqa: F811
    glaze = loaded(shop["glaze"])
    assert catalog.price_of(glaze, kinds["opt"].pk)[0] == Decimal("1000")
    assert catalog.price_of(glaze, dollars.pk) == (None, None)
    Price.objects.filter(price_type=kinds["opt"]).update(currency="")
    assert catalog.price_of(loaded(shop["glaze"]), kinds["opt"].pk)[0] == Decimal("1000")
    # Валюты нет ни у цены, ни у типа: 1С её не указала, считаем в тенге.
    PriceType.objects.filter(pk=kinds["opt"].pk).update(currency="")
    assert catalog.price_of(loaded(shop["glaze"]), kinds["opt"].pk)[0] == Decimal("1000")
    assert catalog.get_price_type(kinds["opt"].pk) is not None
    assert catalog.get_price_type(dollars.pk) is None
    assert [kind.name for kind in catalog.price_types()] == ["Опт", "Розница"]
    assert catalog.foreign_types() == [{"id": dollars.pk, "name": "Импорт", "currency": "USD"}]


def test_order_and_terms_refuse_a_foreign_type_and_say_why(client, people, cafe, shop, dollars):  # noqa: F811
    do_login(client, people["head"].email)
    setup = client.get(f"{API}/setup").json()
    assert dollars.pk not in {row["id"] for row in setup["price_types"]}
    assert setup["foreign_types"] == [{"id": dollars.pk, "name": "Импорт", "currency": "USD"}]
    answer = post_json(client, f"{API}/clients/{cafe.pk}/terms", {"price_type_id": dollars.pk})
    assert (answer.status_code, answer.json()) == (422, {"error": "bad_price_type"})
    # Условия записали раньше, чем в 1С сменили валюту: строка без цены, а не 23 тенге.
    terms(cafe, dollars)
    order, _ = orders.create(people["head"], cafe.pk)
    body = {"lines": [{"product_id": shop["glaze"].pk, "quantity": "2"}]}
    assert post_json(client, f"{API}/{order.pk}", body).status_code == 200
    line = Line.objects.get(order=order)
    assert (line.price, line.order.total) == (None, Decimal(0))
    assert orders.price_types_of([cafe.pk]) == {}


def test_site_card_and_agent_do_not_offer_a_foreign_type(shop, kinds, dollars, people):  # noqa: F811
    names = [{"id": dollars.pk, "name": "Импорт", "currency": "USD"}]
    site = Site.objects.get_or_create(pk=1)[0]
    site.price_type_id = dollars.pk
    assert website._price_per_kg(loaded(shop["glaze"]), site) == (None, None)
    for setup in (website.state(people["director"]), agent.policy_view()):
        assert dollars.pk not in {row["id"] for row in setup["price_types"]}
        assert setup["foreign_types"] == names
    found = economics(make_card({**shop, "filling": shop["salt"]}, price_type_id=dollars.pk))
    assert found["price_type"] == "Опт"


def test_price_list_keeps_the_foreign_type_with_its_sign(shop, kinds, dollars, people):  # noqa: F811
    setup = pricelists.setup(people["head"])
    assert dollars.pk in {row["id"] for row in setup["price_types"]}
    spec = {**pricelists.DEFAULT_SPEC, "price_types": [dollars.pk, kinds["opt"].pk]}
    # Цену типа «Опт» в 1С поставили в рублях: без знака рублей в столбце тенге её нет.
    Price.objects.filter(product=shop["salt"], price_type=kinds["opt"]).update(currency="RUB")
    doc = pricelists.build({**spec, "hide_empty": False})
    prices = {row["name"]: row["prices"] for row in doc["items"]}
    assert prices["Проба глазурь (13кг)"] == [Decimal("23"), Decimal("1000")]
    assert prices["Проба соль"] == [None, None]
    assert [kind["currency"] for kind in doc["price_types"]] == ["USD", "KZT"]
    # Валюту не указали у цены или у типа: это тенге, цена в прайсе остаётся.
    for price, kind in (("", "KZT"), ("KZT", "")):
        Price.objects.filter(price_type=kinds["opt"]).update(currency=price)
        PriceType.objects.filter(pk=kinds["opt"].pk).update(currency=kind)
        doc = pricelists.build({**spec, "hide_empty": False})
        prices = {row["name"]: row["prices"] for row in doc["items"]}
        assert prices["Проба глазурь (13кг)"] == [Decimal("23"), Decimal("1000")]


def test_price_list_with_a_foreign_type_is_accepted(client, shop, dollars, people):  # noqa: F811
    do_login(client, people["head"].email)
    body = {**pricelists.DEFAULT_SPEC, "price_types": [dollars.pk]}
    answer = post_json(client, "/api/v1/prices/preview", body)
    assert answer.status_code == 200, answer.content


def test_sums_without_a_price_type_are_printed_in_tenge(client, people, cafe, shop, kinds):  # noqa: F811
    """Менеджер ставит свою цену, типа цен у заказа нет: копия заказа печатала «117 000» без «₸»
    (T62, круг 129). У типа цен без валюты в 1С то же самое выходило в прайсе."""
    order = Order.objects.create(client=cafe, owner=people["manager"], total=Decimal("117000"),
                                 stage_at=timezone.now())  # fmt: skip
    Line.objects.create(order=order, product=shop["glaze"], position=1, name="Глазурь",
                        quantity=30, price=Decimal("3900"), amount=Decimal("117000"))  # fmt: skip
    assert order.price_type is None
    text = pages(render.order_pdf(orders._paper(order)))[0]
    assert text.count("₸") == 3 and "117\xa0000\xa0₸" in text.replace(" ", "\xa0")
    assert orders.view(people["manager"], order)["currency"] == "KZT"

    rows = {catalog.PRICE_TYPES: [{"Ref_Key": "pt-none", "Description": "Без валюты"}]}
    catalog.rebuild(lambda name, base="main": rows.get(name, []) if base == "main" else [])
    assert PriceType.objects.get(onec_ref="pt-none").currency == "KZT"
