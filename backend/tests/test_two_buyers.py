"""У клиента 2 покупателя 1С — ТОО и ИП (D-331): на кого счёт, накладная и акт, говорит человек.
Раньше CRM молча брала 1 из них, а менеджер узнавал об этом из готовой бумаги."""

import pytest

from apps.audit.models import AuditLog
from apps.ledger.models import Counterparty
from apps.onec.models import ActTask, WriteTask
from apps.orders.models import File, Order

from . import test_channels as chat
from .conftest import post_json
from .test_onec_act import act_state, acts, period
from .test_onec_bill import BILL_REF, ask, made
from .test_onec_sale import REF, TASKS, connector, key, ordered, press, send_file  # noqa: F401
from .test_onec_sale_bases import SECOND_PARTY, SECOND_REF, finish, keys, tasks, twin  # noqa: F401
from .test_orders import API, cafe, kinds, people, shop, upload  # noqa: F401
from .test_reduce import less, placed, view  # noqa: F401

LTD, SOLE = "11111111-ee57-11f1-9c1a-b047e9c3b29c", "22222222-ee57-11f1-9c1a-b047e9c3b29c"


@pytest.fixture
def two(cafe):  # noqa: F811
    """ТОО и ИП 1 клиента. Карточка сама связана с ТОО: прежде документ шёл на него."""
    cafe.onec_ref = LTD
    cafe.save()
    return [Counterparty.objects.create(onec_ref=ref, name=name, bin=bin_, client=cafe)
            for ref, name, bin_ in ((LTD, "ТОО Проба", "990540000011"),
                                    (SOLE, "ИП Проба", "901332300125"))]  # fmt: skip


def choose(client, order_id, buyer_id):
    return post_json(client, f"{API}/{order_id}/onec-buyer", {"buyer_id": buyer_id})


def picked(order):
    return [(row["name"], row["picked"], row["last"]) for row in order["onec_buyers"]]


def test_papers_wait_for_the_choice_and_go_to_the_chosen_buyer(client, key, ordered, two):  # noqa: F811
    pk = ordered["id"]
    order = view(client, ordered)
    assert picked(order) == [("ТОО Проба", False, False), ("ИП Проба", False, False)]
    assert order["onec_buyers"][1]["bin"] == "901332300125" and "onec_buyer" in order["actions"]
    for step in (ask, press):
        answer = step(client, pk)
        assert (answer.status_code, answer.json()) == (422, {"error": "choose_buyer"})
    assert tasks(client, key) == tasks(client, key, "bill") == []

    order = choose(client, pk, two[1].pk).json()
    assert picked(order) == [("ТОО Проба", False, False), ("ИП Проба", True, False)]
    assert AuditLog.objects.get(action="orders.onec_buyer_set").data["buyer"] == "ИП Проба"
    # 1С готовит счёт: сменить покупателя нельзя, пока документ в пути.
    assert "onec_buyer" not in ask(client, pk).json()["actions"]
    assert choose(client, pk, two[0].pk).json() == {"error": "onec_buyer_not_allowed"}
    task = tasks(client, key, "bill")[0]
    assert task["client"] == SOLE
    finish(client, key, task["id"], BILL_REF, "00000000015")
    send_file(client, key, task["id"], name="Счёт на оплату 15.pdf")
    order = view(client, ordered)
    assert (order["onec_bill"]["old"], order["files"][0]["outdated"]) == (False, False)

    # Клиент платит с ТОО: прежний счёт устарел, новый и накладная — на ТОО.
    assert order["stage"] == "documents"
    order = choose(client, pk, two[0].pk).json()
    assert (order["onec_bill"]["old"], order["files"][0]["outdated"]) == (True, True)
    # Заказ снова ждёт документ: «Документы у клиента» с прежним счётом было бы неправдой.
    assert (order["stage"], order["docs_ready_at"]) == ("reserve", None)
    assert "onec_bill" in order["actions"]
    assert made(client, key, pk, "00000000016", SECOND_REF)["client"] == LTD
    assert press(client, pk).status_code == 200
    sale = tasks(client, key)[0]
    assert sale["client"] == LTD
    finish(client, key, sale["id"], REF, "00000004762")
    # Накладная есть: на кого она, решено.
    assert "onec_buyer" not in view(client, ordered)["actions"]
    assert choose(client, pk, two[1].pk).json() == {"error": "onec_buyer_not_allowed"}


