"""Накладная в 1С из заказа (S10, D-121): кнопка в заказе, задание коннектору, итог в заказе."""

import json
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import Role, RoleGrant
from apps.audit.models import AuditLog
from apps.onec import service as onec
from apps.onec.models import WriteTask
from apps.orders.models import Order

from . import test_channels as chat
from .conftest import post_json
from .test_orders import API, cafe, confirmed, kinds, people, shop  # noqa: F401

TASKS = "/api/v1/onec/tasks"
REF = "c958d2af-ee5a-11f1-9c1a-b047e9c3b29c"


@pytest.fixture
def key(db):
    return onec.issue_token("office-pc")


def connector(client, key, url, body=None):
    auth = {"HTTP_AUTHORIZATION": f"Bearer {key}"}
    if body is None:
        return client.get(url, **auth)
    return client.post(url, data=json.dumps(body), content_type="application/json", **auth)


@pytest.fixture
def ordered(client, people, kinds, shop, cafe):  # noqa: F811
    cafe.onec_ref = "d6ebc096-ee57-11f1-9c1a-b047e9c3b29c"
    cafe.save()
    return confirmed(client, people, kinds, shop, cafe)


def press(client, order_id):
    return post_json(client, f"{API}/{order_id}/onec-sale")


def test_manager_queues_the_waybill_and_the_connector_writes_it(client, key, ordered, shop):  # noqa: F811
    assert "onec_sale" in ordered["actions"]
    answer = press(client, ordered["id"])
    assert answer.status_code == 200, answer.json()
    order = answer.json()
    assert order["onec_sale"]["status"] == "queued"
    assert "onec_sale" not in order["actions"]  # 1 документ на заказ
    assert press(client, ordered["id"]).json() == {"error": "onec_sale_not_allowed"}

    got = connector(client, key, TASKS).json()["tasks"]
    assert len(got) == 1
    task = got[0]
    assert task["kind"] == "sale" and task["order"] == ordered["id"]
    assert task["post"] is False  # режим по умолчанию: черновик (A-022)
    assert task["client"] == "d6ebc096-ee57-11f1-9c1a-b047e9c3b29c"
    assert task["comment"] == f"CRM заказ №{ordered['id']}"
    # Счёт и З-2 печатают менеджера: исполнитель, ответственный за поставку (T87).
    assert task["manager"] == Order.objects.get(pk=ordered["id"]).owner.get_full_name() != ""
    assert task["lines"] == [{"product": shop["glaze"].onec_ref, "quantity": "26.000",
                              "price": "1000.00"}]  # fmt: skip
    # Взятое задание второй раз не выдаётся, пока коннектор не пропал.
    assert connector(client, key, TASKS).json()["tasks"] == []

    done = connector(client, key, f"{TASKS}/{task['id']}", {"ref": REF, "number": "00000004762"})
    assert done.status_code == 200, done.content
    view = client.get(f"{API}/{ordered['id']}").json()
    assert view["onec_sale"]["status"] == "done"
    assert view["onec_sale"]["number"] == "00000004762"
    assert "onec_sale" not in view["actions"]
    # Повтор того же ответа ничего не ломает.
    again = connector(client, key, f"{TASKS}/{task['id']}", {"ref": REF, "number": "00000004762"})
    assert again.status_code == 200
    actions = set(AuditLog.objects.values_list("action", flat=True))
    assert {"onec.sale_queued", "onec.sale_done"} <= actions


def test_product_only_in_the_second_base_gets_no_waybill(client, key, ordered, shop):  # noqa: F811
    """Товара нет в официальной базе 1С — накладная туда не уходит (D-169)."""
    from apps.catalog.models import Product

    Product.objects.filter(pk=shop["glaze"].pk).update(base="second")
    assert press(client, ordered["id"]).json() == {"error": "product_not_in_onec"}
    assert not WriteTask.objects.exists()


def test_failed_waybill_shows_the_reason_and_can_be_pressed_again(client, key, ordered):
    press(client, ordered["id"])
    task = connector(client, key, TASKS).json()["tasks"][0]
    bad = connector(client, key, f"{TASKS}/{task['id']}",
                    {"error": "no_contract", "text": "У контрагента нет договора"})  # fmt: skip
    assert bad.status_code == 200
    view = client.get(f"{API}/{ordered['id']}").json()
    assert view["onec_sale"]["status"] == "failed"
    assert view["onec_sale"]["error"] == "no_contract"
    assert "onec_sale" in view["actions"]
    assert press(client, ordered["id"]).json()["onec_sale"]["status"] == "queued"


