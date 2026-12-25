"""Склад узнаёт, что заказ изменили или отменили, а резерв говорит правду (T62, круг 90, D-306,
D-307): коробка уже собрана, а состав другой; «Резерв снят» — товар и правда свободен."""

from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.catalog.models import StockLine, Warehouse
from apps.onec.models import ConnectorToken, SyncRun
from apps.orders import render, service
from apps.orders.models import Order
from config.errors import ApiProblem

from . import test_channels as chat
from .test_order_refund import WHY, paid  # noqa: F401
from .test_orders import (  # noqa: F401
    API,
    cafe,
    change,
    gateway_settings,
    kinds,
    people,
    shop,
    upload,
    warehouse,
)
from .test_reduce import less, line, placed, reasons, step, view  # noqa: F401

STOCK = "/api/v1/stock/orders"
pytestmark = pytest.mark.usefixtures("warehouse")


def queues(client):
    """Очереди склада: {очередь: номера заказов}."""
    return {name: [row["id"] for row in client.get(STOCK, {"view": name}).json()["items"]]
            for name in service.STOCK_VIEWS}  # fmt: skip


def only(**names):
    return {name: names.get(name, []) for name in service.STOCK_VIEWS}


def moves(order):
    return [(row["code"], Decimal(row["quantity"])) for row in order["box"]["moves"]]


def packs(order):
    return [Decimal(row["pack"] or 0) for row in order["box"]["moves"]]


@pytest.fixture
def packed(client, people, placed):  # noqa: F811
    """Кладовщик собрал коробку, вошёл менеджер."""
    chat.login(client, people["storekeeper"])
    order = step(client, placed, "packed").json()
    assert order["box"] is None and queues(client) == only(packed=[placed["id"]])
    chat.login(client, people["manager"])
    return order


# ---------- Коробка собрана, а заказ изменили ----------


def test_cancelled_order_leaves_a_box_to_take_apart(client, people, packed):  # noqa: F811
    number = packed["id"]
    done = step(client, packed, "cancel", WHY).json()
    assert (done["stage"], done["packed_at"]) == ("cancelled", None)
    assert "apart" not in done["actions"]  # разбирает склад, а не менеджер
    assert step(client, packed, "apart").status_code == 403
    chat.login(client, people["storekeeper"])
    assert queues(client) == only(apart=[number])
    assert reasons(client) == {number: ["take_apart"]}
    page = client.get(STOCK, {"view": "apart"}).json()
    assert page["counts"] == {"pick": 0, "packed": 0, "ship": 0, "apart": 1, "done": 0}
    assert page["items"][0]["old_box"] is True
    seen = view(client, packed)
    assert seen["actions"] == ["apart"] and seen["box"]["moves"] == []  # разбирают целиком
    apart = step(client, packed, "apart").json()
    assert apart["box"]["apart_at"] and apart["actions"] == ["apart_back"]
    assert queues(client) == only() and reasons(client) == {}
    assert service.row_out(Order.objects.get(pk=number), prices=False)["old_box"] is False
    # Второе нажатие ничего не меняет. Ошибся — вернул.
    step(client, packed, "apart")
    back = step(client, packed, "apart", {"done": False}).json()
    assert back["box"]["apart_at"] is None and queues(client) == only(apart=[number])
    names = AuditLog.objects.filter(action__startswith="orders.box_").order_by("id")
    assert list(names.values_list("action", flat=True)) == ["orders.box_apart", "orders.box_back"]


def test_order_cancelled_before_packing(client, people, placed, make_user):  # noqa: F811
    step(client, placed, "cancel", WHY)
    chat.login(client, people["storekeeper"])
    assert queues(client) == only()
    assert step(client, placed, "apart").json() == {"error": "not_found"}
    # Владелец платформы видит каждый заказ: коробки в этом нет и для него.
    owner = make_user(email="owner@example.kz", role=Role.PLATFORM_OWNER)
    with pytest.raises(ApiProblem) as refused:
        service.take_apart(owner, placed["id"])
    assert refused.value.code == "bad_stage"


