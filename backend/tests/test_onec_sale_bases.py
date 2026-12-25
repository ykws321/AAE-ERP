"""Накладная заказа при 2 базах 1С (T43, D-171): с документами — в обе базы, без документов —
только во вторую. Форму печатает своя база заказа; коннектор берёт и закрывает только задания
своей базы."""

from types import SimpleNamespace

import pytest
from django.utils import timezone

from apps.catalog.models import Product, Warehouse
from apps.ledger import service as ledger
from apps.ledger.models import Counterparty
from apps.onec import service as onec
from apps.onec.models import WriteTask
from apps.orders.models import Order

from . import test_channels as chat
from .test_onec_sale import NEW_PARTY, REF, TASKS, connector, ordered, press, send_file  # noqa: F401
from .test_orders import API, cafe, kinds, people, shop  # noqa: F401
from .test_reduce import less, look, reasons, view

SECOND_REF = "aaaaaaaa-ee5a-11f1-9c1a-b047e9c3b29c"
TWIN_REF = "bbbbbbbb-ee57-11f1-9c1a-b047e9c3b29c"
SECOND_PARTY = "cccccccc-ee57-11f1-9c1a-b047e9c3b29c"


@pytest.fixture
def keys(db):
    return SimpleNamespace(main=onec.issue_token("office-pc"),
                           second=onec.issue_token("office-pc-2", "second"))  # fmt: skip


@pytest.fixture
def twin(db, shop, cafe):  # noqa: F811
    """Вторая база подключена: её склад, тот же товар со своей ссылкой, свой контрагент клиента."""
    Warehouse.objects.create(base="second", onec_ref="w2", name="Склад", docs="without")
    glaze = shop["glaze"]
    row = Product.objects.create(base="second", onec_ref=TWIN_REF, name=glaze.name,
                                 name_key=glaze.name_key, unit=glaze.unit,
                                 synced_at=timezone.now(), duplicate_of=glaze)  # fmt: skip
    Counterparty.objects.create(base="second", onec_ref=SECOND_PARTY, name=cafe.name, client=cafe)
    return row


def tasks(client, key, kind="sale"):
    return [task for task in connector(client, key, TASKS).json()["tasks"] if task["kind"] == kind]


def finish(client, key, task_id, ref, number):
    answer = connector(client, key, f"{TASKS}/{task_id}", {"ref": ref, "number": number})
    assert answer.status_code == 200, answer.content


def test_order_with_documents_goes_to_both_bases(client, keys, ordered, shop, twin):  # noqa: F811
    order = press(client, ordered["id"]).json()
    assert (order["onec_sale"]["base"], order["onec_sale"]["status"]) == ("main", "queued")
    assert (order["onec_sale_second"]["base"], order["onec_sale_second"]["status"]) == (
        "second", "queued")  # fmt: skip
    main, second = tasks(client, keys.main), tasks(client, keys.second)
    assert len(main) == len(second) == 1
    assert main[0]["lines"][0]["product"] == shop["glaze"].onec_ref
    assert second[0]["lines"][0]["product"] == TWIN_REF  # ссылка товара во второй базе
    assert second[0]["client"] == SECOND_PARTY
    assert second[0]["comment"] == main[0]["comment"] == f"CRM заказ №{ordered['id']}"

    finish(client, keys.main, main[0]["id"], REF, "00000004762")
    finish(client, keys.second, second[0]["id"], SECOND_REF, "00000000071")
    view = client.get(f"{API}/{ordered['id']}").json()
    assert view["onec_sale"]["number"] == "00000004762"
    assert view["onec_sale_second"]["number"] == "00000000071"
    assert "onec_sale" not in view["actions"]
    # Форму печатает своя база заказа: с документами — официальная. Вторая не печатает.
    assert [task["id"] for task in tasks(client, keys.main, "print")] == [main[0]["id"]]
    assert tasks(client, keys.second, "print") == []