def test_refused_waybill_waits_for_those_who_can_press_again(client, key, ordered, make_user):
    """1С отвечает через минуты: менеджер ушёл из заказа и ждал накладную, которой нет (T62)."""

    def seen(user):
        chat.login(client, user)
        rows = client.get(f"{API}/attention").json()
        return {row["id"] for row in rows if "onec_failed" in row["reasons"]}

    owner = Order.objects.get(pk=ordered["id"]).owner
    other = make_user(email="other-manager@example.kz", role=Role.MANAGER)
    keeper = make_user(email="keeper-refused@example.kz", role=Role.STOREKEEPER)
    book = make_user(email="book-refused@example.kz", role=Role.ACCOUNTANT)
    head = make_user(email="head-refused@example.kz", role=Role.SALES_HEAD)
    mine = {ordered["id"]}

    def refuse():
        chat.login(client, owner)
        assert press(client, ordered["id"]).status_code == 200
        assert seen(owner) == set()  # задание в пути: ждать ещё рано
        task = connector(client, key, TASKS).json()["tasks"][0]
        assert seen(owner) == set()
        connector(client, key, f"{TASKS}/{task['id']}", {"error": "no_contract", "text": "Нет"})
        return task["id"]

    refuse()
    assert (seen(owner), seen(book)) == (mine, mine)
    # РОП видит заказ менеджера, но причину исправляют менеджер и бухгалтерия.
    assert (seen(other), seen(keeper), seen(head)) == (set(), set(), set())
    # Кнопку у роли забрали: звать к ней нечестно.
    off = RoleGrant.objects.create(role="manager", kind="action", code="orders.onec_sale",
                                   allowed=False)  # fmt: skip
    assert seen(owner) == set()
    off.delete()
    # Причину исправили и нажали ещё раз: старый отказ больше не зовёт.
    refuse()
    assert WriteTask.objects.filter(status="failed").count() == 2 and seen(owner) == mine
    chat.login(client, owner)
    press(client, ordered["id"])
    assert seen(owner) == set() and seen(book) == set()
    # Заказ отгрузили или отменили: накладная из заказа ему не нужна.
    WriteTask.objects.update(status="failed")
    assert seen(owner) == mine
    Order.objects.filter(pk=ordered["id"]).update(shipped_at=timezone.now())
    assert seen(owner) == set()
    Order.objects.filter(pk=ordered["id"]).update(shipped_at=None, stage="cancelled")
    assert seen(owner) == set()


def test_lost_connector_gets_the_task_again_after_the_pause(client, key, ordered):
    press(client, ordered["id"])
    first = connector(client, key, TASKS).json()["tasks"]
    WriteTask.objects.update(taken_at=timezone.now() - timedelta(minutes=onec.RETAKE_MINUTES + 1))
    assert [t["id"] for t in connector(client, key, TASKS).json()["tasks"]] == [first[0]["id"]]


@pytest.mark.parametrize(
    "body, code",
    [
        ({}, "bad_result"),
        ({"ref": REF, "error": "no_contract"}, "bad_result"),
        ({"error": "made_up"}, "unknown_error"),
    ],
)
def test_bad_result_is_refused(client, key, ordered, body, code):
    press(client, ordered["id"])
    task = connector(client, key, TASKS).json()["tasks"][0]
    answer = connector(client, key, f"{TASKS}/{task['id']}", body)
    assert answer.status_code == 422
    assert answer.json() == {"error": code}


def test_result_for_a_task_not_taken_is_refused(client, key, ordered):
    press(client, ordered["id"])
    task = WriteTask.objects.get()
    answer = connector(client, key, f"{TASKS}/{task.pk}", {"ref": REF, "number": "1"})
    assert answer.status_code == 409


def test_connector_routes_need_the_key(client, ordered):
    assert client.get(TASKS).status_code == 401
    assert client.get(TASKS, HTTP_AUTHORIZATION="Bearer wrong").status_code == 401


