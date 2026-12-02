"""Работа с клиентами (S52): отработанные клиенты и звонки WhatsApp по сотрудникам."""

from datetime import date, timedelta

from django.utils import timezone

from apps.channels.models import Dialog, Message
from apps.clients.models import Client
from apps.deals.models import Deal, Task
from apps.orders.models import Order
from apps.reports import metrics as m

from . import test_channels as chat
from .test_channels import gateway_settings, gw, make_channel, staff  # noqa: F401
from .test_reports import at

URL = "/api/v1/reports"
DAY = date(2026, 11, 10)
PERIOD = {"day_from": "2026-11-01", "day_to": "2026-11-30"}


def msg(dialog, minutes, *, direction="in", origin="client", kind="text", state="", author=1,
        client=10):  # fmt: skip
    return {"dialog_id": dialog, "channel_id": 1, "channel": "Номер 1", "client_id": client,
            "origin": origin, "direction": direction, "kind": kind, "call_state": state,
            "title": f"Проба {dialog}", "sent_at": at(DAY) + timedelta(minutes=minutes),
            "author_id": author, "author": f"Сотрудник {author}"}  # fmt: skip


# --- Метрики ----------------------------------------------------------------------------------


def test_worked_clients_join_messages_tasks_and_orders():
    messages = [
        msg(1, 0),  # клиент написал — не работа сотрудника
        msg(1, 5, direction="out", origin="phone"),
        msg(2, 0, direction="out", origin="agent", client=11),  # агент — не человек
        msg(3, 0, direction="out", origin="system", client=None),  # диалог без клиента
        msg(4, 0, direction="out", origin="phone", kind="call", client=12),
        msg(6, 0, direction="out", origin="phone", client=14, author=None),  # номер без человека
    ]
    tasks = [{"person_id": 1, "person": "Сотрудник 1", "client_id": 13},
             {"person_id": 2, "person": "Сотрудник 2", "client_id": 10},
             {"person_id": None, "person": "", "client_id": 15}]  # закрыла система  # fmt: skip
    created = [{"person_id": 1, "person": "Сотрудник 1", "client_id": 10}]
    found = m.worked(messages, tasks, created)
    assert found[1]["clients"] == {10, 12, 13}
    assert (found[1]["messages_out"], found[1]["tasks_done"], found[1]["orders_created"]) == (
        1, 1, 1)  # звонок — не сообщение  # fmt: skip
    assert found[2]["clients"] == {10} and 11 not in found[1]["clients"]
    assert None not in found


def test_calls_count_lost_calls_and_callbacks():
    messages = [
        msg(1, 0, kind="call", state="missed"),
        msg(1, 9, direction="out", origin="phone", kind="call"),  # перезвонили
        msg(2, 0, kind="call", state="declined"),
        msg(2, 3, direction="out", origin="agent"),  # агент — не ответ человека
        msg(3, 0, kind="call", state="answered", author=2),
        msg(4, 0, kind="call", state="ended"),  # мог быть принят с телефона
        msg(5, 0, kind="call", state="missed"),
        msg(5, 1, kind="call", state="missed"),  # 2 пропуска — 1 клиент без ответа
        msg(5, 2),
    ]
    found = m.calls(messages)
    one = found["people"][1]
    # Исходящий звонок — ответ человека, но не входящий звонок.
    assert (one["calls_in"], one["calls_missed"]) == (5, 4) and "calls_out" not in one
    assert one["calls_not_returned"] == 2
    assert found["people"][2]["calls_in"] == 1 and found["people"][2]["calls_missed"] == 0
    assert [row["client"] for row in found["not_returned"]] == ["Проба 2", "Проба 5"]
    assert found["not_returned"][1]["missed_at"] == at(DAY)  # время первого пропуска


# --- Панель -----------------------------------------------------------------------------------


def tiles(data):
    return {tile["key"]: tile["value"] for tile in data["tiles"]}


