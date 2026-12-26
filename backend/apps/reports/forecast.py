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
# Сезон: месячный индекс считается, только когда есть 24 полных месяца истории. В 1 годе сезон
# не отличить от роста: зима до запуска CRM и лето после него дали «сезон» 1,9 и 0,1 (T62).
SEASON_MONTHS = 24
# Столько дней истории хватает на 24 полных месяца при любом сегодняшнем числе.
HISTORY_DAYS = 2 * 366 + 31
# Спрос по товару: 12 недель истории, из них 4 последние — «сейчас».
DEMAND_WEEKS = 12
RECENT_WEEKS = 4
# Признак товара: рост или падение спроса на 25 % и больше.
TREND_STEP = Decimal("0.25")
# Закуп: срок поставки 9 дней у всех (из Омска и Адыгеи — 3 дня, остальные — 7–9: чей товар,
# CRM не знает, и экран говорит об этом) и запас на 4 недели.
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
    """Индекс месяца: его дневная выручка ÷ средняя за 12 месяцев вокруг него. Рост компании
    входит в обе части и сокращается: в индексе остаётся только сезон.

    Нужны 24 последних полных месяца: иначе индекса нет и сезон не меняет прогноз."""
    if first is None:
        return {}
    months: list[tuple[int, float]] = []
    upto = date(end.year, end.month, 1)
    if _next_month(upto) - timedelta(days=1) <= end:
        upto = _next_month(upto)
    for _ in range(SEASON_MONTHS):
        month = (upto - timedelta(days=1)).replace(day=1)
        if month < first:
            return {}
        total = sum((days.get(month + timedelta(days=step), Decimal(0))
                     for step in range((upto - month).days)), Decimal(0))  # fmt: skip
        months.insert(0, (month.month, float(total) / (upto - month).days))
        upto = month
    index = {}
    for place in range(6, SEASON_MONTHS - 6):  # у этих 12 месяцев есть полный год вокруг
        around = sum(rate for _, rate in months[place - 6 : place + 6]) / 12
        number, rate = months[place]
        index[number] = rate / around if around else 1.0
    return index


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
    """Ошибка прогноза недели, %: 8 прошлых недель против средней из 8 недель перед каждой.
    Сумма промахов ÷ сумма выручки этих недель.

    Среднее из процентов каждой недели не годится: 1 праздничная неделя с малой выручкой давала
    «681 %» при обычной ошибке 20–30 % (T62). Выручки за 8 недель нет — нет числа."""
    weeks = week_sums(days, end, TEST_WEEKS + BASE_WEEKS)
    missed = Decimal(0)
    for place in range(BASE_WEEKS, len(weeks)):
        missed += abs(weeks[place] - sum(weeks[place - BASE_WEEKS : place]) / BASE_WEEKS)
    fact = sum(weeks[BASE_WEEKS:])
    if fact <= 0:
        return None
    return (missed / fact * 100).quantize(TENTH, rounding=ROUND_HALF_UP)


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
