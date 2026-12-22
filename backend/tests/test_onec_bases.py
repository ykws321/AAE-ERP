"""2 базы 1С (S69, D-169): ключ коннектора знает свою базу. Сырой слой, товары, склады и остатки
второй базы живут рядом с официальной и не смешиваются с ней."""

import json
from decimal import Decimal

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.catalog import service as catalog
from apps.catalog.models import Price, Product, StockLine, Warehouse
from apps.onec import service
from apps.onec.models import ConnectorToken, RawRecord, WriteTask

from . import test_channels as chat
from .conftest import do_login, post_json
from .test_onec import DATA, FINISH, INGEST, PRODUCTS, RUN, good, load, send
from .test_orders import cafe, kinds, people, shop  # noqa: F401

SECOND_RUN = "20261207-120000-bbbb2222"
STOCK = "AccountingRegister_Типовой_Остатки"
STORES = "Catalog_Склады"


def snapshot(client, key, run, lines, store="wh-1"):
    """Срез остатков 1 базы: склад и строки «товар|склад|счёт», как шлёт коннектор."""
    records = [{"key": f"{ref}|{store}|acc-1330",
                "data": {"Номенклатура_Key": ref, "Склад_Key": store, "Account_Key": "acc-1330",
                         "Количество": quantity, "Сумма": quantity * 10}}
               for ref, quantity in lines]  # fmt: skip
    warehouses = [{"key": store, "data": {"Ref_Key": store, "Description": "Основной"}}]
    for entity, items in ((STORES, warehouses), (STOCK, records)):
        answer = send(client, key, INGEST, {"run": run, "entity": entity, "records": items})
        assert answer.status_code == 200, answer.content
    answer = send(client, key, FINISH, {"run": run, "complete": [STORES, STOCK]})
    assert answer.status_code == 200, answer.content
    return answer.json()


def second_data():
    """Вторая база — копия официальной (ссылки те же) и товар, которого нет в официальной."""
    data = {
        name: list(items)
        for name, items in DATA.items()
        if name != "InformationRegister_ЦеныНоменклатуры"
    }
    poppy = good("p-9", "Мак кондитерский (5кг)", "00000000009")
    data["Catalog_Номенклатура"] = [*data["Catalog_Номенклатура"], poppy]
    return data


def test_each_base_keeps_its_own_records_products_and_stock(client, db):
    main_key = service.issue_token("office-pc")
    second_key = service.issue_token("office-pc-2", "second")
    assert load(client, main_key).status_code == 200
    stats = load(client, second_key, data=second_data(), run=SECOND_RUN).json()
    # Те же ключи 1С в двух базах: 2 записи, а не 1 перезаписанная.
    assert RawRecord.objects.filter(entity="Catalog_Номенклатура", key="p-1").count() == 2
    assert stats["second_products"] == 5 and stats["products"] == 4
    assert (stats["duplicate_groups"], stats["duplicate_copies"]) == (0, 0)  # не лишние коды

    glaze = Product.objects.get(base="main", onec_ref="p-1")
    twin = Product.objects.get(base="second", onec_ref="p-1")
    # Товар по имени: запись второй базы — копия главной записи официальной базы.
    assert twin.duplicate_of_id == glaze.pk and glaze.duplicate_of_id is None
    assert not Price.objects.filter(product__base="second").exists()  # цены — только официальные
    poppy = Product.objects.get(onec_ref="p-9")
    assert (poppy.base, poppy.duplicate_of_id) == ("second", None)  # новый товар пришёл сам
    # Двойник второй базы — не «лишний код»: очередь справочника и качество данных его не видят.
    assert catalog.list_groups()[1:] == (0, 0)
    assert catalog.quality()["extra_codes"] == 0
    # Товар есть в обеих базах, а в отчёте он 1: число то же, что в разделе «Товары» (T62).
    listed = Product.objects.filter(is_active=True, is_service=False, duplicate_of=None).count()
    assert catalog.quality()["products"] == listed < Product.objects.count()

    snapshot(client, main_key, RUN.replace("aaaa", "acac"), [("p-1", 5), ("p-2", 7)])
    snapshot(client, second_key, SECOND_RUN.replace("bbbb", "bcbc"), [("p-1", 12), ("p-9", 4)])
    second_store = Warehouse.objects.get(base="second")
    assert second_store.docs == "without"  # склад второй базы — без документов, режим сам
    main_store = Warehouse.objects.get(base="main")
    main_store.docs = "with"
    main_store.save()
    assert StockLine.objects.filter(base="second").count() == 2
    with_docs = catalog.stock_of([glaze.pk, poppy.pk], "with")
    without = catalog.stock_of([glaze.pk, poppy.pk], "without")
    assert with_docs == {glaze.pk: Decimal(5), poppy.pk: Decimal(0)}
    assert without == {glaze.pk: Decimal(12), poppy.pk: Decimal(4)}

    # Прогон второй базы без товара p-2 прячет только запись второй базы.
    data = second_data()
    data["Catalog_Номенклатура"] = [item for item in data["Catalog_Номенклатура"]
                                    if item["Ref_Key"] != "p-2"]  # fmt: skip
    gone = load(client, second_key, data=data, run=SECOND_RUN.replace("bbbb", "bdbd")).json()
    assert gone["gone"] == 1
    assert RawRecord.objects.get(base="second", entity="Catalog_Номенклатура", key="p-2").gone
    assert not RawRecord.objects.get(base="main", entity="Catalog_Номенклатура", key="p-2").gone
    assert Product.objects.get(base="main", onec_ref="p-2").is_active
    assert not Product.objects.get(base="second", onec_ref="p-2").is_active


