"""Раздел «Прайс» (S34, D-069): индустрии, сборка прайса, файл, отправка клиенту, история."""

import io
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from django.utils import timezone
from openpyxl import load_workbook

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.catalog.models import Price, PriceType, Product
from apps.channels.models import Channel, Dialog, Member, Message
from apps.clients.models import Client, Contact
from apps.jobs import service as jobs
from apps.orders.models import Terms
from apps.pricelists import render, service
from apps.pricelists.models import Industry, PriceList, Sending
from apps.printing import service as printing

from . import test_channels as chat
from .conftest import post_json

API = "/api/v1/prices"
gw = chat.gw
gateway_settings = chat.gateway_settings  # ключ вебхука и папка файлов для тестов


@pytest.fixture
def people(make_user):
    return {
        "manager": make_user(email="mgr@example.kz", role=Role.MANAGER, first_name="Тимур"),
        "other": make_user(email="mgr2@example.kz", role=Role.MANAGER),
        "head": make_user(email="head@example.kz", role=Role.SALES_HEAD),
        "keeper": make_user(email="keeper@example.kz", role=Role.CATALOG_KEEPER),
        "marketer": make_user(email="mark@example.kz", role=Role.MARKETER),
        "storekeeper": make_user(email="store@example.kz", role=Role.STOREKEEPER),
    }


@pytest.fixture
def kinds(db):
    return {
        "retail": PriceType.objects.create(
            use="sale", onec_ref="pt-1", name="Розница", currency="KZT"
        ),
        "opt": PriceType.objects.create(use="sale", onec_ref="pt-2", name="Опт", currency="KZT"),
        "old": PriceType.objects.create(
            use="sale", onec_ref="pt-3", name="Старая", is_active=False
        ),
    }


def item(name, group, code, prices=None, **extra):
    """Товар каталога с ценами {тип: (значение, дата)}."""
    row = Product.objects.create(
        onec_ref=f"ref-{code}", code=code, name=name, name_key=service.catalog.name_key(name),
        group_name=group, synced_at=timezone.now(), **extra,
    )  # fmt: skip
    for kind, (value, when) in (prices or {}).items():
        Price.objects.create(product=row, price_type=kind, value=Decimal(value), currency="KZT",
                             period=when)  # fmt: skip
    return row


@pytest.fixture
def shop(kinds):
    """Каталог пробы. Стартовые индустрии миграции не находят эти товары по словам."""
    r, o = kinds["retail"], kinds["opt"]
    day1, day2 = date(2026, 11, 20), date(2026, 11, 28)
    return {
        "glaze": item("Проба глазурь тёмная (5кг)", "Проба Глазури", "P-1",
                      {r: ("1000", day1), o: ("900", day1)}, pack_size=Decimal("5"),
                      pack_unit="кг"),
        "filling": item("Проба бисквит вишня", "Проба Начинки", "P-2",
                        {r: ("333.33", day2)}),
        "salt": item("Проба соль пищевая", "Проба Бакалея", "P-3", {r: ("100", day1)}),
        "empty": item("Проба глазурь белая", "Проба Глазури", "P-4"),
        "pepper": item("Проба зерно розовое", "Проба Специи", "P-5", {o: ("50", day1)}),
        "copy": item("Проба глазурь копия", "Проба Глазури", "P-6", {r: ("1", day1)},
                     is_active=False),
    }  # fmt: skip


@pytest.fixture
def trade(shop):
    """Индустрии пробы: «Сладкое» по рубрике, «Выпечка» по слову, связаны как смежные."""
    sweet = Industry.objects.create(name="Проба сладкое", groups=["Проба Глазури"])
    bake = Industry.objects.create(name="Проба выпечка", keywords="бисквит")
    spice = Industry.objects.create(name="Проба специи", products=[shop["pepper"].pk])
    sweet.related.add(bake)
    return {"sweet": sweet, "bake": bake, "spice": spice}


def spec(**values):
    return {"price_types": [], **values}


def ids(doc):
    return [row["id"] for row in doc["items"]]


# --- Слова индустрии -------------------------------------------------------------------------


def test_words_match_word_starts_and_phrases():
    assert service.stems(" Начинк, ГЛАЗУРЬ,, на  заказ ") == ["начинк", "глазурь", "на заказ"]
    assert service.matches(["начинк"], "начинка вишня") is True
    assert service.matches(["лен"], "зеленый чай") is False  # начало слова, не середина
    assert service.matches(["на заказ"], "торты на заказ") is True
    assert service.matches(["на заказ"], "торты назаказ") is False
    assert service.matches(["начинк"], "") is False
    assert service.matches([], "начинка") is False


