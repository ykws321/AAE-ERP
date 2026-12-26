"""Заказы (S09, D-072): форма заказа, проверка, согласование РОП, документы, оплата, отгрузка."""

import io
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.audit.service import record
from apps.catalog.models import Price, PriceType, Product
from apps.channels.models import Channel, Dialog, Member, Message
from apps.clients.models import Client, Contact
from apps.deals.models import Deal, Task
from apps.jobs import service as jobs
from apps.orders import render, service
from apps.orders.models import File, Line, Order, OrderSetting, Terms
from apps.printing import service as printing

from . import test_channels as chat
from .conftest import post_json

API = "/api/v1/orders"
gw = chat.gw
gateway_settings = chat.gateway_settings  # ключ вебхука и папка файлов для тестов


@pytest.fixture
def people(make_user):
    return {
        "manager": make_user(email="mgr@example.kz", role=Role.MANAGER, first_name="Тимур"),
        "other": make_user(email="mgr2@example.kz", role=Role.MANAGER),
        "lead": make_user(email="lead@example.kz", role=Role.TEAM_LEAD),
        "head": make_user(email="head@example.kz", role=Role.SALES_HEAD),
        "director": make_user(email="dir@example.kz", role=Role.DIRECTOR),
        "accountant": make_user(email="acc@example.kz", role=Role.ACCOUNTANT),
        "storekeeper": make_user(email="store@example.kz", role=Role.STOREKEEPER),
        "marketer": make_user(email="mark@example.kz", role=Role.MARKETER),
        "purchaser": make_user(email="buy@example.kz", role=Role.PURCHASER, first_name="Айдос"),
    }


@pytest.fixture
def warehouse(db):
    """Склад работает в CRM (D-148): «Отгружен» и «Товара нет» отмечает только склад."""
    return OrderSetting.objects.create(key=service.WAREHOUSE_KEY, value=True)


@pytest.fixture
def kinds(db):
    return {
        "opt": PriceType.objects.create(use="sale", onec_ref="pt-1", name="Опт", currency="KZT"),
        "retail": PriceType.objects.create(
            use="sale", onec_ref="pt-2", name="Розница", currency="KZT"
        ),
        "old": PriceType.objects.create(
            use="sale", onec_ref="pt-3", name="Старая", is_active=False
        ),
    }


def item(name, code, prices=None, **extra):
    row = Product.objects.create(
        onec_ref=f"ref-{code}", code=code, name=name, name_key=name.lower(), unit="кг",
        group_name="Проба", synced_at=timezone.now(), **extra,
    )  # fmt: skip
    for kind, value in (prices or {}).items():
        Price.objects.create(product=row, price_type=kind, value=Decimal(value), currency="KZT",
                             period=date(2026, 11, 28))  # fmt: skip
    return row


@pytest.fixture
def shop(kinds):
    opt, retail = kinds["opt"], kinds["retail"]
    return {
        "glaze": item("Проба глазурь (13кг)", "P-1", {opt: "1000", retail: "1200"},
                      pack_size=Decimal("13"), pack_unit="кг"),
        "salt": item("Проба соль", "P-2", {opt: "100.50"}),
        "free": item("Проба начинка без цены", "P-3"),
        "spice": item("Проба специя (500г)", "P-4", {opt: "4000"}, pack_size=Decimal("500"),
                      pack_unit="г"),
        "gone": item("Проба снята", "P-5", {opt: "1"}, is_active=False),
        "micro": item("Проба ароматизатор (1г)", "P-6", {opt: "1"}, pack_size=Decimal("1"),
                      pack_unit="г"),
    }  # fmt: skip


@pytest.fixture
def cafe(db):
    row = Client.objects.create(name="Проба кондитерская", name_key="проба кондитерская",
                                city="Алматы")  # fmt: skip
    Contact.objects.create(client=row, phone="+77011112233", kind="mobile", is_primary=True)
    return row


def terms(client_row, kind, **values):
    return Terms.objects.create(client=client_row, price_type=kind, **values)


def new_order(client, cafe, **extra):
    answer = post_json(client, API, {"client_id": cafe.pk, **extra})
    assert answer.status_code == 200, answer.json()
    return answer.json()


def change(client, order_id, body):
    return post_json(client, f"{API}/{order_id}", body)


def codes(order):
    return [item["code"] for item in order["checks"]]


def upload(client, order_id, name="Счёт 1.pdf", kind="invoice", data=b"%PDF-1.4 proba"):
    return client.post(f"{API}/{order_id}/files",
                       {"file": SimpleUploadedFile(name, data), "kind": kind})  # fmt: skip


# --- Упаковка и единицы ----------------------------------------------------------------------


def test_pack_turns_into_base_units_only_when_the_units_agree(shop):
    assert service.pack_base(shop["glaze"]) == Decimal("13")
    assert service.pack_base(shop["spice"]) == Decimal("0.500")  # 500 г при единице кг
    assert service.pack_base(shop["salt"]) is None  # нет упаковки
    odd = Product(unit="шт", pack_size=Decimal("25"), pack_unit="кг")
    assert service.pack_base(odd) is None  # кг в штуки система не переводит
    litre = Product(unit="л.", pack_size=Decimal("750"), pack_unit="мл")
    assert service.pack_base(litre) == Decimal("0.750")
    crumb = Product(unit="кг", pack_size=Decimal("0.4"), pack_unit="г")
    assert service.pack_base(crumb) is None  # меньше 1 г: упаковки нет
    assert printing.number(Decimal("52.000")) == "52"
    assert printing.number(Decimal("1250.500")) == f"1{printing.NBSP}250,5"


# --- Заказ в пределах условий ----------------------------------------------------------------


def test_manager_builds_an_order_within_terms_and_it_goes_to_reserve(client, people, kinds,
                                                                     shop, cafe):  # fmt: skip
    terms(cafe, kinds["opt"], deferral_days=0)
    chat.login(client, people["manager"])
    found = client.get(f"{API}/products?q=глазурь&price_type_id={kinds['opt'].pk}").json()
    assert found[0]["pack_base"] == "13.000" and Decimal(found[0]["price"]) == 1000
    assert found[0]["pack_label"] == "13 кг"
    assert client.get(f"{API}/clients?q=конд").json()[0]["id"] == cafe.pk

    order = new_order(client, cafe)
    assert (order["stage"], order["price_type_id"], order["docs"]) == (
        "draft", kinds["opt"].pk, "with"
    )  # fmt: skip
    rows = client.get(f"{API}/attention").json()
    assert [(row["id"], row["reasons"], row["returned"]) for row in rows] == [
        (order["id"], ["draft"], False)
    ]  # черновик без возврата от РОП — только «черновик»
    single = client.get(f"{API}/products?id={shop['glaze'].pk}&price_type_id={kinds['opt'].pk}")
    assert [(row["id"], row["price"]) for row in single.json()] == [(shop["glaze"].pk, "1000.00")]
    assert client.get(f"{API}/products?id={shop['gone'].pk}").json() == []
    assert order["actions"] == ["edit", "submit", "cancel", "send", "shipping"]
    answer = change(client, order["id"], {"lines": [
        {"product_id": shop["glaze"].pk, "packs": "4"},
        {"product_id": shop["salt"].pk, "quantity": "2,5"},
        {"product_id": shop["spice"].pk, "packs": "3"},
    ], "note": "  Привезти  утром \nподъезд 2 "})  # fmt: skip
    assert answer.status_code == 200, answer.json()
    order = answer.json()
    lines = order["lines_items"]
    assert [line["quantity"] for line in lines] == ["52.000", "2.500", "1.500"]
    assert [line["amount"] for line in lines] == ["52000.00", "251.25", "6000.00"]
    assert order["total"] == "58251.25" and order["note"] == "Привезти утром\nподъезд 2"
    assert codes(order) == ["stock_unknown"]  # только факт: среза остатков 1С нет

    sent = post_json(client, f"{API}/{order['id']}/submit").json()
    assert sent["stage"] == "reserve"
    held = timezone.datetime.fromisoformat(sent["reserved_until"]) - timezone.now()
    assert timedelta(days=2, hours=23) < held <= timedelta(days=3)
    assert "edit" not in sent["actions"] and "draft" in sent["actions"]
    page = client.get(f"{API}/list").json()
    assert page["total"] == 1 and page["counts"]["reserve"] == {"count": 1, "sum": "58251.25"}
    assert page["items"][0]["lines"] == 3
    # Срок оплаты нужен списку: полоса этапов ставит оплату до или после отгрузки.
    assert page["items"][0]["deferral_days"] == 0
    log = AuditLog.objects.get(action="orders.submitted")
    assert log.data["stage"] == "reserve" and log.data["checks"] == ["stock_unknown"]
    # Заказ ушёл из черновика: правка и повторная отправка не проходят.
    assert change(client, order["id"], {"note": "x"}).json() == {"error": "bad_stage"}
    assert post_json(client, f"{API}/{order['id']}/submit").json() == {"error": "bad_stage"}


def test_price_type_change_reprices_lines_but_keeps_a_manual_price(client, people, kinds, shop,
                                                                   cafe):  # fmt: skip
    terms(cafe, kinds["opt"])
    chat.login(client, people["manager"])
    order = new_order(client, cafe)
    change(client, order["id"], {"lines": [
        {"product_id": shop["glaze"].pk, "quantity": "1"},
        {"product_id": shop["salt"].pk, "quantity": "1", "price": "90"},
    ]})  # fmt: skip
    order = change(client, order["id"], {"price_type_id": kinds["retail"].pk}).json()
    glaze, salt = order["lines_items"]
    assert (glaze["price"], glaze["manual"]) == ("1200.00", False)
    assert (salt["list_price"], salt["price"], salt["manual"]) == (None, "90.00", True)
    assert set(codes(order)) == {"price_type", "manual_price", "stock_unknown"}
    half = change(client, order["id"], {"lines": [
        {"product_id": shop["free"].pk, "quantity": "0.125", "price": "1"},
    ]}).json()  # fmt: skip
    assert half["lines_items"][0]["amount"] == "0.13"  # 0,125 → 0,13: половина вверх
    change(client, order["id"], {"lines": [
        {"product_id": shop["glaze"].pk, "quantity": "1"},
        {"product_id": shop["salt"].pk, "quantity": "1", "price": "90"},
    ]})  # fmt: skip
    order = change(client, order["id"], {"price_type_id": kinds["opt"].pk}).json()
    salt = order["lines_items"][1]
    assert (salt["list_price"], salt["price"], salt["manual"]) == ("100.50", "90.00", True)
    # Цена человека, равная цене прайса, — не ручная цена.
    order = change(client, order["id"], {"lines": [
        {"product_id": shop["salt"].pk, "quantity": "1", "price": "100.50"},
    ]}).json()  # fmt: skip
    assert order["lines_items"][0]["manual"] is False and "manual_price" not in codes(order)


