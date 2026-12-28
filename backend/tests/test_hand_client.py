"""Кто меняет менеджера клиента (T63, D-373): РОП — у любого, менеджер отдаёт только своего."""

from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.catalog.models import Product
from apps.clients import dedup
from apps.clients.models import Client, ClientPair
from apps.deals import funnels
from apps.deals.models import Deal, Handover, Rhythm, Task
from apps.demand.models import Waiting
from apps.orders.models import Order

from .conftest import do_login, post_json

URL = "/api/v1/clients"


@pytest.fixture
def people(make_user):
    names = {"dana": Role.MANAGER, "timur": Role.MANAGER, "asem": Role.MANAGER,
             "head": Role.SALES_HEAD}  # fmt: skip
    return {
        name: make_user(email=f"{name}@example.test", role=role, first_name=name.title())
        for name, role in names.items()
    }


def deal(client, owner, funnel="new_client"):
    now = timezone.now()
    row = Deal.objects.create(client=client, owner=owner, funnel=funnel, stage="lead",
                              stage_at=now)  # fmt: skip
    Task.objects.create(deal=row, title="Позвонить", assignee=owner, due_at=now + timedelta(days=1))
    return row


def rhythm_of(client, owner):
    today = timezone.localdate()
    return Rhythm.objects.create(client=client, owner=owner, orders=2, last_order_on=today, days=3,
                                 threshold_days=30, expected_on=today, ratio=1,
                                 status="ok")  # fmt: skip


def hand(http, client, to):
    return post_json(http, f"/api/v1/deals/clients/{client.pk}/hand", {"owner_id": to.pk})


@pytest.mark.django_db
def test_a_manager_hands_over_only_an_own_client_with_its_work(client, people):
    dana, timur, asem = people["dana"], people["timur"], people["asem"]
    cafe = Client.objects.create(name="Кафе", manager_name="Dana")
    mine, colleague = deal(cafe, dana), deal(cafe, asem, "return")
    order = Order.objects.create(client=cafe, owner=dana, stage_at=timezone.now())
    other = Order.objects.create(client=Client.objects.create(name="Завод"), owner=dana,
                                 stage_at=timezone.now())  # fmt: skip
    rhythm_of(cafe, dana)

    do_login(client, people["timur"].email)
    assert client.get(f"{URL}/{cafe.pk}").json()["mine"] is False
    answer = hand(client, cafe, timur)
    assert (answer.status_code, answer.json()) == (403, {"error": "not_your_client"})

    do_login(client, dana.email)
    assert client.get(f"{URL}/{cafe.pk}").json()["mine"] is True
    answer = hand(client, cafe, timur)
    assert answer.status_code == 200, answer.json()
    body = answer.json()
    assert {key: body[key] for key in ("to", "deals", "tasks", "rhythm", "orders")} == {
        "to": "Timur", "deals": 1, "tasks": 1, "rhythm": 1, "orders": 1
    }  # fmt: skip
    for row in (cafe, mine, colleague, order, other):
        row.refresh_from_db()
    assert cafe.manager_name == "Timur"
    rhythm = Rhythm.objects.get(client=cafe)
    assert rhythm.owner == timur and rhythm.handed_at, "сделка «Возврат клиента» пойдёт новому"
    assert (mine.owner, mine.tasks.get().assignee, order.owner) == (timur, timur, timur)
    # Работу коллеги с этим клиентом и чужих клиентов передача не трогает.
    assert (colleague.owner, other.owner) == (asem, dana)
    assert client.get(f"{URL}/{cafe.pk}").json()["mine"] is False
    assert hand(client, cafe, dana).status_code == 403, "назад вернёт только РОП"
    log = AuditLog.objects.get(action="clients.handed")
    assert (log.actor, log.object_id, log.data["to"]) == (dana, str(cafe.pk), timur.pk)


@pytest.mark.django_db
def test_the_head_hands_over_any_client_with_the_work_of_everybody(client, people):
    dana, timur, asem = people["dana"], people["timur"], people["asem"]
    cafe = Client.objects.create(name="Кафе", manager_name="Зульфира")
    owners = (dana, asem, None, timur)
    rows = [deal(cafe, who, name) for who, name in zip(owners, funnels.FUNNELS, strict=False)]
    assert len(rows) == 4
    do_login(client, people["head"].email)
    assert hand(client, cafe, timur).json()["deals"] == 3
    assert set(Deal.objects.filter(client=cafe).values_list("owner_id", flat=True)) == {timur.pk}
    assert AuditLog.objects.filter(action="deals.reassigned").count() == len(rows) - 1
    answer = hand(client, cafe, timur)
    assert (answer.status_code, answer.json()) == (422, {"error": "same_owner"})