def test_reduced_order_says_what_to_take_out(client, people, packed):  # noqa: F811
    number = packed["id"]
    assert less(client, packed, 1, "4").status_code == 200
    less(client, packed, 1, "3")  # ещё раз: в коробке по-прежнему 10 кг
    chat.login(client, people["storekeeper"])
    assert queues(client) == only(pick=[number])
    assert client.get(STOCK, {"view": "pick"}).json()["items"][0]["old_box"] is True
    seen = view(client, packed)
    assert moves(seen) == [(line(packed, 1)["code"], Decimal(-7))]
    assert "apart" not in seen["actions"]
    assert step(client, packed, "apart").json() == {"error": "bad_stage"}
    again = step(client, packed, "packed", {"seen": seen["changed_at"]}).json()
    assert again["box"] is None and queues(client) == only(packed=[number])
    # Собрали заново — в коробке новый состав: дальше сравнивают с ним.
    chat.login(client, people["manager"])
    less(client, packed, 1, "0")
    chat.login(client, people["storekeeper"])
    assert moves(view(client, packed)) == [(line(packed, 1)["code"], Decimal(-3))]


def test_box_waits_while_the_order_is_changed(client, people, packed):  # noqa: F811
    number, salt = packed["id"], line(packed, 1)
    step(client, packed, "draft")
    chat.login(client, people["storekeeper"])
    # Заказ меняют: коробка стоит, отдавать и разбирать её рано.
    assert queues(client) == only(packed=[number]) and reasons(client) == {}
    seen = view(client, packed)
    assert (seen["stage"], seen["actions"], seen["box"]["moves"]) == ("draft", [], [])
    chat.login(client, people["manager"])
    change(client, number, {"lines": [{"product_id": salt["product_id"], "quantity": "12"}]})
    chat.login(client, people["storekeeper"])
    assert view(client, packed)["box"]["moves"] == []  # состав ещё не решён: перекладывать рано
    chat.login(client, people["manager"])
    assert step(client, packed, "submit").json()["stage"] == "reserve"
    chat.login(client, people["storekeeper"])
    assert queues(client) == only(pick=[number])
    glaze = line(packed, 0)
    seen = view(client, packed)
    assert moves(seen) == [(glaze["code"], -Decimal(glaze["quantity"])), (salt["code"], Decimal(2))]
    assert packs(seen) == [Decimal(glaze["pack_base"]), 0]  # вёдра склад считает вёдрами


def test_missing_line_is_not_in_the_box(client, people, packed):  # noqa: F811
    chat.login(client, people["storekeeper"])
    salt = line(packed, 1)
    step(client, packed, "missing", {"line_id": salt["id"], "missing": True})
    assert moves(view(client, packed)) == [(salt["code"], Decimal(10))]
    # Отметил «Не собран» сам — коробки нет, говорить не о чем.
    step(client, packed, "missing", {"line_id": salt["id"], "missing": False})
    step(client, packed, "packed")
    assert step(client, packed, "packed", {"packed": False}).json()["box"] is None


def test_box_of_a_paid_order_stands_until_the_money_goes_back(client, people, paid):  # noqa: F811
    number = paid["id"]
    chat.login(client, people["storekeeper"])
    step(client, paid, "packed")
    assert queues(client) == only(ship=[number])
    chat.login(client, people["manager"])
    step(client, paid, "ask-cancel", WHY)
    chat.login(client, people["storekeeper"])
    assert queues(client) == only(packed=[number])
    chat.login(client, people["accountant"])
    step(client, paid, "unpaid")
    chat.login(client, people["storekeeper"])
    assert queues(client) == only(apart=[number])


def test_shipping_closes_the_old_box(client, people, paid):  # noqa: F811
    Order.objects.filter(pk=paid["id"]).update(old_box={"at": "2026-12-24T10:00:00+05:00",
                                                        "lines": []})  # fmt: skip
    chat.login(client, people["storekeeper"])
    assert step(client, paid, "shipped").json()["box"] is None


# ---------- Сумм склад не видит ни в одном месте заказа ----------


