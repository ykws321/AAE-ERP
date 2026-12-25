"""Связь с 1С: вход коннектора по ключу, сырой слой, сборка товаров и цен, раздел «Товары»."""

import json
from decimal import Decimal
from io import StringIO

import pytest
from django.core.management import call_command
from django.utils import timezone

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.catalog import service as catalog
from apps.catalog.models import Price, Product
from apps.onec import service
from apps.onec.models import ConnectorToken, RawRecord, SyncRun

from .conftest import do_login

INGEST = "/api/v1/onec/ingest"
FINISH = "/api/v1/onec/finish"
PRODUCTS = "/api/v1/products"
RUN = "20261130-150000-aaaa1111"
KZT, KG, GROUP, WHOLESALE, RETAIL = "cur-kzt", "unit-kg", "group-1", "type-opt", "type-roz"
ORG = "org-1"


def good(ref, name, code, **extra):
    return {
        "Ref_Key": ref, "Description": name, "Code": code, "IsFolder": False, "Parent_Key": GROUP,
        "DeletionMark": False, "Артикул": "", "БазоваяЕдиницаИзмерения_Key": KG, "Услуга": False,
        **extra,
    }  # fmt: skip


def price(ref, type_ref, value, period="2026-11-30T00:00:00"):
    return {
        "Period": period, "Active": True, "Организация_Key": ORG, "Номенклатура_Key": ref,
        "ТипЦен_Key": type_ref, "Валюта_Key": KZT, "Цена": value,
    }  # fmt: skip


DATA = {
    "Catalog_КлассификаторЕдиницИзмерения": [{"Ref_Key": KG, "Description": "кг"}],
    "Catalog_Валюты": [{"Ref_Key": KZT, "Description": "KZT"}],
    "Catalog_ТипыЦенНоменклатуры": [
        {"Ref_Key": WHOLESALE, "Description": "Оптовая", "ВалютаЦены_Key": KZT},
        {"Ref_Key": RETAIL, "Description": "Розничная", "ВалютаЦены_Key": KZT},
    ],
    "Catalog_Номенклатура": [
        {"Ref_Key": GROUP, "Description": "Товары", "Code": "1", "IsFolder": True},
        good("p-1", "Глазурь  белая (25кг)", "00000000001", Артикул="GL-25"),
        good("p-2", "Ванилин кристалл", "00000000002"),
        good("p-3", "Доставка", "00000000003", Услуга=True),
        good("p-4", "Старый товар", "00000000004", DeletionMark=True),
    ],
    "InformationRegister_ЦеныНоменклатуры": [
        price("p-1", WHOLESALE, 3100),
        price("p-1", RETAIL, 3500.5),
        price("p-2", WHOLESALE, 9000, "2026-10-01T00:00:00"),
        price("p-unknown", WHOLESALE, 1),
    ],
}
KEYS = {
    "InformationRegister_ЦеныНоменклатуры": ("Организация_Key", "Номенклатура_Key", "ТипЦен_Key")
}


@pytest.fixture
def key(db):
    return service.issue_token("office-pc")


def send(client, key, url, body):
    extra = {"HTTP_AUTHORIZATION": f"Bearer {key}"} if key else {}
    return client.post(url, data=json.dumps(body), content_type="application/json", **extra)


def load(client, key, data=DATA, run=RUN, complete=None):
    for entity, items in data.items():
        fields = KEYS.get(entity, ("Ref_Key",))
        records = [{"key": "|".join(item[name] for name in fields), "data": item} for item in items]
        response = send(client, key, INGEST, {"run": run, "entity": entity, "records": records})
        assert response.status_code == 200, response.content
    done = list(data) if complete is None else complete
    return send(client, key, FINISH, {"run": run, "complete": done})


def test_connector_routes_need_a_connector_key(client, make_user, key):
    body = {"run": RUN, "entity": "Catalog_Валюты", "records": []}
    assert send(client, None, INGEST, body).json() == {"error": "unauthorized"}
    assert send(client, "wrong-key", INGEST, body).status_code == 401
    assert send(client, None, FINISH, {"run": RUN, "complete": []}).status_code == 401
    # Сессия человека, даже владельца платформы, не открывает маршрут коннектора.
    make_user(role=Role.PLATFORM_OWNER)
    do_login(client)
    assert send(client, None, INGEST, body).status_code in (401, 403)
    assert RawRecord.objects.count() == 0
    assert send(client, key, INGEST, body).status_code == 200


def test_switched_off_key_is_refused(client, key):
    ConnectorToken.objects.update(is_active=False)
    body = {"run": RUN, "entity": "Catalog_Валюты", "records": []}
    assert send(client, key, INGEST, body).status_code == 401