# --- Проверка и согласование -----------------------------------------------------------------


def test_order_outside_terms_waits_for_the_sales_head(client, people, kinds, shop, cafe):
    chat.login(client, people["manager"])
    order = new_order(client, cafe)
    assert order["price_type_id"] is None and order["deferral_days"] == 0
    order = change(client, order["id"], {"price_type_id": kinds["opt"].pk, "deferral_days": 10,
                                         "docs": "without", "lines": [
        {"product_id": shop["glaze"].pk, "packs": "1", "price": "950"},
    ]}).json()  # fmt: skip
    assert codes(order) == ["no_terms", "manual_price", "credit_limit", "stock_unknown"]
    levels = {item["code"]: item["level"] for item in order["checks"]}
    assert levels["no_terms"] == "approval" and levels["stock_unknown"] == "info"
    order = post_json(client, f"{API}/{order['id']}/submit").json()
    wanted = ["draft", "cancel", "send", "repeat", "shipping"]
    assert (order["stage"], order["actions"]) == ("check", wanted)
    # Менеджер не решает сам: право РОП.
    assert post_json(client, f"{API}/{order['id']}/decide", {"approve": True}).status_code == 403

    chat.login(client, people["head"])
    rows = client.get(f"{API}/attention").json()
    assert [(row["id"], row["reasons"]) for row in rows] == [(order["id"], ["approve"])]
    refused = post_json(client, f"{API}/{order['id']}/decide", {"approve": False})
    assert refused.json() == {"error": "note_required"}
    back = post_json(client, f"{API}/{order['id']}/decide",
                     {"approve": False, "note": "Цена ниже опта"}).json()  # fmt: skip
    assert back["stage"] == "draft" and back["approval_note"] == "Цена ниже опта"

    chat.login(client, people["manager"])
    rows = client.get(f"{API}/attention").json()
    assert [(row["reasons"], row["returned"]) for row in rows] == [(["returned"], True)]
    change(client, order["id"], {"lines": [{"product_id": shop["glaze"].pk, "packs": "1"}]})
    again = post_json(client, f"{API}/{order['id']}/submit").json()
    assert again["stage"] == "check" and again["approval_note"] == ""

    chat.login(client, people["director"])  # директор тоже согласует
    done = post_json(client, f"{API}/{order['id']}/decide", {"approve": True, "note": "Ок"})
    data = done.json()
    assert (data["stage"], data["approved_by"], data["approval_note"]) == (
        "reserve", "dir@example.kz", "Ок"
    )  # fmt: skip
    assert post_json(client, f"{API}/{order['id']}/decide", {"approve": True}).json() == {
        "error": "bad_stage"
    }
    assert AuditLog.objects.filter(action="orders.approved").count() == 1
    assert AuditLog.objects.filter(action="orders.rejected").count() == 1


def test_terms_decide_which_order_needs_approval(client, people, kinds, shop, cafe):
    chat.login(client, people["manager"])
    body = {"price_type_id": kinds["opt"].pk, "deferral_days": 14, "credit_limit": "100000",
            "docs": "always"}  # fmt: skip
    assert post_json(client, f"{API}/clients/{cafe.pk}/terms", body).status_code == 403
    # Условий нет: свободного лимита нет (A-035).
    assert client.get(f"{API}/clients/{cafe.pk}").json()["free_limit"] is None
    chat.login(client, people["head"])
    for bad, code in (
        ({"price_type_id": kinds["old"].pk}, "bad_price_type"),
        ({"deferral_days": 181}, "bad_deferral"),
        ({"credit_limit": "-1"}, "bad_credit_limit"),
        ({"credit_limit": "1.005"}, "bad_credit_limit"),
        ({"credit_limit": "500.000"}, "bad_credit_limit"),  # 500 тысяч, а не 500 ₸
        ({"credit_limit": "много"}, "bad_credit_limit"),
        ({"docs": "maybe"}, "bad_docs"),
    ):
        assert post_json(client, f"{API}/clients/{cafe.pk}/terms", {**body, **bad}).json() == {
            "error": code
        }
    summary = post_json(client, f"{API}/clients/{cafe.pk}/terms", body).json()
    assert summary["terms"]["deferral_days"] == 14 and summary["terms"]["price_type"] == "Опт"
    assert summary["terms"]["credit_limit"] == "100000.00"
    assert summary["free_limit"] == "100000.00"  # долга нет: свободен весь лимит
    log = AuditLog.objects.get(action="orders.terms_changed")
    assert log.data["before"] is None and log.data["after"]["docs"] == "always"

    chat.login(client, people["manager"])
    order = new_order(client, cafe)
    assert (order["deferral_days"], order["price_type_id"]) == (14, kinds["opt"].pk)
    order = change(client, order["id"], {"lines": [{"product_id": shop["glaze"].pk,
                                                    "packs": "7"}]}).json()  # fmt: skip
    assert order["total"] == "91000.00" and codes(order) == ["stock_unknown"]
    order = change(client, order["id"], {"lines": [{"product_id": shop["glaze"].pk,
                                                    "packs": "8"}]}).json()  # fmt: skip
    limit = next(item for item in order["checks"] if item["code"] == "credit_limit")
    assert (limit["debt"], limit["limit"]) == ("0", "100000.00")  # 104 000 больше лимита
    order = change(client, order["id"], {"deferral_days": 15, "docs": "without", "lines": [
        {"product_id": shop["salt"].pk, "quantity": "1"},
    ]}).json()  # fmt: skip
    assert codes(order) == ["deferral", "docs_always", "stock_unknown"]
    deferral = order["checks"][0]
    assert (deferral["days"], deferral["allowed"]) == (15, 14)


def test_blocking_checks_keep_the_order_in_draft(client, people, kinds, shop, cafe):
    terms(cafe, kinds["opt"])
    chat.login(client, people["manager"])
    order = new_order(client, cafe)
    assert codes(order) == ["empty"]
    assert post_json(client, f"{API}/{order['id']}/submit").json() == {"error": "order_blocked"}
    order = change(client, order["id"], {"lines": [{"product_id": shop["free"].pk,
                                                    "quantity": "1"}]}).json()  # fmt: skip
    assert order["checks"][0] == {"code": "no_price", "lines": 1, "level": "block"}
    assert post_json(client, f"{API}/{order['id']}/submit").json() == {"error": "order_blocked"}
    assert Order.objects.get().stage == "draft" and Order.objects.get().checks == []
    manual = {"product_id": shop["free"].pk, "quantity": "1", "price": "500"}
    order = change(client, order["id"], {"lines": [manual]}).json()
    assert codes(order) == ["manual_price", "stock_unknown"]
    assert post_json(client, f"{API}/{order['id']}/submit").json()["stage"] == "check"


def test_lines_are_checked_before_the_order_changes(client, people, kinds, shop, cafe):
    terms(cafe, kinds["opt"])
    chat.login(client, people["manager"])
    order = new_order(client, cafe)
    url = f"{API}/{order['id']}"
    good = {"product_id": shop["glaze"].pk, "packs": "1"}
    change(client, order["id"], {"lines": [good]})
    for lines, code in (
        ([{"product_id": shop["gone"].pk, "quantity": "1"}], "bad_product"),
        ([{"product_id": 999999, "quantity": "1"}], "bad_product"),
        ([good, good], "duplicate_line"),
        ([{"product_id": shop["salt"].pk, "packs": "1"}], "bad_quantity"),  # нет упаковки
        ([{"product_id": shop["salt"].pk}], "bad_quantity"),
        ([{"product_id": shop["salt"].pk, "quantity": "0"}], "bad_quantity"),
        ([{"product_id": shop["salt"].pk, "quantity": "-1"}], "bad_quantity"),
        ([{"product_id": shop["salt"].pk, "quantity": "1.0005"}], "bad_quantity"),
        ([{"product_id": shop["salt"].pk, "quantity": "NaN"}], "bad_quantity"),
        ([{"product_id": shop["salt"].pk, "quantity": "1000001"}], "bad_quantity"),
        ([{"product_id": shop["glaze"].pk, "packs": "100000"}], "bad_quantity"),
        ([{"product_id": shop["salt"].pk, "quantity": "1", "price": "0"}], "bad_price"),
        ([{"product_id": shop["salt"].pk, "quantity": "1", "price": "1.001"}], "bad_price"),
        ([{"product_id": shop["salt"].pk, "quantity": str(n)} for n in range(1, 202)],
         "too_many_lines"),
    ):  # fmt: skip
        assert post_json(client, url, {"lines": lines}).json() == {"error": code}, lines
    for body, code in (
        ({"price_type_id": kinds["old"].pk}, "bad_price_type"),
        ({"price_type_id": 999999}, "bad_price_type"),
        ({"deferral_days": -1}, "bad_deferral"),
        ({"deferral_days": 181}, "bad_deferral"),
        ({"docs": "half"}, "bad_docs"),
        ({"note": "з" * 501}, "too_long"),
    ):
        assert post_json(client, url, body).json() == {"error": code}, body
    saved = Order.objects.get()
    assert saved.lines.count() == 1 and saved.total == Decimal("13000")  # отказ ничего не менял
    # 0,001 упаковки по 0,5 кг = 0,0005 кг → 0,001 кг: половина вверх, строка не пустая.
    tiny = post_json(client, url, {"lines": [{"product_id": shop["spice"].pk, "packs": "0.001"}]})
    assert tiny.json()["lines_items"][0]["quantity"] == "0.001"
    # 0,001 упаковки по 1 г = 0,000001 кг: строка без количества не проходит.
    dust = post_json(client, url, {"lines": [{"product_id": shop["micro"].pk, "packs": "0.001"}]})
    assert dust.json() == {"error": "bad_quantity"}


# --- Документы, оплата, отгрузка -------------------------------------------------------------


def make_line(manager):
    line = Channel.objects.create(code="wa7", title="Проба", state="working", mode="send",
                                  owner=manager)  # fmt: skip
    Member.objects.create(channel=line, user=manager)
    return line


def test_lines_without_a_price_type_say_so(client, people, kinds, shop, cafe):
    """Тип цены не выбран — цен нет ни у одного товара. CRM просила «введите цену» (круг 73)."""
    chat.login(client, people["manager"])
    order = new_order(client, cafe)
    row = {"product_id": shop["glaze"].pk, "packs": "1"}
    order = change(client, order["id"], {"price_type_id": None, "lines": [row]}).json()
    assert order["checks"][0] == {"code": "no_price_type", "lines": 1, "level": "block"}
    assert post_json(client, f"{API}/{order['id']}/submit").json() == {"error": "order_blocked"}
    order = change(client, order["id"], {"price_type_id": kinds["opt"].pk}).json()
    assert codes(order) == ["no_terms", "stock_unknown"]


