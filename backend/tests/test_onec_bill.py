"""Счёт на оплату в 1С из заказа (T88, D-325): кнопка, задание коннектору, готовый файл в заказе."""

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import Role, RoleGrant
from apps.audit.models import AuditLog
from apps.onec import service as onec
from apps.onec.models import WriteTask
from apps.orders import service as orders
from apps.orders.models import File, Order
from config.errors import ApiProblem

from . import test_channels as chat
from .conftest import post_json
from .test_onec_sale import REF, TASKS, connector, key, ordered, press, send_file  # noqa: F401
from .test_onec_sale_bases import SECOND_REF, TWIN_REF, finish, keys, tasks, twin  # noqa: F401
from .test_orders import API, cafe, kinds, people, shop, upload  # noqa: F401
from .test_reduce import less, placed, reasons, step, view  # noqa: F401

BILL_REF = "b3932c89-001e-11f2-9c22-b047e9c3b29c"


def ask(client, order_id):
    return post_json(client, f"{API}/{order_id}/onec-bill")


def made(client, key, order_id, number="00000000015", ref=BILL_REF):  # noqa: F811
    """1С создала счёт: задание выдано и закрыто ответом коннектора."""
    answer = ask(client, order_id)
    assert answer.status_code == 200, answer.json()
    task = tasks(client, key, "bill")[0]
    finish(client, key, task["id"], ref, number)
    return task


def test_bill_goes_to_1c_and_its_form_lands_in_the_order(client, key, ordered, shop):  # noqa: F811
    assert "onec_bill" in ordered["actions"]
    order = ask(client, ordered["id"]).json()
    assert (order["onec_bill"]["status"], order["onec_sale"]) == ("queued", None)
    assert (
        order["onec_bill"]["old"] is False
    )  # счёта ещё нет: «на прежний состав» было бы неправдой
    # Счёт ждёт обмена: второго не просят, а накладную создать можно.
    assert "onec_bill" not in order["actions"] and "onec_sale" in order["actions"]
    assert ask(client, ordered["id"]).json() == {"error": "onec_bill_not_allowed"}

    got = connector(client, key, TASKS).json()["tasks"]
    assert [task["kind"] for task in got] == ["bill"]
    task = got[0]
    assert task["lines"] == [{"product": shop["glaze"].onec_ref, "quantity": "26.000",
                              "price": "1000.00"}]  # fmt: skip
    assert (task["comment"], task["post"]) == (f"CRM заказ №{ordered['id']}", False)
    assert task["manager"] == Order.objects.get(pk=ordered["id"]).owner.get_full_name() != ""

    finish(client, key, task["id"], BILL_REF, "00000000015")
    paper = {"id": task["id"], "kind": "print", "doc": "bill", "ref": BILL_REF,
             "number": "00000000015"}  # fmt: skip
    assert connector(client, key, TASKS).json()["tasks"] == [paper]
    answer = send_file(client, key, task["id"], name="Счёт на оплату 15.pdf")
    assert answer.status_code == 200, answer.content
    item = File.objects.get()
    assert (item.kind, item.order_id, item.added_by) == ("invoice", ordered["id"], None)
    order = view(client, ordered)
    assert (order["stage"], order["onec_bill"]["status"], order["onec_bill"]["old"]) == (
        "documents", "done", False)  # fmt: skip
    # Счёт готов: кнопки счёта нет, накладная ещё впереди.
    assert "onec_bill" not in order["actions"] and "onec_sale" in order["actions"]
    assert ask(client, ordered["id"]).json() == {"error": "onec_bill_not_allowed"}
    assert connector(client, key, TASKS).json()["tasks"] == []
    log = set(AuditLog.objects.values_list("action", flat=True))
    assert {"onec.bill_queued", "onec.bill_done", "orders.onec_file_added"} <= log
    assert not {"onec.sale_queued", "onec.sale_done"} & log


def test_posting_mode_is_for_waybills_only(client, key, people, ordered):  # noqa: F811
    chat.login(client, people["accountant"])
    assert post_json(client, f"{API}/settings/onec-post", {"onec_post": True}).status_code == 200
    ask(client, ordered["id"])
    press(client, ordered["id"])
    got = {task["kind"]: task["post"] for task in connector(client, key, TASKS).json()["tasks"]}
    assert got == {"bill": False, "sale": True}