def test_each_base_waits_for_its_own_correction(client, keys, people, ordered, twin):  # noqa: F811
    """Официальную накладную исправили, форма в заказе, а вторая база прежняя: дело не закрыто."""
    from apps.orders.models import Order as Row

    press(client, ordered["id"])
    main, second = tasks(client, keys.main)[0], tasks(client, keys.second)[0]
    finish(client, keys.main, main["id"], REF, "00000004762")
    finish(client, keys.second, second["id"], SECOND_REF, "00000000071")
    order = less(client, ordered, 0, "13").json()
    price = order["lines_items"][0]["price"]
    assert tasks(client, keys.main, "look") == [{"id": main["id"], "kind": "look", "ref": REF}]
    assert [task["id"] for task in tasks(client, keys.second, "look")] == [second["id"]]
    assert look(client, keys.main, main["id"],
                [(main["lines"][0]["product"], "13", price)]).json() == {"fixed": True}  # fmt: skip
    assert send_file(client, keys.main, main["id"]).status_code == 200
    order = view(client, ordered)
    assert (order["stage"], order["onec_sale"]["old"], order["onec_sale_second"]["old"]) == (
        "documents", False, True)  # fmt: skip
    chat.login(client, people["accountant"])
    assert "fix_waybill" in reasons(client)[ordered["id"]]
    assert tasks(client, keys.main, "look") == []
    assert (
        look(client, keys.second, second["id"], [(TWIN_REF, "13", price)]).json()["fixed"] is True
    )
    assert view(client, ordered)["onec_sale_second"]["old"] is False
    assert tasks(client, keys.second, "print") == []  # форму даёт только своя база заказа
    assert ordered["id"] not in reasons(client)
    assert Row.objects.get(pk=ordered["id"]).files.count() == 1


def test_order_without_documents_goes_only_to_the_second_base(client, keys, ordered, twin):  # noqa: F811
    Order.objects.filter(pk=ordered["id"]).update(docs=Order.Docs.WITHOUT)
    assert "onec_sale" in client.get(f"{API}/{ordered['id']}").json()["actions"]
    order = press(client, ordered["id"]).json()
    assert (order["onec_sale"]["base"], order["onec_sale"]["status"]) == ("second", "queued")
    assert order["onec_sale_second"] is None
    assert tasks(client, keys.main) == []
    second = tasks(client, keys.second)
    assert [line["product"] for line in second[0]["lines"]] == [TWIN_REF]
    finish(client, keys.second, second[0]["id"], SECOND_REF, "00000000072")
    assert [task["id"] for task in tasks(client, keys.second, "print")] == [second[0]["id"]]
    answer = send_file(client, keys.second, second[0]["id"])
    assert answer.status_code == 200, answer.content
    assert client.get(f"{API}/{ordered['id']}").json()["files"][0]["kind"] == "waybill"


def test_connector_closes_only_tasks_of_its_base(client, keys, ordered, twin):  # noqa: F811
    press(client, ordered["id"])
    main, second = tasks(client, keys.main)[0], tasks(client, keys.second)[0]
    body = {"ref": REF, "number": "1"}
    wrong = connector(client, keys.second, f"{TASKS}/{main['id']}", body)
    assert (wrong.status_code, wrong.json()) == (403, {"error": "wrong_base"})
    wrong = connector(client, keys.main, f"{TASKS}/{second['id']}", body)
    assert (wrong.status_code, wrong.json()) == (403, {"error": "wrong_base"})
    finish(client, keys.second, second["id"], SECOND_REF, "2")
    assert send_file(client, keys.main, second["id"]).json() == {"error": "wrong_base"}
    # Акты сверки — только официальная база: коннектор второй базы их не берёт и не закрывает.
    from datetime import date

    from apps.onec.models import ActTask

    act = ActTask.objects.create(client_id=1, client_ref=SECOND_PARTY, start=date(2026, 1, 1),
                                 end=date(2026, 6, 30))  # fmt: skip
    assert tasks(client, keys.second, "act") == []
    assert [task["id"] for task in tasks(client, keys.main, "act")] == [act.pk]
    assert connector(client, keys.second, "/api/v1/onec/acts/1", {"data": "JVBERi0x"}).json() == {
        "error": "wrong_base"
    }


def test_product_missing_in_the_second_base_stops_both_documents(client, keys, ordered, twin):  # noqa: F811
    twin.delete()
    assert press(client, ordered["id"]).json() == {"error": "product_not_in_second_base"}
    assert not WriteTask.objects.exists()