def test_who_sees_the_button(client, people, ordered):  # noqa: F811
    oid = ordered["id"]
    for role, sees in [("other", False), ("accountant", True), ("head", True),
                       ("storekeeper", False), ("director", False)]:  # fmt: skip
        client.logout()
        chat.login(client, people[role])
        view = client.get(f"{API}/{oid}")
        if view.status_code != 200:
            assert not sees, role
            continue
        assert ("onec_sale" in view.json()["actions"]) is sees, role
        if not sees:
            assert press(client, oid).status_code in (403, 404, 409), role
    chat.login(client, people["accountant"])
    Order.objects.filter(pk=oid).update(shipped_at=timezone.now(), stage="payment")
    shipped = client.get(f"{API}/{oid}").json()["actions"]  # товар уехал: накладная уже не нужна
    assert "onec_sale" not in shipped and "onec_bill" in shipped


def test_order_without_documents_or_without_client_in_1c_gets_no_document(
    client,
    people,  # noqa: F811
    kinds,  # noqa: F811
    shop,  # noqa: F811
    cafe,  # noqa: F811
):
    order = confirmed(client, people, kinds, shop, cafe)
    assert "onec_sale" in order["actions"]
    assert press(client, order["id"]).json() == {"error": "client_not_in_onec"}
    Order.objects.filter(pk=order["id"]).update(docs=Order.Docs.WITHOUT)
    view = client.get(f"{API}/{order['id']}").json()
    assert "onec_sale" not in view["actions"]
    assert WriteTask.objects.count() == 0


def test_two_presses_at_once_give_one_task(db, monkeypatch, make_user):
    """2 нажатия разом: проверка обоих видит пустоту, база пускает только 1 задание."""
    from django.db import IntegrityError, transaction

    from config.errors import ApiProblem

    user = make_user(email="acc@example.kz")
    onec.queue_sale(order_id=5, payload={"lines": []}, user=user)
    with pytest.raises(IntegrityError), transaction.atomic():
        WriteTask.objects.create(order_id=5, payload={}, status=WriteTask.Status.DONE)

    class Blind:  # второй запрос не увидел первое задание: оно ещё не записано
        def __getattr__(self, name):
            return lambda *a, **k: self if name != "first" else None

    real = WriteTask.sales
    monkeypatch.setattr(WriteTask, "sales", type("M", (), {
        "select_for_update": lambda self: Blind(), "create": real.create})())  # fmt: skip
    with pytest.raises(ApiProblem) as caught:
        onec.queue_sale(order_id=5, payload={"lines": []}, user=user)
    assert caught.value.code == "onec_sale_pending"
    monkeypatch.undo()
    assert WriteTask.objects.filter(order_id=5).count() == 1
    # Отказ не мешает новому заданию после ошибки 1С.
    WriteTask.objects.filter(order_id=5).update(status=WriteTask.Status.FAILED)
    onec.queue_sale(order_id=5, payload={"lines": []}, user=user)


def test_accountant_turns_on_posting_and_the_task_carries_it(client, key, people, ordered):  # noqa: F811
    """Режим A-022: бухгалтерия выбирает «CRM проводит»; задание несёт режим на момент нажатия."""
    url = f"{API}/settings/onec-post"
    assert post_json(client, url, {"onec_post": True}).status_code == 403  # менеджер
    client.logout()
    chat.login(client, people["accountant"])
    setup = client.get(f"{API}/setup").json()
    assert (setup["onec_post"], setup["can_onec_post"]) == (False, True)
    assert post_json(client, url, {"onec_post": "да"}).status_code == 422
    assert post_json(client, url, {"onec_post": True}).json() == {"onec_post": True}
    assert AuditLog.objects.filter(action="orders.onec_post_set").count() == 1
    press(client, ordered["id"])
    task = connector(client, key, TASKS).json()["tasks"][0]
    assert task["post"] is True
    # 1С создала документ, но провести не дала: документ есть, причина видна в заказе.
    connector(client, key, f"{TASKS}/{task['id']}",
              {"ref": REF, "number": "7", "posted": False, "text": "Нет товара"})  # fmt: skip
    sale = client.get(f"{API}/{ordered['id']}").json()["onec_sale"]
    assert (sale["status"], sale["posted"], sale["error_text"]) == ("done", False, "Нет товара")


GOOD_BIN = "160440007161"  # контрольный разряд сходится
NEW_PARTY = "99999999-ee57-11f1-9c1a-b047e9c3b29c"


@pytest.mark.parametrize(
    ("code", "good"),
    [("160440007161", True), ("160440007162", False), ("16044000716", False),
     ("16044000716x", False), ("１６０４４０００７１６１", False), ("000000000000", True)],
)  # fmt: skip
def test_bin_check_digit(code, good):
    from apps.clients import service as clients

    assert clients.bin_checked(code) is good