def starter():
    """Стартовые индустрии заново: тест с очисткой базы мог стереть строки миграции.

    Функция миграции работает на модели миграции, как при настоящем migrate.
    """
    from importlib import import_module

    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor

    Industry.objects.all().delete()
    state = MigrationExecutor(connection).loader.project_state(
        ("pricelists", "0002_starter_industries")
    )
    import_module("apps.pricelists.migrations.0002_starter_industries").add(state.apps, None)


def test_starter_industries_and_client_hint(db):
    starter()
    names = set(Industry.objects.values_list("name", flat=True))
    assert len(names) == 9 and "Кондитерское производство" in names
    cafe = Industry.objects.get(name="Пекарни и кофейни")
    sweet = Industry.objects.get(name="Кондитерское производство")
    assert cafe in sweet.related.all() and sweet in cafe.related.all()  # связь в обе стороны
    assert sweet.pk in service.suggest_industries("Кондитерский цех, торты на заказ")
    assert service.suggest_industries("Автосервис") == []


def test_fit_by_rubric_word_and_product(shop, trade):
    sweet = service._industry_rule(trade["sweet"])
    rows = {row["id"]: row for row in service.catalog.price_products()}
    assert service.fit(sweet, rows[shop["glaze"].pk]) == "rubric"
    assert service.fit(service._industry_rule(trade["bake"]), rows[shop["filling"].pk]) == "word"
    assert service.fit(service._industry_rule(trade["spice"]), rows[shop["pepper"].pk]) == "product"
    assert service.fit(sweet, rows[shop["salt"].pk]) is None
    trade["sweet"].excluded = [shop["glaze"].pk]
    assert service.fit(service._industry_rule(trade["sweet"]), rows[shop["glaze"].pk]) is None
    trade["spice"].excluded = [shop["pepper"].pk]  # «убран» сильнее «вручную»
    assert service.fit(service._industry_rule(trade["spice"]), rows[shop["pepper"].pk]) is None
    assert shop["copy"].pk not in rows  # товар не активен — в прайс не идёт


# --- Сборка -----------------------------------------------------------------------------------


def test_build_with_related_groups_added_removed_and_empty(people, kinds, shop, trade):
    user = people["manager"]
    r, o = kinds["retail"].pk, kinds["opt"].pk

    def doc(**values):
        return service.build(service.clean_spec(spec(price_types=[r], **values), user=user))

    plain = doc(industries=[trade["sweet"].pk], with_related=False)
    assert ids(plain) == [shop["glaze"].pk] and plain["hidden"] == 1  # белая глазурь без цены
    near = doc(industries=[trade["sweet"].pk])
    assert ids(near) == [shop["glaze"].pk, shop["filling"].pk]
    assert near["industries"] == ["Проба выпечка", "Проба сладкое"]
    assert [row["why"] for row in near["items"]] == ["rubric", "word"]
    assert near["price_date"] == date(2026, 11, 28)
    shown = doc(industries=[trade["sweet"].pk], hide_empty=False)
    assert shop["empty"].pk in ids(shown)
    assert shown["items"][ids(shown).index(shop["empty"].pk)]["prices"] == [None]
    rubric = doc(industries=[trade["sweet"].pk], groups=["Проба Начинки"],
                 added=[shop["salt"].pk])  # fmt: skip
    assert ids(rubric) == [shop["salt"].pk, shop["filling"].pk]  # добавленный товар вне рубрики
    assert rubric["items"][0]["why"] == "added"
    cut = doc(industries=[trade["sweet"].pk], removed=[shop["filling"].pk, shop["salt"].pk],
              added=[shop["salt"].pk])  # fmt: skip
    assert ids(cut) == [shop["salt"].pk, shop["glaze"].pk]  # «добавить» сильнее «убрать»
    everything = doc()
    assert {shop["glaze"].pk, shop["filling"].pk, shop["salt"].pk} <= set(ids(everything))
    assert {row["why"] for row in everything["items"]} == {"all"}
    by_name = doc(industries=[trade["sweet"].pk], sort="name")
    assert ids(by_name) == [shop["filling"].pk, shop["glaze"].pk]
    both = service.build(service.clean_spec(
        spec(price_types=[o, r], industries=[trade["spice"].pk]), user=user))  # fmt: skip
    assert both["items"][0]["prices"] == [Decimal("50"), None]
    assert [kind["name"] for kind in both["price_types"]] == ["Опт", "Розница"]