def test_main_record_comes_from_the_official_base(client, db):
    """Вторая база прочитана раньше и цен нет: главная запись всё равно из официальной базы."""
    second_key = service.issue_token("office-pc-2", "second")
    main_key = service.issue_token("office-pc")
    load(client, second_key, data=second_data(), run=SECOND_RUN)
    bare = {name: items for name, items in DATA.items() if "Цены" not in name}
    load(client, main_key, data=bare)
    vanilla = Product.objects.get(base="main", onec_ref="p-2")
    twin = Product.objects.get(base="second", onec_ref="p-2")
    assert twin.pk < vanilla.pk and not Price.objects.exists()
    assert (vanilla.duplicate_of_id, twin.duplicate_of_id) == (None, vanilla.pk)


def test_products_screen_shows_no_twin_as_an_extra_code(client, make_user, db):
    main_key = service.issue_token("office-pc")
    second_key = service.issue_token("office-pc-2", "second")
    load(client, main_key)
    load(client, second_key, data=second_data(), run=SECOND_RUN)
    make_user(role=Role.MANAGER)
    do_login(client)
    items = {row["name"]: row for row in client.get(PRODUCTS).json()["items"]}
    assert items["Глазурь белая (25кг)"]["other_codes"] == []
    assert "Мак кондитерский (5кг)" in items


def test_second_base_connector_leaves_tasks_of_the_official_base(client, db):
    """Задание официальной базы коннектор второй базы не берёт и не закрывает; акты сверки —
    только официальная база (D-169, T43). Задания второй базы: test_onec_sale_bases.py."""
    second_key = service.issue_token("office-pc-2", "second")
    task = WriteTask.objects.create(order_id=1, payload={"lines": []})
    answer = client.get("/api/v1/onec/tasks", HTTP_AUTHORIZATION=f"Bearer {second_key}")
    assert answer.json() == {"tasks": []}
    task.refresh_from_db()
    assert task.status == WriteTask.Status.QUEUED
    WriteTask.objects.filter(pk=task.pk).update(status=WriteTask.Status.TAKEN)
    url = f"/api/v1/onec/tasks/{task.pk}"
    body = {"ref": "11111111-2222-3333-4444-555555555555", "number": "1"}
    assert send(client, second_key, url, body).json() == {"error": "wrong_base"}
    assert send(
        client, second_key, f"{url}/file", {"name": "a.pdf", "data": "JVBERi0x"}
    ).json() == {"error": "wrong_base"}
    assert send(client, second_key, "/api/v1/onec/acts/1", {"data": "JVBERi0x"}).json() == {
        "error": "wrong_base"
    }
    main_key = service.issue_token("office-pc")
    # Коннектор официальной базы закрывает то же задание: запись шла в его базу.
    assert send(client, main_key, url, body).json() == {"status": "done"}


