"""Клиенты и отдел продаж (S51): XYZ, удержание по когортам, отток, ценность, время ответа."""

from datetime import date, timedelta
from decimal import Decimal

from apps.channels.models import Dialog, Message
from apps.clients.models import Client
from apps.orders.models import Order
from apps.reports import metrics as m

from . import test_channels as chat
from .test_channels import gateway_settings, gw, make_channel, staff  # noqa: F401
from .test_reports import at

URL = "/api/v1/reports"
END = date(2026, 11, 30)


def row(client, day, total="100", owner=1):
    return {"client_id": client, "client": f"Проба {client}", "shipped_on": day,
            "total": Decimal(total), "owner_id": owner, "owner": f"Менеджер {owner}"}  # fmt: skip


def months_back(values, client):
    """Суммы по месяцам: первое значение — ноябрь 2026, дальше месяцем раньше."""
    found = []
    for offset, value in enumerate(values):
        month = 11 - offset
        found.append(row(client, date(2026 if month > 0 else 2025, (month - 1) % 12 + 1, 15),
                         str(value)))  # fmt: skip
    return found


# --- Метрики ----------------------------------------------------------------------------------


def test_xyz_borders_by_spread_of_six_months():
    orders = [
        *months_back([100] * 6, 1),  # разброса нет — X
        *months_back([90, 110] * 3, 2),  # ровно 10% — ещё X
        *months_back([75, 125] * 3, 3),  # ровно 25% — ещё Y
        *months_back([70, 130] * 3, 4),  # 30% — Z
        row(5, date(2026, 11, 2)),  # 1 месяц из 6 — Z
        row(6, date(2026, 5, 31)),  # 7-й месяц назад — вне окна
        *months_back([0, 0], 7),  # отгрузки на 0 ₸ — класса нет
    ]
    assert m.xyz(orders, END) == {1: "X", 2: "X", 3: "Y", 4: "Z", 5: "Z"}
    # Декабрь не прошёл: окно то же — июнь–ноябрь. 31 декабря — окно июль–декабрь.
    assert m.xyz(orders, date(2026, 12, 2)) == m.xyz(orders, END)
    assert m.xyz(orders, date(2026, 12, 31))[1] == "Z"


def test_churned_when_last_shipment_plus_lost_days_falls_in_the_period():
    start = date(2026, 11, 1)
    lost = 180
    orders = [
        row(1, start - timedelta(days=lost)),  # потерян 1 ноября — граница
        row(2, END - timedelta(days=lost)),  # потерян 30 ноября — граница
        row(3, END - timedelta(days=lost - 1)),  # потерян 1 декабря — нет
        row(4, start - timedelta(days=lost + 1)),  # потерян 31 октября — нет
        row(5, start - timedelta(days=lost)),
        row(5, start - timedelta(days=10)),  # позже покупал — не ушёл
        row(6, END - timedelta(days=lost), owner=2),
        row(6, END + timedelta(days=2)),  # отгрузка после периода в расчёт не идёт
    ]
    gone = m.churned(orders, start, END, lost)
    assert sorted(gone) == [1, 2, 6] and gone[6]["owner_id"] == 2


def test_churn_never_exceeds_the_clients_of_the_period_start():
    """Отток 138,9% (T62, круг 71): ушедших делили на клиентов, среди которых их нет."""
    start, lost = date(2026, 11, 1), 180
    orders = [
        row(1, start - timedelta(days=lost)),  # ушёл 1 ноября: на начало ещё клиент — граница
        row(2, END - timedelta(days=lost)),  # ушёл 30 ноября
        row(3, start - timedelta(days=1)),  # покупал накануне — остался
        row(4, start - timedelta(days=100)),
        row(4, start + timedelta(days=3)),  # купил в периоде — остался
        row(5, start - timedelta(days=lost + 1)),  # потерян раньше — не в счёт
        row(6, start),  # первый раз купил в первый день периода — на начало не клиент
    ]
    gone = m.churned(orders, start, END, lost)
    assert sorted(gone) == [1, 2]
    assert m.churn(orders, gone, start, lost) == Decimal("50.0")
    # Длинный период: клиент 6 пришёл и ушёл внутри него. В оттоке его нет, доля не больше 100%.
    late = date(2027, 6, 30)
    gone = m.churned(orders, start, late, lost)
    assert sorted(gone) == [1, 2, 3, 4, 6]
    assert m.churn(orders, gone, start, lost) == Decimal("100.0")
    assert m.churn([], {}, start, lost) is None


