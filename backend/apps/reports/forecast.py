"""Прогнозы компании (S57): простые правила, точность которых система проверяет на прошлом.

Каждый прогноз начинается с правила (вкладка «Отчёты и прогнозы», раздел «Прогнозы»). Модель
заменит правило, когда её точность на прошлых неделях будет выше. Здесь только расчёт: данные
приходят готовыми, функции не читают базу.
"""

import math
from collections import defaultdict
from datetime import date, timedelta
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal

# Горизонты прогноза выручки в днях: неделя, месяц, квартал, полгода, год.
HORIZONS = (7, 30, 90, 180, 365)
# База прогноза: средняя неделя за 8 последних недель.
BASE_WEEKS = 8
# Проверка точности: 8 прошлых недель, каждая против средней из 8 недель перед ней.
TEST_WEEKS = 8
# Коридор прогноза: 80 % недель попадают в него при нормальном разбросе.
Z80 = 1.2816
# Сезон: месячный индекс считается, только когда история не короче года.
SEASON_DAYS = 365
# Спрос по товару: 12 недель истории, из них 4 последние — «сейчас».
DEMAND_WEEKS = 12
RECENT_WEEKS = 4
# Признак товара: рост или падение спроса на 25 % и больше.
TREND_STEP = Decimal("0.25")
# Закуп: срок поставки до 9 дней (Омск и Адыгея — 3 дня, остальные — 7–9) и запас на 4 недели.
LEAD_DAYS = 9
COVER_DAYS = 28
CENT = Decimal("0.01")
# Прогноз — оценка: граммы дали бы ложную точность («6,667 кг в неделю»).
TENTH = Decimal("0.1")


def _money(value) -> Decimal:
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def _tenge(value) -> Decimal:
    """Прогноз денег — оценка: тиыны в «8 455 714,29 ₸» обещают точность, которой нет."""
    return Decimal(value).quantize(Decimal(1), rounding=ROUND_HALF_UP)


def by_day(rows, *, field="total", day="shipped_on") -> dict[date, Decimal]:
    """Сумма по дням: строки отгрузок → день → сумма поля."""
    found: dict[date, Decimal] = defaultdict(Decimal)
    for row in rows:
        if row.get(day) is not None:
            found[row[day]] += Decimal(row.get(field) or 0)
    return dict(found)


def week_sums(days: dict[date, Decimal], end: date, weeks: int) -> list[Decimal]:
    """Суммы по 7 дней назад от end включительно. Последняя неделя стоит последней."""
    sums = []
    for back in range(weeks - 1, -1, -1):
        last = end - timedelta(days=7 * back)
        sums.append(sum((days.get(last - timedelta(days=step), Decimal(0))
                         for step in range(7)), Decimal(0)))  # fmt: skip
    return sums


def _spread(values: list[Decimal]) -> float:
    """Стандартное отклонение недельных сумм. Меньше 2 недель — 0."""
    if len(values) < 2:
        return 0.0
    mean = sum(values) / len(values)
    return math.sqrt(sum(float(value - mean) ** 2 for value in values) / (len(values) - 1))


def season(days: dict[date, Decimal], end: date, first: date | None) -> dict[int, float]:
    """Индекс месяца: средняя дневная выручка месяца ÷ средняя дневная выручка года.

    Нужна история от года: иначе индекса нет и сезон не меняет прогноз. Берутся полные
    месяцы последних 2 лет до end."""
    if first is None or (end - first).days < SEASON_DAYS:
        return {}
    start = max(first, end - timedelta(days=2 * SEASON_DAYS))
    per_month: dict[int, list[float]] = defaultdict(list)
    month = date(start.year, start.month, 1)
    if month < start:
        month = _next_month(month)
    while _next_month(month) - timedelta(days=1) <= end:
        upto = _next_month(month)
        total = sum((days.get(month + timedelta(days=step), Decimal(0))
                     for step in range((upto - month).days)), Decimal(0))  # fmt: skip
        per_month[month.month].append(float(total) / (upto - month).days)
        month = upto
    if len(per_month) < 12:
        return {}
    rates = {number: sum(values) / len(values) for number, values in per_month.items()}
    mean = sum(rates.values()) / 12
    return {number: (rate / mean if mean else 1.0) for number, rate in rates.items()}