def test_second_base_party_by_the_same_ref_or_by_bin(client, keys, ordered, twin, cafe):  # noqa: F811
    """Контрагента второй базы нет у клиента: та же ссылка, что в официальной (копия базы), иначе
    поиск по БИН, как в официальной (S92). Нет ни того, ни другого — отказ до заданий."""
    Counterparty.objects.filter(base="second").update(client=None, onec_ref=cafe.onec_ref)
    press(client, ordered["id"])
    assert tasks(client, keys.second)[0]["client"] == cafe.onec_ref

    WriteTask.objects.all().delete()
    Counterparty.objects.filter(base="second").delete()
    assert press(client, ordered["id"]).json() == {"error": "client_not_in_onec"}
    assert not WriteTask.objects.exists()
    cafe.bin = "160440007161"
    cafe.save()
    press(client, ordered["id"])
    second = tasks(client, keys.second)[0]
    assert second["client"] == ""
    assert second["client_new"] == {"id": cafe.pk, "bin": "160440007161", "name": cafe.name}


def test_party_of_the_second_base_is_not_the_client_ref(client, keys, ordered, twin, cafe):  # noqa: F811
    """Клиент без ссылки идёт по БИН в обе базы. Ответ второй базы не даёт клиенту ссылку:
    ссылка клиента CRM — контрагент официальной базы (S92)."""
    cafe.onec_ref, cafe.bin = "", "160440007161"
    cafe.save()
    Counterparty.objects.filter(base="second").delete()
    press(client, ordered["id"])
    main, second = tasks(client, keys.main)[0], tasks(client, keys.second)[0]
    assert "client_new" in main and "client_new" in second
    answer = connector(client, keys.second, f"{TASKS}/{second['id']}",
                       {"ref": SECOND_REF, "number": "9", "client": SECOND_PARTY})  # fmt: skip
    assert answer.status_code == 200, answer.content
    cafe.refresh_from_db()
    assert cafe.onec_ref == ""
    answer = connector(client, keys.main, f"{TASKS}/{main['id']}",
                       {"ref": REF, "number": "10", "client": NEW_PARTY})  # fmt: skip
    cafe.refresh_from_db()
    assert cafe.onec_ref == NEW_PARTY


def test_failed_second_base_document_is_queued_again_alone(client, keys, ordered, twin):  # noqa: F811
    press(client, ordered["id"])
    main, second = tasks(client, keys.main)[0], tasks(client, keys.second)[0]
    finish(client, keys.main, main["id"], REF, "5")
    bad = connector(client, keys.second, f"{TASKS}/{second['id']}",
                    {"error": "no_contract", "text": "Нет договора"})  # fmt: skip
    assert bad.status_code == 200
    view = client.get(f"{API}/{ordered['id']}").json()
    assert view["onec_sale_second"]["status"] == "failed"
    assert "onec_sale" in view["actions"]
    order = press(client, ordered["id"]).json()
    assert order["onec_sale"]["status"] == "done"
    assert order["onec_sale_second"]["status"] == "queued"
    assert WriteTask.objects.filter(base="main").count() == 1
    assert tasks(client, keys.main) == []


def test_second_base_document_links_the_order(client, keys, ordered, twin):  # noqa: F811
    """Накладная второй базы знает заказ: проверка оплат и резерв берут её по ссылке с меткой
    базы (ledger.qualified), а не по сумме."""
    Order.objects.filter(pk=ordered["id"]).update(docs=Order.Docs.WITHOUT)
    press(client, ordered["id"])
    second = tasks(client, keys.second)[0]
    finish(client, keys.second, second["id"], SECOND_REF, "8")
    marked = ledger.qualified("second", SECOND_REF)
    assert onec.sale_orders([marked, SECOND_REF]) == {marked: ordered["id"]}
    # Та же ссылка без метки — документ официальной базы, не наш.
    assert onec.sale_orders([SECOND_REF]) == {}
    assert onec.done_sales([ordered["id"]]) == {}  # сверка A-033 берёт официальную базу
    send_file(client, keys.second, second["id"])
    assert list(onec.draft_files().values()) == [marked]