def test_client_value_takes_twelve_months():
    orders = [
        row(1, END, "50"),
        row(1, END - timedelta(days=364), "20"),
        row(1, END - timedelta(days=365), "999"),
        row(1, END + timedelta(days=1), "999"),
    ]
    assert m.client_value(orders, END) == {1: Decimal(70)}


def test_cohorts_retention_and_months_not_yet_come():
    orders = [
        row(1, date(2026, 9, 3)), row(1, date(2026, 10, 9)),
        row(2, date(2026, 9, 20)), row(2, date(2026, 11, 2)),
        row(3, date(2025, 12, 1)), row(3, date(2026, 6, 1)),
    ]  # fmt: skip
    firsts = {1: date(2026, 9, 3), 2: date(2026, 9, 20), 3: date(2025, 12, 1),
              4: date(2025, 11, 30)}  # 13-я когорта назад — вне таблицы  # fmt: skip
    found = m.cohorts(orders, firsts, END)
    assert found == [
        {"cohort": "2026-09", "cohort_size": 2, "month_1": Decimal("50.0"),
         "month_2": Decimal("50.0"), "month_3": None, "month_6": None},
        {"cohort": "2025-12", "cohort_size": 1, "month_1": Decimal("0.0"),
         "month_2": Decimal("0.0"), "month_3": Decimal("0.0"), "month_6": Decimal("100.0")},
    ]  # fmt: skip
    # 29 ноября ноябрь ещё идёт: месяц 2 сентябрьской когорты — без числа.
    assert m.cohorts(orders, firsts, END - timedelta(days=1))[0]["month_2"] is None


def test_first_replies_keep_the_author():
    start = at(END)
    messages = [
        {"dialog_id": 1, "channel_id": 1, "channel": "Проба", "origin": "client", "sent_at": start,
         "author_id": None},
        {"dialog_id": 1, "channel_id": 1, "channel": "Проба", "origin": "system",
         "sent_at": start + timedelta(minutes=6), "author_id": 7},
    ]  # fmt: skip
    assert m.first_replies(messages)[0]["author_id"] == 7


# --- Панели -----------------------------------------------------------------------------------


def tiles(data):
    return {tile["key"]: tile["value"] for tile in data["tiles"]}


def table(data, key):
    return next(item for item in data["tables"] if item["key"] == key)


def ship(client, owner, day, total="100"):
    Order.objects.create(client=client, owner=owner, stage="payment", stage_at=at(day),
                         total=Decimal(total), shipped_at=at(day), paid_at=at(day))  # fmt: skip