def test_terms_set_from_the_decision_leave_the_reasons(client, people, kinds, shop, cafe):
    """РОП задал условия клиента из решения по заказу, а заказ повторял, что их нет (круг 73)."""
    chat.login(client, people["manager"])
    order = new_order(client, cafe)
    url = f"{API}/{order['id']}"
    row = {"product_id": shop["glaze"].pk, "packs": "1", "price": "950"}
    change(client, order["id"], {"price_type_id": kinds["opt"].pk, "lines": [row]})
    sent = post_json(client, f"{url}/submit").json()
    assert sent["stage"] == "check" and codes(sent)[:2] == ["no_terms", "manual_price"]

    chat.login(client, people["head"])
    assert codes(client.get(url).json()) == codes(sent)
    terms(cafe, kinds["opt"])
    assert codes(client.get(url).json()) == codes(sent)[1:]  # остальные причины на месте
    done = post_json(client, f"{url}/decide", {"approve": True}).json()
    # Запись решения — поводы на день решения: условия РОП уже задал.
    assert done["stage"] == "reserve" and codes(done) == codes(sent)[1:]


def test_deal_waits_for_the_terms_and_moves_on_with_them(client, people, kinds, cafe):
    """Окно велело менеджеру нажать «Первый заказ», а РОП не узнавал, что его ждут (T62, круг 73).

    РОП видит сделку в «Моём дне». Он задал условия клиента — сделка пошла дальше (D-256)."""
    at = {"stage_at": timezone.now(), "owner": people["manager"], "client": cafe}
    deal = Deal.objects.create(funnel="new_client", stage="terms", **at)
    growth = Deal.objects.create(funnel="growth", stage="trial", **at)
    Deal.objects.create(funnel="new_client", stage="terms", result="lost", **at)
    url, day = f"/api/v1/deals/{deal.pk}", "/api/v1/deals/my-day"

    def way(at=url):
        row = client.get(at).json()
        return row["next_stages"][-1], row["needs_terms"]

    def waits():
        found = client.get(day).json()
        assert found["totals"]["terms"] == len(found["terms"])
        return [row["id"] for row in found["terms"]]

    chat.login(client, people["manager"])
    assert way() == ("trial", "first_order")
    assert way(f"/api/v1/deals/{growth.pk}") == ("first_order", "")
    assert waits() == []
    chat.login(client, people["head"])
    assert way() == ("first_order", "first_order")
    assert waits() == [deal.pk]  # сделка чужая, вид «Мои»

    body = {"price_type_id": kinds["opt"].pk, "deferral_days": 0, "credit_limit": "0"}
    other = Client.objects.create(name="Проба цех", name_key="проба цех")
    early = Deal.objects.create(funnel="new_client", stage="offer", **{**at, "client": other})
    assert post_json(client, f"{API}/clients/{other.pk}/terms", body).status_code == 200
    early.refresh_from_db()
    deal.refresh_from_db()
    assert (early.stage, deal.stage) == ("offer", "terms")  # ранний этап и чужая сделка стоят
    Task.objects.create(deal=deal, kind="terms", assignee=people["manager"],
                        due_at=timezone.now())  # fmt: skip
    assert post_json(client, f"{API}/clients/{cafe.pk}/terms", body).status_code == 200
    task = Task.objects.get(deal=deal, kind="terms")
    assert (task.state, task.done_by) == ("done", people["head"])
    deal.refresh_from_db()
    growth.refresh_from_db()
    assert (deal.stage, growth.stage) == ("first_order", "trial")
    assert Deal.objects.get(result="lost").stage == "terms"
    log = AuditLog.objects.get(action="deals.stage_changed")
    assert (log.actor, log.data) == (people["head"], {"from": "terms", "to": "first_order",
                                                      "by": "terms"})  # fmt: skip
    assert waits() == []

    # Условия уже утверждены: дальше менеджер ведёт сам, РОП её в списке не видит.
    Deal.objects.filter(pk=deal.pk).update(stage="terms")
    assert waits() == []
    chat.login(client, people["manager"])
    assert way() == ("first_order", "")
    assert post_json(client, f"{url}/stage", {"stage": "first_order"}).status_code == 200


@pytest.mark.parametrize("stage", ["new", "offer", "first_order"])
def test_paid_and_shipped_order_wins_the_new_client_deal_at_any_stage(client, people, kinds, shop,
                                                                      cafe, stage):  # fmt: skip
    """Клиент купил сразу: сделка осталась «Новый лид» и требовала «Ответить клиенту» (D-253)."""
    deals = {
        funnel: Deal.objects.create(client=cafe, funnel=funnel, stage=at, owner=people["manager"],
                                    stage_at=timezone.now())
        for funnel, at in (("new_client", stage), ("growth", "idea"))
    }  # fmt: skip
    number = confirmed(client, people, kinds, shop, cafe)["id"]
    chat.login(client, people["accountant"])
    assert post_json(client, f"{API}/{number}/paid").status_code == 200
    Order.objects.filter(pk=number).update(stage="shipment")
    assert Deal.objects.get(pk=deals["new_client"].pk).result == "open"  # оплачен, не отгружен
    chat.login(client, people["storekeeper"])
    assert post_json(client, f"{API}/{number}/shipped").json()["stage"] == "closed"
    results = {funnel: Deal.objects.get(pk=row.pk).result for funnel, row in deals.items()}
    assert results == {"new_client": "won", "growth": "open"}


def confirmed(client, people, kinds, shop, cafe, **term):
    terms(cafe, kinds["opt"], **term)
    chat.login(client, people["manager"])
    order = new_order(client, cafe)
    change(client, order["id"], {"lines": [{"product_id": shop["glaze"].pk, "packs": "2"}]})
    order = post_json(client, f"{API}/{order['id']}/submit").json()
    assert order["stage"] == "reserve"
    return order


def test_prepaid_order_goes_documents_payment_shipment_and_closes(client, people, kinds, shop,
                                                                  cafe, gw, settings):  # fmt: skip
    make_line(people["manager"])
    chat.hook(client, chat.upsert("wa7", "IN-1"))
    deal = Deal.objects.create(client=cafe, funnel="new_client", stage="first_order",
                               owner=people["manager"], stage_at=timezone.now())  # fmt: skip
    order = confirmed(client, people, kinds, shop, cafe)
    number = order["id"]
    # Копия заказа клиенту для подтверждения: этап не меняется.
    long = post_json(client, f"{API}/{number}/send", {"caption": "я" * 1001})
    assert (long.status_code, long.json()) == (422, {"error": "too_long"})
    copy = post_json(client, f"{API}/{number}/send", {"caption": "Ваш заказ"}).json()
    assert copy["stage"] == "reserve" and copy["files"][0]["kind"] == "order"
    message = Message.objects.get(kind="file")
    assert message.media_name == f"Заказ {number}.pdf" and message.text == "Ваш заказ"
    assert message.dialog_id == Dialog.objects.get().pk
    assert jobs.work_once(chat.later()) is True
    assert gw.sent[-1][2:5] == ("file", "application/pdf", f"Заказ {number}.pdf")

    assert upload(client, number).status_code == 403  # документ кладёт бухгалтерия
    chat.login(client, people["accountant"])
    rows = client.get(f"{API}/attention").json()
    assert [(row["id"], row["reasons"]) for row in rows] == [(number, ["make_documents"])]
    for name, kind, data, code in (
        ("Счёт.exe", "invoice", b"MZ", "attachment_type"),
        ("Счёт.pdf", "receipt", b"%PDF", "bad_file_kind"),
        ("Счёт.pdf", "invoice", b"", "file_required"),
    ):
        assert upload(client, number, name, kind, data).json() == {"error": code}
    big = upload(client, number, data=b"0" * (16 * 1024 * 1024 + 1))
    assert big.json() == {"error": "file_too_big"}
    stored = Path(settings.MEDIA_ROOT) / "orders"
    assert len(list(stored.rglob("*.*"))) == 1  # только копия заказа: отказ не оставил файл
    order = upload(client, number).json()
    assert order["stage"] == "documents"
    assert order["actions"] == ["upload", "onec_bill", "onec_sale", "pay", "picking"]
    assert len(list(stored.rglob("*.*"))) == 2
    invoice = next(item for item in order["files"] if item["kind"] == "invoice")
    log = AuditLog.objects.get(action="orders.document_added")
    assert set(log.data) == {"file", "kind", "size"}  # имя файла в журнал не идёт

    chat.login(client, people["manager"])
    rows = client.get(f"{API}/attention").json()
    assert [(row["id"], row["reasons"]) for row in rows] == [(number, ["send_documents"])]
    again = post_json(client, f"{API}/{number}/send", {}).json()
    assert again["stage"] == "documents"  # копия заказа — не документ 1С: этап тот же
    order = post_json(client, f"{API}/{number}/send", {"file_id": invoice["id"]}).json()
    assert order["stage"] == "payment"  # предоплата: документы у клиента, ждём оплату
    sent = next(item for item in order["files"] if item["id"] == invoice["id"])
    assert sent["sent_by"] == "Тимур" and sent["state"] == "queued"
    assert post_json(client, f"{API}/{number}/paid").status_code == 403

    chat.login(client, people["storekeeper"])
    rows = client.get(f"{API}/attention").json()  # ещё не оплачен: склад только собирает
    assert [(row["id"], row["reasons"]) for row in rows] == [(number, ["pack"])]
    chat.login(client, people["accountant"])
    order = post_json(client, f"{API}/{number}/paid").json()
    assert order["stage"] == "shipment" and order["paid_by"] == "acc@example.kz"
    assert post_json(client, f"{API}/{number}/paid").json() == {"error": "bad_stage"}

    chat.login(client, people["storekeeper"])
    rows = client.get(f"{API}/attention").json()
    assert [(row["id"], row["reasons"], row["total"]) for row in rows] == [
        (number, ["pack", "ship"], None)
    ]
    seen = client.get(f"{API}/{number}").json()
    assert seen["total"] is None and seen["lines_items"][0]["price"] is None  # склад без цен
    assert seen["actions"] == ["pack", "missing", "ship", "picking"]
    sheet = client.get(f"{API}/{number}/picking")
    assert sheet.status_code == 200 and sheet.getvalue()[:4] == b"%PDF"
    assert "attachment" in sheet["Content-Disposition"]
    order = post_json(client, f"{API}/{number}/shipped", {"note": "Забрал водитель"}).json()
    assert (order["stage"], order["shipped_by"], order["ship_note"]) == (
        "closed", "store@example.kz", "Забрал водитель"
    )  # fmt: skip
    deal.refresh_from_db()
    assert deal.result == "won"  # условие воронки 1: заказ отгружен и оплачен
    assert AuditLog.objects.filter(action="orders.closed").count() == 1
    assert post_json(client, f"{API}/{number}/shipped").json() == {"error": "bad_stage"}