def test_bill_without_a_file_yet_is_old_after_the_change(client, key, ordered, two):  # noqa: F811
    """1С счёт создала, файл ещё не пришёл, клиент платит с другого юрлица: счёт уже прежний."""
    pk = ordered["id"]
    choose(client, pk, two[1].pk)
    ask(client, pk)
    finish(client, key, tasks(client, key, "bill")[0]["id"], BILL_REF, "00000000015")
    assert view(client, ordered)["onec_bill"]["old"] is False
    order = choose(client, pk, two[0].pk).json()
    assert order["onec_bill"]["old"] is True and "onec_bill" in order["actions"]
    # Файл прежнего счёта в заказ уже не придёт: коннектор его не печатает.
    assert not WriteTask.bills.get().print_form


def test_the_step_itself_can_name_the_buyer(client, key, ordered, two):  # noqa: F811
    """Окно выбора — перед документом: 1 нажатие выбирает покупателя и создаёт документ."""
    url, sole = f"{API}/{ordered['id']}", {"buyer_id": two[1].pk}
    assert picked(post_json(client, f"{url}/onec-bill", sole).json())[1][1] is True
    # Счёт ещё в пути, а накладная — на того же: выбор прежний, отказа нет.
    assert post_json(client, f"{url}/onec-sale", {"buyer_id": two[0].pk}).json() == {
        "error": "onec_buyer_not_allowed"}  # fmt: skip
    assert post_json(client, f"{url}/onec-sale", sole).status_code == 200
    got = connector(client, key, TASKS).json()["tasks"]
    assert {(task["kind"], task["client"]) for task in got} == {("bill", SOLE), ("sale", SOLE)}
    assert AuditLog.objects.filter(action="orders.onec_buyer_set").count() == 1


def test_choice_is_only_among_live_buyers_of_this_client(client, key, people, ordered, two):  # noqa: F811
    pk = ordered["id"]
    alien = Counterparty.objects.create(onec_ref="x", name="ТОО Чужое")
    assert choose(client, pk, alien.pk).json() == {"error": "bad_buyer"}
    choose(client, pk, two[1].pk)
    # Выбранного убрали в 1С: остался 1 — выбирать не из кого, документы идут на него.
    Counterparty.objects.filter(pk=two[1].pk).update(is_active=False)
    order = view(client, ordered)
    assert order["onec_buyers"] == [] and "onec_buyer" not in order["actions"]
    assert ask(client, pk).status_code == 200
    assert tasks(client, key, "bill")[0]["client"] == LTD
    # Склад покупателей не видит, чужой менеджер заказа не меняет.
    Counterparty.objects.filter(pk=two[1].pk).update(is_active=True)
    chat.login(client, people["storekeeper"])
    assert choose(client, pk, two[0].pk).status_code == 403


def test_two_records_with_one_bin_are_one_buyer(client, key, ordered, two):  # noqa: F811
    Counterparty.objects.filter(pk=two[1].pk).update(bin=two[0].bin)
    assert view(client, ordered)["onec_buyers"] == []
    assert ask(client, ordered["id"]).status_code == 200
    assert tasks(client, key, "bill")[0]["client"] == LTD


def test_next_order_remembers_the_last_buyer(client, ordered, two):  # noqa: F811
    choose(client, ordered["id"], two[1].pk)
    again = post_json(client, API, {"client_id": two[0].client_id, "repeat_of": ordered["id"]})
    order = view(client, again.json())
    # Подсказка, а не выбор: на кого документы, человек говорит сам.
    assert picked(order) == [("ТОО Проба", False, False), ("ИП Проба", False, True)]
    assert Order.objects.get(pk=order["id"]).onec_buyer is None