def test_storekeeper_reads_no_sums(client, people, packed, tmp_path, settings):  # noqa: F811
    settings.MEDIA_ROOT = tmp_path
    chat.login(client, people["accountant"])
    for name, kind in (("Счёт.pdf", "invoice"), ("Накладная.pdf", "waybill"),
                       ("Сертификат.pdf", "other")):  # fmt: skip
        assert upload(client, packed["id"], name, kind).status_code == 200
    Order.objects.filter(pk=packed["id"]).update(
        approval_note="Скидка 5 %, долг 200 000", cancel_note="Дорого: 500 000",
        checks=[{"code": "over_limit", "limit": "100", "debt": "90"}])  # fmt: skip
    seen = view(client, packed)
    papers = {row["kind"]: row["id"] for row in seen["files"]}
    assert set(papers) == {"invoice", "waybill", "other"} and seen["approval_note"]
    root = f"{API}/{packed['id']}"
    assert client.get(f"{root}/copy").status_code == 200
    # «Открыть» показывает бумагу во вкладке, без неё маршрут файл скачивает (D-322).
    for path in (f"files/{papers['waybill']}", "copy"):
        ways = [client.get(f"{root}/{path}{ask}") for ask in ("?view=1", "")]
        assert [way["Content-Disposition"].split(";")[0] for way in ways] == [
            "inline", "attachment"]  # fmt: skip
        assert all(way.getvalue()[:4] == b"%PDF" for way in ways)  # дочитан: файл не занят

    chat.login(client, people["storekeeper"])
    seen = view(client, packed)
    assert (seen["checks"], seen["approval_note"], seen["cancel_note"]) == ([], "", "")
    # Накладная едет с товаром. Счёт и копия заказа — одни суммы.
    assert {row["kind"] for row in seen["files"]} == {"waybill", "other"}
    assert client.get(f"{root}/copy").json() == {"error": "forbidden"}
    assert client.get(f"{root}/files/{papers['invoice']}").json() == {"error": "not_found"}
    assert client.get(f"{root}/files/{papers['waybill']}").status_code == 200
    # Заказ виден складу только из-за коробки: бумаг в нём для него нет.
    chat.login(client, people["manager"])
    step(client, packed, "cancel", WHY)
    chat.login(client, people["storekeeper"])
    assert view(client, packed)["files"] == []
    assert client.get(f"{root}/files/{papers['waybill']}").json() == {"error": "not_found"}


def test_order_taken_back_by_the_manager(client, people, placed):  # noqa: F811
    # РОП согласовал с заметкой, а в черновик заказ вернул сам менеджер.
    Order.objects.filter(pk=placed["id"]).update(approval_note="Согласен")
    order = step(client, placed, "draft").json()
    assert (order["returned"], order["approval_note"]) == (False, "")
    assert reasons(client) == {placed["id"]: ["draft"]}


# ---------- «Собран» — на тот состав, который кладовщик видел ----------


def test_pack_mark_belongs_to_the_lines_he_saw(client, people, placed):  # noqa: F811
    chat.login(client, people["storekeeper"])
    first = view(client, placed)
    assert first["changed_at"] is None
    chat.login(client, people["manager"])
    less(client, placed, 1, "4")
    chat.login(client, people["storekeeper"])
    # Собирал по прежнему составу или отметка ждала связи: в коробке 10 кг вместо 4.
    late = step(client, placed, "packed", {"seen": "none"})
    assert (late.status_code, late.json()) == (409, {"error": "lines_changed"})
    fresh = view(client, placed)
    assert step(client, placed, "packed", {"seen": fresh["changed_at"]}).status_code == 200
    # Старая вкладка состава не шлёт: работает, как раньше.
    step(client, placed, "packed", {"packed": False})
    assert step(client, placed, "packed").status_code == 200


def test_untouched_order_is_packed_with_the_mark(client, people, placed):  # noqa: F811
    chat.login(client, people["storekeeper"])
    assert step(client, placed, "packed", {"seen": "none"}).status_code == 200


def test_picking_sheet_says_the_minute(client, people, placed, monkeypatch):  # noqa: F811
    texts = []
    monkeypatch.setattr("apps.printing.service.esc", lambda text: texts.append(text) or text)
    paper = service._paper(Order.objects.get(pk=placed["id"]))
    paper["made_at"] = datetime(2026, 12, 24, 9, 5)
    story = []
    monkeypatch.setattr("apps.printing.service.document",
                        lambda title, rows, **_: story.extend(rows) or b"")  # fmt: skip
    render.picking_pdf(paper)
    printed = [row.getPlainText() for row in story if hasattr(row, "getPlainText")]
    assert "Распечатан 24.12.2026 в 09:05" in printed


# ---------- Резерв ----------


@pytest.fixture
def shelf(shop):  # noqa: F811
    """Срез 1С: соли на складе 15 кг, глазури много."""
    Warehouse.objects.create(onec_ref="w1", name="Основной", docs="both")
    for product, value in ((shop["glaze"], "900"), (shop["salt"], "15")):
        StockLine.objects.create(product=product, warehouse_ref="w1", quantity=Decimal(value))
    token = ConnectorToken.objects.create(name="pc", token_hash="x" * 64)
    SyncRun.objects.create(run="r1", token=token, finished_at=timezone.now())
    return shop