def test_debt_in_1c_is_a_fact_of_the_check_and_of_the_card(client, people, kinds, shop, cafe):
    """T71: по 1С клиент должен больше, чем по заказам CRM. Заказ это не держит (D-316)."""
    from apps.ledger.models import Counterparty
    from apps.onec.models import ConnectorToken, SyncRun

    order = confirmed(client, people, kinds, shop, cafe, deferral_days=7,
                      credit_limit=Decimal("100000"))  # fmt: skip
    chat.login(client, people["manager"])

    def card():
        found = client.get(f"{API}/clients/{cafe.pk}").json()
        return found["onec_debt"], found["onec_debt_second"], found["onec_debt_at"]

    def fact():
        found = client.get(f"{API}/{draft['id']}").json()["checks"]
        return next((item for item in found if item["code"] == "onec_debt"), None)

    draft = new_order(client, cafe)
    assert card() == (None, None, None) and fact() is None  # 1С о долге молчит
    row = Counterparty.objects.create(onec_ref="buyer-1", name="Кафе", client=cafe, owed=0)
    assert card() == ("0.00", None, None) and fact() is None
    Counterparty.objects.filter(pk=row.pk).update(owed=1)
    assert fact() == {"code": "onec_debt", "level": "info", "sum": "1.00", "at": None}
    token = ConnectorToken.objects.create(name="офис", token_hash="x")
    moment = timezone.now().replace(microsecond=0)
    SyncRun.objects.create(run="r1", token=token, finished_at=moment)
    Counterparty.objects.filter(pk=row.pk).update(owed=None)
    assert card() == (None, None, None)  # часа без числа нет
    Counterparty.objects.filter(pk=row.pk).update(owed=Decimal("-500"))
    assert card()[0] == "-500.00" and fact() is None  # аванс — не долг
    Counterparty.objects.filter(pk=row.pk).update(owed=Decimal("0.01"))
    assert fact()["sum"] == "0.01"
    # Отгрузили на 26 000: столько же в 1С — нового 1С не говорит, на тиын больше — говорит.
    Order.objects.filter(pk=order["id"]).update(stage="payment", shipped_at=timezone.now())
    assert client.get(f"{API}/clients/{cafe.pk}").json()["debt"] == "26000.00"
    Counterparty.objects.filter(pk=row.pk).update(owed=Decimal("26000"))
    assert fact() is None
    Counterparty.objects.create(base="second", onec_ref="buyer-1", name="Кафе", client=cafe,
                                owed=Decimal("26000.01"))  # fmt: skip
    assert card()[:2] == ("26000.00", "26000.01")
    assert parse_datetime(card()[2]) == moment
    found = fact()
    assert (found["level"], found["sum"]) == ("info", "26000.01")
    assert parse_datetime(found["at"]) == moment
    assert client.get(f"{API}/clients/{cafe.pk}").json()["free_limit"] == "74000.00"
    # Факт заказ не держит: он идёт в резерв без решения РОП.
    change(client, draft["id"], {"lines": [{"product_id": shop["salt"].pk, "quantity": "1"}]})
    sent = post_json(client, f"{API}/{draft['id']}/submit").json()
    assert sent["stage"] == "reserve"
    assert "onec_debt" in codes(sent)
    # Склад сумм не видит.
    chat.login(client, people["storekeeper"])
    assert client.get(f"{API}/{draft['id']}").json()["checks"] == []


def test_deferred_order_ships_first_then_waits_for_payment_and_goes_overdue(client, people, kinds,
                                                                           shop, cafe):  # fmt: skip
    order = confirmed(client, people, kinds, shop, cafe, deferral_days=7,
                      credit_limit=Decimal("100000"))  # fmt: skip
    number = order["id"]
    assert post_json(client, f"{API}/{number}/handed").json() == {"error": "bad_stage"}
    chat.login(client, people["accountant"])
    upload(client, number, "Накладная.pdf", "waybill")
    chat.login(client, people["manager"])
    order = post_json(client, f"{API}/{number}/handed").json()  # бумага с водителем
    assert order["stage"] == "shipment"  # отсрочка: отгрузка до оплаты
    chat.login(client, people["storekeeper"])
    order = post_json(client, f"{API}/{number}/shipped").json()
    assert order["stage"] == "payment"
    assert order["due_on"] == str(timezone.localdate() + timedelta(days=7))
    assert order["reserved_until"] is None

    chat.login(client, people["manager"])
    summary = client.get(f"{API}/clients/{cafe.pk}").json()
    assert (summary["debt"], summary["overdue"], summary["overdue_orders"]) == ("26000.00", "0", 0)
    # Свободный лимит в карточке клиента (A-035): лимит 100 000 минус долг 26 000.
    assert summary["free_limit"] == "74000.00"
    Order.objects.filter(pk=number).update(due_on=timezone.localdate())
    assert client.get(f"{API}/attention").json() == []  # срок сегодня — ещё не просрочка
    assert client.get(f"{API}/clients/{cafe.pk}").json()["overdue_orders"] == 0
    assert post_json(client, f"{API}/{number}/reserve").json() == {"error": "bad_stage"}
    Order.objects.filter(pk=number).update(due_on=timezone.localdate() - timedelta(days=1))
    rows = client.get(f"{API}/attention").json()
    assert [(row["id"], row["reasons"]) for row in rows] == [(number, ["overdue"])]
    late = new_order(client, cafe)
    late = change(client, late["id"], {"lines": [{"product_id": shop["salt"].pk,
                                                  "quantity": "1"}]}).json()  # fmt: skip
    # Черновик не отгружен: долг клиента он не меняет.
    assert client.get(f"{API}/clients/{cafe.pk}").json()["debt"] == "26000.00"
    overdue = next(item for item in late["checks"] if item["code"] == "overdue")
    assert (overdue["orders"], overdue["sum"], overdue["level"]) == (1, "26000.00", "approval")
    # Долг 26 000 + новый заказ 100,50 в лимите 100 000: проверка лимита молчит.
    assert "credit_limit" not in codes(late)

    chat.login(client, people["accountant"])
    order = post_json(client, f"{API}/{number}/paid").json()
    assert order["stage"] == "closed"
    chat.login(client, people["manager"])
    late = client.get(f"{API}/{late['id']}").json()
    assert "overdue" not in codes(late)


def test_an_order_with_two_reasons_waits_as_one_card(client, people, cafe):
    """Документы ждут отправки, и резерв снят: заказ 1, карточка 1, число у раздела — 1."""
    now = timezone.now()
    order = Order.objects.create(client=cafe, owner=people["manager"], stage="documents",
                                 stage_at=now, reserve_released_at=now)  # fmt: skip
    chat.login(client, people["manager"])
    rows = client.get(f"{API}/attention").json()
    assert [(row["id"], row["reasons"]) for row in rows] == [
        (order.pk, ["send_documents", "reserve_released"])
    ]
    assert client.get(f"{API}/counts").json()["attention"] == 1


def test_reserve_expires_and_the_manager_extends_it(client, people, kinds, shop, cafe):
    order = confirmed(client, people, kinds, shop, cafe)
    number = order["id"]
    Order.objects.filter(pk=number).update(reserved_until=timezone.now() - timedelta(minutes=1))
    other = Order.objects.create(client=cafe, owner=people["manager"], stage="payment",
                                 stage_at=timezone.now(), paid_at=timezone.now(),
                                 reserved_until=timezone.now() - timedelta(minutes=1))  # fmt: skip
    service._reserve_job({})
    row = Order.objects.get(pk=number)
    assert row.reserved_until is None and row.reserve_released_at is not None
    other.refresh_from_db()
    assert other.reserve_released_at is None  # оплаченный заказ резерв не теряет
    assert AuditLog.objects.filter(action="orders.reserve_released").count() == 1
    rows = client.get(f"{API}/attention").json()
    assert [(row["id"], row["reasons"]) for row in rows] == [
        (number, ["make_documents", "reserve_released"])
    ]
    order = post_json(client, f"{API}/{number}/reserve").json()
    assert order["reserved_until"] and order["reserve_released"] is False
    rows = client.get(f"{API}/attention").json()
    assert [row["reasons"] for row in rows] == [["make_documents"]]
    Order.objects.filter(pk=number).update(reserved_until=None, reserve_released_at=timezone.now())
    post_json(client, f"{API}/{number}/draft")
    again = post_json(client, f"{API}/{number}/submit").json()
    assert again["stage"] == "reserve" and again["reserve_released"] is False


def test_cancel_and_return_to_draft_follow_the_stage(client, people, kinds, shop, cafe,
                                                     warehouse):  # fmt: skip
    order = confirmed(client, people, kinds, shop, cafe)
    number = order["id"]
    back = post_json(client, f"{API}/{number}/draft").json()
    assert back["stage"] == "draft" and back["reserved_until"] is None
    assert post_json(client, f"{API}/{number}/cancel", {"reason": "why"}).json() == {
        "error": "bad_reason"
    }
    done = post_json(client, f"{API}/{number}/cancel",
                     {"reason": "client_refused", "note": "Передумал"}).json()  # fmt: skip
    assert (done["stage"], done["cancel_reason"], done["actions"]) == (
        "cancelled", "client_refused", ["repeat"]
    )  # fmt: skip
    assert post_json(client, f"{API}/{number}/cancel", {"reason": "other"}).json() == {
        "error": "bad_stage"
    }
    assert post_json(client, f"{API}/{number}/send", {}).json() == {"error": "bad_stage"}

    second = confirmed(client, people, kinds, shop, Client.objects.create(name="Б", name_key="б"))
    chat.login(client, people["accountant"])
    post_json(client, f"{API}/{second['id']}/paid")
    chat.login(client, people["manager"])
    paid = client.get(f"{API}/{second['id']}").json()
    assert paid["stage"] == "reserve"
    assert paid["actions"] == ["ask_cancel", "extend", "reduce", "onec_sale", "send", "repeat",
                               "shipping"]  # fmt: skip
    assert post_json(client, f"{API}/{second['id']}/cancel", {"reason": "other"}).json() == {
        "error": "bad_stage"
    }  # оплаченный заказ: возврат денег — решение людей, не кнопка отмены
    assert post_json(client, f"{API}/{second['id']}/draft").json() == {"error": "bad_stage"}


def test_prepaid_order_paid_early_goes_straight_to_shipment(client, people, kinds, shop, cafe,
                                                            settings):  # fmt: skip
    order = confirmed(client, people, kinds, shop, cafe)
    number = order["id"]
    chat.login(client, people["accountant"])
    early = post_json(client, f"{API}/{number}/paid").json()
    assert early["stage"] == "reserve"
    assert early["actions"] == ["upload", "onec_sale", "unpay", "picking"]
    upload(client, number)
    chat.login(client, people["manager"])
    order = post_json(client, f"{API}/{number}/handed").json()
    assert order["stage"] == "shipment"  # оплата пришла раньше: этап оплаты не нужен

    # Документ в черновик: отказ, файл на диске не остаётся.
    draft = new_order(client, cafe)
    chat.login(client, people["accountant"])
    assert upload(client, draft["id"]).json() == {"error": "bad_stage"}
    stored = [path.name for path in (Path(settings.MEDIA_ROOT) / "orders").rglob("*.*")]
    assert len(stored) == 1  # только счёт заказа выше


