"""Раздел «Отчёты»: каталог метрик и панели по ролям (вкладка «Отчёты и прогнозы»)."""

from datetime import date, datetime, timedelta
from decimal import Decimal

from django.utils import timezone

from apps.channels.models import Message
from apps.clients.models import Client
from apps.deals.models import Deal, Rhythm
from apps.ledger.models import Counterparty
from apps.orders.models import Order
from apps.reports import metrics as m

from . import test_channels as chat
from .test_channels import gateway_settings, gw, make_channel, staff  # noqa: F401

URL = "/api/v1/reports"
DAY = date(2026, 11, 10)


def at(day: date, hour=12) -> datetime:
    return timezone.make_aware(datetime(day.year, day.month, day.day, hour))


# --- Каталог метрик ---------------------------------------------------------------------------


def test_debt_age_buckets_have_exact_borders():
    today = date(2026, 12, 1)
    ages = [m.debt_age({"shipped_on": today - timedelta(days=d)}, today)
            for d in (0, 30, 31, 60, 61, 90, 91)]  # fmt: skip
    assert ages == ["0_30", "0_30", "31_60", "31_60", "61_90", "61_90", "90_plus"]


def test_abc_grades_by_cumulative_share():
    orders = [{"client_id": cid, "client": f"Проба {cid}", "total": Decimal(value)}
              for cid, value in ((1, 700), (2, 150), (2, 0), (3, 100), (4, 50))]  # fmt: skip
    grades = m.abc(orders)
    assert [(row["client_id"], row["grade"], row["share"]) for row in grades] == [
        (1, "A", Decimal("70.0")),
        (2, "A", Decimal("15.0")),  # накопленные 70% до клиента — ещё класс A
        (3, "B", Decimal("10.0")),
        (4, "C", Decimal("5.0")),
    ]
    assert m.top10_share(grades) == Decimal("100.0")
    assert m.abc([]) == [] and m.top10_share([]) is None
    # Отгрузка на 0 ₸ (образцы): накопленная доля уже 100% — класс C, панель не падает.
    free = [{"client_id": 1, "client": "Проба 1", "total": Decimal("10")},
            {"client_id": 2, "client": "Проба 2", "total": Decimal("0")}]  # fmt: skip
    assert [row["grade"] for row in m.abc(free)] == ["A", "C"]


def test_first_reply_counts_only_people_and_the_first_waiting_message():
    start = at(DAY)

    def msg(dialog, origin, minutes):
        return {"dialog_id": dialog, "channel_id": 1, "channel": "Проба", "client_id": None,
                "origin": origin, "sent_at": start + timedelta(minutes=minutes)}  # fmt: skip

    messages = [
        msg(1, "phone", 0),  # ответ без вопроса — не ожидание
        msg(1, "client", 1),
        msg(1, "client", 3),  # ожидание идёт с первого сообщения клиента
        msg(1, "agent", 4),  # агент — не ответ человека
        msg(1, "system", 11),
        msg(2, "client", 0),
        msg(2, "phone", 30),
        msg(3, "client", 5),  # без ответа
    ]
    replies = m.first_replies(messages)
    assert [(row["dialog_id"], row["minutes"]) for row in replies] == [(1, 10.0), (2, 30.0)]
    assert m.first_reply(replies) == Decimal("20.0")
    assert m.unanswered(messages) == {3}
    assert m.first_reply([]) is None


def test_lead_metrics():
    deals = [
        {"created_on": DAY, "closed_on": DAY + timedelta(days=4), "result": "won"},
        {"created_on": DAY, "closed_on": DAY + timedelta(days=10), "result": "won"},
        {"created_on": DAY, "closed_on": None, "result": "open"},
        {"created_on": DAY - timedelta(days=40), "closed_on": DAY, "result": "won"},
    ]
    start, end = DAY, DAY + timedelta(days=30)
    assert len(m.leads(deals, start, end)) == 3
    assert m.conversion(deals, start, end) == Decimal("66.7")
    # Сделки, выигранные за период: 4, 10 и 40 дней. Лид старый, но заказ — в периоде.
    assert m.deal_days(deals, start, end) == Decimal("10.0")
    firsts = {1: DAY, 2: DAY - timedelta(days=100)}
    shipped = [{"client_id": 1}, {"client_id": 2}, {"client_id": 1}]
    assert m.new_clients(shipped, firsts, start, end) == 1


# --- Панели -----------------------------------------------------------------------------------


