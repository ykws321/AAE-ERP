"""Утренняя сводка в WhatsApp (S56, D-100): до 5 сотрудников, у каждого свой набор чисел."""

from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from apps.accounts.models import Role, SectionOff
from apps.agent import runner
from apps.agent import service as agent
from apps.audit.models import AuditLog
from apps.channels import service as channels
from apps.channels.models import Channel, Dialog, Message, Stop
from apps.clients.models import Client, Contact
from apps.deals.models import Deal
from apps.onec.models import SyncRun
from apps.orders.models import Order
from apps.plans.models import Line, Plan
from apps.summary import service
from apps.summary.models import METRICS, Recipient, Switch
from config.errors import ApiProblem

from . import test_channels as chat
from .test_channels import gateway_settings, gw, staff  # noqa: F401
from .test_reports import at

STATE = "/api/v1/summary/state"
PEOPLE = "/api/v1/summary/recipients"
HEAD_PHONE = "+77015550101"
DIRECTOR_PHONE = "+77015550102"


def post(client, path, body=None):
    return client.post(path, body or {}, content_type="application/json")


@pytest.fixture
def line(db):
    return Channel.objects.create(code="wa1", title="Проба номер", state="working", mode="send")


def recipient(staff, who, phone, metrics=None):  # noqa: F811
    return Recipient.objects.create(user=staff[who], phone=phone,
                                    metrics=metrics or list(METRICS))  # fmt: skip


def turn_on(line):
    Switch.objects.create(pk=1, on=True, channel=line)


def clock(monkeypatch, moment):
    monkeypatch.setattr(timezone, "now", lambda: moment["now"])


def summaries():
    return list(Message.objects.filter(dialog__is_staff=True).order_by("id"))


# --- Выключено по умолчанию -------------------------------------------------------------------


def test_off_by_default_sends_nothing(staff, line, monkeypatch):  # noqa: F811
    recipient(staff, "head", HEAD_PHONE)
    clock(monkeypatch, {"now": at(date(2026, 12, 2), 9)})
    service.morning({})
    assert Message.objects.count() == 0 and Dialog.objects.count() == 0
    Switch.objects.create(pk=1, on=False, channel=line)
    service.morning({})
    assert Message.objects.count() == 0


# --- Консоль владельца платформы --------------------------------------------------------------


