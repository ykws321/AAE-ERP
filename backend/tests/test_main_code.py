"""Главный код товара сменился — записи CRM идут за товаром (T62, круг 82).

1С хранит 1 товар под 2–3 кодами. Главным становится другой код, когда его выбрал человек, когда
у него появилась цена или когда прежний код убрали в 1С. Раньше резерв, ожидание клиента, замены
и шаблоны прайса оставались на прежнем коде: новый заказ видел занятый товар свободным."""

from decimal import Decimal

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.campaigns.models import Campaign
from apps.catalog import service as catalog
from apps.catalog.models import PriceLink, PriceRow, PriceSheet, Product, StockLine, Warehouse
from apps.channels.models import Channel, Dialog, Message
from apps.claims.models import Claim
from apps.deals.models import Deal
from apps.demand.models import Ask, Lost, Pair, Waiting
from apps.ledger.models import Purchase, PurchaseLine, Sale, SaleLine
from apps.library.models import LibraryFile, Wanted
from apps.onec.models import ConnectorToken, SyncRun
from apps.orders.models import Line, Order
from apps.pricelists.models import Industry, PriceList, TechCard
from apps.samples.models import SampleLine, SampleRequest
from apps.website import service as website

from . import test_channels as chat
from .conftest import post_json
from .test_orders import cafe, change, item, kinds, new_order, people, terms  # noqa: F401

NAME = "Проба какао"


@pytest.fixture
def codes(kinds):  # noqa: F811
    """1 товар под 2 кодами: «old» главный — у него цена. Соль — другой товар."""
    opt = kinds["opt"]
    rows = {
        "old": item(NAME, "K-2", {opt: "1000"}),
        "new": item(NAME, "K-1"),
        "salt": item("Проба соль", "S-1", {opt: "100"}),
    }
    catalog.group_duplicates()
    return rows


def main_is(row):
    return Product.objects.get(pk=row.pk).duplicate_of_id is None


def leave(row):
    """Код убрали в 1С: обмен принёс пометку удаления и собрал группы заново."""
    Product.objects.filter(pk=row.pk).update(is_active=False)
    catalog.group_duplicates()


def rows_of(product, salt, client) -> list[tuple]:
    """По 1 строке в каждой таблице, где есть ссылка на товар: (запись, поле)."""
    now = timezone.now()
    deal = Deal.objects.create(client=client, funnel="claim", stage="new", stage_at=now)
    order = Order.objects.create(client=client, stage="closed", stage_at=now)
    line = Channel.objects.create(title="Продажи")
    dialog = Dialog.objects.create(channel=line, chat_id="1@s.whatsapp.net", client=client)
    message = Message.objects.create(dialog=dialog, remote_id="m1", direction="in", sent_at=now)
    amount = {"client": client, "product": product, "quantity": Decimal(5), "docs": "with"}
    file = LibraryFile.objects.create(title="Сертификат", kind="quality", name="c.pdf",
                                      path="c.pdf", size=1)  # fmt: skip
    file.products.add(product)
    product.substitutes.add(salt)
    salt.substitutes.add(product)
    swaps, files = Product.substitutes.through, LibraryFile.products.through
    sheet = PriceSheet.objects.create(file_name="прайс.xlsx")
    sale = Sale.objects.create(onec_ref="s1", kind="sale", day=now.date(), number="1")
    bought = Purchase.objects.create(onec_ref="p1", day=now.date(), number="1")
    request = SampleRequest.objects.create(client=client)
    swap = Pair.objects.create(kind="swap", product=product, other=salt, clients=3)
    together = Pair.objects.create(kind="together", product=salt, other=product, clients=3)
    return [
        (swaps.objects.get(from_product=product), "from_product"),
        (swaps.objects.get(to_product=product), "to_product"),
        (files.objects.get(), "product"),
        (Wanted.objects.create(order=order, product=product), "product"),
        (PriceRow.objects.create(sheet=sheet, position=1, name=NAME, name_key="какао",
                                 product=product, status="linked"), "product"),
        (PriceLink.objects.create(name_key="какао", product=product), "product"),
        (Line.objects.create(order=order, position=1, product=product, code=product.code,
                             name=NAME, quantity=5), "product"),
        (Campaign.objects.create(name="Акция", channel=line, text="Привет", product=product),
         "product"),
        (SampleLine.objects.create(request=request, product=product, quantity=1), "product"),
        (Claim.objects.create(deal=deal, order=order, product=product), "product"),
        (Waiting.objects.create(**amount), "product"),
        (Lost.objects.create(**amount, name=NAME, reason="price"), "product"),
        (Ask.objects.create(message=message, product=product, name=NAME), "product"),
        (swap, "product"),
        (together, "other"),
        (SaleLine.objects.create(sale=sale, line=1, product_ref=product.onec_ref, product=product,
                                 quantity=1, revenue=1, vat=0, cost=0), "product"),
        (PurchaseLine.objects.create(purchase=bought, line=1, product_ref=product.onec_ref,
                                     product=product, quantity=1, price=1, amount=1), "product"),
    ]  # fmt: skip