def test_bin_second_pass_weights():
    """Остаток 10 на первом проходе: контрольный разряд считают веса 3–11, 1, 2."""
    from apps.clients import service as clients

    def rest(code, weights):
        return sum(int(d) * w for d, w in zip(code, weights, strict=True)) % 11

    head = next(f"{n:011d}" for n in range(1, 10**6) if rest(f"{n:011d}", range(1, 12)) == 10)
    second = rest(head, (3, 4, 5, 6, 7, 8, 9, 10, 11, 1, 2))
    assert second != 10
    assert clients.bin_checked(f"{head}{second}") is True
    assert clients.bin_checked(f"{head}{(second + 1) % 10}") is False


def test_client_without_ref_goes_by_bin_and_gets_the_party(
    client,
    key,
    people,  # noqa: F811
    kinds,  # noqa: F811
    shop,  # noqa: F811
    cafe,  # noqa: F811
):
    cafe.bin = GOOD_BIN
    cafe.save()
    order = confirmed(client, people, kinds, shop, cafe)
    assert press(client, order["id"]).status_code == 200
    task = connector(client, key, TASKS).json()["tasks"][0]
    assert task["client"] == ""
    assert task["client_new"] == {"id": cafe.pk, "bin": GOOD_BIN, "name": cafe.name}
    done = connector(client, key, f"{TASKS}/{task['id']}",
                     {"ref": REF, "number": "7", "client": NEW_PARTY})  # fmt: skip
    assert done.status_code == 200, done.content
    cafe.refresh_from_db()
    assert cafe.onec_ref == NEW_PARTY
    log = AuditLog.objects.get(action="onec.sale_done")
    assert log.data["client_linked"] is True


def test_party_from_the_exchange_is_used_before_the_bin(client, key, people, kinds, shop, cafe):  # noqa: F811
    from apps.ledger.models import Counterparty

    cafe.bin = GOOD_BIN
    cafe.save()
    Counterparty.objects.create(onec_ref=NEW_PARTY, name="x", bin=GOOD_BIN, client=cafe,
                                is_active=False)  # fmt: skip
    Counterparty.objects.create(onec_ref=REF, name="x", bin=GOOD_BIN, client=cafe)
    order = confirmed(client, people, kinds, shop, cafe)
    press(client, order["id"])
    task = connector(client, key, TASKS).json()["tasks"][0]
    assert task["client"] == REF  # неактивный контрагент не берётся
    assert "client_new" not in task


def test_a_buyer_deleted_in_1c_gets_no_document(client, key, people, kinds, shop, cafe):  # noqa: F811
    """Бухгалтер убрал дубль покупателя, а карточка держала его ссылку: накладная шла на него."""
    from apps.clients import dedup
    from apps.clients import service as clients
    from apps.clients.models import Client
    from apps.ledger import service as ledger
    from apps.ledger.models import Counterparty

    cafe.bin, cafe.onec_ref = GOOD_BIN, REF
    cafe.save()
    assert ledger.buyer_ref(cafe) == REF  # обмен покупателя ещё не принёс: ссылка новая
    dead = Counterparty.objects.create(onec_ref=REF, name="x", bin=GOOD_BIN, client=cafe)
    assert ledger.buyer_ref(cafe) == REF
    Counterparty.objects.filter(pk=dead.pk).update(is_active=False)
    alive = Counterparty.objects.create(onec_ref=NEW_PARTY, name="x", bin=GOOD_BIN, client=cafe)
    assert ledger.buyer_ref(cafe) == NEW_PARTY
    # Живого нет: коннектор найдёт или создаст покупателя по БИН, карточка получит новую ссылку.
    alive.delete()
    order = confirmed(client, people, kinds, shop, cafe)
    press(client, order["id"])
    task = connector(client, key, TASKS).json()["tasks"][0]
    assert (task["client"], task["client_new"]["id"]) == ("", cafe.pk)
    # Пока 1С создавала покупателя, карточку слили с другой: ссылка приходит в общую.
    common = Client.objects.create(name="Общая", name_key="общая")
    dedup.merge(common, cafe)
    connector(client, key, f"{TASKS}/{task['id']}",
              {"ref": REF, "number": "7", "client": NEW_PARTY})  # fmt: skip
    common.refresh_from_db()
    assert common.onec_ref == NEW_PARTY
    # Запоздалый ответ живую ссылку не меняет, ссылку на удалённого — меняет.
    assert clients.set_onec_ref(cafe.pk, "late") is False
    Counterparty.objects.create(onec_ref=NEW_PARTY, name="x")
    assert clients.set_onec_ref(cafe.pk, "late") is False
    Counterparty.objects.filter(onec_ref=NEW_PARTY).update(is_active=False)
    assert clients.set_onec_ref(cafe.pk, "late") is True
    common.refresh_from_db()
    assert common.onec_ref == "late"