def test_owner_sets_up_recipients(client, staff, line, make_user):  # noqa: F811
    Channel.objects.create(code="wa2", title="Зеркало", state="working", mode="mirror")
    make_user(email="bot@example.kz", role=Role.AGENT)
    make_user(email="gone@example.kz", role=Role.MANAGER, is_active=False)
    chat.login(client, staff["head"])
    assert client.get(STATE).json() == {"error": "forbidden"}
    chat.login(client, staff["boss"])
    data = client.get(STATE).json()
    assert (data["on"], data["channel_id"], data["max"], data["recipients"]) == (False, None, 5, [])
    # Пример в консоли — то же сообщение, что уйдёт людям: числа за вчера.
    day = timezone.localdate() - timedelta(days=1)
    sample = data["sample"]
    assert list(sample["lines"]) == list(METRICS)
    assert "\n".join([sample["head"], *sample["lines"].values(), sample["foot"]]) == (
        service.text(day, METRICS))  # fmt: skip
    assert data["metrics"] == list(METRICS)
    assert data["channels"] == [{"id": line.pk, "title": "Проба номер", "working": True}]
    emails = {person["name"] for person in data["people"]}
    assert "bot@example.kz" not in emails and "gone@example.kz" not in emails
    assert "head@example.kz" in emails

    assert post(client, STATE, {"on": True}).json() == {"error": "summary_no_channel"}
    assert post(client, STATE, {"on": True, "channel_id": line.pk}).json() == {
        "error": "summary_no_recipients"}  # fmt: skip
    mirror = Channel.objects.get(code="wa2")
    assert post(client, STATE, {"on": False, "channel_id": mirror.pk}).json() == {
        "error": "bad_channel"}  # fmt: skip

    def add(who, phone, metrics=("leads", "shipped")):
        return post(client, PEOPLE, {"user_id": staff[who].pk, "phone": phone,
                                     "metrics": list(metrics)})  # fmt: skip

    assert add("head", "12").json() == {"error": "bad_phone"}
    assert add("head", HEAD_PHONE, []).json() == {"error": "bad_metrics"}
    assert add("head", HEAD_PHONE, ["leads", "salary"]).json() == {"error": "bad_metrics"}
    agent = make_user(email="bot2@example.kz", role=Role.AGENT)
    body = {"user_id": agent.pk, "phone": HEAD_PHONE, "metrics": ["leads"]}
    assert post(client, PEOPLE, body).json() == {"error": "bad_person"}
    cafe = Client.objects.create(name="Проба кафе", name_key="проба кафе")
    Contact.objects.create(client=cafe, phone="+77015550199")
    assert add("head", "8 701 555 01 99").json() == {"error": "phone_is_client"}

    data = add("head", "8 701 555 01 01").json()
    row = data["recipients"][0]
    assert (row["phone"], row["metrics"], row["status"]) == (HEAD_PHONE, ["shipped", "leads"], "")
    assert add("director", HEAD_PHONE).json() == {"error": "summary_phone_taken"}
    for number, who in enumerate(("director", "m1", "m2", "lead")):
        assert add(who, f"+7701555020{number}").status_code == 200
    assert add("tech", "+77015550299").json() == {"error": "summary_full"}

    changed = post(client, f"{PEOPLE}/{row['id']}", {"metrics": ["plan", "overdue"]}).json()
    assert changed["recipients"][0]["metrics"] == ["overdue", "plan"]
    assert post(client, f"{PEOPLE}/{row['id']}", {"metrics": []}).json() == {"error": "bad_metrics"}
    assert post(client, f"{PEOPLE}/9999", {"metrics": ["plan"]}).json() == {"error": "not_found"}
    assert len(post(client, f"{PEOPLE}/{row['id']}/remove").json()["recipients"]) == 4
    assert post(client, f"{PEOPLE}/{row['id']}/remove").json() == {"error": "not_found"}

    data = post(client, STATE, {"on": True, "channel_id": line.pk}).json()
    assert (data["on"], data["channel_id"]) == (True, line.pk)
    actions = set(AuditLog.objects.values_list("action", flat=True))
    assert {"summary.recipient_added", "summary.recipient_changed", "summary.recipient_removed",
            "summary.configured"} <= actions  # fmt: skip
    # Журнал не хранит номер сотрудника.
    assert not any(
        HEAD_PHONE in str(row) for row in AuditLog.objects.values_list("data", flat=True)
    )


# --- Отправка ---------------------------------------------------------------------------------


def test_morning_summary_from_company_number(staff, line, gw, monkeypatch):  # noqa: F811
    cafe = Client.objects.create(name="Проба кафе", name_key="проба кафе")
    yesterday = date(2026, 12, 1)
    Order.objects.create(client=cafe, owner=staff["m1"], stage="payment", stage_at=at(yesterday),
                         total=Decimal("125000"), shipped_at=at(yesterday), due_on=yesterday,
                         paid_at=at(yesterday))  # fmt: skip
    asked = Dialog.objects.create(channel=line, chat_id="77019990000@s.whatsapp.net")
    Dialog.objects.filter(pk=asked.pk).update(created_at=at(yesterday))  # обращение за вчера
    recipient(staff, "head", HEAD_PHONE, ["leads", "shipped"])
    recipient(staff, "director", DIRECTOR_PHONE)
    turn_on(line)

    moment = {"now": at(date(2026, 12, 2), 7)}
    clock(monkeypatch, moment)
    service.morning({})
    assert summaries() == []  # до 8:00 рано

    moment["now"] = timezone.make_aware(datetime(2026, 12, 2, 8, 5))
    service.morning({})
    head, director = summaries()
    assert head.text.splitlines() == [
        "Сводка за 01.12.2026, вторник",
        "Отгружено: 125 000 ₸, заказов: 1",
        "Новые лиды: 0",
        "Подробно — «Отчёты» в CRM.",
    ]
    assert "Оплачено: 125 000 ₸, заказов: 1" in director.text
    assert "Новые обращения: 1" in director.text and "План месяца: не задан" in director.text
    assert "Просрочено долга на утро: 0 ₸" in director.text  # заказ оплачен: долга нет
    assert (head.status, head.origin, head.author) == ("queued", "system", None)
    dialog = head.dialog
    assert (dialog.channel, dialog.phone, dialog.title) == (line, HEAD_PHONE, "head@example.kz")
    assert dialog.is_staff and dialog.human_only and dialog.client is None
    assert Client.objects.count() == 1 and Deal.objects.count() == 0
    row = Recipient.objects.get(user=staff["head"])
    assert (row.sent_on, row.message_id, row.error) == (date(2026, 12, 2), head.pk, "")

    service.morning({})
    assert len(summaries()) == 2  # 1 сводка в день

    moment["now"] = timezone.make_aware(datetime(2026, 12, 3, 8, 5))
    service.morning({})
    assert len(summaries()) == 4 and Dialog.objects.filter(is_staff=True).count() == 2