def owners(rows) -> dict:
    return {
        f"{type(row)._meta.label}.{name}": type(row)
        .objects.filter(pk=row.pk)
        .values_list(f"{name}_id", flat=True)
        .first()
        for row, name in rows
    }


@pytest.mark.parametrize("why", ["chosen", "removed"])
def test_every_record_follows_the_main_code(codes, cafe, why):  # noqa: F811
    old, new = codes["old"], codes["new"]
    rows = rows_of(old, codes["salt"], cafe)
    # Новая таблица со ссылкой на товар без строки в этом тесте — ошибка теста.
    assert {(type(row), name) for row, name in rows} == set(catalog.followers())
    catalog.group_duplicates()
    assert set(owners(rows).values()) == {old.pk}  # главный код прежний: ничего не движется
    if why == "chosen":
        catalog.set_main(new.pk)
    else:
        leave(old)
    assert main_is(new)
    assert {label: pk for label, pk in owners(rows).items() if pk != new.pk} == {}
    # Закрытый заказ хранит код, с которым товар отгрузили.
    assert Line.objects.get().code == "K-2"


def test_a_product_without_a_living_code_keeps_its_records(codes, cafe):  # noqa: F811
    salt = codes["salt"]
    row = Lost.objects.create(client=cafe, product=salt, quantity=1, name="Соль", reason="price",
                              docs="with")  # fmt: skip
    leave(salt)
    assert Lost.objects.get(pk=row.pk).product_id == salt.pk
    assert catalog.replaced_by() == {codes["new"].pk: codes["old"].pk}
    assert catalog.order_products([salt.pk]) == {}
    # Та же единица обязательна: «шт» и «кг» — разные товары.
    Product.objects.create(onec_ref="ref-S-2", code="S-2", name="Проба соль", unit="шт",
                           name_key="проба соль", synced_at=timezone.now())  # fmt: skip
    catalog.group_duplicates()
    assert Lost.objects.get(pk=row.pk).product_id == salt.pk


def test_the_reserve_follows_the_main_code(client, people, kinds, codes, cafe):  # noqa: F811
    old, new = codes["old"], codes["new"]
    Warehouse.objects.create(onec_ref="w1", name="Основной", docs="with")
    StockLine.objects.create(product=old, warehouse_ref="w1", quantity=Decimal("10"))
    token = ConnectorToken.objects.create(name="pc", token_hash="x" * 64)
    SyncRun.objects.create(run="r1", token=token, finished_at=timezone.now())
    terms(cafe, kinds["opt"])
    chat.login(client, people["manager"])
    first = new_order(client, cafe)
    ask = {"lines": [{"product_id": old.pk, "quantity": "8"}]}
    change(client, first["id"], ask)
    url = f"/api/v1/orders/{first['id']}"
    assert post_json(client, f"{url}/submit").json()["stage"] == "reserve"
    draft = new_order(client, cafe)
    change(client, draft["id"], ask)

    catalog.set_main(new.pk)
    held = client.get(url).json()["lines_items"][0]
    assert (held["product_id"], held["code"], held["stock"]) == (new.pk, "K-1", "10.000")
    # Второй заказ видит, что 8 из 10 кг заняты.
    line = client.get(f"/api/v1/orders/{draft['id']}").json()["lines_items"][0]
    assert (line["product_id"], line["free"], line["gone"]) == (new.pk, "2.000", False)
    # Окно заказа открыли до смены кода: оно шлёт прежний номер, строка встаёт на новый.
    saved = change(client, draft["id"], {"lines": [{"product_id": old.pk, "quantity": "2"}]})
    assert saved.status_code == 200
    line = saved.json()["lines_items"][0]
    assert (line["product_id"], line["code"], line["quantity"]) == (new.pk, "K-1", "2.000")