@pytest.mark.django_db
def test_a_client_without_a_name_in_the_card_belongs_to_whoever_works_with_it(client, people):
    cafe = Client.objects.create(name="Кафе")
    deal(cafe, people["dana"])
    do_login(client, people["dana"].email)
    assert hand(client, cafe, people["asem"]).status_code == 200


@pytest.mark.django_db
def test_nobody_gets_a_client_on_leave_or_without_a_seller_role(client, people, make_user):
    cafe = Client.objects.create(name="Кафе", manager_name="Dana")
    stock = make_user(email="stock@example.test", role=Role.STOREKEEPER)
    Handover.objects.create(source=people["asem"], target=people["timur"], away=True,
                            made_at=timezone.now())  # fmt: skip
    do_login(client, people["dana"].email)
    assert hand(client, cafe, stock).json() == {"error": "bad_owner"}
    assert hand(client, cafe, people["asem"]).json() == {"error": "owner_away"}
    cafe.refresh_from_db()
    assert cafe.manager_name == "Dana" and not Waiting.objects.exists()


@pytest.mark.django_db
def test_the_field_of_the_card_is_changed_by_the_head(client, people):
    cafe = Client.objects.create(name="Кафе", manager_name="Dana")
    do_login(client, people["dana"].email)
    answer = post_json(client, f"{URL}/{cafe.pk}", {"manager_name": "Timur"})
    assert (answer.status_code, answer.json()) == (403, {"error": "manager_locked"})
    # Остальные поля менеджер правит, и прежнее имя в запросе ему не мешает.
    body = {"manager_name": "Dana", "city": "Алматы"}
    assert post_json(client, f"{URL}/{cafe.pk}", body).status_code == 200
    made = post_json(client, URL, {"name": "Пекарня", "manager_name": "Timur"}).json()
    assert made["manager_name"] == "Dana", "новую карточку ведёт тот, кто её завёл"

    do_login(client, people["head"].email)
    assert post_json(client, f"{URL}/{cafe.pk}", {"manager_name": "Timur"}).status_code == 200
    cafe.refresh_from_db()
    assert (cafe.manager_name, cafe.city) == ("Timur", "Алматы")
    assert (
        post_json(client, URL, {"name": "Цех", "manager_name": "Asem"}).json()["manager_name"]
        == "Asem"
    )


@pytest.mark.django_db
def test_a_draft_order_does_not_make_a_client_of_a_colleague_mine(client, people):
    """Поле «Менеджер» пустое, клиента ведёт Асем. Дана завела черновик заказа: её заказ последний,
    но отдать клиента она не может (проверка защиты 28.12)."""
    cafe = Client.objects.create(name="Кафе")
    deal(cafe, people["asem"])
    Order.objects.create(client=cafe, owner=people["dana"], stage_at=timezone.now())
    do_login(client, people["dana"].email)
    assert client.get(f"{URL}/{cafe.pk}").json()["mine"] is False
    assert hand(client, cafe, people["timur"]).json() == {"error": "not_your_client"}


@pytest.mark.django_db
def test_the_right_is_checked_on_the_locked_card(client, people):
    cafe = Client.objects.create(name="Кафе", manager_name="Dana")
    do_login(client, people["dana"].email)
    with CaptureQueriesContext(connection) as queries:
        assert hand(client, cafe, people["timur"]).status_code == 200
    sql = [row["sql"] for row in queries]
    lock = next(
        n for n, text in enumerate(sql) if "clients_client" in text and "FOR UPDATE" in text
    )
    first = next(n for n, text in enumerate(sql) if 'FROM "clients_client"' in text)
    assert first == lock, "до замка карточку не читают: за это время её мог получить другой"


@pytest.mark.django_db
def test_a_handed_card_is_merged_by_the_head(client, people):
    """Дана отдала карточку Тимуру, у него похожая. Слияние решает РОП, как и при правке поля."""
    given = Client.objects.create(name="Завод", manager_name="Dana")
    own = Client.objects.create(name="Завод 2", manager_name="Timur")
    do_login(client, people["dana"].email)
    assert hand(client, given, people["timur"]).status_code == 200
    given.refresh_from_db()
    pair = ClientPair(low=given, high=own)
    assert dedup.needs_head(pair) is True
    do_login(client, people["head"].email)
    other = Client.objects.create(name="Цех", manager_name="Dana")
    assert hand(client, other, people["timur"]).status_code == 200
    other.refresh_from_db()
    assert dedup.needs_head(ClientPair(low=own, high=other)) is False