def exchange(finished):
    """Последний прогон 1С закончен в это время."""
    SyncRun.objects.all().delete()
    SyncRun.objects.create(run="r1")
    SyncRun.objects.update(started_at=finished, finished_at=finished)


def test_stopped_exchange_is_named_and_waited_for(staff, line, gw, monkeypatch):  # noqa: F811
    """Обмен с 1С стоял с вечера, и «Отгружено: 0 ₸» читалось как день без продаж (T62)."""
    recipient(staff, "head", HEAD_PHONE, ["leads", "dialogs"])
    recipient(staff, "director", DIRECTOR_PHONE)
    turn_on(line)
    exchange(timezone.make_aware(datetime(2026, 12, 1, 17, 30)))
    moment = {"now": timezone.make_aware(datetime(2026, 12, 2, 8, 5))}
    clock(monkeypatch, moment)
    service.morning({})
    [head] = summaries()  # лиды и обращения от 1С не зависят: ждать нечего
    assert head.dialog.phone == HEAD_PHONE and "Обмен" not in head.text
    moment["now"] = timezone.make_aware(datetime(2026, 12, 2, 9, 59))
    service.morning({})
    assert len(summaries()) == 1
    assert service.troubles() == []  # сводка ждёт, это не отказ
    moment["now"] = timezone.make_aware(datetime(2026, 12, 2, 10, 0))
    service.morning({})
    director = summaries()[1]
    assert director.text.splitlines()[-2:] == [
        "Обмен с 1С стоит с 01.12.2026 17:30: отгрузки, оплаты и долг неполные.",
        "Подробно — «Отчёты» в CRM.",
    ]


def test_exchange_that_caught_up_says_nothing(staff, line, gw, monkeypatch):  # noqa: F811
    recipient(staff, "director", DIRECTOR_PHONE)
    turn_on(line)
    exchange(timezone.make_aware(datetime(2026, 12, 1, 23, 59)))
    moment = {"now": timezone.make_aware(datetime(2026, 12, 2, 8, 20))}
    clock(monkeypatch, moment)
    service.morning({})
    assert summaries() == []
    # Обмен прошёл после полуночи и снова встал: вчерашний день CRM знает целиком.
    exchange(timezone.make_aware(datetime(2026, 12, 2, 0, 0)))
    service.morning({})
    [director] = summaries()
    assert "Отгружено: 0\u00a0₸" in director.text and "Обмен" not in director.text


def test_no_summary_at_night(staff, line, gw, monkeypatch):  # noqa: F811
    """ПК включили вечером, и сводка уходила людям ночью (T62)."""
    recipient(staff, "director", DIRECTOR_PHONE)
    turn_on(line)
    moment = {"now": timezone.make_aware(datetime(2026, 12, 2, 20, 0))}
    clock(monkeypatch, moment)
    service.morning({})
    assert summaries() == [] and Recipient.objects.get().sent_on is None
    moment["now"] = timezone.make_aware(datetime(2026, 12, 2, 19, 59))
    service.morning({})
    assert len(summaries()) == 1


def test_console_names_people_who_do_not_see_company_numbers(client, staff, line):  # noqa: F811
    """Сводку получает любой сотрудник (D-100). Консоль говорит, кому эти числа в CRM закрыты."""
    recipient(staff, "m1", HEAD_PHONE)
    recipient(staff, "director", DIRECTOR_PHONE)
    chat.login(client, staff["boss"])

    def seen(part, key):
        return {row[key]: row["sees"] for row in client.get(STATE).json()[part]}

    m1, director = staff["m1"].pk, staff["director"].pk
    assert seen("recipients", "user_id") == {m1: False, director: True}
    people = seen("people", "id")
    assert (people[m1], people[director], people[staff["head"].pk]) == (False, True, True)
    SectionOff.objects.create(user=staff["director"], code="reports")
    assert seen("recipients", "user_id") == {m1: False, director: False}
    assert client.get(STATE).json()["sample"]["behind"] == ""