# --- Повтор и частые товары ------------------------------------------------------------------


def test_draft_names_the_line_whose_product_left_the_catalog(client, people, kinds, shop, cafe):
    """Отказ «Уберите строку» не говорил какую, а «Отправить» пропускало такой заказ (круг 60)."""
    terms(cafe, kinds["opt"])
    chat.login(client, people["manager"])
    order = new_order(client, cafe)
    both = [
        {"product_id": shop["glaze"].pk, "packs": "2"},
        {"product_id": shop["salt"].pk, "quantity": "3"},
    ]
    order = change(client, order["id"], {"lines": both}).json()
    assert [line["gone"] for line in order["lines_items"]] == [False, False]
    assert "product_gone" not in codes(order)
    Product.objects.filter(pk=shop["salt"].pk).update(is_active=False)
    order = client.get(f"{API}/{order['id']}").json()
    assert [line["gone"] for line in order["lines_items"]] == [False, True]
    assert {"code": "product_gone", "lines": 1, "level": "block"} in order["checks"]
    assert change(client, order["id"], {"lines": both}).json() == {"error": "bad_product"}
    assert post_json(client, f"{API}/{order['id']}/submit").json() == {"error": "order_blocked"}
    # Строку убрали: заказ уходит.
    order = change(client, order["id"], {"lines": both[:1]}).json()
    assert "product_gone" not in codes(order)
    assert post_json(client, f"{API}/{order['id']}/submit").json()["stage"] == "reserve"
    # Отправленный заказ прежний товар держит: пометки и запрета нет.
    Product.objects.filter(pk=shop["glaze"].pk).update(is_active=False)
    order = client.get(f"{API}/{order['id']}").json()
    assert [line["gone"] for line in order["lines_items"]] == [False]


def reprice(product, kind, value):
    Price.objects.filter(product=product, price_type=kind).update(value=Decimal(value))


def draft_of_two(client, cafe, kinds, shop):
    """Черновик в пределах условий: глазурь 26 кг по 1000 и соль 3 кг по 100,50."""
    terms(cafe, kinds["opt"])
    order = new_order(client, cafe)
    return change(client, order["id"], {"lines": [
        {"product_id": shop["glaze"].pk, "packs": "2"},
        {"product_id": shop["salt"].pk, "quantity": "3"},
    ]}).json()  # fmt: skip


def test_old_draft_waits_for_a_choice_when_the_1c_price_moved(client, people, kinds, shop, cafe):
    """Черновик лежал, цена в 1С выросла: заказ молча уходил по старой цене (круг 81)."""
    chat.login(client, people["manager"])
    order = draft_of_two(client, cafe, kinds, shop)
    assert codes(order) == ["stock_unknown"] and order["total"] == "26301.50"
    url = f"{API}/{order['id']}"
    reprice(shop["glaze"], kinds["opt"], "1100")
    order = client.get(url).json()
    assert [(row["price"], row["price_now"]) for row in order["lines_items"]] == [
        ("1000.00", "1100.00"), ("100.50", None),
    ]  # fmt: skip
    assert order["checks"][0] == {"code": "price_changed", "lines": 1, "level": "block"}
    assert post_json(client, f"{url}/submit").json() == {"error": "order_blocked"}
    # Правка другой строки цену глазури не трогает: раньше она менялась молча.
    lines = [{"product_id": shop["glaze"].pk, "packs": "2"},
             {"product_id": shop["salt"].pk, "quantity": "4"}]  # fmt: skip
    order = change(client, order["id"], {"lines": lines}).json()
    assert (order["total"], order["lines_items"][0]["price_now"]) == ("26402.00", "1100.00")
    assert order["lines_items"][0]["list_price"] == "1000.00"  # экран считает сумму по ней
    # «Взять новые цены»: экран шлёт черновик целиком, тип цен в нём прежний.
    order = change(client, order["id"], {"lines": lines, "price_type_id": kinds["opt"].pk,
                                         "fresh_prices": True}).json()  # fmt: skip
    assert (order["total"], order["lines_items"][0]["price"]) == ("29002.00", "1100.00")
    assert order["lines_items"][0]["price_now"] is None and codes(order) == ["stock_unknown"]
    assert post_json(client, f"{url}/submit").json()["stage"] == "reserve"


def unit(product, name):
    Product.objects.filter(pk=product.pk).update(unit=name, pack_size=None, pack_unit="")


def test_new_1c_unit_stops_the_order_until_a_person_counts_again(client, people, kinds, shop,
                                                                 cafe):  # fmt: skip
    """1С сменила «кг» на «шт»: 26 кг молча становились 26 шт (круг 86)."""
    chat.login(client, people["manager"])
    order = draft_of_two(client, cafe, kinds, shop)
    url = f"{API}/{order['id']}"
    unit(shop["salt"], "КГ.")  # то же самое другими буквами — не смена
    assert codes(client.get(url).json()) == ["stock_unknown"]
    unit(shop["glaze"], "шт")
    order = client.get(url).json()
    assert [(row["unit"], row["unit_now"]) for row in order["lines_items"]] == [
        ("кг", "шт"), ("кг", None),
    ]  # fmt: skip
    assert order["checks"][0] == {"code": "unit_changed", "lines": 1, "level": "block"}
    assert post_json(client, f"{url}/submit").json() == {"error": "order_blocked"}
    # Окно открыто с прежней единицей: правка заметки не превращает 26 кг в 26 шт.
    glaze = {"product_id": shop["glaze"].pk, "packs": "2", "quantity": "26", "unit": "кг"}
    order = change(client, order["id"], {"note": "к 10:00", "lines": [glaze]}).json()
    line = order["lines_items"][0]
    assert (line["unit"], line["unit_now"], line["packs"], line["quantity"]) == (
        "кг", "шт", None, "26.000"
    )  # fmt: skip
    # Человек увидел «шт» и ввёл число заново. Чужую единицу окно не навяжет.
    for sent in ("шт", "ведро", None):
        lines = [{"product_id": shop["glaze"].pk, "quantity": "2", "unit": sent}]
        order = change(client, order["id"], {"lines": lines}).json()
        assert [(row["unit"], row["unit_now"]) for row in order["lines_items"]] == [("шт", None)]
    assert codes(order) == ["stock_unknown"]
    # Штуки дробными не бывают.
    lines = [{"product_id": shop["glaze"].pk, "quantity": "1.5"},
             {"product_id": shop["salt"].pk, "quantity": "1.5"}]  # fmt: skip
    order = change(client, order["id"], {"lines": lines}).json()
    assert order["checks"][0] == {"code": "whole_pieces", "lines": 1, "level": "block"}


def test_new_1c_unit_after_the_submit_stops_the_approval_and_the_waybill(client, people, kinds,
                                                                         shop, cafe):  # fmt: skip
    chat.login(client, people["manager"])
    order = draft_of_two(client, cafe, kinds, shop)
    url = f"{API}/{order['id']}"
    assert post_json(client, f"{url}/submit").json()["stage"] == "reserve"
    cafe.onec_ref = "d6ebc096-ee57-11f1-9c1a-b047e9c3b29c"
    cafe.save()
    unit(shop["glaze"], "шт")
    assert client.get(url).json()["lines_items"][0]["unit_now"] == "шт"
    assert post_json(client, f"{url}/onec-sale").json() == {"error": "unit_changed"}
    Order.objects.filter(pk=order["id"]).update(stage="check")
    chat.login(client, people["head"])
    assert post_json(client, f"{url}/decide", {"approve": True}).json() == {
        "error": "approve_blocked"
    }
    # Документ уже есть: единицу строки больше никто не сверяет.
    Order.objects.filter(pk=order["id"]).update(stage="documents")
    assert client.get(url).json()["lines_items"][0]["unit_now"] is None


def test_repeat_of_an_old_order_remembers_its_unit(client, people, kinds, shop, cafe):
    chat.login(client, people["manager"])
    first = draft_of_two(client, cafe, kinds, shop)
    unit(shop["glaze"], "шт")
    again = new_order(client, cafe, repeat_of=first["id"])
    assert [(row["quantity"], row["unit"], row["unit_now"]) for row in again["lines_items"]] == [
        ("26.000", "кг", "шт"), ("3.000", "кг", None),
    ]  # fmt: skip


def test_new_pack_size_keeps_the_amount_the_person_saw(client, people, kinds, shop, cafe):
    """Черновик «2 × 13 кг = 26 кг», фасовку в 1С исправили на 10 кг: правка заметки давала
    20 кг, а на экране стояло 26."""
    chat.login(client, people["manager"])
    order = draft_of_two(client, cafe, kinds, shop)
    glaze = {"product_id": shop["glaze"].pk, "packs": "2", "quantity": "26", "unit": "кг"}

    def saved(body):
        line = change(client, order["id"], {"lines": [body]}).json()["lines_items"][0]
        return line["packs"], line["quantity"]

    assert saved(glaze) == ("2.000", "26.000")
    Product.objects.filter(pk=shop["glaze"].pk).update(pack_size=Decimal("10"))
    assert saved(glaze) == (None, "26.000")
    assert saved({**glaze, "quantity": "20"}) == ("2.000", "20.000")
    assert saved({**glaze, "quantity": None}) == ("2.000", "20.000")


def test_a_price_that_appeared_is_not_a_changed_one(client, people, kinds, shop, cafe):
    """Цены не было, и прежней цены у строки нет: выбирать не из чего. Правка берёт новую."""
    terms(cafe, kinds["opt"])
    chat.login(client, people["manager"])
    order = new_order(client, cafe)
    lines = {"lines": [{"product_id": shop["free"].pk, "quantity": "2"}]}
    assert codes(change(client, order["id"], lines).json())[0] == "no_price"
    Price.objects.create(product=shop["free"], price_type=kinds["opt"], value=Decimal(500),
                         currency="KZT", period=date(2026, 12, 1))  # fmt: skip
    order = client.get(f"{API}/{order['id']}").json()
    assert codes(order)[0] == "no_price" and "price_changed" not in codes(order)
    assert order["lines_items"][0]["price_now"] is None
    assert change(client, order["id"], lines).json()["total"] == "1000.00"