def test_database_keeps_only_the_hash_of_the_key(key):
    token = ConnectorToken.objects.get()
    assert key not in (token.token_hash, token.name)
    assert len(token.token_hash) == 64


def test_token_command_prints_the_key_once(db):
    out = StringIO()
    call_command("onec_token", "office-pc", stdout=out)
    assert service.check_token(out.getvalue().strip()).name == "office-pc"
    with pytest.raises(Exception, match="уже есть"):
        call_command("onec_token", "office-pc", stdout=StringIO())


@pytest.mark.parametrize(
    ("body", "status", "code"),
    [
        ({"run": RUN, "entity": "Document_Секрет", "records": []}, 422, "unknown_entity"),
        ({"run": "x", "entity": "Catalog_Валюты", "records": []}, 422, "bad_request"),
        (
            {"run": RUN, "entity": "Catalog_Валюты", "records": [{"key": "", "data": {}}]},
            422,
            "bad_request",
        ),
        ({"run": RUN, "entity": "Catalog_Валюты"}, 422, "bad_request"),
    ],
)
def test_bad_ingest_is_refused(client, key, body, status, code):
    response = send(client, key, INGEST, body)
    assert (response.status_code, response.json()) == (status, {"error": code})
    assert RawRecord.objects.count() == 0


def test_too_many_records_are_refused(client, key, monkeypatch):
    monkeypatch.setattr(service, "MAX_RECORDS", 1)
    records = [{"key": "a", "data": {}}, {"key": "b", "data": {}}]
    response = send(
        client, key, INGEST, {"run": RUN, "entity": "Catalog_Валюты", "records": records}
    )
    assert (response.status_code, response.json()) == (413, {"error": "too_many_records"})


def test_ingest_is_idempotent_and_sees_changes(client, key):
    def push(description):
        records = [{"key": KZT, "data": {"Ref_Key": KZT, "Description": description}}]
        return send(
            client, key, INGEST, {"run": RUN, "entity": "Catalog_Валюты", "records": records}
        ).json()

    assert push("KZT") == {"created": 1, "updated": 0, "unchanged": 0}
    assert push("KZT") == {"created": 0, "updated": 0, "unchanged": 1}
    assert push("Тенге") == {"created": 0, "updated": 1, "unchanged": 0}
    assert RawRecord.objects.get().payload["Description"] == "Тенге"


def test_finish_builds_products_and_prices(client, key):
    stats = load(client, key).json()
    assert stats == {
        "gone": 0, "raw": 13, "products": 4, "products_new": 4, "products_changed": 0,
        "products_hidden": 0, "price_types": 2, "prices": 3,
        "duplicate_groups": 0, "duplicate_copies": 0,
        # Коннектора второй базы нет: её товаров тоже нет (D-169).
        "second_products": 0,
        # Остатков 1С в этом прогоне нет (S35).
        "stock_lines": 0,
        # Продаж и закупок 1С в этом прогоне нет (S58).
        "ledger_sales": 0, "ledger_written": 0, "ledger_purchases": 0, "ledger_bought": 0,
        # Оплат 1С тоже нет (T10).
        "ledger_payments": 0, "ledger_paid": 0,
    }  # fmt: skip
    glaze = Product.objects.get(onec_ref="p-1")
    assert (glaze.name, glaze.code, glaze.article) == (
        "Глазурь белая (25кг)",
        "00000000001",
        "GL-25",
    )
    assert (glaze.unit, glaze.group_name) == ("кг", "Товары")
    assert (glaze.pack_size, glaze.pack_unit) == (Decimal("25"), "кг")
    prices = {p.price_type.name: (p.value, p.currency, str(p.period)) for p in glaze.prices.all()}
    assert prices == {
        "Оптовая": (Decimal("3100.00"), "KZT", "2026-11-30"),
        "Розничная": (Decimal("3500.50"), "KZT", "2026-11-30"),
    }
    assert Product.objects.get(onec_ref="p-4").is_active is False
    run = SyncRun.objects.get(run=RUN)
    assert run.finished_at is not None and run.token.name == "office-pc"
    log = AuditLog.objects.get(action="onec.sync_finished")
    assert (log.data["connector"], log.data["products"]) == ("office-pc", 4)


