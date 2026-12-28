"""Наведение порядка: похожие клиенты, слияние, группы одинаковых товаров."""

from collections import Counter

import pytest

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.catalog import service as catalog
from apps.catalog.models import Price, PriceRow, PriceSheet, PriceType, Product, StockLine
from apps.clients import dedup
from apps.clients.models import Client, ClientAlias, ClientPair, Contact, MergeRecord

from .conftest import do_login, post_json
from .test_clients_api import IMPORTS, upload
from .test_clients_importer import HEADER

PAIRS = "/api/v1/clients/pairs"
GROUPS = "/api/v1/products/groups"


def fact(id, name, city="Алматы", contact="", phones=(), bin="", email=""):
    return {"id": id, "name_key": name, "city": city, "contact": contact, "phones": set(phones),
            "bin": bin, "email": email}  # fmt: skip


def make(name, city="Алматы", phones=(), **extra):
    client = Client.objects.create(name=name, name_key=name.lower(), city=city, **extra)
    for index, phone in enumerate(phones):
        Contact.objects.create(client=client, phone=phone, is_primary=index == 0)
    return client


# --- Оценка пары -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        # Сильный признак: система сливает сама.
        (
            fact(1, "мак", phones=["+71"]),
            fact(2, "лютик", "Астана", phones=["+71"]),
            (1.0, ["same_phone"]),
        ),
        (fact(1, "мак", bin="1" * 12), fact(2, "лютик", bin="1" * 12), (1.0, ["same_bin"])),
        (fact(1, "мак", email="a@b.kz"), fact(2, "лютик", email="a@b.kz"), (1.0, ["same_email"])),
        # Слабый признак: вопрос человеку.
        (
            fact(1, "сластена", phones=["+71"]),
            fact(2, "сластена", phones=["+72"]),
            (0.6, ["same_name"]),
        ),
        (
            fact(1, "сластена", contact="айгуль", phones=["+71"]),
            fact(2, "сластена", contact="айгуль"),
            (0.9, ["same_name", "same_contact", "no_phone"]),
        ),
        (
            fact(1, "пекарня", phones=["+71"]),
            fact(2, "пекарня", phones=["+72"]),
            (0.3, ["same_name", "generic_name"]),
        ),
        (
            fact(1, "marrone rosso", phones=["+71"]),
            fact(2, "marrone rosso kazakhstan", phones=["+72"]),
            (0.43, ["similar_name"]),
        ),
        # Не пара.
        (fact(1, "сластена"), fact(2, "сластена", "Астана"), None),
        (fact(1, "сладкий мир"), fact(2, "сладкая жизнь"), None),
        # 1 общее слово из 4: доля 0,25 ниже порога 0,6.
        (fact(1, "альфа трейд"), fact(2, "альфа маркет плюс"), None),
        (fact(1, "мак", bin=""), fact(2, "лютик", bin=""), None),
    ],
)
def test_score_pair(a, b, expected):
    counts = Counter([a["name_key"], b["name_key"]])
    assert dedup.score_pair(a, b, counts) == expected


def test_name_met_3_times_is_generic():
    counts = Counter({"домашняя выпечка": 3, "ромашка": 2})
    assert dedup.is_generic("домашняя выпечка", counts)
    assert dedup.is_generic("чл", Counter())
    assert not dedup.is_generic("ромашка", counts)
    assert not dedup.is_generic("пекарня наргуль", Counter())


# --- Поиск и слияние ---------------------------------------------------------------


def test_scan_asks_about_weak_pairs_and_merges_strong_pairs(db):
    a = make("Сластена", phones=["+77010000001"], contact_person="Айгуль")
    b = make("Сластена", contact_person="Айгуль", note="берут глазурь")
    make("Сластена", city="Астана", phones=["+77010000009"])
    c = make("Лютик", phones=["+77010000002"], email="shop@lutik.kz")
    d = make("ИП Лютик Плюс", city="Астана", phones=["+77010000003"], email="shop@lutik.kz")
    result = dedup.scan()
    assert result == {"merged": 1, "new_questions": 1, "open": 1}
    # Общая почта: система слила сама. Младшая карточка ушла в старшую.
    assert not Client.objects.filter(id=d.id).exists()
    assert sorted(c.contacts.values_list("phone", flat=True)) == ["+77010000002", "+77010000003"]
    record = MergeRecord.objects.get()
    assert (record.kept_id, record.absorbed_id, record.auto, record.reasons) == (
        c.id,
        d.id,
        True,
        ["same_email"],
    )
    assert record.snapshot["name"] == "ИП Лютик Плюс"
    assert record.snapshot["contacts"][0]["phone"] == "+77010000003"
    pair = ClientPair.objects.get()
    # «Сластена» есть в базе 3 раза: название считается родовым, оценка ниже.
    assert (pair.low_id, pair.high_id, pair.score) == (a.id, b.id, 0.6)
    assert pair.reasons == ["same_name", "same_contact", "no_phone", "generic_name"]
    assert dedup.scan() == {"merged": 0, "new_questions": 0, "open": 1}  # повтор ничего не меняет