def test_owner_issues_a_second_base_key_and_its_store_stays_without_docs(client, make_user, db):
    make_user(role=Role.PLATFORM_OWNER)
    do_login(client)
    answer = post_json(client, "/api/v1/console/onec/tokens", {"name": "office-pc-2",
                                                              "base": "second"})  # fmt: skip
    assert answer.status_code == 200
    assert ConnectorToken.objects.get(name="office-pc-2").base == "second"
    log = AuditLog.objects.get(action="onec.token_issued")
    assert log.data == {"name": "office-pc-2", "base": "second"}
    assert answer.json()["key"] not in json.dumps(log.data)
    bad = post_json(client, "/api/v1/console/onec/tokens", {"name": "x", "base": "third"})
    assert bad.status_code == 422 and not ConnectorToken.objects.filter(name="x").exists()

    store = Warehouse.objects.create(base="second", onec_ref="w1", name="Склад 2",
                                     docs="without")  # fmt: skip
    url = f"/api/v1/console/onec/warehouses/{store.pk}"
    for docs in ("with", "both", ""):
        assert post_json(client, url, {"docs": docs}).json() == {
            "error": "second_base_without_docs"
        }
    assert Warehouse.objects.get(pk=store.pk).docs == "without"
    assert post_json(client, url, {"docs": "without"}).status_code == 200


def test_token_command_takes_the_base(db):
    from io import StringIO

    from django.core.management import call_command

    out = StringIO()
    call_command("onec_token", "office-pc-2", "--base", "second", stdout=out)
    token = ConnectorToken.objects.get(name="office-pc-2")
    assert token.base == "second" and service.check_token(out.getvalue().strip()) == token


# --- Остаток заказа по схеме владельца (07.12.2026, D-169) -------------------------------------


def numbers(row: dict, *keys: str) -> tuple:
    return tuple(None if row[key] is None else Decimal(row[key]) for key in keys)


def test_order_takes_stock_by_the_owner_scheme(client, people, kinds, shop, cafe):  # noqa: F811
    """Пример владельца: приход с документами сажают в обе базы. Продали 15 т с документами
    (обе базы) и 5 т без (вторая): на складе 0, с документами 5 — продать с документами нечего.
    Заказ без документов берёт склад второй базы, с документами — меньшее из двух чисел."""
    from django.utils import timezone

    from .test_orders import API, change, codes, new_order, terms

    glaze = shop["glaze"]
    twin = Product.objects.create(base="second", onec_ref=glaze.onec_ref, name=glaze.name,
                                  name_key=glaze.name_key, unit=glaze.unit,
                                  synced_at=timezone.now(), duplicate_of=glaze)  # fmt: skip
    # Склад официальной базы «общий», как у компании до второй базы. При 2 базах режим склада
    # не в счёт: базу знает ключ коннектора.
    store = Warehouse.objects.create(base="main", onec_ref="w1", name="Склад", docs="both")
    Warehouse.objects.create(base="second", onec_ref="w1", name="Склад", docs="without")
    StockLine.objects.create(product=glaze, base="main", warehouse_ref="w1", quantity=Decimal(5))
    terms(cafe, kinds["opt"])
    chat.login(client, people["manager"])
    first = new_order(client, cafe)
    order = change(client, first["id"], {"lines": [{"product_id": glaze.pk, "quantity": "3"}]})
    line = order.json()["lines_items"][0]
    keys = ("stock", "free", "free_shelf", "free_docs")
    assert numbers(line, *keys) == (0, 0, 0, 0)
    assert codes(order.json()) == ["stock_short"]

    StockLine.objects.create(product=twin, base="second", warehouse_ref="w1", quantity=Decimal(12))
    line = client.get(f"{API}/{first['id']}").json()["lines_items"][0]
    assert numbers(line, *keys) == (5, 5, 12, 5)  # с документами — меньшее из 5 и 12
    assert post_json(client, f"{API}/{first['id']}/submit").json()["stage"] == "reserve"
    from apps.orders import service as orders

    # Сверка (A-033): склад второй базы пуст — резерв заказа с документами больше остатка склада,
    # хотя заказов без документов нет.
    StockLine.objects.filter(base="second").delete()
    assert orders.onec_reconcile()["stock"] == [
        {"product": glaze.name, "docs_mode": "without", "reserved": Decimal(3),
         "onec_stock": Decimal(0)},
    ]  # fmt: skip
    StockLine.objects.create(product=twin, base="second", warehouse_ref="w1", quantity=Decimal(12))

    second = new_order(client, cafe)
    body = {"docs": "without", "lines": [{"product_id": glaze.pk, "quantity": "10"}]}
    order = change(client, second["id"], body).json()
    # Без документов: склад 12 минус резерв 3 заказа с документами — товар на складе один.
    assert numbers(order["lines_items"][0], *keys) == (12, 9, 9, 2)
    assert codes(order) == ["stock_short"]
    body = {"lines": [{"product_id": glaze.pk, "quantity": "4"}]}
    assert codes(change(client, second["id"], body).json()) == []
    assert post_json(client, f"{API}/{second['id']}/submit").json()["stage"] == "reserve"
    found = client.get(f"{API}/products", {"q": "глазурь", "docs": "with"}).json()
    row = next(item for item in found if item["id"] == glaze.pk)
    # С документами: 5 − 3; заказ без документов документы не тратит, даже при «общем» складе.
    assert numbers(row, "free", "free_shelf", "free_docs") == (2, 5, 2)
    assert store.docs == "both"
    # Раздел «Товары» (S04): те же числа без заказа — на складе 12 − 7, с документами 5 − 3.
    page = client.get("/api/v1/products", {"q": "глазурь"}).json()
    assert (page["stock_state"], page["two_bases"]) == ("ready", True)
    row = next(item for item in page["items"] if item["id"] == glaze.pk)
    assert numbers(row, "free_without", "free_with") == (5, 2)

    # Сверка CRM и 1С (A-033): на складе второй базы пусто — резерв обоих заказов больше остатка.
    StockLine.objects.filter(base="second").delete()
    assert orders.onec_reconcile()["stock"] == [
        {"product": glaze.name, "docs_mode": "without", "reserved": Decimal(7),
         "onec_stock": Decimal(0)},
    ]  # fmt: skip


