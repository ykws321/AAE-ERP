"""Панель «Агенты» (S54): 8 показателей вкладки «Агенты и скиллы» по скиллам и номерам."""

from datetime import date, timedelta
from decimal import Decimal

from apps.agent.models import Draft, Run
from apps.channels.models import Dialog, Message
from apps.clients.models import Client
from apps.deals.models import Deal
from apps.orders.models import Order
from apps.reports import metrics as m

from . import test_channels as chat
from .test_channels import gateway_settings, gw, make_channel, staff  # noqa: F401
from .test_reports import at

DAY = date(2026, 11, 10)
PERIOD = {"day_from": "2026-11-01", "day_to": "2026-11-30"}


def run(dialog, skill="first_reply", status="sent", minutes=2, reason="", review="",
        tokens=100):  # fmt: skip
    asked = at(DAY)
    return {"skill": skill, "status": status, "reason": reason, "review": review,
            "dialog_id": dialog, "client_id": dialog, "channel_id": 1, "channel": "Номер",
            "asked_at": asked,
            "replied_at": asked + timedelta(minutes=minutes) if status == "sent" else None,
            "tokens": tokens}  # fmt: skip


# --- Метрики ----------------------------------------------------------------------------------


def test_agent_metrics():
    runs = [run(1, minutes=2), run(1, minutes=10), run(2, status="handoff", reason="complaint"),
            run(3, skill="complaint", status="blocked", review="critical"), run(4, minutes=4),
            run(5, status="draft")]  # fmt: skip
    assert m.agent_first_reply(runs) == Decimal("4.0")  # 2, 4, 10
    assert m.handoff_share(runs) == Decimal("40.0")  # 2 диалога из 5
    assert (m.complaints(runs), m.critical(runs)) == (2, 1)
    drafts = [
        {"used": True, "edited": False, "tokens": 50, "skill": "x", "channel_id": 1},
        {"used": True, "edited": True, "tokens": 50, "skill": "x", "channel_id": 1},
        {"used": False, "edited": False, "tokens": 0, "skill": "x", "channel_id": 1},
    ]
    alone = [{"used": True, "edited": False, "tokens": 0, "skill": "qualify", "channel_id": 1}]
    assert m.drafts_clean(drafts) == Decimal("50.0")  # незакрытый черновик — не в счёт
    assert m.tokens_per_dialog(runs, drafts) == 140  # (600 + 100) ÷ 5
    assert m.tokens_per_dialog([], drafts) is None
    rows = {row["skill"]: row for row in m.agent_rows(runs, drafts + alone, "skill")}
    assert set(rows) == {"first_reply", "complaint"}  # черновик без ответов агента — не строка
    assert (rows["first_reply"]["agent_dialogs"], rows["first_reply"]["agent_sent"]) == (4, 3)
    assert rows["complaint"]["critical"] == 1 and rows["first_reply"]["drafts_clean"] is None


def test_fast_share_counts_new_dialogs_only():
    start = at(DAY)

    def msg(dialog, minutes, origin="client", direction="in"):
        return {"dialog_id": dialog, "origin": origin, "direction": direction,
                "sent_at": start + timedelta(minutes=minutes)}  # fmt: skip

    messages = [
        msg(1, 0),
        msg(1, 5, "agent", "out"),  # ровно 5 минут — быстро
        msg(2, 0),
        msg(2, 6, "phone", "out"),  # 6 минут — медленно
        msg(3, 0),  # без ответа
        msg(4, 0, "phone", "out"),
        msg(4, 1),
        msg(4, 10, "system", "out"),  # компания написала первой; ответ через 9 минут
        msg(9, 0),
        msg(9, 1, "agent", "out"),  # старый диалог — не новое обращение
    ]
    assert m.fast_share(messages, {1, 2, 3, 4}) == Decimal("25.0")  # быстро — только 1
    assert m.fast_share([], {1}) is None


def test_ordered_share_takes_thirty_days():
    deals = [{"client_id": 1, "created_on": DAY}, {"client_id": 2, "created_on": DAY},
             {"client_id": 3, "created_on": DAY}, {"client_id": 4, "created_on": DAY}]  # fmt: skip
    days = {1: [DAY + timedelta(days=30)], 2: [DAY + timedelta(days=31)],
            3: [DAY - timedelta(days=1)]}  # fmt: skip
    assert m.ordered_share(deals, None, days) == Decimal("25.0")
    assert m.ordered_share(deals, {1, 2}, days) == Decimal("50.0")
    assert m.ordered_share(deals, set(), days) is None


# --- Панель -----------------------------------------------------------------------------------