def test_merge_keeps_every_value(db):
    kept = make(
        "Сластена", phones=["+77010000001"], activity="торты", note="старое", status="active"
    )
    gone = make(
        "ИП Сластена-2", phones=["+77010000001", "+77010000002"], activity="пекарня",
        address="ул. Абая 5", note="новое", last_contact_on="2026-01-05", source_key="f" * 32,
    )  # fmt: skip
    dedup.merge(kept, gone, reasons=["same_phone"])
    kept.refresh_from_db()
    assert (kept.name, kept.activity, kept.address, kept.status) == (
        "Сластена",
        "торты",
        "ул. Абая 5",
        "active",
    )
    assert str(kept.last_contact_on) == "2026-01-05"
    assert kept.note.split("\n") == [
        "старое",
        "новое",
        "Из слитой карточки: название «ИП Сластена-2»; деятельность «пекарня»",
    ]
    assert list(kept.contacts.values_list("phone", "is_primary")) == [
        ("+77010000001", True),
        ("+77010000002", False),
    ]
    assert list(kept.aliases.values_list("source_key", flat=True)) == ["f" * 32]
    assert Client.objects.count() == 1 and Contact.objects.count() == 2
    assert AuditLog.objects.get(action="clients.merged").data["absorbed"] == gone.id


def test_answer_different_is_remembered(db):
    a, b = make("Сластена", phones=["+77010000001"]), make("Сластена", phones=["+77010000002"])
    dedup.scan()
    pair = ClientPair.objects.get()
    dedup.decide(pair.id, verdict="different")
    assert dedup.scan() == {"merged": 0, "new_questions": 0, "open": 0}
    assert ClientPair.objects.get().status == "different"
    assert Client.objects.count() == 2
    # Даже общий телефон не сливает клиентов, которых человек назвал разными.
    Contact.objects.create(client=b, phone="+77010000001")
    assert dedup.scan()["merged"] == 0
    assert {a.id, b.id} == set(Client.objects.values_list("id", flat=True))


def test_open_question_goes_away_when_the_pair_stops_being_similar(db):
    make("Сластена", phones=["+77010000001"])
    b = make("Сластена", phones=["+77010000002"])
    dedup.scan()
    Client.objects.filter(id=b.id).update(city="Астана")
    assert dedup.scan()["open"] == 0


# --- Маршруты клиентов ---------------------------------------------------------------


@pytest.fixture
def head(client, make_user):
    user = make_user(role=Role.SALES_HEAD)
    do_login(client)
    return user


