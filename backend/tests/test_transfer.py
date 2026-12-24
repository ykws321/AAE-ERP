"""Передача работы сотрудника (S48): сделки, задачи, ритм клиентов и открытые заказы."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.apps import apps
from django.utils import timezone

from apps.accounts.models import Role, RoleGrant, User
from apps.audit.models import AuditLog
from apps.catalog.models import Product
from apps.channels.models import Channel, Dialog, Member
from apps.clients.models import Client
from apps.deals import service as deals
from apps.deals.models import Deal, Handover, Rhythm, Task
from apps.demand.models import Waiting
from apps.orders import service as orders
from apps.orders.models import Order
from apps.samples.models import SampleRequest

from .conftest import do_login, post_json

DEALS = "/api/v1/deals"
TODAY = "/api/v1/today"


@pytest.fixture
def staff(make_user):
    return {
        "m1": make_user(email="m1@example.kz", role=Role.MANAGER, first_name="Тимур"),
        "m2": make_user(email="m2@example.kz", role=Role.MANAGER, first_name="Алия"),
        "lead": make_user(email="lead@example.kz", role=Role.TEAM_LEAD, first_name="Ерлан"),
        "head": make_user(email="head@example.kz", role=Role.SALES_HEAD),
        "director": make_user(email="dir@example.kz", role=Role.DIRECTOR),
        "gone": make_user(email="gone@example.kz", role=Role.MANAGER, is_active=False),
    }


def login(client, user):
    client.logout()
    do_login(client, email=user.email)


def deal(owner, name, result="open"):
    buyer = Client.objects.create(name=name, name_key=name.lower())
    return Deal.objects.create(client=buyer, funnel="new_client", stage="new", owner=owner,
                               result=result, stage_at=timezone.now())  # fmt: skip


def task(on, assignee, *, state=Task.State.OPEN):
    return Task.objects.create(deal=on, assignee=assignee, title="Позвонить", state=state,
                               due_at=timezone.now() + timedelta(hours=1))  # fmt: skip


@pytest.fixture
def work(staff):
    m1, m2 = staff["m1"], staff["m2"]
    first, second = deal(m1, "Пекарня Колос"), deal(m1, "Кафе Лютик")
    lost = deal(m1, "Магазин Арай", result="lost")
    other = deal(m2, "Кафе Нан")
    made = {"first": first, "second": second, "lost": lost, "other": other,
            "mine": task(first, m1), "helper": task(first, m2),
            "done": task(second, m1, state=Task.State.DONE),
            "on_other": task(other, m1), "on_lost": task(lost, m1)}  # fmt: skip
    made["rhythm"] = Rhythm.objects.create(
        client=first.client, orders=3, last_order_on=date(2026, 11, 1), threshold_days=30,
        expected_on=date(2026, 12, 1), days=10, ratio=Decimal("0.5"), status="active", owner=m1,
    )  # fmt: skip
    made["open_order"], _ = orders.create(m1, first.client_id)
    made["closed_order"] = Order.objects.create(client=first.client, owner=m1, stage="closed",
                                                stage_at=timezone.now())  # fmt: skip
    client_row, product = (
        first.client,
        Product.objects.create(name="Соль", code="P-1", synced_at=timezone.now()),
    )
    made["waiting"] = [
        Waiting.objects.create(client=client_row, product=product, quantity=1, owner=m1,
                               state=state, docs=docs)
        for state, docs in (("arrived", "with"), ("waiting", "without"), ("done", "with"),
                            ("cancelled", "with"))
    ]  # fmt: skip
    made["samples"] = [
        SampleRequest.objects.create(client=client_row, owner=m1, status=status)
        for status in ("requested", "issued", "done", "cancelled")
    ]
    return made


def test_lead_transfers_work_of_a_manager(client, staff, work):
    login(client, staff["lead"])
    preview = client.get(f"{DEALS}/work/{staff['m1'].pk}")
    assert preview.status_code == 200, preview.content
    # Сделки: 2 открытые. Задачи: своя и помощника на сделке, своя на чужой сделке.
    expected = {"deals": 2, "tasks": 3, "rhythm": 1, "orders": 1, "waiting": 2, "samples": 2}
    people = [{"id": staff[who].pk, "name": name, "deals": held, "away": False, "closed": 0}
              for who, name, held in (("head", "head@example.kz", 0), ("m2", "Алия", 1),
                                      ("lead", "Ерлан", 0))]  # fmt: skip
    assert preview.json() == {"user_id": staff["m1"].pk, "name": "Тимур", "active": True,
                              "people": people, **expected}  # fmt: skip
    url = f"{DEALS}/work/{staff['m1'].pk}/transfer"
    body = {"to_id": staff["m2"].pk}
    moved = post_json(client, url, body)
    row = Handover.objects.get()
    assert (moved.status_code, moved.json()) == (
        200, {**expected, "closed": 0, "handover": row.pk})  # fmt: skip

    def owner(item):
        item.refresh_from_db()
        return getattr(item, "owner_id", None) or item.assignee_id

    m1, m2 = staff["m1"].pk, staff["m2"].pk
    assert [owner(work[name]) for name in ("first", "second", "lost")] == [m2, m2, m1]
    assert [owner(work[name]) for name in ("mine", "helper", "on_other")] == [m2, m2, m2]
    # Сделанная задача и задача закрытой сделки остаются: это история.
    assert [owner(work[name]) for name in ("done", "on_lost")] == [m1, m1]
    assert [owner(work[name]) for name in ("rhythm", "open_order", "closed_order")] == [m2, m2, m1]
    # Лист ожидания и образцы видит только свой сотрудник: открытые уходят новому (круг 60).
    assert [owner(item) for item in work["waiting"]] == [m2, m2, m1, m1]
    assert [owner(item) for item in work["samples"]] == [m2, m2, m1, m1]
    entry = AuditLog.objects.get(action="deals.transferred")
    assert (entry.actor, entry.data) == (staff["lead"], {"from": m1, "to": m2, **expected})
    # История каждой переданной сделки показывает передачу.
    rows = AuditLog.objects.filter(action="deals.reassigned")
    assert sorted((int(row.object_id), row.data["from"], row.data["to"]) for row in rows) == [
        (work[name].pk, m1, m2) for name in ("first", "second")
    ]
    # Повтор ничего не переносит: работы у сотрудника нет.
    again = post_json(client, url, body).json()
    assert set(again) == {*expected, "closed", "handover"} and not any(again.values())
    assert Handover.objects.count() == 1


def test_transfer_checks_people_and_rights(client, staff, work):
    login(client, staff["m2"])
    url = f"{DEALS}/work/{staff['m1'].pk}/transfer"
    assert post_json(client, url, {"to_id": staff["m2"].pk}).status_code == 403
    assert client.get(f"{DEALS}/work/{staff['m1'].pk}").status_code == 403
    login(client, staff["head"])
    for to, code in (("gone", "bad_owner"), ("director", "bad_owner"), ("m1", "same_owner")):
        answer = post_json(client, url, {"to_id": staff[to].pk})
        assert (answer.status_code, answer.json()) == (422, {"error": code}), to
    unknown = post_json(client, f"{DEALS}/work/999999/transfer", {"to_id": staff["m2"].pk})
    assert unknown.json() == {"error": "bad_owner"}
    assert client.get(f"{DEALS}/work/999999").status_code == 404
    # Ничего не перенесено.
    work["first"].refresh_from_db()
    assert work["first"].owner == staff["m1"]
    assert not AuditLog.objects.filter(action="deals.transferred").exists()


def test_load_shows_disabled_people_who_still_have_work(client, staff, work):
    User.objects.filter(pk=staff["m1"].pk).update(is_active=False)
    login(client, staff["lead"])
    rows = {row["name"]: (row["active"], row["open"]) for row in client.get(TODAY).json()["load"]}
    # Отключённый Тимур с работой — в списке; отключённый без работы — нет.
    assert rows == {"Тимур": (False, 2), "Алия": (True, 1), "Ерлан": (True, 0)}
    url = f"{DEALS}/work/{staff['m1'].pk}/transfer"
    assert post_json(client, url, {"to_id": staff["lead"].pk}).json()["deals"] == 2
    rows = {row["name"] for row in client.get(TODAY).json()["load"]}
    assert rows == {"Алия", "Ерлан"}


def test_leads_without_a_manager_are_seen_and_handed_over(client, staff, work):
    """Лид из WhatsApp стоял без менеджера, и РОП его не видел (T62, круг 74)."""
    old, new = (
        deals.open_lead(Client.objects.create(name=name, name_key=name), source="whatsapp")
        for name in ("аврора", "берёзка")
    )
    old.tasks.update(state="done")  # на лид без менеджера и без задачи смотрит тот же блок
    # Срок ответа — 15 минут: в 23:50 он уже завтра, и число задач на сегодня менялось бы.
    new.tasks.update(due_at=timezone.now() - timedelta(minutes=1))
    Rhythm.objects.update(owner=None)
    login(client, staff["m2"])
    assert client.get(f"{DEALS}/my-day").json()["free"] == []  # менеджер чужих сделок не видит
    login(client, staff["head"])
    for scope in ("mine", "all"):
        day = client.get(f"{DEALS}/my-day", {"scope": scope}).json()
        assert [row["id"] for row in day["free"]] == [new.pk, old.pk], scope
        assert day["totals"]["free"] == 2
        # Лид стоит 1 раз: ни в новых лидах, ни в задачах, ни в сделках без задачи.
        shown = {row["deal_id"] for name in ("overdue", "today") for row in day[name]}
        shown |= {row["id"] for name in ("leads", "idle") for row in day[name]}
        assert not {old.pk, new.pk} & shown, scope
        assert day["totals"]["idle"] == len(day["idle"])
    first = client.get(TODAY).json()["load"][0]
    assert (first["user_id"], first["name"], first["open"]) == (0, "", 2)
    assert first["overdue"] + first["today"] == 1
    url = f"{DEALS}/work/0"
    expected = {"deals": 2, "tasks": 1, "rhythm": 0, "orders": 0, "waiting": 0, "samples": 0}
    seen = client.get(url).json()
    assert len(seen.pop("people")) == 4
    assert seen == {"user_id": 0, "name": "", "active": True, **expected}
    moved = post_json(client, f"{url}/transfer", {"to_id": staff["m2"].pk}).json()
    assert moved == {**expected, "closed": 0, "handover": Handover.objects.get().pk}
    assert set(Deal.objects.filter(pk__in=(old.pk, new.pk)).values_list("owner", flat=True)) == {
        staff["m2"].pk
    }
    # Чужую работу и клиентов 1С без менеджера передача не трогает.
    work["first"].refresh_from_db()
    assert work["first"].owner == staff["m1"]
    assert not Rhythm.objects.exclude(owner=None).exists()
    entry = AuditLog.objects.get(action="deals.transferred")
    assert entry.data == {"from": None, "to": staff["m2"].pk, **expected}
    assert all(row["user_id"] for row in client.get(TODAY).json()["load"])
    assert client.get(f"{DEALS}/my-day").json()["free"] == []


def test_blind_manager_stands_on_the_day_of_the_head(client, staff, work):
    """CRM просила менеджера «попросите РОП», а РОП об этом не узнавал (T77)."""
    line = Channel.objects.create(title="Офис", code="office")
    first = work["first"]

    def dialog(buyer, number, **more):
        return Dialog.objects.create(
            channel=line, chat_id=f"{number}@s", client=buyer, last_at=timezone.now(), **more
        )

    def blind():
        login(client, staff["head"])
        return client.get("/api/v1/chat/alerts").json()["blind"]

    assert blind() == []  # переписки ещё нет: видеть нечего
    dialog(first.client, 1)
    row = {"owner": first.owner.first_name, "title": "Офис"}
    assert blind() == [{**row, "clients": 1}]
    # 2 сделки 1 клиента — 1 клиент. Закрытая сделка и сделка без менеджера — не его работа.
    Deal.objects.filter(pk=deal(first.owner, "Б").pk).update(client=first.client, funnel="return")
    dialog(deal(first.owner, "В", result="lost").client, 2)
    dialog(deal(None, "Г").client, 3)
    dialog(deal(staff["head"], "Д").client, 4)  # РОП видит все номера
    dialog(deal(first.owner, "Е").client, 5, is_personal=True)
    assert blind() == [{**row, "clients": 1}]
    dialog(deal(first.owner, "Ж").client, 6)
    dialog(deal(staff["m2"], "З").client, 7)
    assert blind() == [{**row, "clients": 2}, {"owner": "Алия", "title": "Офис", "clients": 1}]
    # Право видеть все номера у роли сняли: чужих номеров строка не называет.
    off = RoleGrant.objects.create(role="sales_head", kind="action", code="chat.all", allowed=False)
    assert blind() == []
    off.delete()
    # Отключённого сотрудника на номер не добавляют: его работу передают.
    staff["m2"].is_active = False
    staff["m2"].save()
    Member.objects.create(channel=line, user=first.owner)
    assert blind() == []


def test_head_learns_that_the_new_manager_cannot_read_the_chat(client, staff, work):
    """Чат видят сотрудники номера: сделку отдавали тому, кого на номере нет (T62, круг 74)."""
    line, other = (Channel.objects.create(title=name, code=name) for name in ("Офис", "Склад"))
    buyer, now = work["first"].client, timezone.now()
    Dialog.objects.create(channel=line, chat_id="1@s", client=buyer, last_at=now)
    old = {"last_at": now - timedelta(days=9), "client": buyer}
    Dialog.objects.create(channel=other, chat_id="2@s", **old)
    url = f"{DEALS}/{work['first'].pk}"

    def closed(who):
        login(client, staff[who])
        return client.get(url).json()["closed_chat"]

    # Номер — тот, где писали последним. Менеджеру чужой номер не называем.
    assert (closed("head"), closed("m1")) == ("Офис", "")
    login(client, staff["head"])
    given = post_json(client, f"{url}/owner", {"owner_id": staff["m2"].pk}).json()
    assert (given["owner"], given["closed_chat"]) == ("Алия", "Офис")
    # Все сделки сразу: число клиентов, а не диалогов.
    hand = f"{DEALS}/work/{staff['m2'].pk}/transfer"
    assert post_json(client, hand, {"to_id": staff["m1"].pk}).json()["closed"] == 1
    assert "closed" not in AuditLog.objects.get(action="deals.transferred").data
    # РОП видит все номера, менеджеру хватает 1 из них.
    given = post_json(client, f"{url}/owner", {"owner_id": staff["head"].pk}).json()
    assert given["closed_chat"] is None
    post_json(client, f"{url}/owner", {"owner_id": staff["m1"].pk})
    Member.objects.create(channel=other, user=staff["m1"])
    assert (closed("head"), closed("m1")) == (None, None)
    # Личный и служебный диалог — не переписка с клиентом. Закрытой сделке чат не нужен.
    Member.objects.all().delete()
    assert closed("head") == "Офис"
    Deal.objects.filter(pk=work["first"].pk).update(result="won")
    assert closed("head") is None
    Deal.objects.filter(pk=work["first"].pk).update(result="open", owner=None)
    assert closed("head") is None
    Deal.objects.filter(pk=work["first"].pk).update(owner=staff["m1"])
    Dialog.objects.filter(channel=line).update(is_personal=True)
    Dialog.objects.filter(channel=other).update(is_staff=True)
    assert closed("head") is None


def test_people_with_the_same_first_name_are_told_apart(client, staff, work):
    # Нагрузка и окно передачи зовут человека по имени и фамилии: 2 Тимура — 2 разные строки (T62).
    User.objects.filter(pk=staff["m1"].pk).update(last_name="Ахметов")
    User.objects.filter(pk=staff["m2"].pk).update(first_name="Тимур", last_name="Садыков")
    login(client, staff["head"])
    names = {row["name"] for row in client.get(TODAY).json()["load"]}
    assert {"Тимур Ахметов", "Тимур Садыков"} <= names
    assert client.get(f"{DEALS}/work/{staff['m1'].pk}").json()["name"] == "Тимур Ахметов"


def test_service_checks_the_right_itself(staff, work):
    # Модуль проверяет право сам: вызов не из маршрута API тоже не обходит его.
    from apps.deals import service
    from config.errors import ApiProblem

    manager, source = staff["m2"], staff["m1"].pk
    for call in (lambda: service.work_of(manager, source),
                 lambda: service.transfer_work(manager, source, manager.pk)):  # fmt: skip
        with pytest.raises(ApiProblem) as problem:
            call()
        assert (problem.value.status, problem.value.code) == (403, "forbidden")


# Поле owner каждого модуля: что с ним делает «Передать работу».
OWNED = {
    "deals.Deal": "уходит", "deals.Rhythm": "уходит", "orders.Order": "уходит",
    "demand.Waiting": "уходит", "samples.SampleRequest": "уходит",
    "payments.Check": "считает CRM: менеджер заказа или клиента",
    "channels.Channel": "настройка номера: экран номера показывает отключённого",
    "plans.Line": "история: цель человека остаётся его целью",
}  # fmt: skip


def test_every_owner_field_is_decided_for_the_handover():
    """Новый модуль завёл owner, а передача о нём не знает: записи остаются за ушедшим (T62)."""
    found = {
        model._meta.label
        for model in apps.get_models()
        for field in model._meta.get_fields()
        if field.name == "owner" and field.related_model is User
    }
    assert found == set(OWNED)