def _next_month(day: date) -> date:
    return date(day.year + day.month // 12, day.month % 12 + 1, 1)


def _factor(index: dict[int, float], start: date, days: int, base_end: date) -> float:
    """Сезон периода ÷ сезон базы: во сколько раз месяцы прогноза сильнее месяцев базы."""
    if not index:
        return 1.0
    ahead = [index[(start + timedelta(days=step)).month] for step in range(days)]
    base = [index[(base_end - timedelta(days=step)).month] for step in range(7 * BASE_WEEKS)]
    base_mean = sum(base) / len(base)
    return (sum(ahead) / len(ahead)) / base_mean if base_mean else 1.0


def revenue(days: dict[date, Decimal], end: date, first: date | None) -> list[dict]:
    """Выручка на 7, 30, 90, 180 и 365 дней после end: средняя неделя базы × сезон, коридор 80 %."""
    weeks = week_sums(days, end, BASE_WEEKS)
    daily = float(sum(weeks)) / (7 * BASE_WEEKS)
    spread = _spread(weeks)
    index = season(days, end, first)
    rows = []
    for horizon in HORIZONS:
        factor = _factor(index, end + timedelta(days=1), horizon, end)
        total = daily * horizon * factor
        band = Z80 * spread * math.sqrt(horizon / 7) * factor
        rows.append({"horizon": horizon, "forecast_sum": _tenge(total),
                     "forecast_low": _tenge(max(0.0, total - band)),
                     "forecast_high": _tenge(total + band)})  # fmt: skip
    return rows


def month_forecast(days: dict[date, Decimal], today: date) -> Decimal:
    """Выручка месяца today — 1 правило для всех экранов: факт с 1-го числа по today + средняя
    неделя за 8 недель × оставшиеся дни месяца. База — полные дни по вчера: неполный сегодняшний
    день её не занижает. Сезон на остаток месяца не влияет: база уже из этого сезона."""
    month = today.replace(day=1)
    fact = sum((value for day, value in days.items() if month <= day <= today), Decimal(0))
    left = (_next_month(month) - today).days - 1
    if left <= 0:
        return _money(fact)
    weeks = week_sums(days, today - timedelta(days=1), BASE_WEEKS)
    return _tenge(float(fact) + float(sum(weeks)) / (7 * BASE_WEEKS) * left)


def outlook_start(today: date) -> date:
    """Первый день истории для прогноза месяца: 1-е число или 8 недель назад, что раньше."""
    return min(today.replace(day=1), today - timedelta(days=7 * BASE_WEEKS))


def error(days: dict[date, Decimal], end: date) -> Decimal | None:
    """Средняя ошибка прогноза недели, %: 8 прошлых недель против средней из 8 недель перед
    каждой. Неделя без выручки не входит. Нет ни 1 такой недели — нет числа."""
    weeks = week_sums(days, end, TEST_WEEKS + BASE_WEEKS)
    errors = []
    for place in range(BASE_WEEKS, len(weeks)):
        fact = weeks[place]
        if fact <= 0:
            continue
        base = sum(weeks[place - BASE_WEEKS : place]) / BASE_WEEKS
        errors.append(abs(fact - base) / fact)
    if not errors:
        return None
    return (sum(errors) / len(errors) * 100).quantize(TENTH, rounding=ROUND_HALF_UP)


def demand(lines, end: date, stock: dict | None = None) -> list[dict]:
    """Спрос по товару на 4, 8 и 12 недель после end и количество к закупу.

    Неделя спроса = среднее «сейчас» (4 последние недели) и «раньше» (12 недель): свежий спрос
    весит больше. Закуп покрывает срок поставки и 4 недели запаса и вычитает остаток stock
    (D-205). Остатка нет — вычитать нечего, минус в 1С закуп не увеличивает. Признак: рост,
    падение, новый товар, продажи стоп, ровно."""
    weeks: dict[int, list[Decimal]] = defaultdict(lambda: [Decimal(0)] * DEMAND_WEEKS)
    money: dict[int, Decimal] = defaultdict(Decimal)
    names = {}
    start = end - timedelta(days=7 * DEMAND_WEEKS - 1)
    for row in lines:
        day = row["shipped_on"]
        if day is None or not start <= day <= end:
            continue
        place = DEMAND_WEEKS - 1 - (end - day).days // 7
        weeks[row["product_id"]][place] += Decimal(row["quantity"] or 0)
        money[row["product_id"]] += Decimal(row["amount"] or 0)
        names[row["product_id"]] = (row["product"], row["group"])
    rows = []
    for product, series in weeks.items():
        recent = sum(series[-RECENT_WEEKS:]) / RECENT_WEEKS
        earlier = sum(series[:-RECENT_WEEKS]) / (DEMAND_WEEKS - RECENT_WEEKS)
        week = (recent + sum(series) / DEMAND_WEEKS) / 2
        price = money[product] / sum(series) if sum(series) else Decimal(0)
        have = None if stock is None else stock.get(product, Decimal(0))
        need = week * (LEAD_DAYS + COVER_DAYS) / 7 - max(have or Decimal(0), Decimal(0))
        rows.append({
            "product_id": product,
            "product": names[product][0],
            "group": names[product][1],
            "week_qty": week.quantize(TENTH, rounding=ROUND_HALF_UP),
            "qty_4w": (week * 4).quantize(TENTH, rounding=ROUND_HALF_UP),
            "qty_8w": (week * 8).quantize(TENTH, rounding=ROUND_HALF_UP),
            "qty_12w": (week * 12).quantize(TENTH, rounding=ROUND_HALF_UP),
            "stock_qty": have,
            "order_qty": max(need, Decimal(0)).quantize(Decimal(1), rounding=ROUND_CEILING),
            "sum_4w": _tenge(week * 4 * price),
            "trend": _money((recent / earlier - 1) * 100) if earlier else None,
            "signal": signal(recent, earlier),
        })  # fmt: skip
    rows.sort(key=lambda row: (-row["sum_4w"], row["product"]))
    return rows


def signal(recent: Decimal, earlier: Decimal) -> str:
    """Признак спроса: new — раньше не брали; stopped — 4 недели без продаж; up и down — шаг
    25 %; flat — ровно."""
    if not earlier:
        return "new" if recent else "flat"
    if not recent:
        return "stopped"
    change = recent / earlier - 1
    if change >= TREND_STEP:
        return "up"
    if change <= -TREND_STEP:
        return "down"
    return "flat"


def group_trends(rows: list[dict]) -> list[dict]:
    """Прогноз 4 недель по группам товара и доля растущих товаров группы."""
    groups: dict[str, dict] = {}
    for row in rows:
        part = groups.setdefault(row["group"], {"group": row["group"], "sum_4w": Decimal(0),
                                                "products": 0, "products_up": 0,
                                                "products_down": 0})  # fmt: skip
        part["sum_4w"] += row["sum_4w"]
        part["products"] += 1
        part["products_up"] += row["signal"] in ("up", "new")
        part["products_down"] += row["signal"] in ("down", "stopped")
    return sorted(groups.values(), key=lambda part: (-part["sum_4w"], part["group"]))


def expected(rhythms: list[dict], checks: dict[int, Decimal]) -> list:
    """Клиенты, чей заказ ждём по ритму (окно выбирает источник), и обычный чек клиента."""
    rows = [{"client": row["client"], "client_id": row["client_id"], "city": row["city"],
             "expected_on": row["expected_on"], "interval_days": row["interval_days"],
             "avg_check": checks.get(row["client_id"])}
            for row in rhythms]  # fmt: skip
    rows.sort(key=lambda row: (row["expected_on"], row["client"]))
    return rows


def checks(orders) -> dict[int, Decimal]:
    """Обычный чек клиента: медиана сумм 6 последних отгрузок."""
    per_client: dict[int, list[Decimal]] = defaultdict(list)
    for row in orders:
        per_client[row["client_id"]].append(Decimal(row["total"] or 0))
    found = {}
    for client, totals in per_client.items():
        last = sorted(totals[-6:])
        middle = len(last) // 2
        value = last[middle] if len(last) % 2 else (last[middle - 1] + last[middle]) / 2
        found[client] = _money(value)
    return found