def test_rebuild_command_builds_tables_from_the_raw_layer_without_1c(client, key):
    load(client, key)
    # След обновления версии: таблица хранит расчёт старого кода.
    Product.objects.filter(onec_ref="p-1").update(name="старый расчёт", pack_size=None)
    out = StringIO()
    call_command("rebuild_tables", stdout=out)
    glaze = Product.objects.get(onec_ref="p-1")
    assert (glaze.name, glaze.pack_size) == ("Глазурь белая (25кг)", Decimal("25"))
    assert "Товаров: 4." in out.getvalue()
    assert AuditLog.objects.get(action="onec.tables_rebuilt").data["products_changed"] == 1


def test_rebuild_command_changes_nothing_when_the_raw_layer_is_empty(db):
    Product.objects.create(
        onec_ref="x", code="1", name="Товар", name_key="товар", synced_at=timezone.now()
    )
    out = StringIO()
    call_command("rebuild_tables", stdout=out)
    assert Product.objects.get(onec_ref="x").is_active is True
    assert "Сырой слой пуст" in out.getvalue()
    assert not AuditLog.objects.filter(action="onec.tables_rebuilt").exists()


def test_second_run_changes_nothing_and_third_run_follows_1c(client, key):
    load(client, key)
    stamp = Product.objects.get(onec_ref="p-1").synced_at
    # Ничего не изменилось и таблицы не отстают: сборка не нужна (T15).
    again = load(client, key, run=RUN.replace("aaaa", "bbbb")).json()
    assert again == {"gone": 0, "raw": 13, "skipped": True}
    assert Product.objects.get(onec_ref="p-1").synced_at == stamp
    # В 1С цену подняли, товар 2 убрали, товар 1 назвали по-новому.
    changed = {
        **DATA,
        "Catalog_Номенклатура": [
            DATA["Catalog_Номенклатура"][0],
            good("p-1", "Глазурь белая (20 кг)", "00000000001"),
        ],
        "InformationRegister_ЦеныНоменклатуры": [
            price("p-1", WHOLESALE, 3300, "2026-12-01T00:00:00")
        ],
    }
    stats = load(client, key, changed, run=RUN.replace("aaaa", "cccc")).json()
    assert (stats["gone"], stats["products_changed"], stats["products_hidden"]) == (6, 1, 2)
    glaze = Product.objects.get(onec_ref="p-1")
    assert (glaze.name, glaze.pack_size) == ("Глазурь белая (20 кг)", Decimal("20"))
    assert list(glaze.prices.values_list("value", flat=True)) == [Decimal("3300.00")]
    assert Product.objects.get(onec_ref="p-2").is_active is False  # товар не удаляем
    assert Price.objects.count() == 1
    # Прогон с изменениями собран: следующий такой же прогон сборку пропускает.
    assert load(client, key, changed, run=RUN.replace("aaaa", "adad")).json()["skipped"] is True


def test_run_without_finish_makes_the_next_unchanged_run_build(client, key):
    """Прогон упал до finish: его изменения в сыром слое, таблицы старые. Следующий прогон
    без изменений всё равно собирает таблицы (T15)."""
    load(client, key)
    renamed = {"Catalog_Номенклатура": [good("p-1", "Глазурь белая новая (25кг)", "00000000001")]}
    for entity, items in renamed.items():
        records = [{"key": item["Ref_Key"], "data": item} for item in items]
        send(client, key, INGEST, {"run": RUN.replace("aaaa", "eeee"), "entity": entity,
                                   "records": records})  # fmt: skip
    crashed = SyncRun.objects.get(run=RUN.replace("aaaa", "eeee"))
    assert (crashed.changes, crashed.built_changes, crashed.finished_at) == (1, 0, None)
    stats = load(client, key, renamed, run=RUN.replace("aaaa", "ffff"), complete=[]).json()
    assert "skipped" not in stats and stats["products_changed"] == 1
    assert Product.objects.get(onec_ref="p-1").name == "Глазурь белая новая (25кг)"
    assert SyncRun.objects.get(pk=crashed.pk).built_changes == 1
    # Теперь таблицы не отстают: тот же прогон без изменений сборку пропускает.
    again = load(client, key, renamed, run=RUN.replace("aaaa", "abab"), complete=[]).json()
    assert again["skipped"] is True
    # Пропажа записи — тоже изменение: сборка идёт.
    currency = {"Catalog_Валюты": DATA["Catalog_Валюты"]}
    gone = load(client, key, currency, run=RUN.replace("aaaa", "acac"),
                complete=["Catalog_Номенклатура"]).json()  # fmt: skip
    assert gone["gone"] == 5 and "skipped" not in gone