def test_bill_is_never_taken_for_a_waybill(client, key, people, ordered, shop):  # noqa: F811
    """Счёт товар не списывает: резерв держится, склад и сверка о нём не знают, удалять нечего."""
    from apps.ledger.models import Sale
    from apps.onec.models import SyncRun

    pk, glaze = ordered["id"], shop["glaze"].pk
    task = made(client, key, pk, "00000004765")
    send_file(client, key, task["id"], name="Счёт на оплату.pdf")
    token = onec.check_token(key)
    SyncRun.objects.create(run="r9", token=token, finished_at=timezone.now() + timedelta(seconds=1))
    Sale.objects.create(onec_ref=BILL_REF, kind="sale", number="7", day=timezone.localdate(),
                        total=1, digest="0")  # fmt: skip
    assert orders._reserved({glaze}, "with")[glaze] > 0
    assert (onec.sale_task(pk), onec.done_sales([pk]), onec.alive_sales([pk])) == (None, {}, {})
    assert (onec.sale_orders([BILL_REF]), onec.draft_files(), onec.numbered("4765")) == ({}, {}, {})
    assert orders.onec_looks("main") == []
    # Коннектор «посмотреть накладную» на счёт не принимает.
    look = connector(client, key, f"{TASKS}/{task['id']}/look", {"gone": True, "lines": []})
    assert look.status_code == 404
    Order.objects.filter(pk=pk).update(stage="cancelled", stage_at=timezone.now())
    chat.login(client, people["accountant"])
    assert "drop_waybill" not in reasons(client).get(pk, [])


def test_new_composition_gets_a_new_bill(client, key, people, placed):  # noqa: F811
    pk = placed["id"]
    # Коннектор задание ещё не взял: счёт создастся сразу на новый состав.
    ask(client, pk)
    less(client, placed, 1, "8")
    task = tasks(client, key, "bill")[0]
    assert [row["quantity"] for row in task["lines"]][1] == "8.000"
    finish(client, key, task["id"], BILL_REF, "00000000015")
    send_file(client, key, task["id"], name="Счёт на оплату 15.pdf")
    assert "onec_bill" not in view(client, placed)["actions"]

    # Состав сменился после счёта: прежний клиенту не уйдёт, а новый можно создать сразу.
    order = less(client, view(client, placed), 1, "6").json()
    assert order["onec_bill"]["old"] is True and "onec_bill" in order["actions"]
    second = made(client, key, pk, "00000000016", SECOND_REF)
    assert [row["quantity"] for row in second["lines"]][1] == "6.000"
    assert view(client, placed)["onec_bill"]["number"] == "00000000016"
    send_file(client, key, second["id"], name="Счёт на оплату 16.pdf")
    order = view(client, placed)
    assert order["onec_bill"]["old"] is False and "onec_bill" not in order["actions"]
    assert [item["outdated"] for item in order["files"]].count(True) == 1


def test_composition_changed_while_1c_was_busy(client, key, placed):  # noqa: F811
    """Коннектор взял счёт, а состав сменили: форма прежнего в заказ не ложится."""
    ask(client, placed["id"])
    task = tasks(client, key, "bill")[0]
    order = less(client, placed, 1, "8").json()
    assert "onec_bill" not in order["actions"]  # 1С ещё создаёт прежний
    assert (order["onec_bill"]["status"], order["onec_bill"]["old"]) == ("taken", False)
    finish(client, key, task["id"], BILL_REF, "00000000015")
    assert tasks(client, key, "print") == []
    refused = send_file(client, key, task["id"], name="Счёт на оплату 15.pdf")
    assert refused.json() == {"error": "print_cancelled"}
    order = view(client, placed)
    assert order["onec_bill"]["old"] is True and "onec_bill" in order["actions"]
    assert not File.objects.exists()


@pytest.mark.parametrize(("path", "body"), [("draft", {}), ("cancel", {"reason": "price"})])
def test_bill_that_1c_did_not_take_is_dropped(client, key, ordered, path, body):  # noqa: F811
    ask(client, ordered["id"])
    answer = step(client, ordered, path, body)
    assert answer.status_code == 200, answer.json()
    assert connector(client, key, TASKS).json()["tasks"] == []
    assert WriteTask.objects.get().status == "failed"
    assert onec.refused_bills() == []  # это не отказ 1С


