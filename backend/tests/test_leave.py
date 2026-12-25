"""Менеджер в отпуске (T62, круг 88): работа уходит на время и возвращается. Лиды без менеджера
раздают поровну."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.catalog.models import Product
from apps.channels import service as channels
from apps.channels.models import Channel, Dialog, Member
from apps.clients.models import Client
from apps.deals import service as deals
from apps.deals.models import Deal, Handover, Rhythm, Task
from apps.demand.models import Waiting
from apps.orders import service as orders
from apps.samples.models import SampleRequest

from .conftest import do_login, post_json

DEALS = "/api/v1/deals"
TODAY = "/api/v1/today"


@pytest.fixture
def staff(make_user):
    return {
        "m1": make_user(email="m1@example.kz", role=Role.MANAGER, first_name="Тимур"),
        "m2": make_user(email="m2@example.kz", role=Role.MANAGER, first_name="Алия"),
        "m3": make_user(email="m3@example.kz", role=Role.MANAGER, first_name="Ержан"),
        "head": make_user(email="head@example.kz", role=Role.SALES_HEAD, first_name="Проба"),
        "lead": make_user(email="lead@example.kz", role=Role.TEAM_LEAD, first_name="Ерлан"),
    }


def login(client, user):
    client.logout()
    do_login(client, email=user.email)


def buyer(name):
    return Client.objects.create(name=name, name_key=name.lower())


def deal(owner, name, *, funnel="new_client", stage="new", at=None):
    who = name if isinstance(name, Client) else buyer(name)
    return Deal.objects.create(client=who, funnel=funnel, stage=stage, owner=owner,
                               stage_at=at or timezone.now())  # fmt: skip


def task(on, assignee):
    return Task.objects.create(deal=on, assignee=assignee, title="Позвонить",
                               due_at=timezone.now() + timedelta(hours=1))  # fmt: skip


def hand(client, source, target, **extra):
    url = f"{DEALS}/work/{source.pk if source else 0}/transfer"
    return post_json(client, url, {"to_id": target.pk, **extra})


def back(client, row_id):
    return post_json(client, f"{DEALS}/handovers/{row_id}/return", {})


def owner(item):
    item.refresh_from_db()
    return item.assignee_id if isinstance(item, Task) else item.owner_id


def test_work_comes_back_after_the_leave(client, staff):
    m1, m2, m3 = staff["m1"], staff["m2"], staff["m3"]
    mine, his = deal(m1, "Пекарня"), deal(m2, "Кафе")
    helped, asked = task(mine, m2), task(his, m1)
    own = task(his, m2)
    rhythm = Rhythm.objects.create(
        client=mine.client, orders=3, last_order_on=date(2026, 11, 1), threshold_days=30,
        expected_on=date(2026, 12, 1), days=10, ratio=Decimal("0.5"), status="active", owner=m1,
    )  # fmt: skip
    order, _ = orders.create(m1, mine.client_id)
    his_order, _ = orders.create(m2, his.client_id)
    sample = SampleRequest.objects.create(client=mine.client, owner=m1, status="requested")
    login(client, staff["head"])
    until = timezone.localdate() + timedelta(days=10)
    moved = hand(client, m1, m2, on_leave=True, until=until.isoformat())
    assert moved.status_code == 200, moved.content
    gone = [mine, asked, rhythm, order, sample]
    assert {owner(item) for item in gone} == {m2.pk}
    # Замещающий ведёт клиента дальше: новая сделка клиента и её задача — у него.
    later = deal(m2, mine.client, funnel="develop", stage="idea")
    step = task(later, m2)
    fresh = task(mine, m2)
    # 1 сделку РОП отдал третьему: её отпуск не касается.
    other = deal(m1, "Магазин")
    Handover.objects.update(items={**Handover.objects.get().items,
                                   "deals": [mine.pk, other.pk]})  # fmt: skip
    Deal.objects.filter(pk=other.pk).update(owner=m3)
    row = moved.json()["handover"]
    got = back(client, row)
    assert got.status_code == 200, got.content
    assert {owner(item) for item in [*gone, later, step, fresh]} == {m1.pk}
    # Своё у замещающего осталось своим, помощник — помощником, третий — третьим.
    assert [owner(item) for item in (his, his_order, own, helped)] == [m2.pk] * 4
    assert owner(other) == m3.pk
    assert got.json() == {"deals": 2, "tasks": 3, "rhythm": 1, "orders": 1, "waiting": 0,
                          "samples": 1}  # fmt: skip
    entry = AuditLog.objects.get(action="deals.returned")
    assert (entry.actor, entry.data["from"], entry.data["to"]) == (staff["head"], m2.pk, m1.pk)
    assert AuditLog.objects.filter(action="deals.reassigned", object_id=str(later.pk)).exists()
    # Второй раз возвращать нечего.
    assert (back(client, row).status_code, back(client, row).json()) == (
        409, {"error": "handover_closed"})  # fmt: skip


def test_new_orders_come_home_with_the_client(client, staff):
    """Клиент спрашивает о заказе своего менеджера, а чужой заказ менеджеру не открыть."""
    m1, m2 = staff["m1"], staff["m2"]
    salt = Product.objects.create(name="Соль", code="P-1", synced_at=timezone.now())
    shop, cafe = buyer("Магазин"), buyer("Кафе")
    first, _ = orders.create(m1, shop.pk)  # у клиента 1 заказ: ни сделки, ни ритма
    before, _ = orders.create(m2, shop.pk)  # Алия продавала ему и до отпуска
    lead = deal(m1, "Пекарня")  # у клиента только сделка
    login(client, staff["head"])
    row = hand(client, m1, m2, on_leave=True)
    assert row.json()["orders"] == 1 and "clients" not in row.json()

    def work(who):
        order, _ = orders.create(m2, who.pk)
        wait = Waiting.objects.create(client=who, product=salt, quantity=1, owner=m2, docs="with")
        return order, wait, SampleRequest.objects.create(client=who, owner=m2, status="requested")

    fresh, alien = work(shop), work(cafe)
    bread, _ = orders.create(m2, lead.client_id)
    got = back(client, row.json()["handover"]).json()
    assert (got["orders"], got["waiting"], got["samples"]) == (3, 1, 1)
    assert {owner(item) for item in (first, bread, *fresh)} == {m1.pk}
    assert {owner(item) for item in (before, *alien)} == {m2.pk}
    login(client, m1)
    assert client.get(f"/api/v1/orders/{fresh[0].pk}").status_code == 200


def test_work_returns_through_two_leaves(client, staff):
    m1, m2, m3 = staff["m1"], staff["m2"], staff["m3"]
    mine, his = deal(m1, "Пекарня"), deal(m2, "Кафе")
    login(client, staff["head"])
    first = hand(client, m1, m2, on_leave=True).json()["handover"]
    second = hand(client, m2, m3, on_leave=True).json()["handover"]
    assert (owner(mine), owner(his)) == (m3.pk, m3.pk)
    # Замещает того, кто сам ушёл: человек один — последний в цепочке.
    assert deals.cover(m1) == m3
    assert back(client, first).status_code == 200
    assert (owner(mine), owner(his)) == (m1.pk, m3.pk)
    assert back(client, second).status_code == 200
    assert (owner(mine), owner(his)) == (m1.pk, m2.pk)
    assert deals.away() == {}


def test_work_is_found_after_the_stand_in_left_the_company(client, staff):
    m1, m2, m3 = staff["m1"], staff["m2"], staff["m3"]
    mine, his = deal(m1, "Пекарня"), deal(m2, "Кафе")
    old = deal(m3, "Магазин")
    login(client, staff["head"])
    hand(client, m3, m2)  # до отпуска: к нему не относится
    row = hand(client, m1, m2, on_leave=True).json()["handover"]
    m2.is_active = False
    m2.save()
    hand(client, m2, m3)
    assert (owner(mine), owner(his), owner(old)) == (m3.pk, m3.pk, m3.pk)
    assert back(client, row).json()["deals"] == 1
    assert (owner(mine), owner(his), owner(old)) == (m1.pk, m3.pk, m3.pk)


def test_return_leaves_alone_what_was_never_his(client, staff):
    m1, m2, m3 = staff["m1"], staff["m2"], staff["m3"]
    old = deal(m2, "Магазин")
    login(client, staff["head"])
    hand(client, m2, m3)  # давняя передача: к отпуску Тимура не относится
    mine, asked = deal(m1, "Пекарня"), deal(m1, "Кафе")
    # С клиентом Тимура Алия вела свою сделку ещё до отпуска.
    hers = deal(m2, mine.client, funnel="develop", stage="idea")
    row = hand(client, m1, m2, on_leave=True).json()["handover"]
    # 1 клиента РОП отдал Ержану руками: решение РОП возврат не отменяет.
    post_json(client, f"{DEALS}/{asked.pk}/owner", {"owner_id": m3.pk})
    assert back(client, row).json()["deals"] == 1
    assert [owner(one) for one in (mine, hers, asked, old)] == [m1.pk, m2.pk, m3.pk, m3.pk]


def test_leave_without_work_still_moves_the_leads(client, staff):
    m1, m2 = staff["m1"], staff["m2"]
    login(client, staff["head"])
    assert hand(client, m1, m2).json()["handover"] is None
    row = hand(client, m1, m2, on_leave=True).json()["handover"]
    assert deals.away() == {m1.pk: m2.pk}
    # Лид из рук в руки отпускнику тоже не уходит, а свою сделку он не теряет.
    free = deal(None, "Лид")
    given = post_json(client, f"{DEALS}/{free.pk}/owner", {"owner_id": m1.pk})
    assert (given.status_code, given.json()) == (422, {"error": "owner_away"})
    load = client.get(TODAY).json()["load"]
    assert {one["name"]: one["away"] for one in load if one["user_id"]} == {
        "Тимур": True, "Алия": False, "Ержан": False, "Ерлан": False}  # fmt: skip
    # Новый лид, заведённый на отпускника, ждал бы конца отпуска (T62, круг 121). Список его метит.
    new = {"name": "Новый", "phone": "87010000009", "owner_id": m1.pk}
    refused = post_json(client, DEALS, new)
    assert (refused.status_code, refused.json()) == (422, {"error": "owner_away"})
    people = client.get(f"{DEALS}/meta").json()["people"]
    assert [one["id"] for one in people if one["away"]] == [m1.pk]
    login(client, m1)  # свой лид отпускник заводит сам
    assert post_json(client, DEALS, {"name": "Свой", "phone": "87010000008"}).status_code == 200
    login(client, staff["head"])
    back(client, row)
    assert post_json(client, DEALS, new).status_code == 200
    assert post_json(client, f"{DEALS}/{free.pk}/owner", {"owner_id": m1.pk}).status_code == 200


def test_a_wrong_transfer_is_taken_back_within_an_hour(client, staff):
    m1, m2 = staff["m1"], staff["m2"]
    mine = deal(m1, "Пекарня")
    login(client, staff["head"])
    row = hand(client, m1, m2).json()["handover"]
    # Насовсем: новая сделка клиента у нового менеджера остаётся у него.
    later = deal(m2, mine.client, funnel="develop", stage="idea")
    # Чужой промах возвращает тот, кто его сделал.
    login(client, staff["lead"])
    assert back(client, row).json() == {"error": "undo_late"}
    login(client, staff["head"])
    assert back(client, row).status_code == 200
    assert (owner(mine), owner(later)) == (m1.pk, m2.pk)
    row = hand(client, m1, m2).json()["handover"]
    Handover.objects.filter(pk=row).update(made_at=timezone.now() - timedelta(minutes=61))
    assert back(client, row).json() == {"error": "undo_late"}
    assert owner(mine) == m2.pk
    # Отпуск возвращает любой руководитель и в любой день.
    row = hand(client, m2, m1, on_leave=True).json()["handover"]
    Handover.objects.filter(pk=row).update(made_at=timezone.now() - timedelta(days=30))
    login(client, staff["lead"])
    assert back(client, row).status_code == 200


def test_who_may_go_and_who_may_take(client, staff, make_user):
    m1, m2, m3 = staff["m1"], staff["m2"], staff["m3"]
    off = make_user(email="off@example.kz", role=Role.MANAGER, is_active=False)
    login(client, staff["head"])
    past = (timezone.localdate() - timedelta(days=1)).isoformat()
    assert hand(client, m1, m2, on_leave=True, until=past).json() == {"error": "bad_date"}
    today = timezone.localdate().isoformat()
    assert hand(client, m1, m2, until=today).json() == {"error": "bad_date"}
    assert hand(client, off, m2, on_leave=True).json() == {"error": "leave_nobody"}
    assert hand(client, None, m2, on_leave=True).json() == {"error": "leave_nobody"}
    assert hand(client, m1, m2, on_leave=True, until=today).status_code == 200
    # Тот, кто сам в отпуске, чужую работу не берёт.
    assert hand(client, m3, m1).json() == {"error": "owner_away"}
    assert Handover.objects.count() == 1
    people = client.get(f"{DEALS}/work/{m3.pk}").json()["people"]
    assert {one["name"]: one["away"] for one in people if one["name"] in ("Тимур", "Алия")} == {
        "Тимур": True, "Алия": False}  # fmt: skip
    assert "Ержан" not in {one["name"] for one in people}
    # Ушёл совсем, пока был в отпуске: работа остаётся у того, кто её ведёт.
    row = Handover.objects.get().pk
    m1.is_active = False
    m1.save()
    assert back(client, row).json() == {"error": "bad_owner"}
    assert client.get(TODAY).json()["handovers"] == []
    login(client, m2)
    assert back(client, row).status_code == 403
    assert post_json(client, f"{DEALS}/free/spread", {"to_ids": [m2.pk]}).status_code == 403


def test_day_screen_shows_the_leave(client, staff):
    m1, m2, m3 = staff["m1"], staff["m2"], staff["m3"]
    login(client, staff["head"])
    today = timezone.localdate()
    row = hand(client, m1, m2, on_leave=True, until=today.isoformat()).json()["handover"]

    def seen(who):
        login(client, staff[who])
        return [(one["id"], one["source"], one["target"], one["role"], one["over"])
                for one in client.get(TODAY).json()["handovers"]]  # fmt: skip

    assert seen("head") == [(row, "Тимур", "Алия", "", False)]
    assert seen("m1") == [(row, "Тимур", "Алия", "source", False)]
    assert seen("m2") == [(row, "Тимур", "Алия", "target", False)]
    assert seen("m3") == []
    Handover.objects.update(until=today - timedelta(days=1))
    assert seen("lead") == [(row, "Тимур", "Алия", "", True)]
    login(client, staff["head"])
    back(client, row)
    assert seen("head") == []
    # Передача насовсем в списке отпусков не стоит.
    deal(m1, "Пекарня")
    assert hand(client, m1, m3).json()["handover"]
    assert seen("head") == []


@pytest.mark.django_db
def test_new_leads_pass_the_one_on_leave(client, staff):
    m1, m2, m3 = staff["m1"], staff["m2"], staff["m3"]
    line = Channel.objects.create(kind="whatsapp", title="Отдел", owner=m1, lead_rule="turn")
    Member.objects.bulk_create([Member(channel=line, user=m1), Member(channel=line, user=m2)])
    login(client, staff["head"])
    row = hand(client, m1, m3, on_leave=True).json()["handover"]
    assert [channels._lead_owner(line) for _ in range(2)] == [m2, m2]
    # Номер 1 сотрудника: лид идёт тому, кто его замещает.
    line.lead_rule = "owner"
    assert channels._lead_owner(line) == m3
    # Задачу агента и системы — тоже ему.
    assert deals._doer(m1) == m3
    back(client, row)
    assert (channels._lead_owner(line), deals._doer(m1)) == (m1, m1)
    line.lead_rule = "turn"
    assert channels._lead_owner(line) == m1


def test_leads_are_spread_evenly(client, staff):
    m1, m2, m3 = staff["m1"], staff["m2"], staff["m3"]
    free = [deal(None, f"Лид {at}") for at in range(7)]
    mark = task(free[0], None)
    # С клиентом уже работает Ержан: и лид — ему.
    deal(m3, free[0].client, funnel="develop", stage="idea")
    # Второй лид того же клиента идёт вместе с первым.
    twin = deal(None, free[1].client, funnel="develop", stage="idea")
    login(client, staff["head"])
    url = f"{DEALS}/free/spread"
    got = post_json(client, url, {"to_ids": [m1.pk, m3.pk, m2.pk, m1.pk]})
    assert got.status_code == 200, got.content
    people = got.json()["people"]
    assert [one["name"] for one in people] == ["Тимур", "Ержан", "Алия"]
    counts = [one["deals"] for one in people]
    assert (sum(counts), max(counts) - min(counts) <= 1) == (8, True)
    assert owner(free[0]) == m3.pk and owner(mark) == m3.pk
    assert owner(free[1]) == owner(twin)
    assert not Deal.objects.filter(owner=None).exists()
    # Каждому — своя запись: раздачу возвращают целиком.
    rows = got.json()["handovers"]
    assert len(rows) == 3
    assert [back(client, row).status_code for row in rows] == [200] * 3
    assert Deal.objects.filter(owner=None).count() == 8 and owner(mark) is None
    # Без людей, с чужой ролью и с отпускником раздачи нет.
    assert post_json(client, url, {"to_ids": []}).json() == {"error": "bad_owner"}
    assert post_json(client, url, {"to_ids": [m1.pk, 999999]}).json() == {"error": "bad_owner"}
    hand(client, m1, m2, on_leave=True)
    assert post_json(client, url, {"to_ids": [m1.pk, m2.pk]}).json() == {"error": "owner_away"}
    assert Deal.objects.filter(owner=None).count() == 8


def test_spread_prefers_the_one_who_sees_the_chat(client, staff):
    m1, m2 = staff["m1"], staff["m2"]
    line = Channel.objects.create(kind="whatsapp", title="Отдел")
    Member.objects.create(channel=line, user=m2)
    talks = [deal(None, f"Лид {at}") for at in range(2)]
    for at, one in enumerate(talks):
        Dialog.objects.create(channel=line, chat_id=f"{at}@s", client=one.client, title="Проба")
    quiet = [deal(None, f"Без чата {at}") for at in range(2)]
    # Порядок раздачи — от новых: сначала без переписки, потом с ней.
    login(client, staff["head"])
    # Кто не увидит чат, сказано до раздачи.
    people = client.get(f"{DEALS}/work/0").json()["people"]
    assert {one["name"]: one["closed"] for one in people if one["name"] in ("Тимур", "Алия")} == {
        "Тимур": 2, "Алия": 0}  # fmt: skip
    got = post_json(client, f"{DEALS}/free/spread", {"to_ids": [m1.pk, m2.pk]}).json()
    # Поровну важнее: 1 из 2 клиентов с перепиской достался тому, кого на номере нет.
    assert [(one["name"], one["deals"], one["closed"]) for one in got["people"]] == [
        ("Тимур", 2, 1), ("Алия", 2, 0)]  # fmt: skip
    Deal.objects.filter(pk__in=[one.pk for one in quiet]).delete()
    Deal.objects.update(owner=None)
    Deal.objects.filter(pk=talks[0].pk).update(result="won")
    got = post_json(client, f"{DEALS}/free/spread", {"to_ids": [m1.pk, m2.pk]}).json()
    assert [(one["name"], one["closed"]) for one in got["people"]] == [("Алия", 0)]


def test_unanswered_leads_are_shared_too(client, staff):
    """Кому ещё не ответили, раздают первыми: у каждого их поровну, а не все у 1."""
    hour = timezone.now() - timedelta(hours=1)
    old = [deal(None, f"Старый {at}", stage="qualify", at=hour) for at in range(2)]
    hot = [deal(None, f"Новый {at}") for at in range(2)]
    login(client, staff["head"])
    ids = {"to_ids": [staff["m1"].pk, staff["m2"].pk]}
    assert post_json(client, f"{DEALS}/free/spread", ids).status_code == 200
    assert {owner(one) for one in hot} == {owner(one) for one in old} == set(ids["to_ids"])


def test_the_work_of_a_disabled_person_without_deals_is_seen(client, staff, make_user):
    off = make_user(email="off@example.kz", role=Role.MANAGER, first_name="Дамир")
    order, _ = orders.create(off, buyer("Пекарня").pk)
    SampleRequest.objects.create(client=order.client, owner=off, status="issued")
    login(client, staff["head"])

    def row():
        load = client.get(TODAY).json()["load"]
        return next(((one["open"], one["rest"]) for one in load if one["name"] == "Дамир"), None)

    assert row() == (0, 0)  # работает: его заказы — его дело
    off.is_active = False
    off.save()
    assert row() == (0, 2)
    assert client.get(f"{DEALS}/work/{off.pk}").json()["active"] is False
    hand(client, off, staff["m1"])
    assert row() is None
