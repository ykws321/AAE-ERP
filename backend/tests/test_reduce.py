"""Отгрузить меньше, чем заказали (T62, круг 89, D-304): товара не хватило или клиент берёт меньше.
Документы на прежний состав не уходят клиенту, а накладную в 1С бухгалтерия видит делом."""

from decimal import Decimal

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.demand.models import Lost, Waiting
from apps.jobs.models import Job
from apps.onec.models import RawRecord, SyncRun, WriteTask
from apps.orders import service
from apps.orders.models import Order
from apps.payments.service import SYNC_JOB

from . import test_channels as chat
from .conftest import post_json
from .test_onec_sale import REF, TASKS, connector, key, press, send_file  # noqa: F401
from .test_orders import (  # noqa: F401
    API,
    cafe,
    change,
    gateway_settings,
    kinds,
    new_order,
    people,
    shop,
    terms,
    upload,
)

SALE = "Document_РеализацияТоваровУслуг"


@pytest.fixture
def placed(client, people, kinds, shop, cafe):  # noqa: F811
    """Заказ в резерве: 2 ведра глазури и 10 кг соли, предоплата."""
    cafe.onec_ref = "d6ebc096-ee57-11f1-9c1a-b047e9c3b29c"
    cafe.save()
    terms(cafe, kinds["opt"], deferral_days=0)
    chat.login(client, people["manager"])
    order = new_order(client, cafe)
    change(client, order["id"], {"lines": [
        {"product_id": shop["glaze"].pk, "packs": "2"},
        {"product_id": shop["salt"].pk, "quantity": "10"},
    ]})  # fmt: skip
    order = post_json(client, f"{API}/{order['id']}/submit").json()
    assert order["stage"] == "reserve"
    return order


def step(client, order, path, body=None):
    return post_json(client, f"{API}/{order['id']}/{path}", body or {})


def line(order, index):
    return order["lines_items"][index]


def less(client, order, index, quantity, **extra):
    return step(client, order, "reduce",
                {"line_id": line(order, index)["id"], "quantity": quantity, **extra})  # fmt: skip


def view(client, order):
    return client.get(f"{API}/{order['id']}").json()


def reasons(client):
    return {row["id"]: row["reasons"] for row in client.get(f"{API}/attention").json()}


def test_paid_order_without_a_missing_item_still_ships(client, people, placed, shop):  # noqa: F811
    chat.login(client, people["accountant"])
    upload(client, placed["id"])
    step(client, placed, "paid")
    chat.login(client, people["manager"])
    assert step(client, placed, "handed").json()["stage"] == "shipment"
    order = step(client, placed, "missing", {"line_id": line(placed, 1)["id"]}).json()
    # Тупик: ни отгрузить, ни отменить, ни вернуть в черновик.
    assert not {"ship", "cancel", "draft"} & set(order["actions"]) and "reduce" in order["actions"]

    order = less(client, placed, 1, "4", wait=True).json()
    assert (order["stage"], order["total"]) == ("reserve", "26402.00")
    assert (line(order, 1)["quantity"], line(order, 1)["missing"]) == ("4.000", False)
    assert order["paid_at"] and not order["docs_handed_at"]
    # Остальное клиент ждёт: товар придёт — менеджер узнает.
    wait = Waiting.objects.get()
    assert (wait.quantity, wait.order_id, wait.owner) == (6, order["id"], people["manager"])
    assert not Lost.objects.exists()
    # Прежний счёт клиенту больше не уходит.
    old = order["files"][0]
    assert old["outdated"] is True
    refused = step(client, placed, "send", {"file_id": old["id"]})
    assert (refused.status_code, refused.json()) == (422, {"error": "file_outdated"})

    chat.login(client, people["accountant"])
    assert reasons(client)[order["id"]] == ["make_documents"]
    order = upload(client, placed["id"], name="Счёт 2.pdf").json()
    assert order["stage"] == "documents"
    assert [item["outdated"] for item in order["files"]].count(True) == 1
    chat.login(client, people["manager"])
    order = step(client, placed, "handed").json()
    assert (order["stage"], "ship" in order["actions"]) == ("shipment", True)
    assert step(client, placed, "shipped").json()["stage"] == "closed"
    entry = AuditLog.objects.get(action="orders.line_reduced")
    assert (entry.data["was"], entry.data["now"], entry.data["code"]) == ("10.000", "4.000", "P-2")