def test_product_added_by_hand_stays_without_a_price(people, kinds, shop, trade):
    """Человек нажал «Добавить», а товара в прайсе не было: у него нет цены (D-345)."""
    body = spec(price_types=[kinds["retail"].pk], industries=[trade["sweet"].pk],
                with_related=False, added=[shop["empty"].pk])  # fmt: skip
    doc = service.build(service.clean_spec(body, user=people["manager"]))
    assert ids(doc) == [shop["empty"].pk, shop["glaze"].pk] and doc["hidden"] == 0
    assert (doc["items"][0]["why"], doc["items"][0]["prices"]) == ("added", [None])
    # Без ручного добавления он скрыт, как и раньше: галочка «Скрыть товары без цены».
    doc = service.build(service.clean_spec({**body, "added": []}, user=people["manager"]))
    assert ids(doc) == [shop["glaze"].pk] and doc["hidden"] == 1


def test_price_type_of_the_client_comes_from_his_terms(client, people, kinds, trade):
    """Заказ клиента CRM считает по типу цен из условий: прайс и диалог знают этот тип (D-345)."""
    cafe = Client.objects.create(name="Проба условия", name_key="проба условия")
    other = Client.objects.create(name="Проба без условий", name_key="проба без условий")
    line = Channel.objects.create(code="wa7", title="Проба", state="working", mode="send",
                                  owner=people["manager"])  # fmt: skip
    Member.objects.create(channel=line, user=people["manager"])
    talks = {
        who: Dialog.objects.create(
            channel=line, chat_id=f"7701111{at}@s.whatsapp.net", client=who
        )  # fmt: skip
        for at, who in enumerate([cafe, other, None])
    }
    terms = Terms.objects.create(client=cafe, price_type=kinds["opt"])
    chat.login(client, people["manager"])

    def found():
        rows = client.get(f"{API}/clients?q=Проба").json()
        return {row["name"]: row["price_type"] for row in rows}

    def of(who):
        return client.get(f"{API}/dialogs/{talks[who].pk}/type").json()["price_type"]

    opt = {"id": kinds["opt"].pk, "name": "Опт"}
    assert found() == {"Проба условия": opt, "Проба без условий": None}
    assert service.orders.price_types_of([other.pk]) == {}  # только те, о ком спросили
    assert (of(cafe), of(other), of(None)) == (opt, None, None)
    # Тип цен убрали из 1С: заказ его не возьмёт, и прайсу он не советчик.
    Terms.objects.filter(pk=terms.pk).update(price_type=kinds["old"])
    assert found()["Проба условия"] is None and of(cafe) is None
    # Чужой диалог закрыт, как и в разделе «Сообщения».
    chat.login(client, people["other"])
    assert client.get(f"{API}/dialogs/{talks[cafe].pk}/type").json() == {"error": "not_found"}
    chat.login(client, people["marketer"])
    assert client.get(f"{API}/dialogs/{talks[cafe].pk}/type").status_code == 403


def test_discount_only_from_the_head(people, kinds, shop, trade):
    r = kinds["retail"].pk
    head, manager = people["head"], people["manager"]
    clean = service.clean_spec(spec(price_types=[r], industries=[trade["sweet"].pk],
                                    discount="10"), user=head)  # fmt: skip
    doc = service.build(clean)
    assert [row["prices"] for row in doc["items"]] == [[Decimal("900.00")], [Decimal("300.00")]]
    # Половина тиына округляется вверх: 0,405 → 0,41.
    assert service._price(Decimal("0.45"), Decimal("10")) == Decimal("0.41")
    with pytest.raises(service.ApiProblem) as problem:
        service.clean_spec(spec(price_types=[r], discount="5"), user=manager)
    assert problem.value.code == "discount_forbidden"
    template = {"discount": "10.00"}
    assert service.clean_spec(spec(price_types=[r], discount="10"), user=manager,
                              base=template)["discount"] == "10.00"  # fmt: skip
    with pytest.raises(service.ApiProblem) as problem:
        service.clean_spec(spec(price_types=[r], discount="15"), user=manager, base=template)
    assert problem.value.code == "discount_forbidden"
    for value in ("-1", "50.01", "много", "NaN", "Infinity"):
        with pytest.raises(service.ApiProblem) as problem:
            service.clean_spec(spec(price_types=[r], discount=value), user=head)
        assert problem.value.code == "bad_discount", value


def test_spec_rejects_bad_parts(people, kinds, trade):
    user = people["manager"]
    r = kinds["retail"].pk
    archived = Industry.objects.create(name="Проба архив", archived_at=timezone.now())
    cases = [
        ({}, "price_type_required"),
        ({"price_types": [kinds["old"].pk]}, "price_type_not_found"),
        ({"price_types": [r, kinds["opt"].pk, 998, 999]}, "too_many_price_types"),
        ({"price_types": [r], "industries": [archived.pk]}, "industry_not_found"),
        ({"price_types": [r], "industries": ["1"]}, "bad_spec"),
        ({"price_types": [r], "industries": [True]}, "bad_spec"),
        ({"price_types": [r], "added": [987654]}, "product_not_found"),
        ({"price_types": [r], "columns": ["cost"]}, "bad_spec"),
        ({"price_types": [r], "sort": "price"}, "bad_spec"),
        ({"price_types": [r], "note": "н" * 501}, "too_long"),
        ({"price_types": [r], "industries": list(range(1, 22))}, "too_many_industries"),
    ]
    for raw, code in cases:
        with pytest.raises(service.ApiProblem) as problem:
            service.clean_spec(raw, user=user)
        assert problem.value.code == code, raw
    clean = service.clean_spec({"price_types": [r, r], "columns": ["period", "code"]}, user=user)
    assert (clean["price_types"], clean["columns"]) == ([r], ["code", "period"])


