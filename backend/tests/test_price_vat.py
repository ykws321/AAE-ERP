"""Цена 1С без НДС (D-354, T62, круг 127). Тип цен «Плановая» 1С хранит без НДС, остальные — с НДС.
Отметку коннектор читал, а CRM о ней молчала: цену без НДС ставили в заказ и прайс как полную."""

import io

import pytest
from openpyxl import load_workbook

from apps.accounts.models import Role
from apps.agent import service as agent
from apps.campaigns import service as campaigns
from apps.catalog import service as catalog
from apps.catalog.models import PriceType
from apps.orders import service as orders
from apps.pricelists import service as pricelists
from apps.website import service as website
from config.errors import ApiProblem

from .conftest import do_login, post_json
from .test_orders import cafe, kinds, new_order, people, shop, terms  # noqa: F401
from .test_tech_cards import make_card

NAME = "Опт (без\u00a0НДС)"


@pytest.fixture
def bare(kinds):  # noqa: F811
    """«Опт» хранит цены без НДС, «Розница» — с НДС."""
    PriceType.objects.filter(pk=kinds["opt"].pk).update(with_vat=False)
    return PriceType.objects.get(pk=kinds["opt"].pk)


def test_mark_comes_from_1c_and_follows_it(db):
    def read(**marks):
        rows = [{"Ref_Key": key, "Description": key, **mark} for key, mark in marks.items()]
        catalog.rebuild(lambda name, base="main": rows if name == catalog.PRICE_TYPES else [])
        return dict(PriceType.objects.values_list("name", "with_vat"))

    no, yes = {"ЦенаВключаетНДС": False}, {"ЦенаВключаетНДС": True}
    # Отметки в записи нет — о НДС молчим, как раньше.
    assert read(a=no, b=yes, c={}) == {"a": False, "b": True, "c": True}
    assert read(a=yes, b=no, c={}) == {"a": True, "b": False, "c": True}


def test_label_says_it_once():
    assert PriceType(name="Опт", with_vat=False).label == NAME
    assert PriceType(name="Опт").label == "Опт"
    for name in ("Опт без НДС", "ОПТ БЕЗ НДС"):  # 1С уже сказала это в названии
        assert PriceType(name=name, with_vat=False).label == name


def test_every_choice_of_a_type_says_it(client, bare, people, cafe, shop):  # noqa: F811
    terms(cafe, bare)
    do_login(client, people["head"].email)
    setup = client.get("/api/v1/orders/setup").json()
    assert [row["name"] for row in setup["price_types"]] == [NAME, "Розница"]
    seen = client.get(f"/api/v1/orders/clients/{cafe.pk}").json()
    assert seen["terms"]["price_type"] == NAME
    assert new_order(client, cafe)["price_type"] == NAME  # тип цен клиента в его заказе
    assert orders.price_types_of([cafe.pk]) == {cafe.pk: {"id": bare.pk, "name": NAME}}
    card = make_card({"glaze": shop["glaze"], "filling": shop["salt"]}, price_type_id=bare.pk)
    products = catalog.order_products([shop["glaze"].pk, shop["salt"].pk])
    assert pricelists.card_economics(card, products, bare)["price_type"] == NAME
    listed = client.get("/api/v1/products").json()
    assert listed["price_types"] == [NAME, "Розница"]
    # Имя у цены и у столбца одно: по нему экран находит цену.
    assert {price["type"] for row in listed["items"] for price in row["prices"]} == {
        NAME, "Розница"}  # fmt: skip
    assert {price["with_vat"] for row in listed["items"] for price in row["prices"]
            if price["type"] == NAME} == {False}  # fmt: skip
    assert NAME in {row["name"] for row in pricelists.setup(people["head"])["price_types"]}
    # Агенту и сайту такой тип не дают, и экран говорит почему.
    for choice in (agent.policy_view(), website.state(people["director"])):
        assert [row["name"] for row in choice["price_types"]] == ["Розница"]
        assert choice["bare_types"] == ["Опт"]


def test_client_reads_it_in_every_price(client, bare, people, cafe, shop, monkeypatch):  # noqa: F811
    terms(cafe, bare)
    spec = {**pricelists.DEFAULT_SPEC, "price_types": [bare.pk], "hide_empty": False}
    doc, data, _ = pricelists.make_file(people["head"], spec=spec, title="Проба", fmt="xlsx")
    assert [kind["name"] for kind in doc["price_types"]] == [NAME]
    cells = [cell for row in load_workbook(io.BytesIO(data)).active.values for cell in row]
    assert NAME in cells  # заголовок столбца в файле, который читает клиент
    # Личный прайс в рассылке.
    assert orders.personal_prices(cafe.pk)["with_vat"] is False
    PriceType.objects.filter(pk=bare.pk).update(with_vat=True)
    assert orders.personal_prices(cafe.pk)["with_vat"] is True
    prices = {"mine": [{"name": "Глазурь", "price": 1000}], "recommended": [], "with_vat": False}
    monkeypatch.setattr(campaigns.orders, "personal_prices", lambda client_id: prices)
    assert campaigns._price_text(cafe.pk).endswith("Цены без НДС.")
    prices["with_vat"] = True
    assert "НДС" not in campaigns._price_text(cafe.pk)


def test_site_and_agent_refuse_a_type_without_vat(client, bare, make_user):
    """Списка мало: старая вкладка прислала бы тип, каким он был до смены отметки в 1С."""
    owner = make_user(email="own@example.kz", role=Role.PLATFORM_OWNER)
    do_login(client, owner.email)
    with pytest.raises(ApiProblem) as problem:
        website.set_settings(owner, {"url": "", "price_type_id": bare.pk})
    assert problem.value.code == "price_type_not_found"
    answer = post_json(client, "/api/v1/agent/hours", {"price_type_id": bare.pk})
    assert (answer.status_code, answer.json()["error"]) == (422, "bad_price_type")
    other = PriceType.objects.get(name="Розница")
    answer = post_json(client, "/api/v1/agent/hours", {"price_type_id": other.pk})
    assert (answer.status_code, answer.json()["price_type_id"]) == (200, other.pk)


def test_site_drops_a_price_that_lost_its_vat(shop, kinds):  # noqa: F811
    """1С сняла отметку у выбранного типа: на сайт не уходит цена, которая выглядит полной."""
    site = website.get_site()
    site.price_type_id = kinds["opt"].pk
    glaze = catalog.order_products([shop["glaze"].pk])[shop["glaze"].pk]
    assert website._price_per_kg(glaze, site)[1] == 1000
    PriceType.objects.filter(pk=kinds["opt"].pk).update(with_vat=False)
    glaze = catalog.order_products([shop["glaze"].pk])[shop["glaze"].pk]
    assert website._price_per_kg(glaze, site) == (None, None)
    # Заказ цену видит: менеджер читает оговорку в названии типа.
    assert catalog.price_of(glaze, kinds["opt"].pk)[0] == 1000