def test_manager_answers_but_a_pair_of_2_managers_waits_for_the_head(client, make_user):
    make("Сластена", phones=["+77010000001"], manager_name="Тимур")
    make("Сластена", phones=["+77010000002"], manager_name="  тимур ")
    make("Ромашка", phones=["+77010000003"], manager_name="Тимур")
    make("Ромашка", phones=["+77010000004"])
    mine = make("Лютик", phones=["+77010000005"], manager_name="Тимур")
    other = make("Лютик", phones=["+77010000006"], manager_name="Зульфира")
    dedup.scan()
    make_user(role=Role.MANAGER)
    do_login(client)
    assert client.get("/api/v1/me").json()["actions"] == [
        "chat.work",
        "claims.create",
        "clients.act",
        "clients.edit",
        "clients.pairs",
        "deals.work",
        "orders.onec_sale",
        "orders.ship_mark",
        "orders.work",
        "payments.check",
        "prices.history",
        "prices.send",
        "prospects.touch",
        "samples.request",
        "samples.result",
    ]
    items = {item["low"]["name"]: item for item in client.get(PAIRS).json()["items"]}
    assert {name: item["needs_head"] for name, item in items.items()} == {
        "Сластена": False,
        "Ромашка": False,
        "Лютик": True,
    }
    # Свои пары менеджер решает сам.
    same = {"verdict": "same", "keep": items["Сластена"]["low"]["id"]}
    assert post_json(client, f"{PAIRS}/{items['Сластена']['id']}", same).json() == {"ok": True}
    different = {"verdict": "different"}
    assert post_json(client, f"{PAIRS}/{items['Ромашка']['id']}", different).json() == {"ok": True}
    # Пару 2 разных менеджеров сотрудник не решает: ни «один», ни «разные».
    for body in ({"verdict": "same", "keep": mine.id}, different):
        refused = post_json(client, f"{PAIRS}/{items['Лютик']['id']}", body)
        assert (refused.status_code, refused.json()) == (403, {"error": "needs_head"})
    assert Client.objects.filter(id__in=[mine.id, other.id]).count() == 2
    assert ClientPair.objects.get(low=mine).status == ClientPair.Status.OPEN
    # Новый поиск запускает руководитель.
    assert post_json(client, f"{PAIRS}/scan").json() == {"error": "forbidden"}
    assert Client.objects.count() == 5


def test_role_outside_sales_does_not_see_questions(client, make_user):
    make("Сластена", phones=["+77010000001"])
    make("Сластена", phones=["+77010000002"])
    dedup.scan()
    pair = ClientPair.objects.get()
    make_user(role=Role.MARKETER)
    do_login(client)
    assert client.get(PAIRS).json() == {"error": "forbidden"}
    body = {"verdict": "same", "keep": pair.low_id}
    assert post_json(client, f"{PAIRS}/{pair.id}", body).status_code == 403
    assert Client.objects.count() == 2
    # Индустрии прайса и рассылки.
    assert client.get("/api/v1/me").json()["actions"] == ["campaigns.work", "prices.edit"]


def test_head_answers_same_and_different(client, head):
    a = make("Сластена", phones=["+77010000001"])
    b = make("Сластена", phones=["+77010000002"])
    c = make("Сластена", phones=["+77010000003"])
    assert post_json(client, f"{PAIRS}/scan").json() == {"merged": 0, "new_questions": 3, "open": 3}
    page = client.get(PAIRS).json()
    assert page["total"] == 3
    first = page["items"][0]
    assert (first["low"]["id"], first["high"]["id"], first["reasons"]) == (
        a.id,
        b.id,
        ["same_name", "generic_name"],
    )
    assert first["low"]["contacts"][0]["phone"] == "+77010000001"
    bad = post_json(client, f"{PAIRS}/{first['id']}", {"verdict": "same", "keep": c.id})
    assert (bad.status_code, bad.json()) == (422, {"error": "bad_request"})
    assert post_json(client, f"{PAIRS}/{first['id']}", {"verdict": "maybe"}).status_code == 422
    assert Client.objects.count() == 3
    # «Один клиент»: остаётся карточка b.
    done = post_json(client, f"{PAIRS}/{first['id']}", {"verdict": "same", "keep": b.id})
    assert done.json() == {"ok": True}
    assert set(Client.objects.values_list("id", flat=True)) == {b.id, c.id}
    assert MergeRecord.objects.get().merged_by == head
    rest = client.get(PAIRS).json()
    assert rest["total"] == 1  # вопросы с убранной карточкой сняты
    other = rest["items"][0]["id"]
    assert post_json(client, f"{PAIRS}/{other}", {"verdict": "different"}).json() == {"ok": True}
    again = post_json(client, f"{PAIRS}/{other}", {"verdict": "different"})
    assert (again.status_code, again.json()) == (409, {"error": "pair_closed"})
    assert post_json(client, f"{PAIRS}/999999", {"verdict": "different"}).status_code == 404
    assert client.get(PAIRS).json()["total"] == 0
    assert AuditLog.objects.filter(action="clients.pair_different").count() == 1
    assert client.get("/api/v1/me").json()["actions"] == [
        "agent.review",
        "agent.skills",
        "agent.stop",
        "campaigns.approve",
        "campaigns.work",
        "catalog.cost",
        "catalog.substitutes",
        "chat.all",
        "chat.numbers",
        "chat.work",
        "claims.all",
        "claims.create",
        "claims.decide",
        "clients.act",
        "clients.edit",
        "clients.import",
        "clients.manager",
        "clients.merge",
        "clients.pairs",
        "deals.all",
        "deals.approve",
        "deals.settings",
        "deals.work",
        "orders.all",
        "orders.approve",
        "orders.onec_sale",
        "orders.purchase",
        "orders.settings",
        "orders.ship_mark",
        "orders.terms",
        "orders.work",
        "payments.all",
        "payments.check",
        "plans.bonus",
        "plans.edit",
        "plans.view",
        "prices.discount",
        "prices.edit",
        "prices.history",
        "prices.send",
        "prospects.manage",
        "prospects.touch",
        "reports.export",
        "samples.all",
        "samples.request",
        "samples.result",
    ]