def test_zero_removes_the_item_and_the_shortage_is_counted(client, placed):
    # Клиент сам берёт меньше: это не нехватка.
    order = less(client, placed, 0, "13").json()
    assert (line(order, 0)["packs"], line(order, 0)["amount"]) == ("1.000", "13000.00")
    assert not Lost.objects.exists()
    order = less(client, placed, 0, "5").json()
    assert (line(order, 0)["packs"], line(order, 0)["quantity"]) == (None, "5.000")
    # Товара нет, ждать клиент не будет: спрос упущен.
    step(client, placed, "missing", {"line_id": line(placed, 0)["id"]})
    order = less(client, placed, 0, "0").json()
    assert [(row["position"], row["code"]) for row in order["lines_items"]] == [(1, "P-2")]
    assert order["total"] == "1005.00"
    lost = Lost.objects.get()
    assert (lost.reason, lost.quantity, lost.order_id) == ("no_stock", 5, order["id"])
    # Пустой заказ отгружать нечего: его отменяют.
    refused = less(client, placed, 1, "0")
    assert (refused.status_code, refused.json()) == (422, {"error": "last_line"})


def test_packed_order_is_packed_again(client, people, placed):  # noqa: F811
    chat.login(client, people["storekeeper"])
    assert step(client, placed, "packed", {"packed": True}).json()["packed_at"]
    chat.login(client, people["manager"])
    assert less(client, placed, 1, "9").json()["packed_at"] is None


@pytest.mark.parametrize(
    ("quantity", "code"),
    [("10", "not_less"), ("11", "not_less"), ("-1", "bad_quantity"), ("", "bad_quantity"),
     ("1.0005", "bad_quantity")],
)  # fmt: skip
def test_bad_quantity_is_refused(client, placed, quantity, code):
    answer = less(client, placed, 1, quantity)
    assert (answer.status_code, answer.json()) == (422, {"error": code})
    assert view(client, placed)["total"] == placed["total"]


def test_pieces_stay_whole_and_a_new_unit_is_not_waited_for(client, placed, shop):  # noqa: F811
    Order.objects.get(pk=placed["id"]).lines.filter(position=2).update(unit="шт")
    assert less(client, placed, 1, "4.5").json() == {"error": "whole_pieces"}
    # В 1С товар в кг, а строка в штуках: 6 «шт» нельзя записать как 6 кг.
    assert less(client, placed, 1, "4", wait=True).json() == {"error": "unit_changed"}
    step(client, placed, "missing", {"line_id": line(placed, 1)["id"]})
    assert less(client, placed, 1, "4").status_code == 200
    assert not Lost.objects.exists()


def test_who_may_reduce_and_when(client, people, placed):  # noqa: F811
    chat.login(client, people["other"])
    assert less(client, placed, 1, "4").status_code == 404
    for role in ("storekeeper", "accountant"):
        chat.login(client, people[role])
        assert "reduce" not in view(client, placed)["actions"]
        assert less(client, placed, 1, "4").status_code == 403
    chat.login(client, people["manager"])
    gone = step(client, placed, "reduce", {"line_id": 0, "quantity": "1"})
    assert gone.status_code == 404
    Order.objects.filter(pk=placed["id"]).update(shipped_at=placed["submitted_at"], stage="payment")
    assert less(client, placed, 1, "4").json() == {"error": "bad_stage"}
    Order.objects.filter(pk=placed["id"]).update(shipped_at=None, stage="draft")
    assert less(client, placed, 1, "4").json() == {"error": "bad_stage"}


def test_the_rest_is_added_to_what_the_client_waits_for(client, placed, cafe, shop):  # noqa: F811
    url = "/api/v1/demand/waiting"
    first = {"client_id": cafe.pk, "product_id": shop["salt"].pk, "quantity": "50", "docs": "with"}
    assert post_json(client, url, first).status_code == 200
    less(client, placed, 1, "4", wait=True)
    assert Waiting.objects.get().quantity == 56
    # Прежняя запись в другой единице: 50 «шт» и 6 кг не складываются.
    Waiting.objects.update(unit="шт", quantity=50)
    less(client, placed, 1, "3", wait=True)
    assert (Waiting.objects.get().quantity, Waiting.objects.get().unit) == (1, "кг")
    # Сама запись по-прежнему берёт новое число, а не прибавляет его.
    post_json(client, url, {**first, "quantity": "20"})
    assert Waiting.objects.get().quantity == 20