def test_partial_run_does_not_hide_records(client, key):
    load(client, key)
    part = {"Catalog_Номенклатура": DATA["Catalog_Номенклатура"][:2]}
    stats = load(client, key, part, run=RUN.replace("aaaa", "dddd"), complete=[]).json()
    assert (stats["gone"], stats["skipped"]) == (0, True)
    assert Product.objects.filter(is_active=True).count() == 3


@pytest.mark.parametrize(
    ("name", "pack"),
    [
        ("Глазурь (25кг)", (Decimal("25"), "кг")),
        ('Конфитюр "Вишня" (6 кг)', (Decimal("6"), "кг")),
        ("Ароматизатор (0,5 л)", (Decimal("0.5"), "л")),
        ("Краситель (100гр.)", (Decimal("100"), "г")),
        ("Ванилин (Китай)", (None, "")),
        # T16: вес или объём в любом месте названия, последний из них.
        ("Сахар (25кг) новый", (Decimal("25"), "кг")),
        ("Глазурь белая 25 кг", (Decimal("25"), "кг")),
        ("Мак кондитерский мешок 25 кг", (Decimal("25"), "кг")),
        ("Повидло ведро яблочное 12,5 кг", (Decimal("12.5"), "кг")),
        ("Какао 10-12% 25 кг ФРАНЦИЯ", (Decimal("25"), "кг")),
        ("Сироп 1 л (коробка 6 шт)", (Decimal("1"), "л")),
        # 2 веса: фасовка — последний, в нём товар продаётся.
        ("Сухое молоко 1 кг (мешок 25 кг)", (Decimal("25"), "кг")),
        ("Вафли 6х1кг", (Decimal("1"), "кг")),
        ("Стакан 250 мл.", (Decimal("250"), "мл")),
        ("Дрожжи 500гр", (Decimal("500"), "г")),
        ("Крахмал 25 KG", (Decimal("25"), "кг")),
        # Не фасовка: концентрация, число без единицы, единица внутри слова, ноль.
        ("Пектин 150 г/л", (None, "")),
        ("Ароматизатор 7015", (None, "")),
        ("Мука 2 гранулы", (None, "")),
        ("Плёнка 300 мм", (None, "")),
        ("Мука", (None, "")),
        ("Смесь 0 кг", (None, "")),
    ],
)
def test_pack_from_the_name(name, pack):
    assert catalog.parse_pack(name) == pack


def test_products_list_needs_the_section(client, make_user, key):
    load(client, key)
    assert client.get(PRODUCTS).json() == {"error": "unauthorized"}
    make_user(role=Role.ACCOUNTANT)
    do_login(client)
    assert client.get(PRODUCTS).json() == {"error": "forbidden"}


def test_manager_searches_products(client, make_user, key):
    load(client, key)
    make_user(role=Role.MANAGER)
    do_login(client)
    page = client.get(PRODUCTS).json()
    # Услуга и товар с пометкой удаления в список не входят.
    assert [item["name"] for item in page["items"]] == ["Ванилин кристалл", "Глазурь белая (25кг)"]
    assert (page["total"], page["price_types"]) == (2, ["Оптовая", "Розничная"])
    assert page["synced_at"] is not None
    glaze = page["items"][1]
    assert (glaze["unit"], glaze["pack_size"], glaze["pack_unit"]) == ("кг", "25.000", "кг")
    assert [(p["type"], p["value"]) for p in glaze["prices"]] == [
        ("Оптовая", "3100.00"),
        ("Розничная", "3500.50"),
    ]

    def names(query):
        return [item["name"] for item in client.get(PRODUCTS, {"q": query}).json()["items"]]

    assert names("белая глазурь") == ["Глазурь белая (25кг)"]
    assert names("GL-25") == ["Глазурь белая (25кг)"]
    assert names("00000000002") == ["Ванилин кристалл"]
    assert names("сахар") == []
    assert client.get(PRODUCTS, {"limit": 0}).json() == {"error": "bad_request"}
    assert len(client.get(PRODUCTS, {"limit": 1, "offset": 1}).json()["items"]) == 1


