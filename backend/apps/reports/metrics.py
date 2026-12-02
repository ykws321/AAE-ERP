"""Каталог метрик (вкладка «Отчёты и прогнозы»): 1 формула на метрику.

Функции получают строки модулей (заказы, сделки, сообщения) и считают число.
Панели и выгрузки берут метрику только отсюда.
"""

import calendar
from collections import defaultdict
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from statistics import median

# Метрика → вид числа на экране: money, count, percent, days, minutes.
CATALOG = {
    "shipped_sum": "money",
    "shipped_orders": "count",
    "avg_check": "money",
    "new_clients": "count",
    "active_base": "count",
    "leads": "count",
    "won": "count",
    "conversion": "percent",
    "deal_days": "days",
    "debt": "money",
    "overdue": "money",
    "debt_orders": "count",
    "top10_share": "percent",
    "share": "percent",
    "first_reply": "minutes",
    "replies": "count",
    "unanswered": "count",
    "dialogs": "count",
    "dialogs_with_order": "percent",
    # Главный экран директора (S47): тот же период прошлого месяца и прогноз месяца.
    "month_before": "money",
    "forecast": "money",
}
# Срок долга от дня отгрузки.
DEBT_AGES = ("0_30", "31_60", "61_90", "90_plus")
# Класс ABC: доля накопленной суммы. A — первые 80%, B — до 95%, C — остальное.
ABC_LIMITS = (("A", Decimal(80)), ("B", Decimal(95)), ("C", Decimal(100)))
# Ответ человека: сотрудник с телефона или из системы. Агент — отдельная панель.
HUMAN = ("phone", "system")


def _round(value, places="0.1"):
    return value.quantize(Decimal(places), rounding=ROUND_HALF_UP)


def percent(part, whole):
    """Доля в процентах, 1 знак. Пустое целое — нет числа."""
    if not whole:
        return None
    return _round(Decimal(part) * 100 / Decimal(whole))


def shipped_sum(orders) -> Decimal:
    """Выручка системы: сумма отгруженных заказов. Выручка 1С придёт с историей продаж."""
    return sum((row["total"] or Decimal(0) for row in orders), Decimal(0))


# Прогноз месяца по темпу 1–6 дней неустойчив: число появляется с 7-го числа.
FORECAST_FROM_DAY = 7


def month_forecast(shipped: Decimal, today: date) -> Decimal | None:
    """Прогноз месяца по темпу: отгружено с 1-го числа ÷ прошедшие дни × дни месяца."""
    if today.day < FORECAST_FROM_DAY:
        return None
    days = calendar.monthrange(today.year, today.month)[1]
    return _round(shipped * days / today.day, "0.01")


def avg_check(orders):
    """Средний чек: сумма отгрузок ÷ число отгруженных заказов."""
    if not orders:
        return None
    return _round(shipped_sum(orders) / len(orders), "0.01")


def new_clients(orders, firsts, start, end) -> int:
    """Новые клиенты: первая отгрузка клиента попала в период."""
    found = {row["client_id"] for row in orders}
    return sum(1 for client in found if client in firsts and start <= firsts[client] <= end)


def active_base(orders) -> int:
    """Активная база: клиенты с 1 или более отгрузками за окно (30 дней до конца периода)."""
    return len({row["client_id"] for row in orders})


def leads(deals, start, end) -> list:
    """Лиды периода: сделки «Новый клиент», созданные за период."""
    return [row for row in deals if start <= row["created_on"] <= end]


def conversion(deals, start, end):
    """Конверсия воронки: лиды периода с первым заказом ÷ все лиды периода."""
    found = leads(deals, start, end)
    return percent(sum(1 for row in found if row["result"] == "won"), len(found))


def deal_days(deals, start, end):
    """Срок сделки: медиана дней от лида до первого заказа у сделок, выигранных за период."""
    days = [
        (row["closed_on"] - row["created_on"]).days
        for row in deals
        if row["result"] == "won" and row["closed_on"] and start <= row["closed_on"] <= end
    ]
    return Decimal(median(days)).quantize(Decimal("0.1")) if days else None


def debt_age(row, today) -> str:
    """Срок долга от дня отгрузки: 0–30, 31–60, 61–90, больше 90 дней."""
    days = (today - row["shipped_on"]).days
    if days <= 30:
        return "0_30"
    if days <= 60:
        return "31_60"
    if days <= 90:
        return "61_90"
    return "90_plus"


def debt_ages(debts, today) -> dict:
    ages = {age: Decimal(0) for age in DEBT_AGES}
    for row in debts:
        ages[debt_age(row, today)] += row["total"] or Decimal(0)
    return ages


def overdue(debts, today) -> Decimal:
    """Просрочка: долг заказов, у которых срок оплаты прошёл."""
    return sum(
        (row["total"] or Decimal(0) for row in debts if row["due_on"] and row["due_on"] < today),
        Decimal(0),
    )


def abc(orders) -> list[dict]:
    """Классы ABC клиентов по сумме отгрузок: A — 80% суммы, B — следующие 15%, C — 5%."""
    sums = defaultdict(Decimal)
    names = {}
    for row in orders:
        sums[row["client_id"]] += row["total"] or Decimal(0)
        names[row["client_id"]] = row["client"]
    whole = sum(sums.values(), Decimal(0))
    found, total = [], Decimal(0)
    for client, value in sorted(sums.items(), key=lambda item: (-item[1], item[0])):
        before = percent(total, whole) or Decimal(0)
        total += value
        # Клиент с нулевой суммой после 100% накопленной доли — последний класс, не ошибка.
        grade = next((name for name, limit in ABC_LIMITS if before < limit), ABC_LIMITS[-1][0])
        found.append({"client_id": client, "client": names[client], "sum": value,
                      "share": percent(value, whole), "grade": grade})  # fmt: skip
    return found


def top10_share(rows):
    """Доля 10 крупнейших клиентов в сумме отгрузок."""
    whole = sum((row["sum"] for row in rows), Decimal(0))
    return percent(sum((row["sum"] for row in rows[:10]), Decimal(0)), whole)


def first_replies(messages) -> list[dict]:
    """Ожидание ответа: сообщение клиента после ответа (или первое) ждёт ответа человека.

    Возвращает ожидания с ответом: диалог, номер, минуты. Сообщения идут по диалогу и времени."""
    found, waiting = [], {}
    for row in messages:
        dialog = row["dialog_id"]
        if row["origin"] == "client":
            waiting.setdefault(dialog, row)
        elif row["origin"] in HUMAN and dialog in waiting:
            start = waiting.pop(dialog)
            minutes = (row["sent_at"] - start["sent_at"]).total_seconds() / 60
            found.append({"dialog_id": dialog, "channel_id": row["channel_id"],
                          "channel": row["channel"], "minutes": minutes})  # fmt: skip
    return found


def first_reply(replies):
    """Время первого ответа: медиана минут от сообщения клиента до ответа человека."""
    minutes = [row["minutes"] for row in replies]
    return _round(Decimal(median(minutes))) if minutes else None


def unanswered(messages) -> set:
    """Диалоги без ответа: последнее сообщение периода — от клиента."""
    last = {}
    for row in messages:
        last[row["dialog_id"]] = row["origin"]
    return {dialog for dialog, origin in last.items() if origin == "client"}