@pytest.mark.django_db
def test_the_work_handed_by_the_head_takes_the_client_with_it(client, people):
    """РОП передал работу Даны Тимуру. Прошлый заказ вела Дана, но клиент уже не её."""
    cafe = Client.objects.create(name="Кафе")
    Order.objects.create(client=cafe, owner=people["dana"], stage="closed",
                         stage_at=timezone.now())  # fmt: skip
    rhythm_of(cafe, people["dana"])
    do_login(client, people["head"].email)
    work = f"/api/v1/deals/work/{people['dana'].pk}/transfer"
    assert post_json(client, work, {"to_id": people["timur"].pk}).status_code == 200
    do_login(client, people["dana"].email)
    assert hand(client, cafe, people["asem"]).json() == {"error": "not_your_client"}
    # Прежние заказы вела Дана: спорный случай, и Тимур его сам не отдаёт.
    do_login(client, people["timur"].email)
    assert hand(client, cafe, people["asem"]).json() == {"error": "not_your_client"}


@pytest.mark.django_db
def test_a_substitute_does_not_give_away_the_clients_of_a_person_on_leave(client, people):
    """Дана в отпуске, её сделка у Тимура. Клиент вернётся к ней: отдать его насовсем нельзя."""
    cafe = Client.objects.create(name="Кафе")
    row = deal(cafe, people["dana"])
    do_login(client, people["head"].email)
    work = f"/api/v1/deals/work/{people['dana'].pk}/transfer"
    body = {"to_id": people["timur"].pk, "on_leave": True}
    assert post_json(client, work, body).status_code == 200
    row.refresh_from_db()
    assert row.owner == people["timur"]
    do_login(client, people["timur"].email)
    assert hand(client, cafe, people["asem"]).json() == {"error": "not_your_client"}
    # И слить его со своим клиентом Тимур не может: карточка с его именем сняла бы запрет.
    own = Client.objects.create(name="Кафе 2", manager_name="Timur")
    assert dedup.needs_head(ClientPair(low=cafe, high=own)) is True
    Handover.objects.update(returned_at=timezone.now())
    assert dedup.needs_head(ClientPair(low=cafe, high=own)) is False
    assert client.get(f"{URL}/{cafe.pk}").json()["mine"] is True


@pytest.mark.django_db
def test_a_colleague_who_promised_the_goods_keeps_the_client(client, people):
    """Клиент ждёт товар у Асем, сделок и заказов нет. Черновик Даны не делает его своим."""
    cafe = Client.objects.create(name="Кафе")
    goods = Product.objects.create(onec_ref="p-1", name="Начинка вишня", unit="кг",
                                   synced_at=timezone.now())  # fmt: skip
    Waiting.objects.create(client=cafe, owner=people["asem"], product=goods, quantity=5,
                           docs="with")  # fmt: skip
    Order.objects.create(client=cafe, owner=people["dana"], stage_at=timezone.now())
    do_login(client, people["dana"].email)
    assert hand(client, cafe, people["timur"]).json() == {"error": "not_your_client"}


@pytest.mark.django_db
def test_a_merge_does_not_take_a_client_from_a_person_on_leave(client, people):
    """Клиент Даны ждёт товар, сделок нет. Тимур замещает: слить карточку с пустой он не может,
    а после слияния от РОП клиента всё равно не отдаст (проверка защиты 28.12)."""
    cafe, blank = (Client.objects.create(name=name) for name in ("Кафе", "Кафе 2"))
    goods = Product.objects.create(onec_ref="p-1", name="Начинка вишня", unit="кг",
                                   synced_at=timezone.now())  # fmt: skip
    Waiting.objects.create(client=cafe, owner=people["dana"], product=goods, quantity=5,
                           docs="with")  # fmt: skip
    do_login(client, people["head"].email)
    work = f"/api/v1/deals/work/{people['dana'].pk}/transfer"
    body = {"to_id": people["timur"].pk, "on_leave": True}
    assert post_json(client, work, body).status_code == 200
    assert dedup.needs_head(ClientPair(low=cafe, high=blank)) is True

    dedup.merge(blank, cafe)
    kept = Client.objects.get()
    assert kept.pk == blank.pk
    do_login(client, people["timur"].email)
    assert hand(client, kept, people["asem"]).json() == {"error": "not_your_client"}