# --- Файл ------------------------------------------------------------------------------------


def test_pdf_and_excel_files(client, people, kinds, shop, trade):
    chat.login(client, people["manager"])
    body = {"title": "Прайс для кондитеров", "format": "pdf",
            "spec": spec(price_types=[kinds["retail"].pk, kinds["opt"].pk],
                         industries=[trade["sweet"].pk], columns=["code", "pack"],
                         note="Доставка по Алматы")}  # fmt: skip
    answer = post_json(client, f"{API}/file", body)
    assert answer.status_code == 200 and answer["Content-Type"] == "application/pdf"
    assert answer.content.startswith(b"%PDF") and b"DejaVuSans" in answer.content
    assert "filename*=utf-8''" in answer["Content-Disposition"]
    assert ".pdf" in answer["Content-Disposition"]

    excel = post_json(client, f"{API}/file", {**body, "format": "xlsx"})
    assert excel.status_code == 200
    sheet = load_workbook(io.BytesIO(excel.content)).active
    rows = [[cell for cell in row] for row in sheet.iter_rows(values_only=True)]
    assert rows[1][0] == "Прайс для кондитеров"
    assert ["Цены на 28.11.2026"] == [row[0] for row in rows if str(row[0]).startswith("Цены на")]
    head = rows.index(["Код", "Товар", "Фасовка", "Розница", "Опт"])
    assert rows[head + 1][0] == "Проба Глазури"  # строка рубрики
    assert rows[head + 2] == ["P-1", "Проба глазурь тёмная (5кг)", "5 кг", 1000, 900]
    assert rows[head + 3][0] == "Проба Начинки"
    assert rows[head + 4][-1] == render.NO_PRICE  # нет оптовой цены
    assert sheet.cell(head + 3, 4).number_format == '#,##0.00" ₸"'

    # Печать (T62): товар и цена на 1 листе, шапка таблицы — на каждом.
    assert sheet.sheet_properties.pageSetUpPr.fitToPage is True
    assert (sheet.page_setup.fitToWidth, sheet.page_setup.fitToHeight) == (1, 0)
    assert sheet.print_title_rows == f"${head + 1}:${head + 1}"
    assert sheet.cell(head + 1, 4).alignment.horizontal == "right"
    assert sheet.cell(head + 1, 2).alignment.horizontal is None
    # Длинная заметка идёт строками по ширине таблицы и не уходит за край листа.
    noted = {**body, "format": "xlsx", "spec": {**body["spec"], "note": "Доставка по городу " * 20}}
    pages = load_workbook(io.BytesIO(post_json(client, f"{API}/file", noted).content)).active
    notes = [str(row[0].value) for row in pages.iter_rows() if "Доставка" in str(row[0].value)]
    assert len(notes) > 2 and max(len(text) for text in notes) <= printing.sheet_width(pages)

    # Формула в тексте (T40): название вида «=HYPERLINK(...)» в Excel остаётся текстом.
    attack = '=HYPERLINK("http://example.kz","x")'
    hostile = load_workbook(io.BytesIO(post_json(client, f"{API}/file", {
        **body, "format": "xlsx", "title": attack}).content)).active  # fmt: skip
    assert hostile["A2"].value == attack and hostile["A2"].data_type == "s"

    assert post_json(client, f"{API}/file", {**body, "format": "doc"}).json() == {
        "error": "bad_format"
    }
    assert post_json(client, f"{API}/file", {**body, "title": "  "}).json() == {
        "error": "price_title_required"
    }
    empty = {**body, "spec": spec(price_types=[kinds["retail"].pk], industries=[],
                                  groups=["Нет такой рубрики"])}  # fmt: skip
    assert post_json(client, f"{API}/file", empty).json() == {"error": "price_list_empty"}
    log = AuditLog.objects.filter(action="prices.downloaded").order_by("id").first()
    assert log.data == {"rows": 2, "format": "pdf", "list": None}  # цены в журнал не идут