def test_the_old_price_stays_only_with_the_sales_head(client, people, kinds, shop, cafe):
    """«Оставить прежние»: цена становится ценой вне прайса, и её решает РОП."""
    chat.login(client, people["manager"])
    order = draft_of_two(client, cafe, kinds, shop)
    reprice(shop["glaze"], kinds["opt"], "1100")
    order = change(client, order["id"], {"lines": [
        {"product_id": shop["glaze"].pk, "packs": "2", "price": "1000"},
        {"product_id": shop["salt"].pk, "quantity": "3"},
    ]}).json()  # fmt: skip
    first = order["lines_items"][0]
    assert (first["price"], first["list_price"], first["price_now"]) == ("1000.00", "1100.00", None)
    assert codes(order) == ["manual_price", "stock_unknown"]
    assert post_json(client, f"{API}/{order['id']}/submit").json()["stage"] == "check"


def test_a_price_that_left_the_price_list_goes_to_the_sales_head(client, people, kinds, shop,
                                                                cafe):  # fmt: skip
    chat.login(client, people["manager"])
    order = draft_of_two(client, cafe, kinds, shop)
    Price.objects.filter(product=shop["glaze"]).delete()
    order = client.get(f"{API}/{order['id']}").json()
    assert order["checks"][0] == {"code": "manual_price", "lines": 1, "level": "approval"}
    assert order["lines_items"][0]["price_now"] is None
    # Правка строк берёт прайс как есть: цены нет — её вводит человек.
    order = change(client, order["id"], {"lines": [{"product_id": shop["glaze"].pk,
                                                    "packs": "2"}]}).json()  # fmt: skip
    assert order["checks"][0] == {"code": "no_price", "lines": 1, "level": "block"}


def test_the_sales_head_decides_by_the_checks_of_today(client, people, kinds, shop, cafe):
    """РОП решал по проверке дня отправки: за это время росли долг и цена, товар снимали."""
    known = terms(cafe, kinds["opt"], deferral_days=14, credit_limit=Decimal(100000))
    chat.login(client, people["manager"])
    order = new_order(client, cafe)
    change(client, order["id"], {"lines": [
        {"product_id": shop["glaze"].pk, "packs": "2"},
        {"product_id": shop["salt"].pk, "quantity": "3", "price": "90"},
    ]})  # fmt: skip
    url = f"{API}/{order['id']}"
    sent = post_json(client, f"{url}/submit").json()
    assert (sent["stage"], codes(sent)) == ("check", ["manual_price", "stock_unknown"])

    reprice(shop["glaze"], kinds["opt"], "1100")
    Terms.objects.filter(pk=known.pk).update(credit_limit=Decimal(1000))
    chat.login(client, people["head"])
    order = client.get(url).json()
    assert [(item["code"], item["level"]) for item in order["checks"]] == [
        ("price_changed", "approval"), ("manual_price", "approval"),
        ("credit_limit", "approval"), ("stock_unknown", "info"),
    ]  # fmt: skip
    assert order["lines_items"][0]["price_now"] == "1100.00"

    Product.objects.filter(pk=shop["salt"].pk).update(is_active=False)
    refused = post_json(client, f"{url}/decide", {"approve": True})
    assert (refused.status_code, refused.json()) == (422, {"error": "approve_blocked"})
    assert client.get(url).json()["stage"] == "check"
    Product.objects.filter(pk=shop["salt"].pk).update(is_active=True)
    done = post_json(client, f"{url}/decide", {"approve": True}).json()
    assert done["stage"] == "reserve" and done["lines_items"][0]["price"] == "1000.00"
    # Запись помнит, что РОП видел, когда согласовал. В резерве цена уже решена.
    assert codes(done) == ["price_changed", "manual_price", "credit_limit", "stock_unknown"]
    assert done["lines_items"][0]["price_now"] is None
    log = AuditLog.objects.get(action="orders.approved")
    assert log.data["checks"] == codes(done)


def test_no_reason_left_and_the_record_keeps_why_the_order_came(client, people, kinds, shop, cafe):
    chat.login(client, people["manager"])
    order = new_order(client, cafe)
    row = {"product_id": shop["glaze"].pk, "packs": "1"}
    change(client, order["id"], {"price_type_id": kinds["opt"].pk, "lines": [row]})
    url = f"{API}/{order['id']}"
    sent = post_json(client, f"{url}/submit").json()
    assert codes(sent) == ["no_terms", "stock_unknown"]
    chat.login(client, people["head"])
    terms(cafe, kinds["opt"])
    assert codes(client.get(url).json()) == ["stock_unknown"]
    done = post_json(client, f"{url}/decide", {"approve": True}).json()
    assert done["stage"] == "reserve" and codes(done) == ["no_terms", "stock_unknown"]


def test_the_new_price_is_hidden_from_roles_without_prices(client, people, kinds, shop, cafe):
    chat.login(client, people["manager"])
    order = Order.objects.get(pk=draft_of_two(client, cafe, kinds, shop)["id"])
    reprice(shop["glaze"], kinds["opt"], "1100")
    moved = service.new_prices(order, list(order.lines.all()))
    assert moved == {shop["glaze"].pk: Decimal(1100)}
    line = order.lines.first()
    assert service._line_out(line, moved=moved)["price_now"] == Decimal(1100)
    assert service._line_out(line, prices=False, moved=moved)["price_now"] is None


def test_repeat_order_takes_current_prices_and_skips_gone_products(client, people, kinds, shop,
                                                                   cafe):  # fmt: skip
    terms(cafe, kinds["opt"])
    chat.login(client, people["manager"])
    first = new_order(client, cafe)
    change(client, first["id"], {"docs": "without", "lines": [
        {"product_id": shop["glaze"].pk, "packs": "2"},
        {"product_id": shop["salt"].pk, "quantity": "3"},
        {"product_id": shop["spice"].pk, "packs": "4"},
    ]})  # fmt: skip
    post_json(client, f"{API}/{first['id']}/submit")
    Price.objects.filter(product=shop["glaze"], price_type=kinds["opt"]).update(value=1100)
    Product.objects.filter(pk=shop["salt"].pk).update(is_active=False)
    Product.objects.filter(pk=shop["spice"].pk).update(pack_size=None, pack_unit="")
    again = new_order(client, cafe, repeat_of=first["id"])
    assert (again["skipped"], again["repeat_of"], again["docs"]) == (1, first["id"], "without")
    glaze, spice = again["lines_items"]
    assert (glaze["packs"], glaze["quantity"], glaze["price"]) == ("2.000", "26.000", "1100.00")
    # Упаковки больше нет: прежнее количество в кг остаётся.
    assert (spice["packs"], spice["quantity"]) == (None, "2.000")
    assert again["total"] == "36600.00"
    other = Client.objects.create(name="Другой", name_key="другой")
    assert post_json(client, API, {"client_id": other.pk, "repeat_of": first["id"]}).json() == {
        "error": "bad_order"
    }
    summary = client.get(f"{API}/clients/{cafe.pk}").json()
    assert [row["product_id"] for row in summary["frequent"]] == [shop["glaze"].pk,
                                                                 shop["spice"].pk]  # fmt: skip
    assert summary["frequent"][0]["packs"] == "2.000"
    assert summary["frequent"][0]["orders"] == 1  # черновик повтора не считается
    assert [row["id"] for row in summary["orders"]] == [again["id"], first["id"]]


# --- Права и видимость -----------------------------------------------------------------------


def test_client_card_names_all_orders_the_person_sees(client, people, cafe):
    """Карточка показывала 5 последних заказов и молчала об остальных (T62, круг 66). Число — только
    о заказах, которые видит этот сотрудник: чужие менеджеру не считаются."""

    def add(buyer, owner):
        return Order.objects.create(client=buyer, owner=people[owner], stage_at=timezone.now())

    own = [add(cafe, "manager") for _ in range(6)]
    add(cafe, "head")
    add(Client.objects.create(name="Другой", name_key="другой"), "manager")
    chat.login(client, people["manager"])
    shown = client.get(f"{API}/clients/{cafe.pk}").json()
    assert shown["orders_total"] == 6
    assert [row["id"] for row in shown["orders"]] == [row.pk for row in own[:0:-1]]
    rest = client.get(f"{API}/list", {"client_id": cafe.pk, "offset": 5}).json()
    assert (rest["total"], [row["id"] for row in rest["items"]]) == (6, [own[0].pk])
    chat.login(client, people["head"])
    assert client.get(f"{API}/clients/{cafe.pk}").json()["orders_total"] == 7


def test_each_role_sees_and_does_only_its_part(client, people, kinds, shop, cafe):
    order = confirmed(client, people, kinds, shop, cafe)
    number = order["id"]
    draft = new_order(client, cafe)
    chat.login(client, people["other"])
    assert client.get(f"{API}/{number}").json() == {"error": "not_found"}
    assert client.get(f"{API}/list").json()["total"] == 0
    chat.login(client, people["lead"])
    rows = client.get(f"{API}/list").json()["items"]  # руководитель группы видит все
    assert [row["id"] for row in rows] == [draft["id"], number]  # новые первыми
    lead_view = client.get(f"{API}/{draft['id']}").json()
    assert lead_view["actions"] == ["edit", "submit", "cancel", "send", "shipping"]
    chat.login(client, people["accountant"])
    seen = client.get(f"{API}/{draft['id']}").json()
    assert seen["total"] == "0.00" and seen["actions"] == []
    assert change(client, draft["id"], {"note": "x"}).status_code == 403
    assert post_json(client, API, {"client_id": cafe.pk}).status_code == 403
    chat.login(client, people["storekeeper"])
    assert client.get(f"{API}/{draft['id']}").json() == {"error": "not_found"}  # черновик скрыт
    assert client.get(f"{API}/list").json()["total"] == 1
    assert client.get(f"{API}/list").json()["counts"]["reserve"]["sum"] is None
    assert post_json(client, f"{API}/{number}/shipped").json() == {"error": "bad_stage"}
    chat.login(client, people["marketer"])
    assert client.get(f"{API}/list").status_code == 403  # нет раздела «Заказы»
    chat.login(client, people["director"])
    assert client.get(f"{API}/list").json()["total"] == 2
    assert post_json(client, API, {"client_id": cafe.pk}).status_code == 403  # директор не собирает
    assert client.get(f"{API}/list?stage=nope").json() == {"error": "bad_stage"}
    assert client.get(f"{API}/list?q=№ {number}").json()["total"] == 1
    assert client.get(f"{API}/list?q=кондит&stage=draft").json()["total"] == 1
    # Строка заказа ищется тем, что в ней видно (T62): номер с экрана, менеджер, телефон клиента.
    staff = people["manager"]
    staff.first_name, staff.last_name = "Дана", "Серікқызы"
    staff.save()
    Contact.objects.create(client=cafe, phone="+77015550011")
    Contact.objects.create(client=cafe, phone="+77015550022")  # 2 телефона — не 2 строки
    for text, total in ((f"Заказ № {number}", 1), ("серикк дана", 2), ("дана нурлан", 0),
                        ("8 701 555 00", 2), ("8 701 555 00 33", 0), ("5550", 0)):  # fmt: skip
        assert client.get(f"{API}/list", {"q": text}).json()["total"] == total, text
    # Склад телефонов не видит: поиск не подтверждает ему, чей это номер. Имя клиента работает.
    chat.login(client, people["storekeeper"])
    for text, total in (("8 701 555 00 11", 0), ("кондит", 1)):
        assert client.get(f"{API}/list", {"q": text}).json()["total"] == total, text
        assert len(client.get("/api/v1/stock/orders", {"q": text}).json()["items"]) == total, text
    chat.login(client, people["director"])
    # «²» — не цифра для int(), 20 цифр — больше bigint: поиск отвечает, а не падает.
    assert client.get(f"{API}/list", {"q": "²"}).json()["total"] == 0
    assert client.get(f"{API}/list", {"q": "№ " + "9" * 20}).json()["total"] == 0