# Склады и остатки товаров (S03, D-112): срез читается целиком, пропавшая строка — остаток 0.
def test_stock_snapshot_marks_a_sold_out_line_gone(client, key):
    stock = "AccountingRegister_Типовой_Остатки"

    def snapshot(run, lines):
        records = [{"key": f"{ref}|wh-1|acc-1330",
                    "data": {"Номенклатура_Key": ref, "Склад_Key": "wh-1",
                             "Account_Key": "acc-1330", "Количество": quantity,
                             "Сумма": quantity * 10}}
                   for ref, quantity in lines]  # fmt: skip
        warehouses = [{"key": "wh-1", "data": {"Ref_Key": "wh-1", "Description": "Основной"}}]
        for entity, items in (("Catalog_Склады", warehouses), (stock, records)):
            answer = send(client, key, INGEST, {"run": run, "entity": entity, "records": items})
            assert answer.status_code == 200, answer.content
        answer = send(client, key, FINISH, {"run": run, "complete": ["Catalog_Склады", stock]})
        assert answer.status_code == 200, answer.content
        return answer.json()

    snapshot(RUN, [("good-1", 5), ("good-2", 3)])
    later = snapshot(RUN.replace("aaaa", "abab"), [("good-1", 4)])
    assert later["gone"] == 1
    rows = {row.key: row for row in RawRecord.objects.filter(entity=stock)}
    assert rows["good-1|wh-1|acc-1330"].payload["Количество"] == 4
    assert rows["good-2|wh-1|acc-1330"].gone


GOODS, STOCK = "Catalog_Номенклатура", "AccountingRegister_Типовой_Остатки"


def many(entity, count):
    if entity == GOODS:
        return [
            good(f"m-{number}", f"Товар {number}", f"1{number:010d}") for number in range(count)
        ]
    return [
        {"Ref_Key": f"s-{number}", "Номенклатура_Key": f"m-{number}", "Склад_Key": "wh-1",
         "Account_Key": "acc-1330", "Количество": 5, "Сумма": 50}
        for number in range(count)
    ]  # fmt: skip


@pytest.mark.parametrize("entity", [GOODS, STOCK])
def test_an_empty_answer_of_1c_does_not_clear_the_catalog(client, key, entity):
    """У пользователя 1С забрали право чтения: 1С отвечает «0 записей» без ошибки (D-245)."""
    load(client, key, {entity: many(entity, 20)})
    currency = {"Catalog_Валюты": DATA["Catalog_Валюты"]}
    empty = RUN.replace("aaaa", "abcd")
    answer = load(client, key, currency, run=empty, complete=["Catalog_Валюты", entity])
    assert (answer.status_code, answer.json()) == (409, {"error": "onec_empty"})
    assert RawRecord.objects.filter(entity=entity, gone=False).count() == 20
    assert Product.objects.filter(is_active=True).count() == (20 if entity == GOODS else 0)
    # Владелец видит причину в списке прогонов, а прогон не считается удачным.
    run = service.overview()["runs"][0]
    assert (run["run"], run["state"], run["finished_at"]) == (empty, "refused", None)
    # Право вернули: следующий прогон проходит, и 1 оставшаяся запись — уже правда.
    after = load(client, key, {entity: many(entity, 1)}, run=RUN.replace("aaaa", "abce"))
    assert (after.status_code, after.json()["gone"]) == (200, 19)


def test_a_few_records_may_really_run_out(client, key):
    load(client, key, {STOCK: many(STOCK, 19)})
    currency = {"Catalog_Валюты": DATA["Catalog_Валюты"]}
    answer = load(client, key, currency, run=RUN.replace("aaaa", "abcd"), complete=[STOCK])
    assert (answer.status_code, answer.json()["gone"]) == (200, 19)


def test_an_empty_answer_is_judged_by_its_own_base_and_its_own_read(client, key):
    """Вторая база новая и пустая: записи официальной — не её. Прогон изменений товары целиком
    не читает: 0 товаров в нём — не пустой ответ."""
    load(client, key, {GOODS: many(GOODS, 20)})
    second = service.issue_token("office-pc-2", "second")
    for number, (who, complete, status) in enumerate(
        [(second, [GOODS], 200), (key, ["Catalog_Валюты"], 200), (key, [GOODS], 409)]
    ):
        body = {"run": RUN.replace("aaaa", f"abc{number}"), "complete": complete}
        assert send(client, who, FINISH, body).status_code == status


def test_every_entity_of_the_connector_is_accepted():
    """Коннектор 1С и сервер знают одни сущности: новая сущность коннектора без сервера — 422."""
    import importlib.util
    import sys
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "connector-1c" / "agent.py"
    sys.path.insert(0, str(path.parent))  # agent импортирует writer из своей папки (S10)
    try:
        spec = importlib.util.spec_from_file_location("connector_agent", path)
        agent = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(agent)
    finally:
        sys.path.remove(str(path.parent))
    sent = {entity for entity, *_ in agent.ENTITIES}
    sent |= {agent.WAREHOUSES[0], agent.STOCK, agent.DEBTS}
    assert sent <= service.ENTITIES
    assert {entity for entity, *_, day in agent.ENTITIES if day} == set(service.WINDOW_FIELDS)