def test_money_and_pack_text():
    nbsp = render.NBSP
    assert render.money(Decimal("12500.00"), "KZT") == f"12{nbsp}500{nbsp}₸"
    assert render.money(Decimal("99.5")) == "99,50"
    assert render.money(Decimal("1234567.05"), "USD") == f"1{nbsp}234{nbsp}567,05{nbsp}$"
    assert render.money(None) == render.NO_PRICE
    assert render.pack_text(Decimal("25.000"), "кг") == "25 кг"
    assert render.pack_text(Decimal("0.500"), "кг") == "0,5 кг"
    assert render.pack_text(None, "кг") == ""
    assert service.file_name('Прайс: "сладкое"/опт', date(2026, 12, 1), "pdf") == (
        "Прайс сладкое опт 01.12.2026.pdf"
    )


# --- Права и шаблоны -------------------------------------------------------------------------


def test_section_and_rights(client, people, kinds, trade):
    chat.login(client, people["storekeeper"])
    assert client.get(f"{API}/setup").status_code == 403  # кладовщик не видит цены
    chat.login(client, people["marketer"])
    data = client.get(f"{API}/setup").json()
    assert (data["can_edit"], data["can_send"], data["can_history"]) == (True, False, False)
    assert client.get(f"{API}/history").status_code == 403
    assert client.get(f"{API}/clients?q=Проба").status_code == 403
    chat.login(client, people["manager"])
    data = client.get(f"{API}/setup").json()
    assert (data["can_edit"], data["can_send"], data["can_discount"]) == (False, True, False)
    sweet = next(row for row in data["industries"] if row["id"] == trade["sweet"].pk)
    assert (sweet["count"], sweet["related"]) == (2, [trade["bake"].pk])
    assert {"name": "Проба Глазури", "count": 2} in data["groups"]
    assert [row["name"] for row in data["price_types"]] == ["Опт", "Розница"]
    assert post_json(client, f"{API}/industries", {"name": "Проба"}).status_code == 403


def test_templates_belong_to_their_author(client, people, kinds, trade):
    r = kinds["retail"].pk
    chat.login(client, people["manager"])
    made = post_json(client, f"{API}/lists", {"title": " Прайс  пекарням ",
                                              "spec": spec(price_types=[r])})  # fmt: skip
    assert made.status_code == 200
    data = made.json()
    assert (data["title"], data["mine"], data["spec"]["price_types"]) == (
        "Прайс пекарням",
        True,
        [r],
    )
    url = f"{API}/lists/{data['id']}"
    chat.login(client, people["other"])
    assert client.get(f"{API}/lists").json()[0]["mine"] is False
    assert post_json(client, url, {"title": "Чужой", "spec": spec(price_types=[r])}).json() == {
        "error": "forbidden"
    }
    assert post_json(client, f"{url}/archive").json() == {"error": "forbidden"}
    chat.login(client, people["head"])
    changed = post_json(client, url, {"title": "Пекарни", "spec": spec(price_types=[r],
                                                                       discount="5")})  # fmt: skip
    assert changed.json()["spec"]["discount"] == "5.00"
    chat.login(client, people["manager"])
    # Менеджер шлёт шаблон РОП со скидкой как есть, но скидку не меняет.
    preview = post_json(client, f"{API}/preview?list_id={data['id']}",
                        spec(price_types=[r], discount="5"))  # fmt: skip
    assert preview.status_code == 200
    assert post_json(client, f"{API}/preview", spec(price_types=[r], discount="5")).json() == {
        "error": "discount_forbidden"
    }
    assert post_json(client, url, {"title": "Пекарни", "spec": spec(price_types=[r],
                                                                    discount="7")}).json() == {
        "error": "discount_forbidden"
    }  # fmt: skip
    assert post_json(client, f"{url}/archive").status_code == 200
    assert client.get(f"{API}/lists").json() == []
    assert PriceList.objects.get().archived_at is not None
    actions = list(AuditLog.objects.filter(action__startswith="prices.list").values_list(
        "action", flat=True).order_by("id"))  # fmt: skip
    assert actions == ["prices.list_created", "prices.list_changed", "prices.list_archived"]