def test_plan_line_follows_the_plan(staff, line, monkeypatch):  # noqa: F811
    day = date(2026, 12, 1)
    numbers = {"plan_sum": Decimal("400000"), "plan_fact": Decimal("125000"),
               "plan_completion": Decimal("31.3"), "plan_status": "approved"}  # fmt: skip
    assert service.LINES["plan"](numbers) == ("План месяца: 31,3\u00a0% — 125 000 ₸ из 400 000 ₸")
    numbers.update(plan_status="approval", plan_completion=Decimal("50.0"))
    assert service.LINES["plan"](numbers).startswith("План месяца (не утверждён): 50\u00a0% — ")
    assert set(service.LINES) == set(METRICS)

    plan = Plan.objects.create(month=day.replace(day=1), status="approved")
    Line.objects.create(plan=plan, owner=staff["m1"], metric="shipped_sum", target=400000)
    cafe = Client.objects.create(name="Проба кафе", name_key="проба кафе")
    Order.objects.create(client=cafe, owner=staff["m1"], stage="payment", stage_at=at(day),
                         total=Decimal("125000"), shipped_at=at(day), due_on=day)  # fmt: skip
    clock(monkeypatch, {"now": at(date(2026, 12, 2), 9)})
    assert "План месяца: 31,3\u00a0% — 125" in service.text(day, ["plan"])


def test_staff_reply_is_not_a_lead(client, staff, line, gw, monkeypatch):  # noqa: F811
    recipient(staff, "head", HEAD_PHONE, ["leads"])
    turn_on(line)
    clock(monkeypatch, {"now": timezone.make_aware(datetime(2026, 12, 2, 8, 5))})
    service.morning({})
    stamp = int(timezone.make_aware(datetime(2026, 12, 2, 9)).timestamp())
    channels.handle(chat.upsert("wa1", "R1", "77015550101@s.whatsapp.net", name="Проба",
                                message={"conversation": "Спасибо"}, stamp=stamp))  # fmt: skip
    dialog = Dialog.objects.get(is_staff=True)
    assert dialog.messages.filter(direction="in").count() == 1
    assert Client.objects.count() == 0 and Deal.objects.count() == 0
    assert channels.agent_may_answer(dialog, timezone.now()) == "staff"
    day = timezone.localdate()
    assert channels.new_dialogs(day, day) == set()
    assert channels.report_messages(day, day) == []
    assert channels.study_total(line.pk) == 0
    assert channels.unanswered(staff["head"])["count"] == 0
    policy = runner.get_policy()
    policy.drafts_on = True
    policy.save()
    with pytest.raises(ApiProblem) as caught:
        agent.make(staff["head"], dialog.pk)
    assert caught.value.code == "staff_dialog"
    chat.login(client, staff["head"])
    rows = client.get("/api/v1/chat/dialogs").json()["items"]
    assert [(row["is_staff"], row["client_id"]) for row in rows] == [(True, None)]


def test_refusals_stay_on_the_recipient(staff, line, gw, monkeypatch):  # noqa: F811
    recipient(staff, "head", HEAD_PHONE)
    turn_on(line)
    moment = {"now": timezone.make_aware(datetime(2026, 12, 2, 8, 5))}
    clock(monkeypatch, moment)
    Channel.objects.filter(pk=line.pk).update(state="qr")
    service.morning({})
    row = Recipient.objects.get()
    assert (row.error, row.sent_on) == ("channel_offline", None)
    assert Message.objects.count() == 0 and Dialog.objects.count() == 0  # отказ без следа

    Channel.objects.filter(pk=line.pk).update(state="working")
    Stop.objects.create(contact=HEAD_PHONE)
    service.morning({})
    assert Recipient.objects.get().error == "client_stopped"
    Stop.objects.all().delete()

    moment["now"] = timezone.make_aware(datetime(2026, 12, 2, 8, 10))
    service.morning({})
    row = Recipient.objects.get()
    assert (row.error, row.sent_on) == ("", date(2026, 12, 2))