def test_import_starts_the_search_and_merged_card_does_not_come_back(client, head):
    # Файл: 2 строки «Сластена» без телефона с разным контактом. Загрузка создаёт 2 клиентов.
    book = {"Алматы": [HEADER, [1, "Сластена", "Айгуль"], [2, "Сластена", "Мадина"]]}
    post_json(client, f"{IMPORTS}/{upload(client, book).json()['id']}/commit")
    pair = client.get(PAIRS).json()["items"][0]  # поиск прошёл сам после загрузки
    post_json(client, f"{PAIRS}/{pair['id']}", {"verdict": "same", "keep": pair["low"]["id"]})
    assert (Client.objects.count(), ClientAlias.objects.count()) == (1, 1)
    # Повторная загрузка того же файла не создаёт слитую карточку заново.
    second = upload(client, book).json()
    assert (second["stats"]["new"], second["stats"]["merge_existing"]) == (0, 2)
    post_json(client, f"{IMPORTS}/{second['id']}/commit")
    assert Client.objects.count() == 1


# --- Группы одинаковых товаров -------------------------------------------------------


def product(ref, name, code, unit="кг", **extra):
    from django.utils import timezone

    return Product.objects.create(
        onec_ref=ref, name=name, name_key=catalog.name_key(name), code=code, unit=unit,
        synced_at=timezone.now(), **extra,
    )  # fmt: skip


@pytest.fixture
def goods(db):
    items = {
        "a1": product("a1", "Ванилин  кристалл", "003"),
        "a2": product("a2", "ванилин кристалл", "001"),
        "a3": product("a3", "Ванилин кристалл", "002"),
        "b1": product("b1", "Ванилин кристалл", "010", unit="шт"),
        "c1": product("c1", "Глазурь белая", "020"),
        "d1": product("d1", "Старый товар", "030", is_active=False),
        "d2": product("d2", "Старый товар", "031", is_active=False),
    }
    kind = PriceType.objects.create(use="sale", onec_ref="t", name="Оптовая")
    Price.objects.create(product=items["a3"], price_type=kind, value=100, period="2026-11-30")
    return items


def refs(**filters):
    return sorted(Product.objects.filter(**filters).values_list("onec_ref", flat=True))


def test_same_name_and_unit_make_1_group(goods):
    assert catalog.group_duplicates() == {"duplicate_groups": 1, "duplicate_copies": 2}
    # Главная запись — запись с ценой. Другая единица — другой товар. Неактивные не входят.
    assert refs(duplicate_of=goods["a3"]) == ["a1", "a2"]
    assert refs(duplicate_of=None) == ["a3", "b1", "c1", "d1", "d2"]
    names = [item.onec_ref for item in catalog.search_products()[0]]
    assert names == ["a3", "b1", "c1"]
    assert [item.onec_ref for item in catalog.search_products("001")[0]] == ["a3"]  # код копии


def test_without_a_price_the_lowest_code_is_the_main_record(goods):
    Price.objects.all().delete()
    catalog.group_duplicates()
    assert refs(duplicate_of=goods["a2"]) == ["a1", "a3"]


def test_choice_of_a_person_stays_after_regrouping(goods):
    catalog.group_duplicates()
    catalog.set_main(goods["a1"].id)
    assert refs(duplicate_of=goods["a1"]) == ["a2", "a3"]
    catalog.group_duplicates()
    assert refs(duplicate_of=goods["a1"]) == ["a2", "a3"]
    assert refs(main_fixed=True) == ["a1"]
    # 1С пометила выбранную запись на удаление: главной становится запись с ценой.
    Product.objects.filter(onec_ref="a1").update(is_active=False)
    catalog.group_duplicates()
    assert refs(duplicate_of=goods["a3"]) == ["a2"]
    assert refs(main_fixed=True) == []