def test_industries_are_edited_by_people_who_know_the_goods(client, people, shop, trade):
    chat.login(client, people["keeper"])
    body = {"name": "Проба мороженое", "keywords": "Пломбир, , ВАФЛ", "groups": ["Проба Глазури"],
            "products": [shop["salt"].pk, shop["glaze"].pk], "excluded": [shop["glaze"].pk],
            "related": [trade["sweet"].pk]}  # fmt: skip
    answer = post_json(client, f"{API}/industries", body)
    assert answer.status_code == 200
    made = Industry.objects.get(name="Проба мороженое")
    assert (made.keywords, made.products, made.excluded) == (
        "пломбир, вафл",
        [shop["salt"].pk],
        [shop["glaze"].pk],
    )  # «убрать» сильнее «добавить»
    assert made in trade["sweet"].related.all()
    assert answer.json()["names"][str(shop["salt"].pk)] == "Проба соль пищевая"
    row = next(item for item in answer.json()["industries"] if item["id"] == made.pk)
    assert row["count"] == 2  # соль вручную и белая глазурь по рубрике, тёмная убрана
    assert post_json(client, f"{API}/industries", {**body, "name": "проба МОРОЖЕНОЕ"}).json() == {
        "error": "industry_exists"
    }
    assert post_json(client, f"{API}/industries", {**body, "name": " "}).json() == {
        "error": "industry_name_required"
    }
    assert post_json(client, f"{API}/industries", {**body, "name": "Х", "products": [999999]}
                     ).json() == {"error": "product_not_found"}  # fmt: skip
    url = f"{API}/industries/{made.pk}"
    own = post_json(client, url, {**body, "related": [made.pk, trade["bake"].pk]})
    assert own.status_code == 200
    assert list(made.related.all()) == [trade["bake"]]  # сама себе не смежная
    assert post_json(client, f"{url}/archive").status_code == 200
    made.refresh_from_db()
    assert made.archived_at is not None and not made.related.exists()
    assert post_json(client, url, body).json() == {"error": "not_found"}
    chat.login(client, people["manager"])
    assert post_json(client, f"{API}/industries/{trade['sweet'].pk}/archive").status_code == 403


def test_industry_and_template_name_what_left_the_price(client, people, shop, trade, kinds):
    """Рубрику переименовали в 1С, товар сняли с продажи: индустрия молча теряла товары."""
    chat.login(client, people["keeper"])
    trade["sweet"].products = [shop["salt"].pk, shop["pepper"].pk]
    trade["sweet"].excluded = [shop["filling"].pk]
    trade["sweet"].save()
    body = {"title": "Проба", "spec": spec(added=[shop["salt"].pk, shop["pepper"].pk],
                                           price_types=[kinds["retail"].pk])}  # fmt: skip
    assert post_json(client, f"{API}/lists", body).json()["gone_products"] == []

    def sweet():
        setup = client.get(f"{API}/setup").json()
        row = next(item for item in setup["industries"] if item["id"] == trade["sweet"].pk)
        return row["gone_groups"], row["gone_products"], setup["names"]

    assert sweet()[:2] == ([], [])
    Product.objects.filter(group_name="Проба Глазури").update(group_name="Проба Шоколад")
    Product.objects.filter(pk__in=[shop["salt"].pk, shop["filling"].pk]).update(is_active=False)
    groups, products, names = sweet()
    assert (groups, products) == (["Проба Глазури"], [shop["salt"].pk])
    # Окно называет и снятый товар: раньше вместо имени стоял номер.
    assert names[str(shop["salt"].pk)] == "Проба соль пищевая"
    assert names[str(shop["filling"].pk)] == "Проба бисквит вишня"
    assert client.get(f"{API}/lists").json()[0]["gone_products"] == [shop["salt"].pk]
    Product.objects.filter(pk=shop["pepper"].pk).update(is_service=True)
    assert client.get(f"{API}/lists").json()[0]["gone_products"] == [
        shop["salt"].pk,
        shop["pepper"].pk,
    ]


# --- Отправка и история ----------------------------------------------------------------------