def test_agents_panel(client, staff, gw):  # noqa: F811
    channel = make_channel(staff, owner="m1", title="Номер Тимура")
    cafe = Client.objects.create(name="Проба кафе", name_key="проба кафе")
    bakery = Client.objects.create(name="Проба пекарня", name_key="проба пекарня")
    first = Dialog.objects.create(channel=channel, chat_id="77010000001", client=cafe)
    second = Dialog.objects.create(channel=channel, chat_id="77010000002", client=bakery)
    Dialog.objects.filter(pk__in=(first.pk, second.pk)).update(created_at=at(DAY))

    def message(dialog, minutes, origin="client", direction="in"):
        return Message.objects.create(dialog=dialog, direction=direction, origin=origin,
                                      text="Проба", remote_id=f"A{dialog.pk}-{minutes}",
                                      status="received" if direction == "in" else "sent",
                                      sent_at=at(DAY) + timedelta(minutes=minutes))  # fmt: skip

    asked = message(first, 0)
    reply = message(first, 3, "agent", "out")
    Run.objects.create(skill="first_reply", function="auto", status="sent", dialog=first,
                       message=asked, sent=reply, tokens_in=300, tokens_out=100)  # fmt: skip
    # Ответ агента стоит в очереди: клиент его ещё не получил — это не «ответил сам».
    waiting = message(first, 1, "agent", "out")
    Message.objects.filter(pk=waiting.pk).update(status="queued")
    Run.objects.create(skill="first_reply", function="auto", status="sent", dialog=first,
                       message=asked, sent=waiting)  # fmt: skip
    other = message(second, 0)
    for status, edited in (("used", False), ("used", True), ("ready", False)):
        draft = Draft.objects.create(dialog=second, message=other, status=status, edited=edited)
        Run.objects.create(skill="price", function="draft", status="draft", dialog=second,
                           message=other, draft=draft, tokens_in=100, tokens_out=100)  # fmt: skip
    # Старый диалог: сообщения в периоде, но это не новое обращение.
    old = Dialog.objects.create(channel=channel, chat_id="77010000003")
    Dialog.objects.filter(pk=old.pk).update(created_at=at(DAY - timedelta(days=40)))
    message(old, 0)
    message(old, 1, "agent", "out")
    Run.objects.create(skill="price", function="auto", status="handoff", dialog=second,
                       message=other, review="critical")  # fmt: skip
    Run.objects.create(skill="first_reply", function="learn", status="shadow", dialog=second,
                       message=other, tokens_in=9000)  # обучение — не в счёт  # fmt: skip
    message(second, 7, "phone", "out")  # человек ответил через 7 минут
    Run.objects.filter(dialog__in=(first, second)).update(created_at=at(DAY))
    Draft.objects.update(created_at=at(DAY))
    # Лид кафе с заказом через 25 дней, уже после периода. «Возврат клиента»: кафе (агент
    # писал сам) с заказом и пекарня (контрольная группа) без заказа.
    for client_row, funnel in ((cafe, "new_client"), (bakery, "return"), (cafe, "return")):
        deal = Deal.objects.create(client=client_row, funnel=funnel, stage="signal" if
                                   funnel == "return" else "new", owner=staff["m1"],
                                   stage_at=at(DAY))  # fmt: skip
        Deal.objects.filter(pk=deal.pk).update(created_at=at(DAY))
    Order.objects.create(client=cafe, owner=staff["m1"], stage="draft", stage_at=at(DAY))
    Order.objects.filter(client=cafe).update(created_at=at(DAY + timedelta(days=25)))

    chat.login(client, staff["head"])
    data = client.get("/api/v1/reports/agents", PERIOD).json()
    tiles = {tile["key"]: tile["value"] for tile in data["tiles"]}
    assert (tiles["agent_dialogs"], tiles["agent_sent"], tiles["agent_first_reply"]) == (
        2, 1, "3.0")  # fmt: skip
    assert (tiles["fast_share"], tiles["drafts_clean"], tiles["handoff_share"]) == (
        "50.0", "50.0", "50.0")  # черновик «готов» ещё не закрыт ответом  # fmt: skip
    # Агент пекарне сам не писал: она в контрольной группе.
    assert (tiles["lead_to_order"], tiles["return_agent"], tiles["return_control"]) == (
        "100.0", "100.0", "0.0")  # fmt: skip
    assert (tiles["complaints"], tiles["critical"], tiles["tokens_per_dialog"]) == (0, 1, 500)
    skills = {row["skill"]: row for row in data["tables"][0]["rows"]}
    assert set(skills) == {"first_reply", "price"} and skills["price"]["drafts_clean"] == "50.0"
    assert data["tables"][1]["rows"][0]["channel"] == "Номер Тимура"

    chat.login(client, staff["m1"])
    assert client.get("/api/v1/reports/agents", PERIOD).json() == {"error": "forbidden"}