def test_a_shipped_order_keeps_the_code_it_was_shipped_with(codes, cafe):  # noqa: F811
    """Товар уехал, оплата ещё ждёт: в накладной 1С стоит прежний код."""
    old, new = codes["old"], codes["new"]
    now = timezone.now()
    for shipped in (now, None):
        order = Order.objects.create(client=cafe, stage="payment", stage_at=now, shipped_at=shipped)
        Line.objects.create(order=order, product=old, name=NAME, code="K-2", quantity=1,
                            position=1)  # fmt: skip
    catalog.set_main(new.pk)
    held = Line.objects.order_by("pk").values_list("code", flat=True)
    assert list(held) == ["K-2", "K-1"]


def test_stock_on_a_removed_code_is_still_on_the_shelf(codes):
    old, new, salt = codes["old"], codes["new"], codes["salt"]
    Warehouse.objects.create(onec_ref="w1", name="Основной", docs="with")
    for product, quantity in ((old, 10), (new, 4), (salt, 7)):
        StockLine.objects.create(product=product, warehouse_ref="w1", quantity=quantity)
    ids = [codes["old"].pk, salt.pk]
    assert catalog.stock_of(ids, "with") == {old.pk: 14, salt.pk: 7}  # код и его копия
    # Спросили и копию: у неё своё число, к главной оно второй раз не идёт.
    assert catalog.stock_of([old.pk, new.pk], "with") == {old.pk: 10, new.pk: 4}
    leave(old)
    assert catalog.stock_of([new.pk], "with") == {new.pk: 14}
    assert catalog.stock_of([new.pk], "without") == {new.pk: 0}
    leave(salt)  # живого кода нет: товар снят с продажи, чужим остатком он не станет
    assert catalog.stock_of([new.pk], "with") == {new.pk: 14}


def test_a_client_waiting_on_both_codes_stays_in_the_list_once(codes, cafe):  # noqa: F811
    old, new = codes["old"], codes["new"]
    amount = {"client": cafe, "docs": "with"}
    extra = Waiting.objects.create(product=old, quantity=Decimal(50), **amount)
    own = Waiting.objects.create(product=new, quantity=Decimal(20), **amount)
    other = Waiting.objects.create(client=cafe, product=old, quantity=3, docs="without")
    done = Waiting.objects.create(product=old, quantity=7, state="done", **amount)
    catalog.set_main(new.pk)
    rows = {row.pk: (row.product_id, row.state, row.quantity) for row in Waiting.objects.all()}
    assert rows == {
        extra.pk: (new.pk, "cancelled", 50),
        own.pk: (new.pk, "waiting", 50),
        other.pk: (new.pk, "waiting", 3),
        done.pk: (new.pk, "done", 7),
    }


def test_pairs_on_both_codes_keep_the_answer_of_a_person(codes):
    old, new, salt = codes["old"], codes["new"], codes["salt"]

    def pair(kind, product, other, state):
        return Pair.objects.create(kind=kind, product=product, other=other, state=state, clients=3)

    pair("swap", old, new, "new")  # товар вместо него самого
    yes = pair("swap", old, salt, "accepted")
    pair("swap", new, salt, "new")
    no = pair("together", salt, new, "rejected")
    pair("together", salt, old, "new")
    catalog.set_main(new.pk)
    found = Pair.objects.order_by("pk").values_list("pk", "product_id", "other_id", "state")
    assert list(found) == [
        (yes.pk, new.pk, salt.pk, "accepted"),
        (no.pk, salt.pk, new.pk, "rejected"),
    ]


def test_links_on_both_codes_stay_once(codes):
    old, new, salt = codes["old"], codes["new"], codes["salt"]
    file = LibraryFile.objects.create(title="Сертификат", kind="quality", name="c.pdf",
                                      path="c.pdf", size=1)  # fmt: skip
    file.products.add(old, new, salt)
    old.substitutes.add(new, salt)
    new.substitutes.add(salt)
    salt.substitutes.add(old, new)
    catalog.set_main(new.pk)
    assert set(file.products.values_list("pk", flat=True)) == {new.pk, salt.pk}
    assert file.products.count() == 2
    links = Product.substitutes.through.objects.values_list("from_product_id", "to_product_id")
    assert sorted(links) == sorted([(new.pk, salt.pk), (salt.pk, new.pk)])