def test_second_base_gets_the_same_buyer(client, keys, ordered, two, twin):  # noqa: F811
    """Во второй базе — тот же покупатель, а не другое юрлицо клиента."""
    pk = ordered["id"]
    choose(client, pk, two[1].pk)
    # Там его нет, а БИН в 1С не заполнен или с опиской: найти или создать его не по чему.
    for bad in ("", "901332300126"):
        Counterparty.objects.filter(pk=two[1].pk).update(bin=bad)
        assert press(client, pk).json() == {"error": "buyer_not_in_second_base"}
    assert tasks(client, keys.main) == []  # все задания или ни одного
    Counterparty.objects.filter(pk=two[1].pk).update(bin=two[1].bin)
    mate = Counterparty.objects.create(base="second", onec_ref="s2", name="ИП Проба",
                                       bin=two[1].bin, client=two[1].client)  # fmt: skip
    assert press(client, pk).status_code == 200
    assert (tasks(client, keys.main)[0]["client"], tasks(client, keys.second)[0]["client"]) == (
        SOLE, mate.onec_ref)  # fmt: skip


def test_buyer_missing_in_the_second_base_is_made_there(client, keys, ordered, two, twin):  # noqa: F811
    """Как карточка без контрагента: коннектор второй базы найдёт покупателя по БИН или создаст."""
    choose(client, ordered["id"], two[1].pk)
    assert press(client, ordered["id"]).status_code == 200
    assert tasks(client, keys.main)[0]["client"] == SOLE
    task = tasks(client, keys.second)[0]
    assert (task["client"], task["client_new"]) == ("", {"bin": two[1].bin, "name": "ИП Проба"})


def test_second_base_follows_the_official_buyer(client, keys, ordered, two, twin):  # noqa: F811
    """В официальной базе покупатель 1, во второй их 2: документ второй базы — на того же."""
    Counterparty.objects.filter(pk=two[1].pk).delete()
    assert Counterparty.objects.filter(base="second").count() == 1  # первым стоит другой
    Counterparty.objects.create(base="second", onec_ref=LTD, name="ТОО", client=two[0].client)
    assert press(client, ordered["id"]).status_code == 200
    assert tasks(client, keys.second)[0]["client"] == LTD


def test_reducing_a_waiting_order_keeps_the_buyer(client, key, placed, two):  # noqa: F811
    """Счёт ждёт обмена, клиент берёт меньше: в задании новый состав и прежний покупатель."""
    choose(client, placed["id"], two[1].pk)
    ask(client, placed["id"])
    assert less(client, placed, 1, "8").status_code == 200
    task = tasks(client, key, "bill")[0]
    assert (task["client"], task["lines"][1]["quantity"]) == (SOLE, "8.000")


def test_act_is_made_for_the_named_buyer(client, key, people, two):  # noqa: F811
    cafe_row = two[0].client
    chat.login(client, people["manager"])
    state = client.get(act_state(cafe_row)).json()
    assert [row["name"] for row in state["buyers"]] == ["ТОО Проба", "ИП Проба"]
    assert post_json(client, acts(cafe_row), period()).json() == {"error": "choose_buyer"}
    assert not ActTask.objects.exists()
    done = post_json(client, acts(cafe_row), {**period(), "buyer_id": two[1].pk}).json()
    assert done["buyer"] == "ИП Проба" and ActTask.objects.get().client_ref == SOLE
    assert client.get(act_state(cafe_row)).json()["items"][0]["buyer"] == "ИП Проба"
    # Покупатель 1: выбирать не из кого, и имя в списке не нужно.
    Counterparty.objects.filter(pk=two[1].pk).update(client=None)
    state = client.get(act_state(cafe_row)).json()
    assert (state["buyers"], state["items"][0]["buyer"]) == ([], "")


def test_other_papers_do_not_send_the_order_back(client, people, ordered, two):  # noqa: F811
    """В заказе лежит только договор: прежних счетов нет, и этап заказа выбор не меняет."""
    chat.login(client, people["accountant"])
    upload(client, ordered["id"], name="Договор.pdf", kind="other")
    chat.login(client, people["manager"])
    assert choose(client, ordered["id"], two[1].pk).json()["stage"] == "documents"


def test_a_paper_added_by_hand_is_not_called_old(client, people, ordered, two):  # noqa: F811
    """Счёт положил бухгалтер: на кого он, CRM не знает и устаревшим не называет."""
    chat.login(client, people["accountant"])
    upload(client, ordered["id"])
    chat.login(client, people["manager"])
    order = choose(client, ordered["id"], two[1].pk).json()
    assert File.objects.get().kind == "invoice" and order["files"][0]["outdated"] is False
    assert order["stage"] == "documents"