def free(product) -> Decimal:
    return service.free_by_docs([product.pk])[product.pk][1]


def expire(order, **extra):
    Order.objects.filter(pk=order["id"]).update(
        reserved_until=timezone.now() - timedelta(minutes=1), **extra)  # fmt: skip
    service._reserve_job({})
    return Order.objects.get(pk=order["id"])


def rival(people, cafe, product, quantity) -> Order:  # noqa: F811
    """Другой заказ держит этот товар."""
    order = Order.objects.create(client=cafe, owner=people["head"], stage="reserve",
                                 stage_at=timezone.now())  # fmt: skip
    order.lines.create(product=product, name=product.name, code=product.code, unit="кг",
                       quantity=quantity, price=1, amount=quantity, position=1)  # fmt: skip
    return order


def test_released_reserve_really_frees_the_goods(client, people, shelf, placed, cafe):  # noqa: F811
    salt = shelf["salt"]
    assert free(salt) == 5
    assert expire(placed).reserve_released_at
    assert free(salt) == 15  # раньше CRM писала «Резерв снят», а товар оставался занят
    # Товар ещё свободен: продлить можно.
    again = step(client, placed, "reserve").json()
    assert again["reserve_released"] is False and free(salt) == 5
    # Его забрал другой заказ: 1 товар двое не держат.
    expire(placed)
    other = rival(people, cafe, salt, 10)
    late = step(client, placed, "reserve")
    assert (late.status_code, late.json()) == (409, {"error": "stock_taken"})
    assert Order.objects.get(pk=placed["id"]).reserve_released_at
    # Нехватку при отправке уже решил РОП: он о ней знал.
    Order.objects.filter(pk=placed["id"]).update(checks=[{"code": "stock_short", "lines": 1}])
    assert step(client, placed, "reserve").status_code == 200
    other.delete()


def test_live_reserve_needs_no_stock_check(client, people, shelf, placed, cafe):  # noqa: F811
    rival(people, cafe, shelf["salt"], 10)  # склад ошибся или 1С отстала: заказ был первым
    assert step(client, placed, "reserve").status_code == 200


def test_box_and_money_hold_the_goods(client, people, shelf, packed, cafe):  # noqa: F811
    salt = shelf["salt"]
    # Срок прошёл, а служба заданий ещё не дошла до заказа без коробки: о коробке не говорят.
    Order.objects.filter(pk=packed["id"]).update(
        packed_at=None, reserved_until=timezone.now() - timedelta(minutes=1))  # fmt: skip
    assert "box_waits" not in reasons(client).get(packed["id"], [])
    Order.objects.filter(pk=packed["id"]).update(packed_at=timezone.now())
    row = expire(packed)
    assert row.reserve_released_at is None and free(salt) == 5
    # Коробка стоит, а срок прошёл: решает менеджер.
    assert reasons(client) == {packed["id"]: ["make_documents", "box_waits"]}
    step(client, packed, "reserve")
    assert reasons(client) == {packed["id"]: ["make_documents"]}
    # Клиент заплатил часть: его товар другому не отдают.
    row = expire(packed, packed_at=None, paid_sum=100)
    assert row.reserve_released_at is None and free(salt) == 5
    # Коробку собрали после снятия резерва: товар физически в ней.
    row = expire(packed, paid_sum=0)
    assert row.reserve_released_at and free(salt) == 15
    chat.login(client, people["storekeeper"])
    held = step(client, packed, "packed").json()
    assert free(salt) == 5
    # Метка говорит то же, что остаток: товар занят, «могут взять в другой заказ» — неправда.
    assert held["reserve_released"] is False and held["reserved_until"]
    # Ошиблись, «Не собран»: коробки нет, держать товар снова нечему. Иначе резерв, который CRM
    # сняла, возвращал бы кладовщик, а товар мог уже взять другой заказ.
    loose = step(client, packed, "packed", {"packed": False}).json()
    assert loose["reserve_released"] is True and free(salt) == 15
    step(client, packed, "packed")
    chat.login(client, people["manager"])
    assert reasons(client) == {packed["id"]: ["make_documents"]}
    # Срок коробки прошёл: менеджер решает о ней, а не о снятом резерве, и продлить может всегда.
    Order.objects.filter(pk=packed["id"]).update(reserved_until=timezone.now() - timedelta(1))
    assert reasons(client) == {packed["id"]: ["make_documents", "box_waits"]}
    rival(people, cafe, salt, 12)
    assert step(client, packed, "reserve").json()["reserved_until"]
    assert reasons(client) == {packed["id"]: ["make_documents"]}