# --- Файлы ------------------------------------------------------------------------------------


def test_order_copy_and_picking_list_have_the_right_content(client, people, kinds, shop, cafe,
                                                            warehouse):  # fmt: skip
    import pypdf

    order = confirmed(client, people, kinds, shop, cafe)
    copy = client.get(f"{API}/{order['id']}/copy")
    pages = pypdf.PdfReader(io.BytesIO(copy.getvalue())).pages
    text = "".join(page.extract_text() for page in pages)
    assert f"Заказ № {order['id']}" in text and "Проба кондитерская" in text
    assert "2 × 13 кг = 26 кг" in text and "26 000" in text and "предоплата" in text
    assert client.get(f"{API}/{order['id']}/picking").status_code == 403  # лист сборки — склад
    chat.login(client, people["storekeeper"])
    sheet = client.get(f"{API}/{order['id']}/picking")
    pages = pypdf.PdfReader(io.BytesIO(sheet.getvalue())).pages
    text = "".join(page.extract_text() for page in pages)
    assert "Склад с документами" in text and "P-1" in text and "26 000" not in text


def test_sales_marks_shipment_while_the_warehouse_works_outside_the_crm(client, people, kinds,
                                                                        shop, cafe):  # fmt: skip
    """Склад пока вне CRM (S65, D-148): «Отгружен» и «Товара нет» отмечает тот, кто ведёт заказ.

    РОП включает склад: эти отметки снова делает только склад. Сделанное для склада осталось."""
    order = confirmed(client, people, kinds, shop, cafe, deferral_days=7,
                      credit_limit=Decimal("100000"))  # fmt: skip
    number, line = order["id"], order["lines_items"][0]["id"]
    assert client.get(f"{API}/setup").json()["warehouse_active"] is False
    assert "missing" in order["actions"] and "picking" in order["actions"]
    # Чужой менеджер заказ не видит и отметить не может.
    chat.login(client, people["other"])
    assert post_json(client, f"{API}/{number}/missing", {"line_id": line}).status_code == 404
    chat.login(client, people["manager"])
    marked = post_json(client, f"{API}/{number}/missing", {"line_id": line, "note": "Нет"}).json()
    assert marked["lines_items"][0]["missing"] is True
    chat.login(client, people["purchaser"])
    assert [row["line_id"] for row in client.get(f"{API}/purchases").json()] == [line]
    chat.login(client, people["manager"])
    found = post_json(client, f"{API}/{number}/missing", {"line_id": line, "missing": False})
    assert found.json()["lines_items"][0]["missing"] is False

    to_shipment(client, people, number)
    rows = client.get(f"{API}/attention").json()
    assert [row["reasons"] for row in rows if row["id"] == number] == [["ship"]]
    assert "ship" in client.get(f"{API}/{number}").json()["actions"]
    # Товара нет: отгрузку сервер не примет, поэтому не предлагает и не зовёт отгружать (T62).
    short = post_json(client, f"{API}/{number}/missing", {"line_id": line}).json()
    assert "ship" not in short["actions"] and "missing" in short["actions"]
    rows = client.get(f"{API}/attention").json()
    assert [row["reasons"] for row in rows if row["id"] == number] == [["missing"]]
    post_json(client, f"{API}/{number}/missing", {"line_id": line, "missing": False})
    # Склад и сейчас может отметить: роль и права склада не убраны.
    chat.login(client, people["storekeeper"])
    assert client.get(f"{API}/{number}").json()["actions"] == ["pack", "missing", "ship", "picking"]

    # Настройку меняют РОП, директор и владелец платформы. Менеджер — нет.
    chat.login(client, people["manager"])
    setting = f"{API}/settings/warehouse"
    assert post_json(client, setting, {"warehouse_active": True}).status_code == 403
    chat.login(client, people["head"])
    wrong = post_json(client, setting, {"warehouse_active": "yes"})
    assert wrong.json() == {"error": "bad_request"}
    turned = post_json(client, setting, {"warehouse_active": True})
    assert turned.json() == {"warehouse_active": True}
    post_json(client, setting, {"warehouse_active": True})  # без изменения — без записи в журнал
    log = AuditLog.objects.get(action="orders.warehouse_set")
    assert (log.data, log.actor_id) == ({"before": False, "after": True}, people["head"].pk)
    assert client.get(f"{API}/setup").json()["warehouse_active"] is True
    with pytest.raises(service.ApiProblem):
        service.set_warehouse(people["head"], "yes")

    chat.login(client, people["manager"])
    seen = client.get(f"{API}/{number}").json()
    assert "ship" not in seen["actions"] and "missing" not in seen["actions"]
    assert client.get(f"{API}/setup").json()["can_ship"] is False
    assert post_json(client, f"{API}/{number}/shipped").json() == {"error": "warehouse_marks"}
    missing = post_json(client, f"{API}/{number}/missing", {"line_id": line})
    assert missing.json() == {"error": "warehouse_marks"}
    waiting = client.get(f"{API}/attention").json()
    assert not [row["id"] for row in waiting if "ship" in row["reasons"]]
    chat.login(client, people["storekeeper"])
    done = post_json(client, f"{API}/{number}/shipped").json()
    assert (done["stage"], done["shipped_by"]) == ("payment", "store@example.kz")


def to_shipment(client, people, number):
    """Заказ с отсрочкой: бухгалтер кладёт накладную, менеджер отдаёт её водителю."""
    chat.login(client, people["accountant"])
    upload(client, number, "Накладная.pdf", "waybill")
    chat.login(client, people["manager"])
    assert post_json(client, f"{API}/{number}/handed").json()["stage"] == "shipment"


def test_manager_ships_own_order_while_the_warehouse_is_off(client, people, kinds, shop, cafe):
    """Выключенный склад: менеджер сам отмечает «Отгружен», отсрочка идёт от этого дня."""
    order = confirmed(client, people, kinds, shop, cafe, deferral_days=7,
                      credit_limit=Decimal("100000"))  # fmt: skip
    to_shipment(client, people, order["id"])
    done = post_json(client, f"{API}/{order['id']}/shipped", {"note": "Забрал клиент"}).json()
    assert (done["stage"], done["shipped_by"], done["ship_note"]) == (
        "payment", "Тимур", "Забрал клиент"
    )  # fmt: skip
    assert done["due_on"] == str(timezone.localdate() + timedelta(days=7))


def test_render_text_helpers():
    line = {"quantity": Decimal("52.000"), "unit": "кг", "packs": Decimal("4"),
            "pack_label": "13 кг"}  # fmt: skip
    # Число и единица не рвутся по строкам: «52» и «кг» врозь читались как 2 числа.
    assert render._quantity(line) == "4 × 13\u00a0кг = 52\u00a0кг"
    assert render._quantity({**line, "packs": None}) == "52\u00a0кг"
    price = {"price": Decimal("1000"), "unit": "кг"}
    assert render._price(price, "") == "1\u00a0000 за\u00a0кг"
    assert render._price({**price, "unit": ""}, "") == "1\u00a0000"
    assert render._price({**price, "price": None}, "") == "—"
    assert render._terms({"deferral_days": 0}) == "Оплата: предоплата"
    assert render._terms({"deferral_days": 7}) == "Оплата: отсрочка 7 дн. от отгрузки"
    assert File.Kind.ORDER == "order" and Line.__name__ == "Line"


# --- Счётчики представлений раздела (D-074) ---------------------------------------------------


def test_order_views_count_waiting_mine_and_all(client, people, kinds, shop, cafe):
    terms(cafe, kinds["opt"], deferral_days=14)
    chat.login(client, people["other"])
    new_order(client, cafe)  # чужой черновик
    chat.login(client, people["manager"])
    new_order(client, cafe)
    new_order(client, cafe)
    # Менеджер видит только свои заказы: 2 черновика ждут его, всего 2.
    assert client.get(f"{API}/counts").json() == {
        "attention": 2, "mine": 2, "all": 2, "waiting": 0,
    }  # fmt: skip
    # Строка списка несёт отсрочку: полоса этапов ставит отгрузку до оплаты.
    rows = client.get(f"{API}/list").json()["items"]
    assert [row["deferral_days"] for row in rows] == [14, 14]
    chat.login(client, people["head"])
    # РОП видит все 3 заказа. Своих нет. Черновики не ждут РОП.
    assert client.get(f"{API}/counts").json() == {
        "attention": 0, "mine": 0, "all": 3, "waiting": 0,
    }  # fmt: skip
    chat.login(client, people["marketer"])
    assert client.get(f"{API}/counts").status_code == 403


# ---------- Остаток 1С и резерв (S35, D-113) ----------


