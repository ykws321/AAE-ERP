"""Закупочная цена 1С (T93, D-336): клиенту и агенту её нет, сотруднику — только с правом."""

from datetime import date
from decimal import Decimal
from importlib import import_module

import pytest
from django.apps import apps as registry

from apps.accounts.models import Role, RoleGrant
from apps.audit.models import AuditLog
from apps.catalog import service as catalog
from apps.catalog.models import PriceRow, PriceSheet, PriceType
from apps.clients.models import Client
from apps.orders.models import Terms
from apps.website.models import Site

from .conftest import do_login, post_json
from .test_onec import KZT
from .test_prices import item, spec

API = "/api/v1"
SECRET = Decimal("7777.77")
SPLIT = Decimal("1000")


@pytest.fixture
def goods(db):
    make = PriceType.objects.create
    cost = make(onec_ref="c", name="Приходная", currency="KZT", use="cost")
    # «Не задано»: владелец ещё не выбрал назначение. Закрыт так же, как закупочный.
    unset = make(onec_ref="u", name="Плановая", currency="KZT")
    sale = make(onec_ref="s", name="Оптовая", currency="KZT", use="sale")
    day = date(2026, 12, 1)
    both = item("Проба халва", "Проба", "C-1",
                {cost: (SECRET, day), unset: (SECRET, day), sale: (SPLIT, day)})  # fmt: skip
    only = item("Проба халва весовая", "Проба", "C-2", {cost: (SECRET, day)})
    return {"cost": cost, "unset": unset, "sale": sale, "both": both, "only": only}


@pytest.fixture
def login(client, make_user):
    def enter(role):
        user = make_user(email=f"{role}@example.kz", role=role)
        client.logout()
        do_login(client, user.email)
        return user

    return enter


def products(client):
    page = client.get(f"{API}/products?q=халва").json()
    prices = {row["type"] for product in page["items"] for row in product["prices"]}
    return page["price_types"], page["cost_types"], prices


@pytest.mark.parametrize(
    "role", [Role.MANAGER, Role.TEAM_LEAD, Role.TECHNOLOGIST, Role.CATALOG_KEEPER]
)
def test_a_role_without_the_right_never_gets_the_cost(client, login, goods, role):
    """Ни 1 ответ сервера не несёт ни название закупочного типа, ни цену."""
    login(role)
    assert products(client) == (["Оптовая"], [], {"Оптовая"})
    sheet = PriceSheet.objects.create(file_name="прайс.xlsx")
    PriceRow.objects.create(sheet=sheet, position=1, name="Проба халва", name_key="проба халва",
                            product=goods["both"], status="linked")  # fmt: skip
    kind = goods["cost"].pk
    opened = 0
    for path in ("/products?q=халва", "/products/price-check", "/products/groups",
                 "/products/pick?q=халва", "/orders/setup",
                 f"/orders/products?q=халва&price_type_id={kind}", "/prices/setup",
                 "/prices/cards", "/prices/products?q=халва"):  # fmt: skip
        answer = client.get(f"{API}{path}")
        assert answer.status_code in (200, 403), (path, answer.content)
        opened += answer.status_code == 200
        text = answer.content.decode()
        assert not [word for word in ("7777", "Приходная", "Плановая") if word in text], path
    assert opened >= 5


@pytest.mark.parametrize("role", [Role.DIRECTOR, Role.SALES_HEAD, Role.PURCHASER])
def test_the_right_opens_the_cost_apart_from_sale_prices(client, login, goods, role):
    """Тип стоит отдельно: окно «Каталог и прайс» вставляет в сообщение только price_types."""
    login(role)
    hidden = ["Плановая", "Приходная"]
    assert products(client) == (["Оптовая"], hidden, {"Оптовая", *hidden})


def test_the_owner_opens_the_cost_to_managers(client, login, goods):
    RoleGrant.objects.create(role=Role.MANAGER, kind="action", code="catalog.cost", allowed=True)
    login(Role.MANAGER)
    assert products(client)[1] == ["Плановая", "Приходная"]