def shop(staff):  # noqa: F811
    cafe = Client.objects.create(name="Проба кафе", name_key="проба кафе")
    bakery = Client.objects.create(name="Проба пекарня", name_key="проба пекарня")
    manager = staff["m1"]
    rows = [
        (cafe, "with", Decimal("1000"), DAY, None, None),
        (bakery, "without", Decimal("500"), DAY, DAY + timedelta(days=7), None),
        (cafe, "with", Decimal("300"), DAY - timedelta(days=95), DAY - timedelta(days=60), None),
        (cafe, "with", Decimal("200"), DAY, None, DAY),  # оплачен: не долг
    ]
    for client, docs, total, shipped, due, paid in rows:
        Order.objects.create(client=client, owner=manager, stage="payment", stage_at=at(shipped),
                             docs=docs, total=total, shipped_at=at(shipped), due_on=due,
                             paid_at=at(paid) if paid else None)  # fmt: skip
    Order.objects.create(client=cafe, owner=manager, stage="cancelled", stage_at=at(DAY),
                         total=Decimal("999"), shipped_at=at(DAY))  # fmt: skip
    Deal.objects.create(client=bakery, funnel="new_client", stage="first_order", owner=manager,
                        source="instagram", stage_at=at(DAY), result="won")  # fmt: skip
    Deal.objects.filter(client=bakery).update(created_at=at(DAY - timedelta(days=3)),
                                              closed_at=at(DAY))  # fmt: skip
    Rhythm.objects.create(
        client=cafe, orders=3, last_order_on=DAY, threshold_days=30, expected_on=DAY, days=5,
        ratio=Decimal("0.2"), status="active",
    )  # fmt: skip
    return cafe, bakery


def get(client, name, **query):
    return client.get(f"{URL}/{name}", query)


def test_panels_follow_roles_and_count_the_system_data(client, staff, gw, settings):  # noqa: F811
    cafe, bakery = shop(staff)
    period = {"day_from": "2026-11-01", "day_to": "2026-11-30"}
    chat.login(client, staff["m1"])
    assert get(client, "sales", **period).status_code == 403  # отдел — не менеджеру
    # «Мои показатели» (T06): только свои заказы, лиды и долги.
    assert client.get(f"{URL}/setup").json()["panels"] == ["mine", "payments"]
    mine = {tile["key"]: tile["value"] for tile in get(client, "mine", **period).json()["tiles"]}
    assert (mine["shipped_sum"], mine["shipped_orders"], mine["leads"]) == ("1700.00", 3, 1)
    assert (mine["debt"], mine["overdue"], mine["conversion"]) == ("1800.00", "800.00", "100.0")
    chat.login(client, staff["m2"])
    other = {tile["key"]: tile["value"] for tile in get(client, "mine", **period).json()["tiles"]}
    assert (other["shipped_orders"], other["leads"], other["active_base"]) == (0, 0, 0)

    chat.login(client, staff["head"])
    assert client.get(f"{URL}/setup").json()["panels"] == ["sales", "clients", "chat",
                                                            "marketing", "products",
                                                            "work", "forecast", "purchase",
                                                            "reconcile", "payments", "plan",
                                                            "market",
                                                            "agents"]  # fmt: skip
    sales = get(client, "sales", **period).json()
    tiles = {tile["key"]: tile["value"] for tile in sales["tiles"]}
    assert tiles["shipped_sum"] == "1700.00" and tiles["shipped_orders"] == 3  # отмена — вне
    assert tiles["avg_check"] == "566.67" and tiles["new_clients"] == 1  # кафе было в августе
    assert tiles["active_base"] == 2  # отгрузки за 30 дней до конца периода
    assert (tiles["leads"], tiles["conversion"], tiles["deal_days"]) == (1, "100.0", "3.0")
    row = sales["tables"][0]["rows"][0]
    assert (row["shipped_orders"], row["shipped_sum"], row["won"]) == (3, "1700.00", 1)
    only = get(client, "sales", docs="without", **period).json()
    assert {tile["key"]: tile["value"] for tile in only["tiles"]}["shipped_sum"] == "500.00"
    assert get(client, "debts", **period).status_code == 403  # долги — директор и бухгалтерия
    clients = get(client, "clients", **period).json()
    # 1 метрика — 1 формула: активная база одна и та же в обеих панелях.
    assert {tile["key"]: tile["value"] for tile in clients["tiles"]}["active_base"] == 2
    top = [row["client"] for row in clients["tables"][0]["rows"]]
    assert top == ["Проба кафе", "Проба пекарня"]
    rhythm = next(bar for bar in clients["bars"] if bar["key"] == "rhythm")
    assert rhythm["items"][0] == {"key": "active", "value": 1}
    market = get(client, "marketing", **period).json()
    assert market["tables"][0]["rows"] == [{"source": "instagram", "leads": 1, "won": 1,
                                            "conversion": "100.0"}]  # fmt: skip

    chat.login(client, staff["boss"])
    debts = get(client, "debts").json()
    tiles = {tile["key"]: tile["value"] for tile in debts["tiles"]}
    assert (tiles["debt"], tiles["debt_orders"]) == ("1800.00", 3)
    ages = {item["key"]: item["value"] for item in debts["bars"][0]["items"]}
    assert ages["90_plus"] == "300.00"  # отгрузка 95+ дней назад
    # Долг и просрочка по клиентам и по менеджерам на 1 экране (A-032): сумма клиентов = долг.
    assert [table["key"] for table in debts["tables"]] == ["managers", "clients"]
    by_client = debts["tables"][1]["rows"]
    assert sum(Decimal(row["debt"]) for row in by_client) == Decimal(tiles["debt"])
    assert sum(row["debt_orders"] for row in by_client) == tiles["debt_orders"]
    assert [row["debt"] for row in by_client] == sorted(
        (row["debt"] for row in by_client), key=Decimal, reverse=True
    )
    assert {"client", "owner", "debt", "overdue"} <= set(by_client[0])
    # Суммы по срокам долга — деньги: экран пишет «331 500 ₸», а не «331500.00».
    for table in debts["tables"]:
        kinds = {column["key"]: column["kind"] for column in table["columns"]}
        assert {kinds[f"age_{age}"] for age in m.DEBT_AGES} == {"money"}, table["key"]
    assert get(client, "nope").json() == {"error": "not_found"}
    assert get(client, "sales", docs="grey").json() == {"error": "bad_docs"}
    assert get(client, "sales", day_from="2026-12-01", day_to="2026-11-01").json() == {
        "error": "bad_period"
    }  # fmt: skip