def test_part_payment_leaves_the_new_rest(client, placed):
    service.set_left(placed["id"], paid=Decimal("20000"), left=Decimal("7005"))
    Job.objects.all().delete()
    less(client, placed, 1, "4")
    assert Order.objects.get(pk=placed["id"]).left_sum == Decimal("6402.00")
    # Клиент мог уже заплатить всю новую сумму: оплаты сверяют сразу, а не через час.
    assert Job.objects.filter(kind=SYNC_JOB).exists()
    less(client, placed, 0, "13")
    assert Order.objects.get(pk=placed["id"]).left_sum == 0


def test_waybill_not_taken_yet_is_made_for_the_new_lines(client, key, placed):  # noqa: F811
    press(client, placed["id"])
    less(client, placed, 1, "4")
    task = connector(client, key, TASKS).json()["tasks"][0]
    assert [row["quantity"] for row in task["lines"]] == ["26.000", "4.000"]
    connector(client, key, f"{TASKS}/{task['id']}", {"ref": REF, "number": "7"})
    assert view(client, placed)["onec_sale"]["old"] is False
    kinds_ = [row["kind"] for row in connector(client, key, TASKS).json()["tasks"]]
    assert kinds_ == ["print"]


def test_accountant_fixes_the_waybill_made_for_the_old_lines(client, key, people, placed):  # noqa: F811
    press(client, placed["id"])
    task = connector(client, key, TASKS).json()["tasks"][0]
    less(client, placed, 1, "4")  # коннектор уже пишет документ
    connector(client, key, f"{TASKS}/{task['id']}", {"ref": REF, "number": "7"})
    # Форму прежней накладной 1С в заказ не кладёт: она сошла бы за новую.
    assert connector(client, key, TASKS).json()["tasks"] == []
    order = view(client, placed)
    assert order["onec_sale"]["old"] is True and "onec_sale" not in order["actions"]
    assert placed["id"] not in reasons(client)  # менеджеру тут делать нечего
    chat.login(client, people["accountant"])
    assert reasons(client)[placed["id"]] == ["fix_waybill"]
    order = upload(client, placed["id"], name="Накладная 7.pdf", kind="waybill").json()
    assert (order["stage"], order["onec_sale"]["old"]) == ("documents", False)
    assert placed["id"] not in reasons(client)


def test_waybill_deleted_in_1c_is_made_again(client, key, people, placed):  # noqa: F811
    press(client, placed["id"])
    task = connector(client, key, TASKS).json()["tasks"][0]
    connector(client, key, f"{TASKS}/{task['id']}", {"ref": REF, "number": "7"})
    less(client, placed, 1, "4")
    raw = RawRecord.objects.create(entity=SALE, key=REF, payload={"DeletionMark": False})
    assert "onec_sale" not in view(client, placed)["actions"]
    assert view(client, placed)["onec_sale"]["gone"] is False
    RawRecord.objects.filter(pk=raw.pk).update(payload={"DeletionMark": True})
    order = view(client, placed)
    # Удалённую накладную исправлять незачем: карточка говорит, что её нет.
    assert (order["onec_sale"]["gone"], order["onec_sale"]["old"]) == (True, False)
    assert "onec_sale" in order["actions"]
    chat.login(client, people["accountant"])
    assert reasons(client)[placed["id"]] == ["make_documents"]
    assert press(client, placed["id"]).json()["onec_sale"]["status"] == "queued"
    fresh = connector(client, key, TASKS).json()["tasks"][0]
    assert [row["quantity"] for row in fresh["lines"]] == ["26.000", "4.000"]
    assert WriteTask.objects.get(pk=task["id"]).error == "onec_deleted"


def test_cancelled_order_gets_no_waybill(client, key, placed):  # noqa: F811
    press(client, placed["id"])
    order = step(client, placed, "cancel", {"reason": "client_refused"}).json()
    assert connector(client, key, TASKS).json()["tasks"] == []
    sale = order["onec_sale"]
    assert (sale["status"], sale["error"], sale["left"]) == ("failed", "order_cancelled", False)


def test_accountant_drops_the_waybill_of_a_cancelled_order(client, key, people, placed):  # noqa: F811
    press(client, placed["id"])
    task = connector(client, key, TASKS).json()["tasks"][0]
    connector(client, key, f"{TASKS}/{task['id']}", {"ref": REF, "number": "7"})
    less(client, placed, 1, "4")
    sale = view(client, placed)["onec_sale"]
    assert (sale["old"], sale["left"]) == (True, False)
    step(client, placed, "cancel", {"reason": "client_refused"})
    # Исправлять накладную отменённого заказа незачем: её удаляют.
    sale = view(client, placed)["onec_sale"]
    assert (sale["old"], sale["left"]) == (False, True)
    assert placed["id"] not in reasons(client)
    chat.login(client, people["accountant"])
    assert reasons(client) == {placed["id"]: ["drop_waybill"]}
    RawRecord.objects.create(entity=SALE, key=REF, payload={"DeletionMark": True})
    assert reasons(client) == {} and view(client, placed)["onec_sale"]["left"] is False