def test_one_base_keeps_the_old_rule_and_no_second_numbers(client, people, kinds, shop, cafe):  # noqa: F811
    """Вторая база не подключена: остаток по режиму склада (D-113), чисел «на складе» и
    «с документами» нет."""
    from .test_orders import change, new_order, terms

    Warehouse.objects.create(onec_ref="w1", name="Склад", docs="both")
    StockLine.objects.create(product=shop["glaze"], warehouse_ref="w1", quantity=Decimal(50))
    terms(cafe, kinds["opt"])
    chat.login(client, people["manager"])
    first = new_order(client, cafe)
    body = {"lines": [{"product_id": shop["glaze"].pk, "quantity": "3"}]}
    line = change(client, first["id"], body).json()["lines_items"][0]
    assert numbers(line, "stock", "free", "free_shelf", "free_docs") == (50, 50, None, None)


def test_products_screen_shows_free_stock_by_documents(client, people, kinds, shop, cafe,  # noqa: F811
                                                       make_user):  # fmt: skip
    """S04: «Товары» показывают свободный остаток без документов и с документами по правилу
    строки заказа. Среза нет или складам не задан режим — чисел нет, экран говорит почему."""
    from .test_orders import API, change, new_order, terms

    glaze = shop["glaze"]
    chat.login(client, people["manager"])
    page = client.get("/api/v1/products").json()
    row = next(item for item in page["items"] if item["id"] == glaze.pk)
    assert (page["stock_state"], page["stock_at"]) == ("none", None)
    assert (row["free_without"], row["free_with"]) == (None, None)

    store = Warehouse.objects.create(onec_ref="w1", name="Склад", docs="")
    StockLine.objects.create(product=glaze, warehouse_ref="w1", quantity=Decimal(50))
    Warehouse.objects.create(onec_ref="w2", name="Без документов", docs="without")
    StockLine.objects.create(product=glaze, warehouse_ref="w2", quantity=Decimal(30))
    page = client.get("/api/v1/products").json()
    assert page["stock_state"] == "ready" and page["two_bases"] is False
    row = next(item for item in page["items"] if item["id"] == glaze.pk)
    assert numbers(row, "free_without", "free_with") == (30, 0)  # склад без режима не в счёт

    store.docs = "with"
    store.save()
    terms(cafe, kinds["opt"])
    first = new_order(client, cafe)
    change(client, first["id"], {"lines": [{"product_id": glaze.pk, "quantity": "8"}]})
    assert post_json(client, f"{API}/{first['id']}/submit").json()["stage"] == "reserve"
    row = next(item for item in client.get("/api/v1/products").json()["items"]
               if item["id"] == glaze.pk)  # fmt: skip
    assert numbers(row, "free_without", "free_with") == (30, 42)  # резерв 8 — только с документами
    # Технолог видит товары и цены, но не остатки: у роли нет заказов и склада.
    technologist = make_user(email="tech@example.kz", role=Role.TECHNOLOGIST)
    chat.login(client, technologist)
    page = client.get("/api/v1/products").json()
    row = next(item for item in page["items"] if item["id"] == glaze.pk)
    assert (page["stock_state"], row["free_without"], row["free_with"]) == ("hidden", None, None)
    chat.login(client, people["purchaser"])  # закуп: заказы и товары
    row = next(item for item in client.get("/api/v1/products").json()["items"]
               if item["id"] == glaze.pk)  # fmt: skip
    assert numbers(row, "free_without", "free_with") == (30, 42)