def test_only_the_platform_owner_changes_this_right(client, login, goods):
    from apps.accounts.roles import LOCKED_ACTIONS

    assert "catalog.cost" in LOCKED_ACTIONS


@pytest.mark.parametrize("closed", ["cost", "unset"])
def test_the_cost_never_reaches_a_client(client, login, goods, closed):
    """Право видеть закупку не даёт поставить её в прайс, условия, заказ и на сайт."""
    kind = goods[closed].pk
    login(Role.SALES_HEAD)
    cafe = Client.objects.create(name="Проба", name_key="проба")
    asked = post_json(client, f"{API}/prices/preview", spec(price_types=[kind]))
    assert asked.json() == {"error": "price_type_not_found"}
    body = {"price_type_id": kind, "deferral_days": 0, "credit_limit": "0", "docs": "always"}
    asked = post_json(client, f"{API}/orders/clients/{cafe.pk}/terms", body)
    assert asked.json() == {"error": "bad_price_type"}
    assert not Terms.objects.exists()
    order = post_json(client, f"{API}/orders", {"client_id": cafe.pk}).json()
    asked = post_json(client, f"{API}/orders/{order['id']}", {"price_type_id": kind})
    assert asked.json() == {"error": "bad_price_type"}, asked.content
    assert catalog.price_of(goods["both"], kind) == (None, None)
    assert catalog.price_of(goods["both"], goods["sale"].pk)[0] == SPLIT


def test_the_cost_does_not_reach_the_site(client, login, goods):
    login(Role.PLATFORM_OWNER)
    asked = post_json(
        client, f"{API}/site/settings", {"url": "", "price_type_id": goods["cost"].pk}
    )
    assert asked.json() == {"error": "price_type_not_found"}
    assert not Site.objects.filter(price_type_id=goods["cost"].pk).exists()


def test_the_agent_is_never_told_the_cost(goods):
    """Цена карточки — то, что агент вправе назвать клиенту. Закупочная туда не попадает, даже
    если её тип успели выбрать в настройке агента или в условиях клиента."""

    def told(kind):
        rows = catalog.match_products("халва", price_type_id=goods[kind].pk)
        return {row["товар"]: row.get("цена в тенге") for row in rows}

    assert told("sale") == {"Проба халва": 1000.0, "Проба халва весовая": None}
    for closed in ("cost", "unset"):
        assert told(closed) == {"Проба халва": None, "Проба халва весовая": None}


def test_a_foreign_or_bare_cost_is_not_named_either(client, login, goods):
    """Экран объясняет, почему типа цен в валюте нет в выборе. Закупочный он не называет."""
    PriceType.objects.create(onec_ref="usd", name="Импорт", currency="USD", use="sale")
    PriceType.objects.create(onec_ref="fob", name="Поставщик FOB", currency="USD", use="cost")
    PriceType.objects.create(
        onec_ref="net", name="Себестоимость", currency="KZT", with_vat=False, use="cost"
    )
    login(Role.MANAGER)
    setup = client.get(f"{API}/prices/setup").json()
    assert [row["name"] for row in setup["price_types"]] == ["Импорт", "Оптовая"]
    for path in ("/prices/setup", "/orders/setup"):
        rows = client.get(f"{API}{path}").json()["foreign_types"]
        assert [row["name"] for row in rows] == ["Импорт"], path
    assert catalog.bare_types() == []


def test_a_product_with_only_the_cost_has_no_price(goods):
    rows, total = catalog.search_products(lack="no_price")
    assert (total, [row.pk for row in rows]) == (1, [goods["only"].pk])
    assert catalog.quality()["no_price"] == 1
    price = {row["id"]: set(row["prices"]) for row in catalog.price_products()}
    assert price == {goods["both"].pk: {goods["sale"].pk}, goods["only"].pk: set()}