def test_unpaid_mark_works_before_the_documents_too(client, people, placed):  # noqa: F811
    chat.login(client, people["accountant"])
    step(client, placed, "paid")
    assert service.set_paid(placed["id"], paid=False, actor=people["accountant"]) is True
    chat.login(client, people["manager"])
    order = view(client, placed)
    assert (order["stage"], order["paid_at"], "cancel" in order["actions"]) == (
        "reserve", None, True)  # fmt: skip


def made(client, key, order):  # noqa: F811
    """Накладная создана в 1С, коннектор уже знает, что её надо напечатать."""
    press(client, order["id"])
    task = connector(client, key, TASKS).json()["tasks"][0]
    connector(client, key, f"{TASKS}/{task['id']}", {"ref": REF, "number": "7"})
    assert [row["kind"] for row in connector(client, key, TASKS).json()["tasks"]] == ["print"]
    return task["id"]


def test_form_printed_before_the_change_does_not_land_in_the_order(client, key, placed):  # noqa: F811
    task = made(client, key, placed)
    less(client, placed, 1, "4")
    answer = send_file(client, key, task)
    assert (answer.status_code, answer.json()) == (409, {"error": "print_cancelled"})
    order = view(client, placed)
    assert (order["files"], order["stage"]) == ([], "reserve")


def test_deleted_waybill_gives_the_reserve_back(client, key, placed, shop):  # noqa: F811
    """Документ удалили в 1С: товар на складе снова держит только резерв заказа."""
    made_id = made(client, key, placed)
    assert send_file(client, key, made_id).status_code == 200
    SyncRun.objects.create(run="r1", finished_at=timezone.now(), stats={"entities": {}})
    salt = [shop["salt"].pk]
    WriteTask.objects.update(posted=True)
    assert service._reserved(salt, "with") == {}
    raw = RawRecord.objects.create(entity=SALE, key=REF, payload={"DeletionMark": True})
    assert service._reserved(salt, "with") == {salt[0]: 10}
    # Новое задание встало на место удалённого документа: резерв по-прежнему держит заказ.
    press(client, placed["id"])
    assert WriteTask.objects.get(pk=made_id).error == "onec_deleted"
    raw.delete()
    assert service._reserved(salt, "with") == {salt[0]: 10}


def test_draft_takes_the_waybill_task_back(client, key, people, placed):  # noqa: F811
    press(client, placed["id"])
    order = step(client, placed, "draft").json()
    assert (order["stage"], order["onec_sale"]["error"]) == ("draft", "order_changed")
    assert connector(client, key, TASKS).json()["tasks"] == []
    step(client, placed, "submit")
    # Задание сняла CRM, а не 1С: «1С не создала накладную» здесь неправда.
    assert placed["id"] not in reasons(client)
    chat.login(client, people["accountant"])
    assert reasons(client)[placed["id"]] == ["make_documents"]


def test_order_changed_in_draft_needs_the_waybill_fixed(client, key, people, placed, shop):  # noqa: F811
    task = made(client, key, placed)
    step(client, placed, "draft")
    change(client, placed["id"], {"lines": [{"product_id": shop["glaze"].pk, "packs": "3"}]})
    assert step(client, placed, "submit").json()["stage"] == "reserve"
    assert send_file(client, key, task).json() == {"error": "print_cancelled"}
    assert view(client, placed)["onec_sale"]["old"] is True
    chat.login(client, people["accountant"])
    assert reasons(client)[placed["id"]] == ["fix_waybill"]


def test_waybill_is_queued_under_the_order_lock(client, placed):
    """Правка в ту же секунду ждёт: иначе 1С получит накладную на прежний состав."""
    with CaptureQueriesContext(connection) as seen:
        assert press(client, placed["id"]).status_code == 200
    rows = [row["sql"] for row in seen.captured_queries]
    lock = next(i for i, sql in enumerate(rows) if "FOR UPDATE" in sql and '"orders_order"' in sql)
    lines = next(i for i, sql in enumerate(rows) if '"orders_line"."quantity"' in sql)
    assert lock < lines
