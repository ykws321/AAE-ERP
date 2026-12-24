"""Клиент отказался от оплаченного заказа (T62, круг 89, D-305): менеджер просит отмену, бухгалтерия
возвращает деньги, заказ отменяется сам. Ошибочную оплату до отгрузки снимают в самом заказе."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.onec.models import WriteTask
from apps.orders import service
from apps.orders.models import Order
from apps.payments.models import Check

from . import test_channels as chat
from .conftest import post_json
from .test_orders import (  # noqa: F401
    API,
    cafe,
    gateway_settings,
    kinds,
    people,
    shop,
    upload,
)
from .test_reduce import less, line, placed, reasons, step, view  # noqa: F401

WHY = {"reason": "client_refused", "note": "Закрывают кафе"}


@pytest.fixture
def paid(client, people, placed):  # noqa: F811
    """Предоплата пришла, товар ещё на складе: заказ ждёт отгрузку."""
    chat.login(client, people["accountant"])
    upload(client, placed["id"])
    chat.login(client, people["manager"])
    step(client, placed, "handed")
    chat.login(client, people["accountant"])
    order = step(client, placed, "paid").json()
    assert order["stage"] == "shipment"
    chat.login(client, people["manager"])
    return order


def test_paid_order_is_cancelled_after_the_money_goes_back(client, people, paid):  # noqa: F811
    actions = view(client, paid)["actions"]
    assert "cancel" not in actions and "ask_cancel" in actions
    asked = step(client, paid, "ask-cancel", WHY).json()
    assert (asked["stage"], asked["refund_asked"], asked["cancel_note"]) == (
        "shipment", True, "Закрывают кафе")  # fmt: skip
    assert asked["actions"] == ["keep"]
    assert reasons(client) == {}
    chat.login(client, people["accountant"])
    assert reasons(client) == {paid["id"]: ["refund"]}
    assert view(client, paid)["actions"] == ["unpay"]
    done = step(client, paid, "unpaid").json()
    assert (done["stage"], done["cancel_reason"], done["paid_at"], done["reserved_until"]) == (
        "cancelled", "client_refused", None, None)  # fmt: skip
    # Отменённый заказ отмены не ждёт: метки в списках нет.
    assert done["refund_asked"] is False and reasons(client) == {}
    names = list(AuditLog.objects.filter(action__startswith="orders.").order_by("id")
                 .values_list("action", flat=True))  # fmt: skip
    assert names[-3:] == ["orders.refund_asked", "orders.unpaid", "orders.cancelled"]


def test_client_changed_his_mind(client, people, paid):  # noqa: F811
    step(client, paid, "ask-cancel", WHY)
    order = step(client, paid, "ask-cancel", {"asked": False}).json()
    assert (order["stage"], order["refund_asked"]) == ("shipment", False)
    assert (order["cancel_reason"], order["cancel_note"]) == ("", "")
    assert "ask_cancel" in order["actions"]
    assert AuditLog.objects.filter(action="orders.refund_dropped").count() == 1
    # Второе нажатие ничего не меняет и в журнал не пишет.
    assert step(client, paid, "ask-cancel", {"asked": False}).status_code == 200
    assert AuditLog.objects.filter(action="orders.refund_dropped").count() == 1
    # Оплату сняли без просьбы: заказ не отменяется, а снова ждёт деньги.
    chat.login(client, people["accountant"])
    order = step(client, paid, "unpaid").json()
    assert (order["stage"], order["paid_at"]) == ("payment", None)


def test_order_waiting_for_the_refund_stands_still(client, people, paid):  # noqa: F811
    step(client, paid, "ask-cancel", WHY)
    moves = [
        ("reduce", {"line_id": line(paid, 0)["id"], "quantity": "1"}),
        ("reserve", {}),
        ("missing", {"line_id": line(paid, 0)["id"]}),
        ("shipping", {"ship_on": None, "way": "pickup", "place": ""}),
        ("ask-cancel", WHY),
    ]
    for path, body in moves:
        answer = step(client, paid, path, body)
        assert (answer.status_code, answer.json()) == (409, {"error": "refund_asked"}), path
    assert step(client, paid, "onec-sale").json() == {"error": "onec_sale_not_allowed"}
    chat.login(client, people["storekeeper"])
    for path in ("packed", "shipped"):
        assert step(client, paid, path).json() == {"error": "refund_asked"}
    counts = client.get("/api/v1/stock/orders").json()["counts"]
    assert (counts["pick"], counts["packed"], counts["ship"]) == (0, 0, 0)
    assert reasons(client) == {} and not Order.objects.get(pk=paid["id"]).packed_at


@pytest.mark.parametrize("body, code", [({"reason": "why"}, "bad_reason"), ({}, "bad_reason")])
def test_refund_needs_a_reason(client, paid, body, code):  # noqa: F811
    assert step(client, paid, "ask-cancel", body).json() == {"error": code}


def test_only_a_paid_order_on_the_shelf_waits_for_a_refund(client, people, placed):  # noqa: F811
    # Не оплачен: отмена сразу. Отгружен: возврат идёт через претензию.
    assert "ask_cancel" not in view(client, placed)["actions"]
    assert step(client, placed, "ask-cancel", WHY).json() == {"error": "bad_stage"}
    chat.login(client, people["accountant"])
    assert "unpay" not in view(client, placed)["actions"]
    assert step(client, placed, "unpaid").json() == {"error": "bad_stage"}


def test_shipped_order_is_unpaid_only_in_the_payment_check(client, people, paid):  # noqa: F811
    assert step(client, paid, "shipped").status_code == 200
    # Отсрочка: отгружен и оплачен раньше срока, но ещё не закрыт.
    Order.objects.filter(pk=paid["id"]).update(stage="payment")
    assert step(client, paid, "ask-cancel", WHY).json() == {"error": "bad_stage"}
    chat.login(client, people["accountant"])
    assert "unpay" not in view(client, paid)["actions"]
    assert step(client, paid, "unpaid").json() == {"error": "bad_stage"}


def test_wrong_payment_mark_is_taken_back(client, people, paid, cafe):  # noqa: F811
    """Отметку поставили не тому заказу. «Проверка оплат» неотгруженных заказов не показывает."""
    row = Check.objects.create(key="o:1", day="2026-12-24", order_id=paid["id"], client=cafe,
                               total=1, state="paid", method="cash", source="order")  # fmt: skip
    other = Check.objects.create(key="o:2", day="2026-12-24", client=cafe, total=1,
                                 state="paid", method="cash", source="order")  # fmt: skip
    assert step(client, paid, "unpaid").status_code == 403  # деньги отмечает бухгалтерия
    chat.login(client, people["accountant"])
    order = step(client, paid, "unpaid").json()
    assert (order["stage"], order["paid_at"], "pay" in order["actions"]) == ("payment", None, True)
    row.refresh_from_db()
    other.refresh_from_db()
    assert (row.state, row.method, row.source, row.checked_by) == (
        "unpaid", "", "person", people["accountant"])  # fmt: skip
    assert other.state == "paid"


def test_refund_request_belongs_to_the_owner(client, people, paid):  # noqa: F811
    chat.login(client, people["other"])
    assert step(client, paid, "ask-cancel", WHY).status_code in (403, 404)
    chat.login(client, people["accountant"])
    assert step(client, paid, "ask-cancel", WHY).status_code == 403


def test_cancelled_after_a_refund_drops_the_waybill_task(client, people, paid):  # noqa: F811
    WriteTask.objects.create(order_id=paid["id"], base="main", status="queued", payload={})
    step(client, paid, "ask-cancel", WHY)
    # Просьба накладную ещё не снимает: клиент может передумать.
    assert WriteTask.objects.get().status == "queued"
    chat.login(client, people["accountant"])
    step(client, paid, "unpaid")
    task = WriteTask.objects.get()
    assert (task.status, task.error) == ("failed", "order_cancelled")


def test_history_says_what_was_cut(client, placed):  # noqa: F811
    less(client, placed, 1, "4")
    row = next(r for r in view(client, placed)["history"] if r["action"] == "orders.line_reduced")
    name = line(placed, 1)["name"]
    assert row["cut"] == {"product": name, "was": "10.000", "now": "4.000", "unit": "кг"}
    assert (
        post_json(client, f"{API}/{placed['id']}/cancel", WHY).json()["history"][0]["cut"] is None
    )


def test_nothing_is_bought_for_an_order_nobody_wants(client, people, paid):  # noqa: F811
    """Строка «товара нет» отменённого заказа оставалась у закупщика навсегда."""
    step(client, paid, "missing", {"line_id": line(paid, 0)["id"]})
    assert [row["order_id"] for row in service.purchase_tasks(people["purchaser"])] == [paid["id"]]
    step(client, paid, "ask-cancel", WHY)
    assert service.purchase_tasks(people["purchaser"]) == []
    assert service.purchase_task_count() == 0
    step(client, paid, "ask-cancel", {"asked": False})
    assert service.purchase_task_count() == 1
    Order.objects.filter(pk=paid["id"]).update(stage="cancelled")
    assert service.purchase_task_count() == 0


def test_waybill_left_after_the_refund_waits_for_the_accountant(client, people, paid):  # noqa: F811
    WriteTask.objects.create(order_id=paid["id"], base="main", status="done", payload={},
                             onec_ref="ref-1", onec_number="7")  # fmt: skip
    step(client, paid, "ask-cancel", WHY)
    chat.login(client, people["accountant"])
    step(client, paid, "unpaid")
    assert Order.objects.get(pk=paid["id"]).refund_asked_at is None
    assert reasons(client) == {paid["id"]: ["drop_waybill"]}


def test_payment_check_does_not_cancel_the_order(client, people, paid, cafe):  # noqa: F811
    """Менеджер отмечает оплаты своих клиентов, но деньги клиенту возвращает бухгалтерия."""
    row = Check.objects.create(key="o:1", day=timezone.localdate(), order_id=paid["id"],
                               client=cafe, owner=people["manager"], total=1, state="paid",
                               method="cash", source="order")  # fmt: skip
    url = f"/api/v1/payments/checks/{row.pk}"
    step(client, paid, "ask-cancel", WHY)
    for who in ("manager", "accountant"):
        chat.login(client, people[who])
        answer = post_json(client, url, {"state": "unpaid"})
        assert (answer.status_code, answer.json()) == (409, {"error": "refund_in_order"}), who
    # Сборка проверки оплат переносит отметки сама: заказ она тоже не отменяет.
    assert service.set_paid(paid["id"], paid=False) is False
    row.refresh_from_db()
    assert (row.state, Order.objects.get(pk=paid["id"]).stage) == ("paid", "shipment")
    chat.login(client, people["manager"])
    step(client, paid, "ask-cancel", {"asked": False})
    # И без просьбы об отмене: снял оплату бухгалтерии — и отменил бы заказ сам.
    assert post_json(client, url, {"state": "unpaid"}).json() == {"error": "not_your_payment"}
    assert post_json(client, url, {"state": "paid", "method": "cash"}).status_code == 200
    # Оплату поставила CRM по 1С: ничья отметка — не своя.
    Order.objects.filter(pk=paid["id"]).update(paid_by=None)
    assert post_json(client, url, {"state": "unpaid"}).json() == {"error": "not_your_payment"}
    Order.objects.filter(pk=paid["id"]).update(paid_by=people["manager"])
    # Отметил сам, но деньги уже видны в 1С: это не ошибка, снимает бухгалтерия.
    # Оплата в валюте тенге не закрывает: сумма 0, а ссылка на оплату есть.
    Check.objects.filter(pk=row.pk).update(seen=["usd-1"], onec_paid=0)
    assert post_json(client, url, {"state": "unpaid"}).json() == {"error": "not_your_payment"}
    Check.objects.filter(pk=row.pk).update(seen=[])
    # Свою ошибку снимает тот, кто отметил.
    assert post_json(client, url, {"state": "unpaid"}).status_code == 200
    assert Order.objects.get(pk=paid["id"]).stage == "payment"


def test_accountant_takes_any_payment_back_in_the_check(client, people, paid, cafe):  # noqa: F811
    row = Check.objects.create(key="o:1", day=timezone.localdate(), order_id=paid["id"],
                               client=cafe, owner=people["manager"], total=1, state="paid",
                               method="cash", source="onec")  # fmt: skip
    Order.objects.filter(pk=paid["id"]).update(paid_by=None)
    url = f"/api/v1/payments/checks/{row.pk}"
    chat.login(client, people["accountant"])
    assert post_json(client, url, {"state": "unpaid"}).status_code == 200
    # Товар уже у клиента: заказ не отменить, и менеджер правит отметку, как раньше (D-168).
    Order.objects.filter(pk=paid["id"]).update(shipped_at=timezone.now(), paid_at=timezone.now(),
                                               stage="closed")  # fmt: skip
    chat.login(client, people["manager"])
    assert post_json(client, url, {"state": "unpaid"}).status_code == 200


def test_payment_rule_holds_for_every_caller(people, paid):  # noqa: F811
    """Отметку накладной 1С сборка переносит к заказу сама: правило то же, что у кнопки."""
    for actor in (None, people["manager"]):
        assert service.set_paid(paid["id"], paid=False, actor=actor, source="person") is False
        assert Order.objects.get(pk=paid["id"]).paid_at
    Order.objects.filter(pk=paid["id"]).update(paid_by=None)
    assert service.set_paid(paid["id"], paid=False, actor=None) is False
    assert service.set_paid(paid["id"], paid=False, actor=people["accountant"]) is True


def test_the_order_is_locked_while_the_right_is_checked(client, people, paid, cafe):  # noqa: F811
    row = Check.objects.create(key="o:1", day=timezone.localdate(), order_id=paid["id"],
                               client=cafe, total=1, state="paid", source="order")  # fmt: skip
    chat.login(client, people["accountant"])
    with CaptureQueriesContext(connection) as seen:
        assert post_json(client, f"/api/v1/payments/checks/{row.pk}",
                         {"state": "unpaid"}).status_code == 200  # fmt: skip
    rows = [item["sql"] for item in seen.captured_queries if '"orders_order"' in item["sql"]]
    assert "FOR UPDATE" in rows[0]