def sync(name, ref="t", during=lambda entity: None):
    """Обмен с 1С прислал 1 тип цен. during — что случилось, пока он читал записи."""
    records = {
        catalog.CURRENCIES: [{"Ref_Key": KZT, "Description": "KZT"}],
        catalog.PRICE_TYPES: [{"Ref_Key": ref, "Description": name, "ВалютаЦены_Key": KZT}],
    }

    def payloads(entity, *rest):
        during(entity)
        return records.get(entity, [])

    catalog.rebuild(payloads)
    return PriceType.objects.get(onec_ref=ref).use


@pytest.mark.parametrize(
    ("name", "use"),
    [("Приходная", "cost"), ("Цена ЗАКУПА", "cost"), ("Себестоимость", "cost"),
     ("От поставщика", "cost"), ("Закупочная оптовая", "cost"), ("Оптовая", "sale"),
     ("РОЗНИЧНАЯ", "sale"), ("Дилерская", "sale"), ("Плановая", ""), ("FOB", "")],
)  # fmt: skip
def test_a_new_type_opens_only_with_a_clear_name(db, name, use):
    """Назначение ставит и миграция (старые записи), и обмен с 1С (новые)."""
    assert sync(name) == use
    PriceType.objects.update(use="")
    import_module("apps.catalog.migrations.0010_price_type_use").mark(registry, None)
    assert PriceType.objects.get().use == use


def test_the_exchange_closes_but_never_opens(db):
    """Выбор владельца обмен не отменяет. Тип, который в 1С назвали закупочным, закрывается."""
    assert sync("Плановая") == ""
    assert sync("Оптовая") == ""  # переименовали: открыть может только человек
    PriceType.objects.update(use="cost")
    assert sync("Розничная") == "cost"
    PriceType.objects.update(use="sale", name="Приходная")
    assert sync("Приходная") == "sale"  # владелец открыл его сам
    assert sync("Приходная 2") == "cost"


def test_the_choice_made_during_an_exchange_stays(db):
    """Обмен прочитал типы цен, владелец закрыл тип: обмен его обратно не открывает."""
    assert sync("Оптовая") == "sale"

    def close(entity):
        if entity == catalog.PRICE_TYPES:
            PriceType.objects.update(use="cost")

    assert sync("Оптовая 2027", during=close) == "cost"
    assert PriceType.objects.get().name == "Оптовая 2027"


def test_a_broken_exchange_changes_nothing(db):
    """Сборка таблиц 1С — 1 транзакция: сбой посередине не оставляет половину записей."""

    def broken(entity):
        if entity == catalog.PRICES:
            raise RuntimeError("проба")

    with pytest.raises(RuntimeError):
        sync("Оптовая", during=broken)
    assert not PriceType.objects.exists()


def test_the_owner_sets_the_use_in_the_console(client, login, goods):
    login(Role.PLATFORM_OWNER)
    url = f"{API}/console/onec/price-types"
    kinds = client.get(f"{API}/console/onec").json()["price_types"]
    assert [(row["name"], row["use"], row["prices"]) for row in kinds] == [
        ("Оптовая", "sale", 1), ("Плановая", "", 1), ("Приходная", "cost", 2),
    ]  # fmt: skip
    kind = goods["unset"].pk
    answer = post_json(client, f"{url}/{kind}", {"use": "sale"})
    assert {row["name"]: row["use"] for row in answer.json()["price_types"]}["Плановая"] == "sale"
    log = AuditLog.objects.get(action="onec.price_use")
    assert (log.object_id, log.data) == (str(kind), {"name": "Плановая", "price_use": "sale"})
    assert post_json(client, f"{url}/{kind}", {"use": ""}).status_code == 422
    assert post_json(client, f"{url}/999", {"use": "cost"}).json() == {"error": "not_found"}
    login(Role.MANAGER)
    assert products(client)[0] == ["Оптовая", "Плановая"]
    for role in (Role.SALES_HEAD, Role.DIRECTOR):
        login(role)
        assert post_json(client, f"{url}/{kind}", {"use": "cost"}).status_code == 403
    assert PriceType.objects.get(pk=kind).use == "sale"