def test_part_of_the_money_takes_the_goods_back(client, people, shelf, placed, cafe):  # noqa: F811
    salt = shelf["salt"]
    row = expire(placed)
    before = row.updated_at
    service.set_left(placed["id"], paid=Decimal(100), left=Decimal(50))
    row.refresh_from_db()
    assert row.reserve_released_at is None and row.reserved_until and free(salt) == 5
    assert (row.paid_sum, row.left_sum) == (100, 50)
    assert row.updated_at == before  # открытая форма менеджера живёт
    # Деньги вернули: 0 — не часть оплаты, товар не держит.
    service.set_left(placed["id"], paid=Decimal(0), left=None)
    expire(placed)
    service.set_left(placed["id"], paid=Decimal(0), left=Decimal(50))
    row.refresh_from_db()
    assert row.reserve_released_at and free(salt) == 15
    # Товар уже у другого заказа: дело остаётся у менеджера.
    rival(people, cafe, salt, 12)
    service.set_left(placed["id"], paid=Decimal(100), left=Decimal(50))
    row.refresh_from_db()
    assert row.reserve_released_at
    # Отгрузили: резерв заново не встаёт.
    Order.objects.exclude(pk=placed["id"]).delete()
    Order.objects.filter(pk=placed["id"]).update(shipped_at=timezone.now(), stage="payment")
    service.set_left(placed["id"], paid=Decimal(200), left=Decimal(20))
    row.refresh_from_db()
    assert row.reserved_until is None


@pytest.mark.parametrize(
    "gone",
    [
        {"stage": "payment", "shipped_at": timezone.now()},
        {"stage": "closed"},
        {"stage": "cancelled"},
    ],
)
def test_released_mark_leaves_with_the_goods(client, people, shelf, placed, gone):  # noqa: F811
    """Красное «Резерв снят» стояло у закрытого заказа навсегда: товар давно у клиента."""
    expire(placed)
    number = placed["id"]
    assert client.get(f"/api/v1/orders/{number}").json()["reserve_released"] is True
    Order.objects.filter(pk=number).update(**gone)
    assert client.get(f"/api/v1/orders/{number}").json()["reserve_released"] is False


def test_payment_takes_the_goods_back(client, people, shelf, placed, cafe):  # noqa: F811
    salt = shelf["salt"]
    expire(placed)
    chat.login(client, people["accountant"])
    order = step(client, placed, "paid").json()
    assert order["reserve_released"] is False and order["reserved_until"] and free(salt) == 5
    step(client, placed, "unpaid")
    expire(placed)
    rival(people, cafe, salt, 10)
    # Деньги пришли, а товар уже у другого: дело остаётся у менеджера.
    assert step(client, placed, "paid").json()["reserve_released"] is True
    chat.login(client, people["manager"])
    assert "reserve_released" in reasons(client)[placed["id"]]
    # Оплаченный товар держат и без резерва: соперник ушёл — третьему свободно 5, а не 15.
    Order.objects.exclude(pk=placed["id"]).delete()
    assert free(salt) == 5


def test_named_day_keeps_the_reserve(client, people, placed):  # noqa: F811
    def till():
        return timezone.localtime(Order.objects.get(pk=placed["id"]).reserved_until)

    near = timezone.localdate() + timedelta(days=service.RESERVE_DAYS)
    assert till().date() == near
    far = timezone.localdate() + timedelta(days=20)

    def ship(day: date | None):
        body = {"ship_on": day.isoformat() if day else None, "way": "pickup", "place": ""}
        assert step(client, placed, "shipping", body).status_code == 200

    # Клиенту обещали день: до его конца товар другому не уйдёт.
    ship(far)
    assert (till().date(), till().hour, till().minute) == (far, 23, 59)
    step(client, placed, "reserve")
    assert till().date() == far
    ship(timezone.localdate())
    assert till().date() == near
    # Резерв уже сняли: новый день его сам не возвращает.
    expire(placed)
    ship(far)
    assert Order.objects.get(pk=placed["id"]).reserved_until is None