def test_manager_sends_a_price_to_a_client_and_sees_the_history(client, people, kinds, shop,
                                                                trade, gw, settings):  # fmt: skip
    line = Channel.objects.create(code="wa7", title="Проба", state="working", mode="send",
                                  owner=people["manager"])  # fmt: skip
    Member.objects.create(channel=line, user=people["manager"])
    cafe = Client.objects.create(name="Проба кондитерская", name_key="проба кондитерская",
                                 activity="Кондитерский цех")  # fmt: skip
    Contact.objects.create(client=cafe, phone="+77011112233", kind="mobile", is_primary=True)
    chat.hook(client, chat.upsert("wa7", "IN-1"))
    dialog = Dialog.objects.get()
    chat.login(client, people["manager"])
    sweets = Industry.objects.create(name="Проба кондитеры", keywords="кондитер")
    found = client.get(f"{API}/clients?q=Проба конд").json()
    assert found[0]["id"] == cafe.pk
    # По полю «Деятельность». Стартовые индустрии миграции тоже могут подойти.
    assert sweets.pk in found[0]["industries"]

    body = {
        "title": "Прайс для кондитеров",
        "format": "pdf",
        "client_id": cafe.pk,
        "caption": "Добрый день! Наш прайс.",
        "spec": spec(price_types=[kinds["retail"].pk], industries=[trade["sweet"].pk]),
    }
    answer = post_json(client, f"{API}/send", body)  # fmt: skip
    assert answer.status_code == 200, answer.json()
    data = answer.json()
    assert (data["client_name"], data["rows"], data["format"], data["state"]) == (
        "Проба кондитерская", 2, "pdf", "queued"
    )  # fmt: skip
    assert data["sent_by"] == "Тимур" and data["dialog_id"] == dialog.pk
    message = Message.objects.get(pk=Sending.objects.get().message_id)
    assert (message.kind, message.text, message.dialog_id) == (
        "file", "Добрый день! Наш прайс.", dialog.pk
    )  # fmt: skip
    assert message.media_name == f"Прайс для кондитеров {timezone.localdate():%d.%m.%Y}.pdf"
    assert jobs.work_once(chat.later()) is True
    assert gw.sent[-1][2:5] == ("file", "application/pdf", message.media_name)

    page = client.get(f"{API}/history").json()
    assert page["total"] == 1 and page["items"][0]["state"] == "sent"
    sent = Sending.objects.get()
    stored = Path(settings.MEDIA_ROOT) / sent.path
    assert sent.path.startswith("pricelists/") and stored.read_bytes()[:4] == b"%PDF"
    copy = client.get(f"{API}/history/{sent.pk}/file")
    assert copy.status_code == 200 and b"".join(copy.streaming_content) == stored.read_bytes()
    assert client.get(f"{API}/history?client_id={cafe.pk + 1}").json()["total"] == 0
    assert client.get(f"{API}/history?mine=true").json()["total"] == 1
    chat.login(client, people["head"])
    assert client.get(f"{API}/history?mine=true").json()["total"] == 0
    assert client.get(f"{API}/history").json()["total"] == 1  # РОП видит все отправки
    chat.login(client, people["manager"])
    log = AuditLog.objects.get(action="prices.sent")
    assert set(log.data) == {"rows", "format", "dialog", "digest"}

    # Диалог по номеру: тот же путь без клиента.
    by_dialog = post_json(
        client, f"{API}/send", {**body, "client_id": None, "dialog_id": dialog.pk, "format": "xlsx"}
    )
    assert by_dialog.status_code == 200 and by_dialog.json()["format"] == "xlsx"  # fmt: skip
    for extra, code in (
        ({"client_id": None}, "recipient_required"),
        ({"client_id": None, "dialog_id": 999999}, "not_found"),
        ({"caption": "т" * 1001}, "too_long"),
    ):
        assert post_json(client, f"{API}/send", {**body, **extra}).json() == {"error": code}
    assert Sending.objects.count() == 2
    files = list((Path(settings.MEDIA_ROOT) / "pricelists").rglob("*.*"))
    assert len(files) == 2  # ошибка отправки не оставляет файл

    chat.login(client, people["marketer"])
    assert post_json(client, f"{API}/send", body).status_code == 403

    # У клиента 2 человека: прайс уходит тому, кого выбрали в окне (T62).
    chat.login(client, people["manager"])
    buyer = Contact.objects.create(client=cafe, phone="+77011112244", kind="mobile")
    talk = Dialog.objects.create(channel=line, chat_id="77011112244@s.whatsapp.net",
                                 phone=buyer.phone, client=cafe)  # fmt: skip
    chosen = post_json(client, f"{API}/send", {**body, "contact_id": buyer.pk}).json()
    assert chosen["dialog_id"] == talk.pk
    # С третьим ещё не писали, а номеров у менеджера 2: прайс уходит с выбранного.
    extra = Channel.objects.create(code="wa9", title="Второй", state="working", mode="send",
                                   owner=people["manager"])  # fmt: skip
    Member.objects.create(channel=extra, user=people["manager"])
    fresh = Contact.objects.create(client=cafe, phone="+77011112255", kind="mobile")
    body = {**body, "contact_id": fresh.pk}
    assert post_json(client, f"{API}/send", body).json() == {"error": "choose_number"}
    chosen = post_json(client, f"{API}/send", {**body, "channel_id": extra.pk}).json()
    assert Dialog.objects.get(pk=chosen["dialog_id"]).channel == extra


def test_failed_send_keeps_no_file_and_no_history(client, people, kinds, shop, trade, gw,
                                                  settings):  # fmt: skip
    line = Channel.objects.create(code="wa8", title="Проба", state="working", mode="mirror",
                                  owner=people["manager"])  # fmt: skip
    Member.objects.create(channel=line, user=people["manager"])
    chat.hook(client, chat.upsert("wa8", "IN-2"))
    dialog = Dialog.objects.get()
    chat.login(client, people["manager"])
    body = {
        "title": "Прайс",
        "format": "pdf",
        "dialog_id": dialog.pk,
        "spec": spec(price_types=[kinds["retail"].pk]),
    }
    answer = post_json(client, f"{API}/send", body)  # fmt: skip
    assert answer.status_code >= 400  # номер в режиме «зеркало»: отправки нет
    assert Sending.objects.count() == 0 and Message.objects.filter(kind="file").count() == 0
    assert not list((Path(settings.MEDIA_ROOT) / "pricelists").rglob("*.*"))