def test_new_choice_of_a_person_replaces_the_old_choice(goods):
    catalog.group_duplicates()
    catalog.set_main(goods["a2"].id)  # код 001
    catalog.set_main(goods["a1"].id)  # код 003
    assert refs(duplicate_of=goods["a1"]) == ["a2", "a3"]
    assert refs(main_fixed=True) == ["a1"]


def test_catalog_queue_routes(client, make_user, goods):
    catalog.group_duplicates()
    assert client.get(GROUPS).json() == {"error": "unauthorized"}
    make_user(role=Role.MANAGER)
    do_login(client)
    assert client.get(GROUPS).json() == {"error": "forbidden"}
    assert post_json(client, f"{GROUPS}/main", {"product_id": goods["a1"].id}).status_code == 403
    listed = client.get("/api/v1/products").json()["items"]
    assert [(item["code"], item["other_codes"]) for item in listed] == [
        ("002", ["001", "003"]),
        ("010", []),
        ("020", []),
    ]
    client.logout()
    make_user(email="keeper@example.kz", role=Role.CATALOG_KEEPER)
    do_login(client, email="keeper@example.kz")
    page = client.get(GROUPS).json()
    assert (page["total"], page["copies"]) == (1, 2)
    group = page["items"][0]
    assert (group["name"], group["chosen"]) == ("Ванилин кристалл", False)
    assert [(i["code"], i["is_main"], i["prices"]) for i in group["items"]] == [
        ("002", True, 1),
        ("001", False, 0),
        ("003", False, 0),
    ]
    done = post_json(client, f"{GROUPS}/main", {"product_id": goods["a2"].id})
    assert done.json() == {
        "id": goods["a2"].id, "code": "001", "is_main": True, "prices": 0, "stock": None,
    }  # fmt: skip
    again = client.get(GROUPS).json()["items"][0]
    assert (again["chosen"], [i["code"] for i in again["items"]]) == (True, ["001", "002", "003"])
    assert post_json(client, f"{GROUPS}/main", {"product_id": goods["d1"].id}).status_code == 404
    assert AuditLog.objects.get(action="catalog.main_set").data["code"] == "001"


def test_code_stock_helps_to_pick_the_main_code_but_not_every_role_sees_it(
    client, make_user, goods
):
    """Главный код выбирали вслепую (T62, круг 75). Ответственный за справочник остаток не видит:
    правило то же, что в «Товарах» (D-182)."""
    catalog.group_duplicates()

    def stock(role):
        client.logout()
        make_user(email=f"{role}@example.kz", role=role)
        do_login(client, email=f"{role}@example.kz")
        return read()

    def read():
        rows = client.get(GROUPS).json()["items"][0]["items"]
        return {row["id"]: row["stock"] and float(row["stock"]) for row in rows}

    assert set(stock(Role.PLATFORM_OWNER).values()) == {None}  # среза остатков нет
    for name, store, quantity in (("a1", "w1", 5), ("a1", "w2", 2), ("d1", "w1", 9)):
        StockLine.objects.create(product=goods[name], warehouse_ref=store, quantity=quantity)
    found = read()
    # Остаток стоит за каждым кодом отдельно, склады сложены, чужой товар не прибавлен.
    assert float(found.pop(goods["a1"].id)) == 7
    assert [float(value) for value in found.values()] == [0, 0]
    assert set(stock(Role.CATALOG_KEEPER).values()) == {None}


def test_queue_tabs_say_how_much_waits(client, make_user, goods):
    catalog.group_duplicates()
    url = "/api/v1/products/queue"
    make_user(role=Role.MANAGER)
    do_login(client)
    assert client.get(url).status_code == 403
    client.logout()
    make_user(email="keeper@example.kz", role=Role.CATALOG_KEEPER)
    do_login(client, email="keeper@example.kz")
    sheet = PriceSheet.objects.create(file_name="прайс.xlsx")
    for position, status in enumerate(("question", "question", "auto", "absent")):
        PriceRow.objects.create(sheet=sheet, position=position, name=f"Строка {position}",
                                name_key=f"строка {position}", status=status)  # fmt: skip
    assert client.get(url).json() == {"codes": 1, "questions": 2}