def test_stock_minus_reserve_of_other_orders_decides_the_second_order(client, people, kinds, shop,
                                                                      cafe):  # fmt: skip
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from apps.catalog.models import StockLine, Warehouse
    from apps.onec.models import ConnectorToken, SyncRun

    # Срез 1С: 60 кг глазури на 2 складах; копия товара (2-й код 1С) лежит на 3-м складе.
    # 4-й склад — «без документов»: заказ «с документами» его остаток не берёт.
    for ref, docs in (("w1", "with"), ("w2", "with"), ("w3", "with"), ("w4", "without")):
        Warehouse.objects.create(onec_ref=ref, name=ref, docs=docs)
    StockLine.objects.create(product=shop["glaze"], warehouse_ref="w4", quantity=Decimal("100"))
    copy = item("Проба глазурь копия", "P-1-2", duplicate_of=shop["glaze"])
    StockLine.objects.create(product=shop["glaze"], warehouse_ref="w1", warehouse="Основной",
                             quantity=Decimal("40"))  # fmt: skip
    StockLine.objects.create(product=shop["glaze"], warehouse_ref="w2", warehouse="Цех",
                             quantity=Decimal("10"))  # fmt: skip
    StockLine.objects.create(product=copy, warehouse_ref="w3", quantity=Decimal("10"))
    token = ConnectorToken.objects.create(name="pc", token_hash="x" * 64)
    read = SyncRun.objects.create(run="r1", token=token, finished_at=timezone.now())
    terms(cafe, kinds["opt"])
    chat.login(client, people["manager"])
    first = new_order(client, cafe)
    order = change(client, first["id"], {"lines": [{"product_id": shop["glaze"].pk,
                                                    "packs": "4"}]}).json()  # fmt: skip
    line = order["lines_items"][0]
    assert (line["stock"], line["free"]) == ("60.000", "60.000")
    assert order["stock_at"] is not None and codes(order) == []
    seen = timezone.datetime.fromisoformat(order["stock_at"])  # JSON: время до миллисекунд
    assert abs(seen - read.finished_at) < timedelta(milliseconds=1)
    with CaptureQueriesContext(connection) as queries:
        assert post_json(client, f"{API}/{first['id']}/submit").json()["stage"] == "reserve"
    # Отправка запирает строки товаров заказа: 2-я отправка ждёт конца 1-й транзакции.
    assert any("FOR UPDATE" in q["sql"] and "catalog_product" in q["sql"] for q in queries)

    # 2-й заказ: 52 кг в резерве 1-го заказа, свободно 8 кг, нужно 13 кг — решает РОП.
    second = new_order(client, cafe)
    order = change(client, second["id"], {"lines": [{"product_id": shop["glaze"].pk,
                                                     "packs": "1"}]}).json()  # fmt: skip
    line = order["lines_items"][0]
    assert (line["stock"], line["free"]) == ("60.000", "8.000")
    assert codes(order) == ["stock_short"] and order["checks"][0]["lines"] == 1
    assert order["checks"][0]["level"] == "approval"
    assert post_json(client, f"{API}/{second['id']}/submit").json()["stage"] == "check"
    # Свой резерв заказ не вычитает: у 1-го заказа свободно 60 кг (2-й на проверке, не в резерве).
    mine = client.get(f"{API}/{first['id']}").json()["lines_items"][0]
    assert (mine["stock"], mine["free"]) == ("60.000", "60.000")

    # Накладная 1С списывает товар (A-025). Срез 1С до накладной её не знает: резерв держится.
    File.objects.create(
        order_id=first["id"],
        kind="waybill",
        name="Накладная.pdf",
        path="x",
        size=1,
        mime="application/pdf",
        digest="0" * 64,
    )
    assert client.get(f"{API}/{second['id']}").json()["lines_items"][0]["free"] == "8.000"
    # Срез 1С после накладной уже без этого товара: резерв CRM снят, иначе товар списан дважды.
    SyncRun.objects.create(run="r2", token=token, finished_at=timezone.now() + timedelta(seconds=1))
    assert client.get(f"{API}/{second['id']}").json()["lines_items"][0]["free"] == "60.000"
    File.objects.filter(order_id=first["id"]).update(kind="invoice")  # счёт товар не списывает
    assert client.get(f"{API}/{second['id']}").json()["lines_items"][0]["free"] == "8.000"

    # Отгруженный заказ (отсрочка: этап «Оплата») резерв больше не держит.
    Order.objects.filter(pk=first["id"]).update(stage="payment", shipped_at=timezone.now())
    fourth = new_order(client, cafe)
    order = change(client, fourth["id"], {"lines": [{"product_id": shop["glaze"].pk,
                                                     "packs": "1"}]}).json()  # fmt: skip
    assert order["lines_items"][0]["free"] == "60.000" and codes(order) == []

    # Уехал или отменён: остаток склада этому заказу ни к чему (круг 98).
    Order.objects.filter(pk=fourth["id"]).update(stage="cancelled")
    for gone in (first["id"], fourth["id"]):
        line = client.get(f"{API}/{gone}").json()["lines_items"][0]
        assert (line["stock"], line["free"]) == (None, None)

    # Заказ «без документов» видит только склад своего режима; резерв «с документами» ему не мешает.
    other = new_order(client, cafe)
    order = change(client, other["id"], {"docs": "without", "lines": [
        {"product_id": shop["glaze"].pk, "packs": "1"}]}).json()  # fmt: skip
    assert order["docs"] == "without"
    assert (order["lines_items"][0]["stock"], order["lines_items"][0]["free"]) == (
        "100.000",
        "100.000",
    )

    # Складам не задан режим документов — остаток не считается, проверка говорит об этом.
    Warehouse.objects.update(docs="")
    order = change(client, other["id"], {"note": "проба"}).json()
    assert codes(order) == ["stock_no_modes"] and order["lines_items"][0]["stock"] is None

    # Без среза остатков — только факт «склад подтвердит», как раньше.
    StockLine.objects.all().delete()
    third = new_order(client, cafe)
    order = change(client, third["id"], {"lines": [{"product_id": shop["salt"].pk,
                                                    "quantity": "1"}]}).json()  # fmt: skip
    assert codes(order) == ["stock_unknown"]
    assert order["lines_items"][0]["stock"] is None and order["stock_at"] is None


def test_stock_lines_are_built_from_the_raw_snapshot(db, shop):
    from apps.catalog import service as catalog
    from apps.catalog.models import StockLine, Warehouse

    data = {
        "Catalog_Склады": [{"Ref_Key": "w1", "Description": "Основной"}],
        "AccountingRegister_Типовой_Остатки": [
            {"Номенклатура_Key": "ref-P-1", "Склад_Key": "w1", "Количество": 30},
            {"Номенклатура_Key": "ref-P-1", "Склад_Key": "w1", "Количество": 2.5},  # счёт 1310
            {"Номенклатура_Key": "ref-P-2", "Склад_Key": "w1", "Количество": 0},
            {"Номенклатура_Key": "нет-в-системе", "Склад_Key": "w1", "Количество": 9},
        ],
    }

    # Записи только официальной базы: вторая база пуста (D-169).
    def payloads(entity, base="main"):
        return data.get(entity, []) if base == "main" else []

    assert catalog._rebuild_stock(payloads) == 1
    store = Warehouse.objects.get()
    assert (store.onec_ref, store.name, store.docs) == ("w1", "Основной", "")
    assert catalog.stock_state() == "no_modes"
    store.docs = "with"
    store.save()
    catalog._rebuild_stock(payloads)  # режим человека не сбрасывается
    assert Warehouse.objects.get().docs == "with" and catalog.stock_state() == "ready"
    row = StockLine.objects.get()
    assert (row.product_id, row.warehouse, row.quantity) == (shop["glaze"].pk, "Основной",
                                                             Decimal("32.500"))  # fmt: skip
    assert catalog.stock_of([shop["glaze"].pk, shop["salt"].pk], "with") == {
        shop["glaze"].pk: Decimal("32.500"), shop["salt"].pk: Decimal(0)}  # fmt: skip


def test_one_shared_warehouse_serves_both_docs_modes(client, people, kinds, shop, cafe):
    """1 склад на оба режима документов — так у компании сейчас (ответ РОП, вопрос 23)."""
    from apps.catalog.models import StockLine, Warehouse

    Warehouse.objects.create(onec_ref="w1", name="Основной склад", docs="both")
    StockLine.objects.create(product=shop["glaze"], warehouse_ref="w1", quantity=Decimal("50"))
    terms(cafe, kinds["opt"])
    chat.login(client, people["manager"])
    first = new_order(client, cafe)
    change(client, first["id"], {"lines": [{"product_id": shop["glaze"].pk, "quantity": "30"}]})
    assert post_json(client, f"{API}/{first['id']}/submit").json()["stage"] == "reserve"
    # Заказ «без документов» берёт тот же склад: свободно 50 − 30 резерва заказа «с документами».
    second = new_order(client, cafe)
    order = change(client, second["id"], {"docs": "without", "lines": [
        {"product_id": shop["glaze"].pk, "quantity": "25"}]}).json()  # fmt: skip
    line = order["lines_items"][0]
    assert (order["docs"], line["stock"], line["free"]) == ("without", "50.000", "20.000")
    assert codes(order) == ["stock_short"]
    # Поиск товара показывает тот же свободный остаток (A-040); без среза остатков — None.
    found = client.get(f"{API}/products", {"q": "глазурь", "docs": "without"}).json()
    glaze = next(row for row in found if row["id"] == shop["glaze"].pk)
    assert (glaze["stock"], glaze["free"]) == ("50.000", "20.000")
    one = client.get(f"{API}/products", {"id": shop["glaze"].pk}).json()[0]
    assert one["free"] == "20.000"
    # Время среза видно и в пустом черновике: рядом с поиском товара.
    from apps.onec.models import ConnectorToken, SyncRun

    token = ConnectorToken.objects.create(name="pc", token_hash="y" * 64)
    SyncRun.objects.create(run="r2", token=token, finished_at=timezone.now())
    assert client.get(f"{API}/{new_order(client, cafe)['id']}").json()["stock_at"] is not None
    StockLine.objects.all().delete()
    assert client.get(f"{API}/products", {"id": shop["glaze"].pk}).json()[0]["stock"] is None


def test_history_folds_repeated_edits_and_keeps_the_start(client, people, cafe):
    """Автосохранение пишет запись на каждую правку. Начало заказа видно и после 60 правок (T62)."""
    chat.login(client, people["manager"])
    order_id = new_order(client, cafe)["id"]
    order = Order.objects.get(pk=order_id)

    def edit(actor, total, times=1):
        for number in range(times):
            record("orders.changed", actor=actor, obj=order,
                   data={"lines": 1, "total": str(total + number)})  # fmt: skip

    def story():
        rows = client.get(f"{API}/{order_id}").json()["history"]
        return [(row["action"], row["actor"], row["times"], row["total"]) for row in rows]

    manager, head = people["manager"], people["head"]
    names = {"manager": service.person(manager), "head": service.person(head)}
    edit(manager, 100, times=60)
    edit(head, 500)
    edit(manager, 700, times=2)
    assert story() == [
        ("orders.changed", names["manager"], 2, "701"),  # сумма — после последней правки
        ("orders.changed", names["head"], 1, "500"),
        ("orders.changed", names["manager"], 60, "159"),
        ("orders.created", names["manager"], 1, None),
    ]
    # Другие действия не складываются: 2 отгрузки подряд — 2 строки.
    for _ in range(2):
        record("orders.shipped", actor=manager, obj=order, data={"total": "5"})
    assert story()[:2] == [("orders.shipped", names["manager"], 1, None)] * 2
    # Строк больше предела: середина уходит, начало остаётся.
    for number in range(40):
        edit(head if number % 2 else manager, number)
    rows = story()
    assert len(rows) == service.STORY_SHOWN and rows[-1][0] == "orders.created"

    # Кладовщик цен не видит: суммы в истории нет.
    Order.objects.filter(pk=order_id).update(stage=Order.Stage.SHIPMENT)
    chat.login(client, people["storekeeper"])
    rows = client.get(f"{API}/{order_id}").json()["history"]
    assert rows and {row["total"] for row in rows} == {None}