def test_work_panel_and_own_numbers(client, staff, gw):  # noqa: F811
    cafe = Client.objects.create(name="Проба кафе", name_key="проба кафе")
    bakery = Client.objects.create(name="Проба пекарня", name_key="проба пекарня")
    channel = make_channel(staff, owner="m1", title="Номер Тимура")
    first = Dialog.objects.create(channel=channel, chat_id="77010000001", client=cafe)
    second = Dialog.objects.create(channel=channel, chat_id="77010000002", title="Аскар")
    third = Dialog.objects.create(channel=channel, chat_id="77010000004", title="Имя в WhatsApp",
                                  client=bakery)  # fmt: skip
    plan = [(first, "in", "client", "call", "missed", None, 0),
            (first, "out", "system", "text", "", staff["m2"], 5),
            (second, "in", "client", "call", "missed", None, 7),
            (third, "in", "client", "call", "declined", None, 9)]  # fmt: skip
    for dialog, direction, origin, kind, state, author, minutes in plan:
        Message.objects.create(dialog=dialog, direction=direction, origin=origin, kind=kind,
                               call_state=state, author=author, remote_id=f"W{minutes}",
                               status="received" if direction == "in" else "sent",
                               sent_at=at(DAY) + timedelta(minutes=minutes))  # fmt: skip
    deal = Deal.objects.create(client=bakery, funnel="new_client", stage="contact",
                               owner=staff["m1"], stage_at=at(DAY))  # fmt: skip
    Task.objects.create(deal=deal, assignee=staff["m1"], title="Позвонить", due_at=at(DAY),
                        state="done", done_at=at(DAY), done_by=staff["m1"])  # fmt: skip
    Task.objects.create(deal=deal, assignee=staff["m1"], title="Отказ", due_at=at(DAY),
                        state="cancelled", done_at=at(DAY), done_by=staff["m1"])  # fmt: skip
    for shift in (-20, 30):  # до периода и после него
        Task.objects.create(deal=deal, assignee=staff["m1"], title="Вне периода", due_at=at(DAY),
                            state="done", done_at=at(DAY + timedelta(days=shift)),
                            done_by=staff["m2"])  # fmt: skip
    shop = Client.objects.create(name="Проба магазин", name_key="проба магазин")
    Order.objects.create(client=shop, owner=staff["m1"], stage="draft", stage_at=at(DAY))
    Order.objects.filter(client=shop).update(created_at=at(DAY))
    Order.objects.create(client=cafe, owner=staff["m1"], stage="draft", stage_at=at(DAY))
    Order.objects.create(client=bakery, owner=staff["m2"], stage="cancelled", stage_at=at(DAY))
    Order.objects.filter(client=bakery).update(created_at=at(DAY))
    Order.objects.filter(client=cafe).update(created_at=at(DAY))

    chat.login(client, staff["head"])
    data = client.get(f"{URL}/work", PERIOD).json()
    found = tiles(data)
    # 3 клиента у 2 сотрудников: число клиентов, а не людей.
    assert (found["clients_worked"], found["messages_out"], found["tasks_done"]) == (3, 1, 1)
    assert (found["calls_in"], found["calls_missed"], found["calls_not_returned"]) == (3, 3, 2)
    rows = {row["owner"]: row for row in data["tables"][0]["rows"]}
    # Тимур: задача по пекарне и заказ кафе; пропущенные звонки — на его номер.
    assert (rows["Тимур"]["clients_worked"], rows["Тимур"]["orders_created"]) == (3, 2)
    assert (rows["Тимур"]["calls_missed"], rows["Тимур"]["calls_not_returned"]) == (3, 2)
    assert (rows["Алия"]["clients_worked"], rows["Алия"]["messages_out"]) == (1, 1)
    lost = data["tables"][1]["rows"]
    # Клиент в базе — его название; иначе имя собеседника в WhatsApp.
    assert [(row["client"], row["owner"], row["channel"]) for row in lost] == [
        ("Аскар", "Тимур", "Номер Тимура"), ("Проба пекарня", "Тимур", "Номер Тимура")]  # fmt: skip
    assert lost[0]["missed_at"].startswith("2026-11-10T")

    chat.login(client, staff["m1"])
    assert client.get(f"{URL}/work", PERIOD).json() == {"error": "forbidden"}
    mine = tiles(client.get(f"{URL}/mine", PERIOD).json())
    assert (mine["clients_worked"], mine["calls_not_returned"]) == (3, 2)
    chat.login(client, staff["m2"])
    mine = tiles(client.get(f"{URL}/mine", PERIOD).json())
    assert (mine["clients_worked"], mine["calls_not_returned"]) == (1, 0)


def test_export_writes_local_time(client, staff, gw):  # noqa: F811
    import io

    from openpyxl import load_workbook

    channel = make_channel(staff, owner="m1")
    dialog = Dialog.objects.create(channel=channel, chat_id="77010000003", title="Проба")
    moment = at(DAY, 9)
    Message.objects.create(dialog=dialog, direction="in", origin="client", kind="call",
                           call_state="missed", remote_id="X1", sent_at=moment)  # fmt: skip
    chat.login(client, staff["head"])
    answer = client.post(f"{URL}/work/file", {**PERIOD, "labels": {}},
                         content_type="application/json")  # fmt: skip
    sheet = load_workbook(io.BytesIO(answer.content)).active
    stamps = [cell.value for row in sheet.iter_rows() for cell in row
              if hasattr(cell.value, "hour")]  # fmt: skip
    assert stamps == [timezone.localtime(moment).replace(tzinfo=None)]