def test_debts_panel_names_who_owes_by_1c(client, staff):  # noqa: F811
    """T71: старый долг и продажи мимо CRM стоят рядом с долгом по заказам CRM."""
    cafe, bakery = shop(staff)
    chat.login(client, staff["boss"])

    def table(**query):
        found = get(client, "debts", **query).json()["tables"]
        return next((item for item in found if item["key"] == "onec_debts"), None)

    def buyer(ref, who, owed, base="main"):
        Counterparty.objects.create(base=base, onec_ref=ref, name=ref, client=who, owed=owed)

    assert table() is None
    fresh = Client.objects.create(name="Покупает мимо CRM", name_key="покупает мимо crm")
    paid = Client.objects.create(name="Аванс", name_key="аванс")
    buyer("b-1", paid, Decimal(-100))
    buyer("b-2", None, Decimal(9000))  # покупатель без карточки
    even = Client.objects.create(name="В расчёте", name_key="в расчёте")
    buyer("b-0", even, Decimal(0))
    assert table() is None  # должников с карточкой нет
    buyer("b-3", bakery, Decimal(700))
    buyer("b-4", fresh, Decimal(2500))
    # Заказов в CRM нет: менеджер — по сделке.
    Deal.objects.create(client=fresh, funnel="new_client", stage="new", owner=staff["m2"],
                        source="whatsapp", stage_at=at(DAY))  # fmt: skip
    found = table()
    assert [column["key"] for column in found["columns"]] == [
        "client", "owner", "crm_debt", "onec_debt"]  # fmt: skip
    assert {column["kind"] for column in found["columns"][2:]} == {"money"}
    manager, other = (staff[key].get_full_name() or staff[key].email for key in ("m1", "m2"))
    assert found["rows"] == [
        {"client": "Покупает мимо CRM", "client_id": fresh.pk, "owner": other, "crm_debt": "0",
         "onec_debt": "2500.00"},
        {"client": "Проба пекарня", "client_id": bakery.pk, "owner": manager, "crm_debt": "500.00",
         "onec_debt": "700.00"},
    ]  # fmt: skip
    assert table(docs="with") is None and table(docs="without") is None
    # Вторая база стоит своей колонкой: базы не складываются.
    buyer("b-5", cafe, Decimal(2600), base="second")
    buyer("b-6", cafe, Decimal(-5))  # в официальной базе аванс, во второй долг: строка нужна
    found = table()
    assert [column["key"] for column in found["columns"]][-1] == "onec_debt_second"
    assert [(row["client_id"], row["crm_debt"], row["onec_debt"], row["onec_debt_second"])
            for row in found["rows"]] == [
        (cafe.pk, "1300.00", "-5.00", "2600.00"), (fresh.pk, "0", "2500.00", None),
        (bakery.pk, "500.00", "700.00", None)]  # fmt: skip
    assert found["rows"][0]["owner"] == manager  # сделки нет: менеджер — по заказу


def test_chat_panel_measures_first_reply(client, staff, gw):  # noqa: F811
    channel = make_channel(staff, owner="m1")
    chat.hook(client, chat.upsert(channel.code, "IN-1"))
    dialog = channel.dialogs.get()
    Message.objects.filter(dialog=dialog).update(sent_at=at(DAY, 10))
    Message.objects.create(dialog=dialog, direction="out", origin="phone", text="Здравствуйте",
                           status="sent", sent_at=at(DAY, 10) + timedelta(minutes=12))  # fmt: skip
    chat.login(client, staff["head"])
    data = get(client, "chat", day_from="2026-11-01", day_to="2026-11-30").json()
    tiles = {tile["key"]: tile["value"] for tile in data["tiles"]}
    assert (tiles["first_reply"], tiles["unanswered"], tiles["dialogs"]) == ("12.0", 0, 1)
