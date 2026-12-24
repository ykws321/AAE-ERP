"""Товара нет → клиент ждёт → товар пришёл → заказ (T62, круг 93, D-312): менеджер видит, кто и
чего ждёт, закуп отвечает на спрос, запись закрывается вместе с заказом и своей задачей."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.catalog.models import Product, StockLine
from apps.channels.models import Channel, Dialog, Member
from apps.clients.models import Client
from apps.deals.models import Deal, Task
from apps.demand import hints
from apps.demand import service as demand
from apps.demand.models import Ask, Lost, Waiting
from apps.orders import service as orders
from apps.orders.models import Order
from config.errors import ApiProblem

from . import test_channels as chat
from .conftest import post_json
from .test_demand import DEMAND, stock  # noqa: F401
from .test_demand_hints import say
from .test_orders import cafe, change, kinds, new_order, people, shop, terms  # noqa: F401
from .test_reduce import less, step, view


@pytest.fixture
def ready(client, people, kinds, stock, cafe):  # noqa: F811
    """Менеджер вошёл, у клиента условия и открытая сделка. Глазури 5 кг, соли 0."""
    cafe.onec_ref = "d6ebc096-ee57-11f1-9c1a-b047e9c3b29c"
    cafe.save()
    terms(cafe, kinds["opt"], deferral_days=0)
    Deal.objects.create(client=cafe, funnel="new_client", stage="new", stage_at=timezone.now(),
                        owner=people["manager"])  # fmt: skip
    chat.login(client, people["manager"])
    return stock


def have(product, quantity):
    StockLine.objects.filter(product=product).update(quantity=Decimal(quantity))


def wait(client, client_row, product, quantity, **extra):
    body = {"client_id": client_row.pk, "docs": "with", **extra}
    answer = post_json(client, f"{DEMAND}/waiting",
                       {**body, "product_id": product.pk, "quantity": quantity})  # fmt: skip
    assert answer.status_code == 200, answer.json()
    return answer.json()


def everyone(client):
    return client.get(f"{DEMAND}/waiting/all").json()


def supply(client, product, **body):
    return post_json(client, f"{DEMAND}/supply/{product.pk}", {"docs": "with", **body})


def asked(order_client, client_row, product, quantity):
    """Заказ клиента на 1 товар в резерве."""
    order = new_order(order_client, client_row)
    change(order_client, order["id"],
           {"lines": [{"product_id": product.pk, "quantity": quantity}]})  # fmt: skip
    return step(order_client, order, "submit").json()


def test_the_list_names_who_waits_and_for_what(client, people, ready, cafe):  # noqa: F811
    glaze = ready["glaze"]
    first = wait(client, cafe, glaze, "52")
    [row] = everyone(client)
    assert (row["client"], row["product"], row["quantity"]) == (
        cafe.name, "Проба глазурь (13кг)", "52.000",
    )  # fmt: skip
    assert (row["state"], row["free"], row["gone"], row["supply"]) == (
        "waiting",
        "5.000",
        False,
        "",
    )
    assert (row["mine"], row["can_close"], row["order_id"]) == (True, True, None)
    assert client.get("/api/v1/orders/counts").json()["waiting"] == 1
    # Чужой менеджер записи не видит, РОП видит все и знает, чья она.
    chat.login(client, people["other"])
    assert everyone(client) == [] and client.get("/api/v1/orders/counts").json()["waiting"] == 0
    [seen] = client.get(f"{DEMAND}/waiting", {"client_id": cafe.pk}).json()
    assert (seen["mine"], seen["can_close"], seen["owner"]) == (False, False, "Тимур")
    chat.login(client, people["head"])
    [seen] = everyone(client)
    assert (seen["id"], seen["mine"], seen["can_close"]) == (first["id"], False, True)
    # Остатков 1С нет — «свободно 0» было бы неправдой.
    StockLine.objects.all().delete()
    # Товар убрали из каталога: ждать его бесполезно.
    Product.objects.filter(pk=glaze.pk).update(is_active=False)
    [seen] = everyone(client)
    assert (seen["free"], seen["gone"]) == (None, True)


def test_a_closed_door_stays_closed(client, people, ready, cafe):  # noqa: F811
    """Чужой заказ в записи не называется: ссылка вела бы в отказ. Чужие новости не в счёт."""
    glaze = ready["glaze"]
    order = new_order(client, cafe)
    change(client, order["id"], {"lines": [{"product_id": glaze.pk, "quantity": "52"}]})
    wait(client, cafe, glaze, "52", order_id=order["id"])
    assert everyone(client)[0]["order_id"] == order["id"]
    chat.login(client, people["other"])
    [seen] = client.get(f"{DEMAND}/waiting", {"client_id": cafe.pk}).json()
    assert (seen["order_id"], seen["order_stage"]) == (None, "")
    Waiting.objects.update(state="arrived")
    assert demand.arrived_count(people["manager"]) == 1
    assert demand.arrived_count(people["other"]) == 0
    # Сотрудник стал кладовщиком: раздела у него нет, числа — тоже.
    Waiting.objects.update(owner=people["storekeeper"])
    assert demand.waiting_count(people["storekeeper"]) == 0


def test_the_order_is_made_from_the_wait(client, people, ready, cafe):  # noqa: F811
    glaze = ready["glaze"]
    row = wait(client, cafe, glaze, "20", docs="without")
    url = f"{DEMAND}/waiting/{row['id']}/order"
    # РОП чужой заказ не заводит: он стал бы заказом РОП.
    chat.login(client, people["head"])
    assert post_json(client, url).json() == {"error": "forbidden"}
    chat.login(client, people["other"])
    assert post_json(client, url).json() == {"error": "not_found"}
    chat.login(client, people["manager"])
    made = post_json(client, url).json()["order_id"]
    order = view(client, {"id": made})
    assert (order["client_id"], order["docs"], order["stage"]) == (cafe.pk, "without", "draft")
    assert [(line["product_id"], line["quantity"]) for line in order["lines_items"]] == [
        (glaze.pk, "20.000")
    ]
    # Второе нажатие открывает тот же черновик.
    assert post_json(client, url).json()["order_id"] == made and Order.objects.count() == 1
    [seen] = everyone(client)
    assert (seen["order_id"], seen["order_stage"]) == (made, "draft")
    # Черновик отменили — следующий заказ новый.
    step(client, order, "cancel", {"reason": "client_refused"})
    assert post_json(client, url).json()["order_id"] != made
    # Единицу товара сменила 1С: 20 кг в 20 шт не превращаются.
    Order.objects.update(stage="cancelled")
    Product.objects.filter(pk=glaze.pk).update(unit="шт")
    assert post_json(client, url).json() == {"error": "unit_changed"}
    [seen] = everyone(client)
    assert (seen["unit"], seen["free"]) == ("кг", None)  # «свободно 5 кг» было бы неправдой
    post_json(client, f"{DEMAND}/waiting/{row['id']}/cancel")
    assert post_json(client, url).json() == {"error": "waiting_closed"}


def test_the_order_closes_the_wait(client, ready, cafe):  # noqa: F811
    glaze = ready["glaze"]
    have(glaze, "26")  # заказ держит товар сам: его же резерв запись не удерживает
    row = wait(client, cafe, glaze, "26")
    demand._arrivals_job({})
    task = Task.objects.get(title__startswith="Товар пришёл")
    other = wait(client, Client.objects.create(name="Другой", name_key="другой"), glaze, "26")
    papers = wait(client, cafe, glaze, "26", docs="without")
    placed = asked(client, cafe, glaze, "26")
    assert placed["stage"] == "reserve"
    state = dict(Waiting.objects.values_list("pk", "state"))
    # Чужой клиент и другой режим документов ждут дальше.
    assert state == {row["id"]: "done", other["id"]: "waiting", papers["id"]: "waiting"}
    task.refresh_from_db()
    assert task.state == "done"
    log = AuditLog.objects.get(action="demand.waiting_ordered")
    assert log.data == {"order": placed["id"], "left": "0.000"}


def test_a_smaller_order_leaves_the_rest_waiting(client, ready, cafe):  # noqa: F811
    glaze = ready["glaze"]
    have(glaze, "60")
    row = wait(client, cafe, glaze, "100")
    placed = asked(client, cafe, glaze, "60")
    left = Waiting.objects.get()
    assert (left.pk, left.quantity, left.state) == (row["id"], Decimal(40), "waiting")
    # Заказ вернули в черновик и отправили снова: остаток он не закрывает второй раз.
    step(client, placed, "draft")
    step(client, placed, "submit")
    left.refresh_from_db()
    assert (left.quantity, left.state) == (Decimal(40), "waiting")


def test_the_rest_of_a_reduced_order_keeps_waiting(client, ready, cafe):  # noqa: F811
    glaze = ready["glaze"]
    have(glaze, "300")
    placed = asked(client, cafe, glaze, "100")
    less(client, placed, 0, "60", wait=True)
    step(client, placed, "draft")
    step(client, placed, "submit")
    row = Waiting.objects.get()
    assert (row.quantity, row.state, row.rest) == (Decimal(40), "waiting", True)
    # Клиент попросил ещё: это уже не остаток того заказа. Уменьшили снова — снова остаток.
    wait(client, cafe, glaze, "10")
    row.refresh_from_db()
    assert (row.quantity, row.rest) == (Decimal(10), False)
    less(client, placed, 0, "55", wait=True)
    row.refresh_from_db()
    assert (row.quantity, row.rest) == (Decimal(15), True)


def test_an_order_without_goods_keeps_the_wait(client, people, ready, cafe):  # noqa: F811
    """РОП согласовал заказ с нехваткой: товара ещё нет. Свой же резерв съедал приход, и о товаре
    менеджеру никто не говорил."""
    glaze = ready["glaze"]
    order = new_order(client, cafe)
    change(client, order["id"], {"lines": [{"product_id": glaze.pk, "quantity": "52"}]})
    body = {"order_id": order["id"], "product_id": glaze.pk, "quantity": "52"}
    row = post_json(client, f"{DEMAND}/waiting", body).json()
    assert step(client, order, "submit").json()["stage"] == "check"
    chat.login(client, people["head"])
    assert step(client, order, "decide", {"approve": True}).json()["stage"] == "reserve"
    assert Waiting.objects.get().state == "waiting"
    demand._arrivals_job({})
    assert Waiting.objects.get().state == "waiting"
    have(glaze, "52")  # пришло ровно под этот заказ
    demand._arrivals_job({})
    assert Waiting.objects.get().state == "arrived"
    chat.login(client, people["manager"])
    [seen] = everyone(client)
    assert (seen["id"], seen["free"], seen["order_stage"]) == (row["id"], "52.000", "reserve")
    # Отгрузили — клиент товар получил, ждать нечего. Накладная уже списала остаток в 1С.
    have(glaze, "0")
    Order.objects.filter(pk=order["id"]).update(stage="shipment", paid_at=timezone.now())
    orders.mark_shipped(people["storekeeper"], order["id"])
    assert Waiting.objects.get().state == "done"


def test_an_order_in_another_unit_closes_nothing(client, ready, cafe):  # noqa: F811
    glaze = ready["glaze"]
    have(glaze, "300")
    wait(client, cafe, glaze, "50")
    Product.objects.filter(pk=glaze.pk).update(unit="шт")
    asked(client, cafe, glaze, "50")
    assert Waiting.objects.get().state == "waiting"  # 50 шт — не 50 кг


def test_goods_sold_before_the_client_knew(client, people, ready, cafe):  # noqa: F811
    glaze = ready["glaze"]
    have(glaze, "100")
    row = wait(client, cafe, glaze, "20")
    demand._arrivals_job({})
    assert client.get("/api/v1/today").json()["arrived"] == 1
    have(glaze, "8")  # часть ещё есть: клиенту есть что предложить
    demand._arrivals_job({})
    assert Waiting.objects.get().state == "arrived"
    have(glaze, "0")
    demand._arrivals_job({})
    gone = Waiting.objects.get()
    assert (gone.state, gone.arrived_at, gone.task) == ("waiting", None, None)
    assert Task.objects.get(title__startswith="Товар пришёл").state == "cancelled"
    assert client.get("/api/v1/today").json()["arrived"] == 0
    assert AuditLog.objects.filter(action="demand.sold_again").count() == 1
    have(glaze, "100")  # пришёл снова — снова дело менеджера
    demand._arrivals_job({})
    assert everyone(client)[0]["id"] == row["id"] and everyone(client)[0]["state"] == "arrived"
    assert Task.objects.filter(title__startswith="Товар пришёл", state="open").count() == 1


def test_the_task_and_the_wait_are_one_job(client, people, ready, cafe):  # noqa: F811
    have(ready["glaze"], "100")
    row = wait(client, cafe, ready["glaze"], "20")
    demand._arrivals_job({})
    task = Task.objects.get(title__startswith="Товар пришёл")
    url = f"{DEMAND}/waiting/{row['id']}"

    def states():
        task.refresh_from_db()
        return Waiting.objects.get().state, task.state

    post_json(client, f"{url}/done")
    assert states() == ("done", "done")
    post_json(client, f"{url}/reopen")
    assert states() == ("arrived", "open")
    post_json(client, f"{url}/cancel")
    assert states() == ("cancelled", "cancelled")
    post_json(client, f"{url}/reopen")
    assert states() == ("arrived", "open")
    # То же с другой стороны: «Готово» и «Вернуть» у задачи сделки.
    assert post_json(client, f"/api/v1/deals/tasks/{task.pk}/done").status_code == 200
    assert states() == ("done", "done")
    assert post_json(client, f"/api/v1/deals/tasks/{task.pk}/reopen").status_code == 200
    assert states() == ("arrived", "open")
    # Клиента записали заново: прежняя запись не открывается вторым номером.
    post_json(client, f"/api/v1/deals/tasks/{task.pk}/done")
    wait(client, cafe, ready["glaze"], "30")
    post_json(client, f"/api/v1/deals/tasks/{task.pk}/reopen")
    assert sorted(Waiting.objects.values_list("state", flat=True)) == ["done", "waiting"]
    # Сделку закрыли — вернувшаяся запись задачу не воскрешает.
    Waiting.objects.filter(state="waiting").delete()
    Deal.objects.update(result="won")
    Task.objects.update(state="done")
    assert post_json(client, f"{url}/reopen").status_code == 200
    assert states() == ("arrived", "done")


def test_an_auto_message_leaves_the_order_to_the_manager(client, people, ready, cafe):  # noqa: F811
    """CRM сама написала клиенту о приходе: задача стоит, пока клиент не закажет (D-186)."""
    have(ready["glaze"], "100")
    row = wait(client, cafe, ready["glaze"], "20")
    demand._arrivals_job({})
    task = Task.objects.get(title__startswith="Товар пришёл")
    assert demand.mark_told(row["id"]) is True
    task.refresh_from_db()
    assert (Waiting.objects.get().state, task.state) == ("done", "open")
    assert demand.not_told(row["id"]) is True  # сообщение не ушло
    assert Waiting.objects.get().state == "arrived"
    demand.mark_told(row["id"])
    asked(client, cafe, ready["glaze"], "20")
    task.refresh_from_db()
    assert (task.state, task.done_by) == ("done", people["manager"])
    # Клиент уже заказал: запоздалый отказ шлюза запись не воскрешает.
    assert demand.not_told(row["id"]) is False


def test_purchasing_sees_the_demand_and_answers(client, people, ready, cafe):  # noqa: F811, PLR0915
    glaze, salt = ready["glaze"], ready["salt"]
    second = Client.objects.create(name="Вторая пекарня", name_key="вторая пекарня")
    wait(client, cafe, glaze, "50")
    wait(client, second, glaze, "30")
    wait(client, cafe, glaze, "10", docs="without")
    wait(client, cafe, salt, "7")
    assert client.get(f"{DEMAND}/supply").status_code == 403  # закупает не менеджер
    assert supply(client, glaze, supply="ordered").status_code == 403

    chat.login(client, people["purchaser"])
    assert client.get("/api/v1/today").json()["supply"] == 3
    rows = client.get(f"{DEMAND}/supply").json()
    assert [(row["product_id"], row["docs"], row["quantity"], row["clients"]) for row in rows] == [
        (glaze.pk, "with", "80.000", 2), (glaze.pk, "without", "10.000", 1),
        (salt.pk, "with", "7.000", 1),
    ]  # fmt: skip
    assert supply(client, glaze, supply="maybe").json() == {"error": "bad_supply"}
    assert supply(client, glaze, supply="refused", note=" ").json() == {"error": "note_required"}
    assert supply(client, glaze, supply="ordered", note="я" * 201).json() == {"error": "too_long"}
    rows = supply(client, glaze, supply="ordered", note="Придёт 28.12").json()
    # Отвеченное уходит вниз, другой режим документов ждёт своего ответа.
    assert [(row["product_id"], row["docs"], row["supply"]) for row in rows] == [
        (glaze.pk, "without", ""), (salt.pk, "with", ""), (glaze.pk, "with", "ordered"),
    ]  # fmt: skip
    assert client.get("/api/v1/today").json()["supply"] == 2
    supply(client, salt, supply="refused", note="Поставщик закрылся")

    chat.login(client, people["manager"])
    found = {(row["product_id"], row["docs"], row["client"]): row for row in everyone(client)}
    row = found[(glaze.pk, "with", cafe.name)]
    assert (row["supply"], row["supply_note"]) == ("ordered", "Придёт 28.12")
    assert row["supply_by"] and row["supply_at"]
    # Товара не будет — дело менеджера: сказать клиенту.
    assert client.get("/api/v1/today").json()["arrived"] == 1
    # Новый клиент на тот же товар: закуп уже ответил.
    third = Client.objects.create(name="Третья", name_key="третья")
    assert wait(client, third, glaze, "5")["supply"] == "ordered"
    assert wait(client, third, salt, "5", docs="without")["supply"] == ""

    chat.login(client, people["purchaser"])
    rows = supply(client, glaze, supply="", note="лишнее").json()
    row = next(row for row in rows if (row["product_id"], row["docs"]) == (glaze.pk, "with"))
    assert (row["supply"], row["note"], row["supply_at"], row["clients"]) == ("", "", None, 3)
    logs = AuditLog.objects.filter(action="demand.supply").order_by("id")
    assert [log.data["supply"] for log in logs] == ["ordered", "refused", "off"]
    Waiting.objects.update(state="done")
    assert supply(client, glaze, supply="ordered").json() == {"error": "waiting_closed"}


def test_a_returned_wait_knows_the_answer(client, people, ready, cafe):  # noqa: F811
    """Запись вернули или товар снова разобрали: закуп уже ответил, второй раз его не спросят."""
    glaze, buyer = ready["glaze"], people["purchaser"]
    second = Client.objects.create(name="Вторая", name_key="вторая")
    row = wait(client, cafe, glaze, "20")
    wait(client, second, glaze, "900")
    post_json(client, f"{DEMAND}/waiting/{row['id']}/cancel")
    demand.set_supply(buyer, glaze.pk, docs="with", supply="ordered", note="28.12")
    back = post_json(client, f"{DEMAND}/waiting/{row['id']}/reopen").json()
    assert (back["supply"], back["supply_note"]) == ("ordered", "28.12")
    have(glaze, "100")
    demand._arrivals_job({})
    have(glaze, "0")
    demand._arrivals_job({})
    assert list(Waiting.objects.values_list("state", "supply")) == [("waiting", "ordered")] * 2
    # Строка без ответа среди отвеченных — тот же товар: число и список говорят одно.
    Waiting.objects.filter(pk=row["id"]).update(supply="")
    Waiting.objects.exclude(pk=row["id"]).update(created_at=timezone.now())
    third = Client.objects.create(name="Третья", name_key="третья")
    Waiting.objects.create(client=third, product=glaze, quantity=1, unit="кг", docs="with")
    [line] = demand.supply_list(buyer)
    assert (line["supply"], demand.supply_count()) == ("ordered", 0)


def test_arrival_clears_the_answer_of_purchasing(client, people, ready, cafe):  # noqa: F811
    glaze = ready["glaze"]
    wait(client, cafe, glaze, "20")
    demand.set_supply(people["purchaser"], glaze.pk, docs="with", supply="ordered", note="28.12")
    have(glaze, "100")
    demand._arrivals_job({})
    row = Waiting.objects.get()
    assert (row.state, row.supply, row.supply_note, row.supply_by) == ("arrived", "", "", None)
    assert demand.supply_count() == 0


def test_a_line_already_in_purchasing_is_not_asked_twice(client, people, ready, cafe):  # noqa: F811
    glaze = ready["glaze"]
    have(glaze, "300")
    placed = asked(client, cafe, glaze, "52")
    line = placed["lines_items"][0]["id"]
    wait(client, cafe, glaze, "52", order_id=placed["id"])
    assert demand.supply_count() == 1
    orders.mark_missing(people["storekeeper"], placed["id"], line)
    assert (orders.purchase_task_count(), demand.supply_count()) == (1, 0)
    # Остаток уменьшенного заказа — это сверх строки: о нём закуп узнаёт отдельно.
    Waiting.objects.update(rest=True)
    assert demand.supply_count() == 1


def test_mixed_units_are_not_summed(client, people, ready, cafe):  # noqa: F811
    glaze = ready["glaze"]
    wait(client, cafe, glaze, "50")
    Product.objects.filter(pk=glaze.pk).update(unit="шт")
    second = Client.objects.create(name="Вторая", name_key="вторая")
    wait(client, second, glaze, "3")
    [row] = demand.supply_list(people["purchaser"])
    assert (row["quantity"], row["unit"], row["clients"]) == (None, "", 2)
    assert demand.waiting_sums() == {glaze.pk: Decimal(3)}


def test_a_question_becomes_a_wait(client, people, ready, cafe):  # noqa: F811
    """Клиент спросил товар, которого нет: CRM давала только «Записать отказ» (круг 93)."""
    channel = Channel.objects.create(code="wa7", title="Проба", state="working", mode="send",
                                     owner=people["manager"])  # fmt: skip
    Member.objects.create(channel=channel, user=people["manager"])
    dialog = Dialog.objects.create(channel=channel, chat_id="7701@s", client=cafe,
                                   phone="+77011112233")  # fmt: skip
    say(dialog, "Здравствуйте! Нужна проба соль")
    hints._asks_job({})
    ask = Ask.objects.get()
    assert ask.product_id == ready["salt"].pk
    url = f"{DEMAND}/asks/{ask.pk}"
    bad = post_json(client, url, {"log": False, "wait": True, "quantity": "0", "docs": "with"})
    assert bad.json() == {"error": "bad_quantity"} and Ask.objects.get().state == "new"
    body = {"log": False, "wait": True, "quantity": "25", "docs": "with"}
    assert post_json(client, url, body).json() == []
    row = Waiting.objects.get()
    assert (row.client_id, row.quantity, row.owner) == (
        dialog.client_id, Decimal(25), people["manager"],
    )  # fmt: skip
    assert Ask.objects.get().state == "waits" and not Lost.objects.exists()
    # Товара нет в каталоге: ждать нечего, остаётся отказ.
    Ask.objects.update(state="new", product=None)
    assert post_json(client, url, body).json() == {"error": "bad_product"}


def test_the_purchase_report_names_waiting_clients(client, ready, cafe, monkeypatch):  # noqa: F811
    from apps.reports import service as reports

    glaze, salt = ready["glaze"], ready["salt"]
    wait(client, cafe, glaze, "50")
    rows = [{"product_id": item.pk, "signal": "", "order_qty": 5} for item in (glaze, salt)]
    monkeypatch.setattr(reports, "_demand", lambda day, **_: rows)
    table = reports._purchase(stock=True)["tables"][0]
    assert "waiting_qty" in [column["key"] for column in table["columns"]]
    assert [row["waiting_qty"] for row in table["rows"]] == [Decimal(50), None]


def test_the_service_guards_itself(people, ready):  # noqa: F811
    for call in (lambda: demand.waiting_all(people["storekeeper"]),
                 lambda: demand.supply_list(people["manager"]),
                 lambda: demand.order_waiting(people["storekeeper"], 1)):  # fmt: skip
        with pytest.raises(ApiProblem) as refused:
            call()
        assert refused.value.code == "forbidden"
    assert demand.waiting_count(people["storekeeper"]) == 0


def test_old_waits_stand_first(client, people, ready, cafe):  # noqa: F811
    late = wait(client, cafe, ready["salt"], "7")
    early = wait(client, Client.objects.create(name="Б", name_key="б"), ready["glaze"], "50")
    Waiting.objects.filter(pk=early["id"]).update(state="arrived")
    third = wait(client, Client.objects.create(name="В", name_key="в"), ready["salt"], "9")
    assert [row["id"] for row in everyone(client)] == [early["id"], late["id"], third["id"]]
    day = timezone.now() - timedelta(days=9)
    Waiting.objects.filter(pk=third["id"]).update(created_at=day)
    [row] = demand.supply_list(people["purchaser"])
    assert (row["since"], row["clients"]) == (day, 2)