# --- Подсказка ИИ по рубрикам ----------------------------------------------------------------


def test_model_suggests_industries_for_rubrics_and_people_decide(client, people, shop, trade,
                                                                 monkeypatch):  # fmt: skip
    from apps.agent import llm
    from apps.agent.models import LearnCall
    from apps.jobs.models import Job
    from apps.pricelists.models import HintRun, RubricHint
    from apps.vault import service as vault

    from . import test_agent_launch as agent

    fake = agent.FakeModel()
    monkeypatch.setattr(llm, "complete", fake)
    Industry.objects.exclude(pk__in=[row.pk for row in trade.values()]).delete()
    RubricHint.objects.create(group="Проба Бакалея", state="declined")  # решённая рубрика
    chat.login(client, people["keeper"])
    run = post_json(client, f"{API}/hints/run")
    assert run.status_code == 200 and run.json()["running"] is True
    assert post_json(client, f"{API}/hints/run").json()["running"] is True
    assert Job.objects.filter(kind="pricelists.hints").count() == 1  # второй подбор не ставится

    # Нет ключа модели: подбор закрывается с кодом, экран его показывает.
    assert jobs.work_once() is True
    view = client.get(f"{API}/hints").json()
    assert (view["running"], view["error"]) == (False, "ai_key_missing")

    vault.set_value("ai_key", agent.KEY, actor=people["head"])
    post_json(client, f"{API}/hints/run")
    order = sorted(trade.values(), key=lambda row: row.name)  # номера индустрий в запросе
    numbers = {row.pk: index for index, row in enumerate(order, 1)}
    fake.answer = json.dumps({"rubrics": [
        {"n": 1, "industries": [numbers[trade["sweet"].pk]], "why": "Глазурь для тортов"},
        {"n": "R2", "industries": [numbers[trade["bake"].pk], 99, "1"], "why": "Начинки"},
        {"n": 7, "industries": [1]},
        {"n": "R²", "industries": [1]},  # «²» проходит isdigit(), int() на нём падал
        "мусор",
    ]})  # fmt: skip
    assert jobs.work_once() is True
    asked = fake.calls[-1]
    assert asked["key"] == agent.KEY and agent.KEY not in asked["user"]
    assert "R1. Проба Глазури: Проба глазурь белая; Проба глазурь тёмная (5кг)" in asked["user"]
    assert "Проба Бакалея" not in asked["user"]  # решённая рубрика в запрос не идёт
    assert "Проба соль" not in asked["user"]
    view = client.get(f"{API}/hints").json()
    assert (view["error"], view["made"]) == ("", 2)
    assert [(row["group"], row["industries"], row["count"]) for row in view["items"]] == [
        ("Проба Глазури", [trade["sweet"].pk], 2),
        ("Проба Начинки", [trade["bake"].pk], 1),
    ]
    assert LearnCall.objects.filter(kind="rubrics").count() == 1  # расход учтён

    taken = post_json(client, f"{API}/hints/decide", {
        "group": "Проба Начинки", "accept": True,
        "industries": [trade["bake"].pk, trade["spice"].pk]})  # fmt: skip
    assert [row["group"] for row in taken.json()["items"]] == ["Проба Глазури"]
    trade["spice"].refresh_from_db()
    assert "Проба Начинки" in trade["spice"].groups
    assert post_json(client, f"{API}/hints/decide", {"group": "Проба Начинки",
                                                     "accept": True}).json() == {
        "error": "not_found"
    }  # fmt: skip
    assert post_json(client, f"{API}/hints/decide", {"group": "Проба Глазури", "accept": True,
                                                     "industries": []}).json() == {
        "error": "industry_required"
    }  # fmt: skip
    post_json(client, f"{API}/hints/decide", {"group": "Проба Глазури", "accept": False})
    assert client.get(f"{API}/hints").json()["items"] == []
    trade["sweet"].refresh_from_db()
    assert trade["sweet"].groups == ["Проба Глазури"]  # отказ рубрику не трогает

    fake.error = "auth"
    RubricHint.objects.filter(group="Проба Специи").delete()
    post_json(client, f"{API}/hints/run")
    assert jobs.work_once() is True
    assert client.get(f"{API}/hints").json()["error"] == "ai_key_rejected"
    assert HintRun.objects.count() == 1
    chat.login(client, people["manager"])
    assert client.get(f"{API}/hints").status_code == 403