def test_sales_and_clients_panels_count_new_gone_and_reply_time(client, staff, gw):  # noqa: F811
    cafe = Client.objects.create(name="Проба кафе", name_key="проба кафе")
    bakery = Client.objects.create(name="Проба пекарня", name_key="проба пекарня")
    shop = Client.objects.create(name="Проба магазин", name_key="проба магазин")
    m1, m2 = staff["m1"], staff["m2"]
    ship(cafe, m1, date(2026, 11, 10))  # первая отгрузка в ноябре — новый клиент Тимура
    ship(bakery, m2, date(2026, 10, 20))  # активный клиент на начало ноября
    ship(bakery, m2, date(2026, 11, 12))
    # Уходит 6 ноября по сроку ритма 180 дней: отток Алии. Со сроком 170 дней ушёл бы в октябре.
    ship(shop, m2, date(2026, 11, 6) - timedelta(days=180))
    channel = make_channel(staff, owner="m1")
    dialog = Dialog.objects.create(channel=channel, chat_id="77010000009", client=cafe)
    for minutes, origin, author in ((0, "client", None), (20, "phone", None), (30, "client", None),
                                    (34, "system", m2)):  # fmt: skip
        direction = "in" if origin == "client" else "out"
        sent = at(date(2026, 11, 10), 10) + timedelta(minutes=minutes)
        status = "received" if direction == "in" else "sent"
        Message.objects.create(dialog=dialog, direction=direction, origin=origin, author=author,
                               text="Проба", remote_id=f"R{minutes}", sent_at=sent,
                               status=status)  # fmt: skip
    # Сообщение из системы с ошибкой не ушло клиенту: это не ответ.
    Message.objects.create(dialog=dialog, direction="out", origin="system", author=m1,
                           text="Проба", remote_id="R-failed", status="failed",
                           sent_at=at(date(2026, 11, 10), 10) + timedelta(minutes=31))  # fmt: skip
    period = {"day_from": "2026-11-01", "day_to": "2026-11-30"}
    chat.login(client, staff["head"])
    sales = client.get(f"{URL}/sales", period).json()
    found = tiles(sales)
    assert (found["new_clients"], found["churned"], found["first_reply"]) == (1, 1, "12.0")
    rows = {row["owner"]: row for row in table(sales, "managers")["rows"]}
    # Ответ с телефона — ответственному за номер (Тимур), ответ из системы — автору (Алия).
    assert (rows["Тимур"]["new_clients"], rows["Тимур"]["churned"]) == (1, 0)
    assert rows["Тимур"]["first_reply"] == "20.0" and rows["Алия"]["first_reply"] == "4.0"
    assert (rows["Алия"]["new_clients"], rows["Алия"]["churned"]) == (0, 1)

    clients = client.get(f"{URL}/clients", period).json()
    found = tiles(clients)
    # На начало ноября 2 клиента: пекарня и магазин. Ушёл магазин: отток 50%.
    assert (found["churned"], found["churn"]) == (1, "50.0")
    top = {row["client"]: row for row in table(clients, "top")["rows"]}
    assert top["Проба пекарня"]["client_value"] == "200.00"
    assert top["Проба пекарня"]["xyz"] == "Z" and top["Проба кафе"]["xyz"] == "Z"
    xyz = next(bar for bar in clients["bars"] if bar["key"] == "xyz")
    assert xyz["items"] == [{"key": "X", "value": 0}, {"key": "Y", "value": 0},
                            {"key": "Z", "value": 2}]  # fmt: skip
    cohorts = table(clients, "cohorts")["rows"]
    assert [(item["cohort"], item["cohort_size"]) for item in cohorts] == [
        ("2026-11", 1), ("2026-10", 1), ("2026-05", 1)]  # fmt: skip
    assert cohorts[1]["month_1"] == "100.0"  # пекарня купила в ноябре снова


def test_long_period_sees_clients_lost_at_its_start(client, staff, gw):  # noqa: F811
    """Период почти 2 года: последняя отгрузка ушедшего клиента раньше 2 лет до конца."""
    shop = Client.objects.create(name="Проба магазин", name_key="проба магазин")
    start = date(2025, 1, 1)
    ship(shop, staff["m2"], start + timedelta(days=5) - timedelta(days=180))  # ушёл 6 января
    chat.login(client, staff["head"])
    period = {"day_from": str(start), "day_to": "2026-11-30"}
    assert tiles(client.get(f"{URL}/clients", period).json())["churned"] == 1
    assert tiles(client.get(f"{URL}/sales", period).json())["churned"] == 1