def test_bill_is_for_an_order_waiting_for_money(client, key, people, ordered):  # noqa: F811
    pk = ordered["id"]
    now = timezone.now()
    for fields, wanted in [
        ({"stage": "documents"}, True),
        ({"stage": "payment"}, True),
        # Отсрочка: товар уехал, а клиент ещё платит.
        ({"stage": "payment", "shipped_at": now}, True),
        ({"stage": "payment", "shipped_at": None, "paid_at": now}, False),
        ({"stage": "shipment", "paid_at": None, "refund_asked_at": now}, False),
        ({"stage": "closed", "refund_asked_at": None}, False),
        ({"stage": "cancelled"}, False),
        ({"stage": "draft"}, False),
    ]:
        Order.objects.filter(pk=pk).update(**fields)
        assert ("onec_bill" in view(client, ordered)["actions"]) is wanted, fields
        if not wanted:
            assert ask(client, pk).json() == {"error": "onec_bill_not_allowed"}, fields
    assert not WriteTask.objects.exists()


def test_who_sees_the_button_and_the_bill(client, key, people, ordered):  # noqa: F811
    pk = ordered["id"]
    for role, sees in [("other", False), ("accountant", True), ("head", True),
                       ("storekeeper", False), ("director", False)]:  # fmt: skip
        chat.login(client, people[role])
        answer = client.get(f"{API}/{pk}")
        if answer.status_code == 200:
            assert ("onec_bill" in answer.json()["actions"]) is sees, role
        if not sees:
            assert ask(client, pk).status_code in (403, 404, 409), role
    # Чужой заказ менеджер не ведёт, даже когда видит его.
    order = Order.objects.get(pk=pk)
    assert not {"onec_bill", "onec_sale"} & set(orders.allowed(people["other"], order))
    chat.login(client, people["manager"])
    made(client, key, pk)
    assert view(client, ordered)["onec_bill"]["number"] == "00000000015"
    # Складу цены и счёт не видны.
    chat.login(client, people["storekeeper"])
    assert view(client, ordered)["onec_bill"] is None
    assert client.get(f"{API}/list", {"q": "00000000015"}).json()["total"] == 0


def test_order_without_a_document_waits_for_its_manager_too(client, key, people, ordered):  # noqa: F811
    """Кнопка счёта у менеджера, а «Нужен документ 1С» видел только бухгалтер (T88)."""

    def waits(role):
        chat.login(client, people[role])
        return "make_documents" in reasons(client).get(ordered["id"], [])

    assert [waits(role) for role in ("manager", "accountant", "other", "head", "storekeeper")] == [
        True, True, False, False, False]  # fmt: skip
    chat.login(client, people["manager"])
    ask(client, ordered["id"])
    assert (waits("manager"), waits("accountant")) == (False, False)  # 1С делает: придёт само
    connector(client, key, TASKS)  # коннектор взял задание
    assert (waits("manager"), waits("accountant")) == (False, False)
    # Обмен стоит дольше 15 минут: документ положит человек.
    late = timezone.now() - timedelta(minutes=16)
    WriteTask.objects.update(created_at=late)
    assert (waits("manager"), waits("accountant")) == (True, True)
    WriteTask.objects.update(created_at=late + timedelta(minutes=2))
    assert (waits("manager"), waits("accountant")) == (False, False)
    WriteTask.objects.all().delete()
    # Товара нет на складе: сначала решают о нём, состав ещё сменится.
    chat.login(client, people["manager"])
    item = view(client, ordered)["lines_items"][0]["id"]
    step(client, ordered, "missing", {"line_id": item})
    assert (waits("manager"), waits("accountant")) == (False, True)
    chat.login(client, people["manager"])
    step(client, ordered, "missing", {"line_id": item, "missing": False})
    assert waits("manager") is True
    # Кнопку у роли забрали — и не зовём.
    off = RoleGrant.objects.create(role="manager", kind="action", code="orders.onec_sale",
                                   allowed=False)  # fmt: skip
    assert waits("manager") is False
    off.delete()
    # Без документов и без второй базы кнопки у менеджера нет: звать его нечестно.
    Order.objects.filter(pk=ordered["id"]).update(docs="without")
    assert (waits("manager"), waits("accountant")) == (False, True)