def test_client_with_a_ref_keeps_it_whatever_the_connector_says(client, key, ordered, cafe):  # noqa: F811
    press(client, ordered["id"])
    task = connector(client, key, TASKS).json()["tasks"][0]
    connector(client, key, f"{TASKS}/{task['id']}", {"ref": REF, "number": "7",
                                                    "client": NEW_PARTY})  # fmt: skip
    cafe.refresh_from_db()
    assert cafe.onec_ref == "d6ebc096-ee57-11f1-9c1a-b047e9c3b29c"


def test_client_with_a_bad_bin_gets_no_task(client, people, kinds, shop, cafe):  # noqa: F811
    cafe.bin = "160440007162"
    cafe.save()
    order = confirmed(client, people, kinds, shop, cafe)
    assert press(client, order["id"]).json() == {"error": "bad_bin"}
    assert WriteTask.objects.count() == 0


def test_bad_client_ref_from_the_connector_is_refused(client, key, ordered):
    press(client, ordered["id"])
    task = connector(client, key, TASKS).json()["tasks"][0]
    answer = connector(client, key, f"{TASKS}/{task['id']}",
                       {"ref": REF, "client": "x' or 1"})  # fmt: skip
    assert answer.status_code == 422


PDF = b"%PDF-1.4 waybill Z-2"


def printed(client, key, ordered):
    """Документ создан в 1С: задание выдано и закрыто ответом коннектора."""
    press(client, ordered["id"])
    task = connector(client, key, TASKS).json()["tasks"][0]
    connector(client, key, f"{TASKS}/{task['id']}", {"ref": REF, "number": "00000004765"})
    return task["id"]


def send_file(client, key, task_id, data=PDF, name="Расходная накладная 4765.pdf"):
    import base64

    body = {"name": name, "data": base64.b64encode(data).decode()}
    return connector(client, key, f"{TASKS}/{task_id}/file", body)


def test_waybill_form_from_1c_lands_in_the_order_once(client, key, ordered):
    """S90 (A-043): созданный документ печатается в заказ файлом «накладная», 1 раз."""
    from apps.orders.models import File

    task_id = printed(client, key, ordered)
    wanted = [t for t in connector(client, key, TASKS).json()["tasks"] if t["kind"] == "print"]
    assert wanted == [{"id": task_id, "kind": "print", "doc": "sale", "ref": REF,
                       "number": "00000004765"}]  # fmt: skip
    answer = send_file(client, key, task_id)
    assert answer.status_code == 200, answer.content
    item = File.objects.get(pk=answer.json()["file"])
    assert (item.kind, item.order_id, item.added_by) == ("waybill", ordered["id"], None)
    view = client.get(f"{API}/{ordered['id']}").json()
    assert view["stage"] == "documents"  # первый документ ведёт заказ к документам
    assert connector(client, key, TASKS).json()["tasks"] == []
    again = send_file(client, key, task_id)
    assert again.json()["file"] == item.pk
    assert File.objects.filter(order_id=ordered["id"], kind="waybill").count() == 1
    assert AuditLog.objects.filter(action="orders.onec_file_added").count() == 1


def test_print_is_asked_for_a_day_only(client, key, ordered):
    task_id = printed(client, key, ordered)
    WriteTask.objects.filter(pk=task_id).update(done_at=timezone.now() - timedelta(hours=25))
    assert connector(client, key, TASKS).json()["tasks"] == []


@pytest.mark.parametrize(
    ("data", "name", "code"),
    [(b"MZ not a pdf", "Накладная.pdf", "attachment_type"),
     (PDF, "Накладная.exe", "attachment_type"),
     (b"", "Накладная.pdf", None)],
)  # fmt: skip
def test_file_that_is_not_a_pdf_is_refused(client, key, ordered, data, name, code):
    from apps.orders.models import File

    task_id = printed(client, key, ordered)
    answer = send_file(client, key, task_id, data=data, name=name)
    assert answer.status_code == 422
    if code:
        assert answer.json() == {"error": code}
    assert File.objects.count() == 0