def test_personal_and_inactive_get_nothing(staff, line, gw, monkeypatch):  # noqa: F811
    Dialog.objects.create(channel=line, chat_id="77015550101@s.whatsapp.net", phone=HEAD_PHONE,
                          is_personal=True)  # fmt: skip
    recipient(staff, "head", HEAD_PHONE)
    recipient(staff, "director", DIRECTOR_PHONE)
    staff["director"].is_active = False
    staff["director"].save()
    turn_on(line)
    clock(monkeypatch, {"now": timezone.make_aware(datetime(2026, 12, 2, 8, 5))})
    service.morning({})
    assert Message.objects.count() == 0
    assert Recipient.objects.get(user=staff["head"]).error == "personal_dialog"
    assert Recipient.objects.get(user=staff["director"]).error == ""


def test_known_dialog_becomes_staff(staff, line, gw, monkeypatch):  # noqa: F811
    # Сотрудник писал на номер раньше: система завела ему карточку. Номер из карточки убрали,
    # диалог остался с карточкой.
    card = Client.objects.create(name="Тимур", name_key="тимур")
    phone = Contact.objects.create(client=card, phone=HEAD_PHONE)
    old = Dialog.objects.create(channel=line, chat_id="77015550101@s.whatsapp.net",
                                phone=HEAD_PHONE, title="Тимур", client=card)  # fmt: skip
    Message.objects.create(dialog=old, remote_id="R0", direction="in", origin="client",
                           text="Привет", sent_at=at(date(2026, 11, 1)))  # fmt: skip
    assert channels.client_dialog(card.pk) == old.pk
    phone.delete()
    recipient(staff, "head", HEAD_PHONE, ["leads"])
    turn_on(line)
    clock(monkeypatch, {"now": timezone.make_aware(datetime(2026, 12, 2, 8, 5))})
    service.morning({})
    old.refresh_from_db()
    assert old.is_staff and old.human_only and old.messages.count() == 2
    # Служебный диалог не идёт в рассылку, автосообщения и ленту клиента. Даже если номер снова
    # встал в карточку.
    phone.save(force_insert=True)
    assert channels.client_dialog(card.pk) is None
    assert channels.mailing_dialogs(line.pk, [card.pk]) == {}
    assert channels.client_messages(card.pk, 10) == []


def test_console_shows_message_status(client, staff, line, gw, monkeypatch):  # noqa: F811
    recipient(staff, "head", HEAD_PHONE, ["leads"])
    turn_on(line)
    clock(monkeypatch, {"now": timezone.make_aware(datetime(2026, 12, 2, 8, 5))})
    service.morning({})
    Message.objects.update(status="delivered")
    chat.login(client, staff["boss"])
    row = client.get(STATE).json()["recipients"][0]
    assert (row["status"], row["sent_on"]) == ("delivered", "2026-12-02")


def test_owner_learns_that_the_summary_did_not_go(staff, line, monkeypatch):  # noqa: F811
    """Отказ стоял только в консоли: человек не получил сводку, и об этом не знал никто (T62)."""
    trouble = [{"kind": "summary", "free": None, "at": None}]
    row = recipient(staff, "head", HEAD_PHONE)
    recipient(staff, "director", DIRECTOR_PHONE)
    Recipient.objects.filter(pk=row.pk).update(error="number_paused")
    assert service.troubles() == []  # сводка выключена
    turn_on(line)
    assert service.troubles() == trouble
    # Человек отключён: сводка ему и не должна идти.
    get_user_model().objects.filter(pk=staff["head"].pk).update(is_active=False)
    assert service.troubles() == []
    get_user_model().objects.filter(pk=staff["head"].pk).update(is_active=True)
    Recipient.objects.update(error="")
    assert service.troubles() == []
    # Номер взял сообщение, а WhatsApp отказал.
    now = at(date(2026, 12, 2), 9)
    clock(monkeypatch, {"now": now})
    service.morning({})
    assert service.troubles() == []
    Message.objects.filter(dialog__phone=HEAD_PHONE).update(status="failed")
    assert service.troubles() == trouble
    # Вчерашний отказ сегодня уже не новость: утром уйдёт новая сводка.
    clock(monkeypatch, {"now": now + timedelta(days=1)})
    assert service.troubles() == []