def test_order_is_found_by_the_number_of_its_bill(client, key, people, ordered):  # noqa: F811
    """Клиент платит «по счёту № 15»: бухгалтер набирает этот номер."""
    made(client, key, ordered["id"], "00000000077")
    chat.login(client, people["accountant"])
    for text in ("77", "00000000077", "№ 77"):
        rows = client.get(f"{API}/list", {"q": text}).json()["items"]
        assert [(row["id"], row["bill"], row["waybill"]) for row in rows] == [
            (ordered["id"], "00000000077", "")], text  # fmt: skip


def test_refused_bill_waits_for_the_manager(client, key, people, ordered):  # noqa: F811
    pk = ordered["id"]

    def refuse(error="no_bank_account"):
        ask(client, pk)
        task = tasks(client, key, "bill")[0]
        answer = connector(client, key, f"{TASKS}/{task['id']}", {"error": error, "text": "Нет"})
        assert answer.status_code == 200, answer.content

    refuse()
    assert reasons(client)[pk] == ["onec_failed"]  # «Нужен документ 1С» рядом повторял бы то же
    chat.login(client, people["accountant"])
    assert reasons(client)[pk] == ["onec_failed"]
    chat.login(client, people["manager"])
    order = view(client, ordered)
    assert (order["onec_bill"]["status"], order["onec_bill"]["error"]) == (
        "failed", "no_bank_account")  # fmt: skip
    assert "onec_bill" in order["actions"]
    # Нажали ещё раз — ждём, снова отказ — снова зовём, хотя прежний счёт в 1С есть.
    ask(client, pk)
    assert pk not in onec.refused_bills()
    finish(client, key, tasks(client, key, "bill")[0]["id"], BILL_REF, "1")
    Order.objects.filter(pk=pk).update(changed_at=timezone.now())
    WriteTask.objects.filter(status="done").update(print_form=False)
    refuse("bill_not_published")
    assert "onec_failed" in reasons(client)[pk]
    # Клиент заплатил: счёт больше не нужен.
    Order.objects.filter(pk=pk).update(paid_at=timezone.now(), stage="shipment")
    assert "onec_failed" not in reasons(client).get(pk, [])


def test_order_of_the_second_base_gets_its_bill_there(client, keys, ordered, twin):  # noqa: F811
    """С документами — счёт только официальной базы. Без документов — второй (D-171)."""
    ask(client, ordered["id"])
    assert len(tasks(client, keys.main, "bill")) == 1 and not tasks(client, keys.second, "bill")
    WriteTask.objects.all().delete()
    Order.objects.filter(pk=ordered["id"]).update(docs=Order.Docs.WITHOUT)
    assert reasons(client)[ordered["id"]] == ["make_documents"]  # вторая база есть — есть и кнопка
    assert ask(client, ordered["id"]).json()["onec_bill"]["base"] == "second"
    assert not tasks(client, keys.main, "bill")
    task = tasks(client, keys.second, "bill")[0]
    assert task["lines"][0]["product"] == TWIN_REF


def test_without_the_second_base_there_is_no_button(client, key, ordered):  # noqa: F811
    Order.objects.filter(pk=ordered["id"]).update(docs=Order.Docs.WITHOUT)
    assert "onec_bill" not in view(client, ordered)["actions"]


def test_two_presses_at_once_give_one_bill(db, make_user):
    user = make_user(email="acc@example.kz", role=Role.ACCOUNTANT)
    onec.queue_bill(order_id=5, payload={"lines": []}, user=user, base="main")
    with pytest.raises(ApiProblem) as caught:
        onec.queue_bill(order_id=5, payload={"lines": []}, user=user, base="main")
    assert caught.value.code == "onec_bill_pending"
    # Накладной того же заказа счёт не мешает, а созданный счёт — новому.
    onec.queue_sale(order_id=5, payload={"lines": []}, user=user)
    WriteTask.bills.update(status="done")
    onec.queue_bill(order_id=5, payload={"lines": []}, user=user, base="main")
    assert (WriteTask.bills.count(), WriteTask.sales.count()) == (2, 1)