def test_file_for_a_document_not_created_is_refused(client, key, ordered):
    press(client, ordered["id"])
    task = connector(client, key, TASKS).json()["tasks"][0]
    assert send_file(client, key, task["id"]).json() == {"error": "task_not_done"}
    assert send_file(client, key, 99999).status_code == 404


def test_file_route_needs_the_key(client, key, ordered):
    task_id = printed(client, key, ordered)
    answer = client.post(f"{TASKS}/{task_id}/file", data="{}", content_type="application/json")
    assert answer.status_code == 401


def test_draft_form_keeps_the_reserve_until_1c_posts_the_document(client, key, ordered, shop):  # noqa: F811
    """Форма черновика от коннектора (S90) товар в 1С не списывает: резерв держится, пока срез
    1С не знает документ проведённым. Проведённый документ снимает резерв, как накладная A-025."""
    from apps.ledger.models import Sale
    from apps.onec.models import SyncRun
    from apps.orders import service as orders

    glaze = shop["glaze"].pk
    task_id = printed(client, key, ordered)
    assert send_file(client, key, task_id).status_code == 200
    token = onec.check_token(key)
    SyncRun.objects.create(run="r9", token=token, finished_at=timezone.now() + timedelta(seconds=1))
    held = orders._reserved({glaze}, "with")
    assert held[glaze] > 0  # черновик: резерв на месте
    Sale.objects.create(onec_ref=REF, kind="sale", number="7", day=timezone.localdate(),
                        total=1, digest="0")  # fmt: skip
    assert orders._reserved({glaze}, "with").get(glaze) is None  # проведён: товар списан в 1С


def test_reconcile_finds_unposted_wrong_sum_and_waybill_less_shipment(client, key, ordered):
    """A-033: сверка CRM и 1С — накладная не проведена сутки, сумма другая, отгрузка без неё."""
    from apps.ledger.models import Sale
    from apps.orders import service as orders

    task_id = printed(client, key, ordered)
    order = Order.objects.get(pk=ordered["id"])
    assert orders.onec_reconcile()["docs"] == []  # создана только что: ждём проведения
    WriteTask.objects.filter(pk=task_id).update(done_at=timezone.now() - timedelta(days=2))
    found = orders.onec_reconcile()["docs"]
    assert [(row["order"], row["issue"]) for row in found] == [(order.pk, "not_posted")]
    sale = Sale.objects.create(onec_ref=REF, kind="sale", number="7", day=timezone.localdate(),
                               total=order.total, digest="0")  # fmt: skip
    assert orders.onec_reconcile()["docs"] == []  # проведена, сумма та же
    Sale.objects.filter(pk=sale.pk).update(total=order.total + 1)
    row = orders.onec_reconcile()["docs"][0]
    assert (row["issue"], row["onec_sum"]) == ("sum_differs", order.total + 1)
    WriteTask.objects.filter(pk=task_id).update(status="failed")
    Order.objects.filter(pk=order.pk).update(shipped_at=timezone.now())
    assert [row["issue"] for row in orders.onec_reconcile()["docs"]] == ["no_waybill"]
    from apps.orders.models import File

    File.objects.create(order_id=order.pk, kind="waybill", name="Накладная.pdf", path="x", size=1,
                        mime="application/pdf", digest="0" * 64)  # fmt: skip
    assert orders.onec_reconcile()["docs"] == []  # накладная вложена вручную (A-025)
    File.objects.filter(order_id=order.pk).delete()
    Order.objects.filter(pk=order.pk).update(docs=Order.Docs.WITHOUT)
    assert orders.onec_reconcile()["docs"] == []  # «без документов» в 1С не идёт


def test_reconcile_panel_is_for_accounting_and_heads(client, people, ordered):  # noqa: F811
    chat.login(client, people["manager"])
    assert client.get("/api/v1/reports/reconcile").status_code == 403
    chat.login(client, people["accountant"])
    panel = client.get("/api/v1/reports/reconcile").json()
    assert [tile["key"] for tile in panel["tiles"]] == [
        "exchange", "no_waybill", "not_posted", "sum_differs", "over_stock",
        "sales_apart"]  # fmt: skip
    assert [table["key"] for table in panel["tables"]] == [
        "reconcile_docs", "reconcile_stock", "reconcile_apart"]  # fmt: skip