def test_price_templates_industries_and_cards_follow(codes):
    old, new, salt = codes["old"].pk, codes["new"].pk, codes["salt"].pk
    bakery = Industry.objects.create(name="Пекарни", products=[old, salt, new], excluded=[])
    bar = Industry.objects.create(name="Бары", products=[new, salt], excluded=[old])
    keep = PriceList.objects.create(title="Опт", spec={"added": [salt], "removed": [old],
                                                       "note": "текст"})  # fmt: skip
    both = PriceList.objects.create(title="Кафе", spec={"added": [new], "removed": [old, salt]})
    bare = PriceList.objects.create(title="Пустой", spec={"note": "без списков"})
    card = TechCard.objects.create(name="Торт", sale_price=100, units_per_day=1, lines=[
        {"product_id": old, "qty": "0.5"}, {"product_id": salt, "qty": "0.1"}])  # fmt: skip
    seen = {row.pk: row.updated_at for row in PriceList.objects.all()}
    catalog.set_main(new)
    for row in (bakery, bar, keep, both, bare, card):
        row.refresh_from_db()
    assert (bakery.products, bakery.excluded) == ([new, salt], [])
    assert (bar.products, bar.excluded) == ([salt], [new])
    # Товар, который убрали из прайса, не возвращается под другим кодом.
    assert keep.spec == {"added": [salt], "removed": [new], "note": "текст"}
    assert both.spec == {"added": [new], "removed": [salt]}
    assert bare.spec == {"note": "без списков"}
    assert card.lines == [{"product_id": new, "qty": "0.5"}, {"product_id": salt, "qty": "0.1"}]
    # Открытую форму шаблона переход не отвергает: человек её не менял.
    assert {row.pk: row.updated_at for row in PriceList.objects.all()} == seen


def test_old_number_finds_the_product(codes):
    """Открытая форма, товар сайта и техкарта помнят прежний номер."""
    old, new, salt = codes["old"], codes["new"], codes["salt"]
    leave(old)
    found = catalog.order_products([old.pk, salt.pk, 10**6])
    assert {pk: row.pk for pk, row in found.items()} == {old.pk: new.pk, salt.pk: salt.pk}
    # Продажи 1С по убранному коду — история того же товара.
    assert catalog.ids_by_ref()["ref-K-2"] == new.pk
    site = website.get_site()
    draft = {"products": [{"id": "cocoa", "crm": old.pk}]}
    assert website._links(draft, site)[old.pk]["id"] == new.pk


def test_a_sample_is_asked_for_on_the_main_code(client, people, codes, cafe):  # noqa: F811
    deal = Deal.objects.create(client=cafe, funnel="new_client", stage="samples",
                               owner=people["manager"], stage_at=timezone.now())  # fmt: skip
    leave(codes["old"])
    chat.login(client, people["manager"])
    body = {"deal_id": deal.pk, "lines": [{"product_id": codes["old"].pk, "quantity": "1"}]}
    assert post_json(client, "/api/v1/samples", body).status_code == 200
    assert SampleLine.objects.get().product_id == codes["new"].pk


def test_price_questions_offer_only_products_on_sale(client, make_user, codes):
    """Кнопка с товаром, который сняли с продажи, отвечала «Товар не найден»."""
    old, new, salt = codes["old"], codes["new"], codes["salt"]
    sheet = PriceSheet.objects.create(file_name="прайс.xlsx")
    row = PriceRow.objects.create(sheet=sheet, position=1, name="Какао 5 кг", name_key="какао 5 кг",
                                  pack_size=5, pack_unit="кг", status="question",
                                  candidates=[old.pk, new.pk, salt.pk])  # fmt: skip
    leave(salt)
    leave(old)
    make_user(email="keep@example.kz", role=Role.CATALOG_KEEPER)
    offered = catalog.price_check()["rows"][0]["candidates"]
    assert [product["id"] for product in offered] == [new.pk]
    # Экран открыт давно: прежний номер связывает строку с живым товаром, фасовка доходит до него.
    catalog.decide_price_row(row_id=row.pk, product_id=old.pk, user=None)
    assert PriceLink.objects.get().product_id == new.pk
    new.refresh_from_db()
    assert (new.pack_size, new.pack_unit, new.pack_from_price) == (5, "кг", True)


def test_the_pack_from_the_price_sheet_moves_to_the_main_code(codes):
    old, new = codes["old"], codes["new"]
    sheet = PriceSheet.objects.create(file_name="прайс.xlsx")
    PriceRow.objects.create(sheet=sheet, position=1, name="Какао 25 кг", name_key="какао 25 кг",
                            pack_size=25, pack_unit="кг", product=old, status="linked")  # fmt: skip
    catalog.group_duplicates()
    catalog._refresh_packs()
    catalog.set_main(new.pk)
    new.refresh_from_db()
    old.refresh_from_db()
    assert (new.pack_size, new.pack_from_price) == (25, True)
    assert (old.pack_size, old.pack_from_price) == (None, False)
