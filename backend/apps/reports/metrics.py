"""Каталог метрик (вкладка «Отчёты и прогнозы»): 1 формула на метрику.

Функции получают строки модулей (заказы, сделки, сообщения) и считают число.
Панели и выгрузки берут метрику только отсюда.
"""

import calendar
from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from statistics import median, pstdev

# Метрика → вид числа на экране: money, count, percent, days, minutes, hours, date, datetime,
# qty, text, state, plan.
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
    # Долг по 1С (T71): рядом долг по заказам CRM, сальдо официальной и второй базы.
    "crm_debt": "money",
    "onec_debt": "money",
    "onec_debt_second": "money",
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
    # Товары (S50): строки отгрузок, скидки, упущенный спрос, товары без движения.
    "buyers": "count",
    "products_sold": "count",
    "discount_sum": "money",
    "discount_share": "percent",
    "discount_lines": "count",
    "lost_sum": "money",
    "lost_lines": "count",
    "lost_leads": "count",
    "lost_clients": "count",
    "lost_quantity": "qty",
    # Причина отказа (S35): подпись даёт веб.
    "reason": "reason",
    "still_products": "count",
    "last_shipped": "date",
    # Качество данных (S50): карточки, справочник, обмен с 1С.
    "clients_total": "count",
    "cards_full": "percent",
    "pairs_open": "count",
    "buyers_loose": "count",
    "filled": "count",
    "products_total": "count",
    "extra_codes": "count",
    "no_pack": "count",
    "no_group": "count",
    "no_price": "count",
    "no_quality": "count",
    "exchange": "state",
    "exchange_hours": "hours",
    # Сверка с 1С (A-033): число расхождений, заказ, суммы, резерв и остаток.
    "no_waybill": "count",
    "not_posted": "count",
    "sum_differs": "count",
    "over_stock": "count",
    "sales_apart": "count",
    "issue": "text",
    "order": "text",
    "client_name": "text",
    "number": "text",
    "docs_mode": "text",
    "crm_sum": "money",
    "left_sum": "money",
    "onec_sum": "money",
    "reserved": "qty",
    "onec_stock": "qty",
    # Оплаты 1С (T10): число и сумма оплат, заказ оплаты, заказы ждут оплату.
    "pay_count": "count",
    "pay_total": "money",
    "pay_matched": "count",
    "pay_unmatched": "count",
    "pay_not_marked": "count",
    "pay_waiting": "count",
    "day": "date",
    "pay_kind": "text",
    "pay_doc": "text",
    "pay_sum": "money",
    "pay_abroad": "text",
    "purpose": "text",
    "match": "text",
    "orders": "text",
    "pay_state": "text",
    "due_on": "date",
    "pay_number": "text",
    "pay_day": "date",
    # Клиенты и отдел продаж (S51): XYZ, удержание по когортам, отток, ценность клиента.
    "xyz": "text",
    "churned": "count",
    "churn": "percent",
    "client_value": "money",
    "cohort": "text",
    "cohort_size": "count",
    "month_1": "percent",
    "month_2": "percent",
    "month_3": "percent",
    "month_6": "percent",
    # Работа с клиентами (S52): отработанные клиенты и звонки WhatsApp.
    "clients_worked": "count",
    "messages_out": "count",
    "tasks_done": "count",
    "orders_created": "count",
    "calls_in": "count",
    "calls_missed": "count",
    "calls_not_returned": "count",
    "missed_at": "datetime",
    # План месяца и бонус (S53).
    "plan_sum": "money",
    "plan_new": "count",
    "completion": "percent",
    "elapsed": "percent",
    "plan_status": "plan",
    "bonus": "money",
    "part": "text",
    "base": "money",
    "rate": "percent",
    "new_count": "count",
    "amount": "money",
    # Сетка бонусов (S59): почему правило дало 0 или меньше — порог плана, порог базы, предел.
    "bonus_note": "text",
    # Агенты (S54): 8 показателей вкладки «Агенты и скиллы» по скиллам и номерам.
    "skill": "text",
    "agent_dialogs": "count",
    "agent_sent": "count",
    "agent_first_reply": "minutes",
    "fast_share": "percent",
    "drafts_clean": "percent",
    "handoff_share": "percent",
    "lead_to_order": "percent",
    "return_agent": "percent",
    "return_control": "percent",
    "complaints": "count",
    "critical": "count",
    "tokens_per_dialog": "count",
    # Прогноз компании и закуп (S57): правила прогноза, ошибка на прошлых неделях.
    "horizon": "days",
    "forecast_sum": "money",
    "forecast_low": "money",
    "forecast_high": "money",
    "forecast_error": "percent",
    "expected_orders": "count",
    "expected_sum": "money",
    "expected_on": "date",
    "interval_days": "days",
    "risk_clients": "count",
    "week_qty": "qty",
    "qty_4w": "qty",
    "qty_8w": "qty",
    "qty_12w": "qty",
    "order_qty": "qty",
    "stock_qty": "qty",
    "waiting_qty": "qty",
    "unit": "text",
    "sum_4w": "money",
    "trend": "percent",
    "signal": "text",
    "products": "count",
    "products_up": "count",
    "products_down": "count",
    "products_new": "count",
    "products_stopped": "count",
    # Маржа по продажам 1С (S58, D-103): выручка без НДС, себестоимость 1С, закупки.
    "revenue_1c": "money",
    "cost_1c": "money",
    "margin_1c": "money",
    "no_cost_1c": "money",
    "margin_share": "percent",
    "bought_1c": "money",
    "sold_qty": "qty",
    "last_price": "money",
    "last_day": "date",
    # Рынок (S60): сегменты клиентов, закуп в месяц, потенциал роста.
    "segment": "text",
    "clients": "count",
    "segmented_share": "percent",
    "month_now": "money",
    "month_avg": "money",
    "month_q3": "money",
    "gap": "money",
    "lift": "money",
    "sleeping_potential": "money",
}
# Срок долга от дня отгрузки.
DEBT_AGES = ("0_30", "31_60", "61_90", "90_plus")
# Класс ABC: доля накопленной суммы. A — первые 80%, B — до 95%, C — остальное.
ABC_LIMITS = (("A", Decimal(80)), ("B", Decimal(95)), ("C", Decimal(100)))
# Класс XYZ: разброс сумм по месяцам (коэффициент вариации). X — до 10%, Y — до 25%, Z — выше.
XYZ_LIMITS = (("X", Decimal(10)), ("Y", Decimal(25)))
XYZ_MONTHS = 6
# Удержание когорты: доля клиентов с отгрузкой через N месяцев после первой.
COHORT_MONTHS = (1, 2, 3, 6)
COHORTS = 12
# Звонок не принят: пропущен или отклонён. «Завершён» мог быть принят с телефона.
CALL_LOST = ("missed", "declined")
# Новое обращение с быстрым ответом: ответ за 5 минут. Лид с заказом: заказ за 30 дней.
FAST_MINUTES = 5
ORDER_DAYS = 30
HANDED = ("handoff", "blocked")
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
    """Выручка системы: сумма отгруженных заказов. Выручку 1С без НДС считает margin()."""
    return sum((row["total"] or Decimal(0) for row in orders), Decimal(0))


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


def losses(deals, start, end) -> list[dict]:
    """Почему лиды отказались: отказы воронки «Новый клиент», закрытые за период, по причинам."""
    found = Counter(
        row["reason"] for row in deals
        if row["result"] == "lost" and row["closed_on"] and start <= row["closed_on"] <= end
    )  # fmt: skip
    whole = sum(found.values())
    return [{"reason": reason, "lost_leads": total, "share": percent(total, whole)}
            for reason, total in found.most_common()]  # fmt: skip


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


def _part(amount) -> Decimal:
    return amount or Decimal(0)


def by_group(lines) -> list[dict]:
    """Продажи по группам товара: сумма строк, доля, число товаров и покупателей.

    Больше сумма — выше. Товар без группы 1С идёт в группу с пустым ключом."""
    groups = defaultdict(lambda: {"sum": Decimal(0), "products": set(), "clients": set()})
    for row in lines:
        part = groups[row["group"] or ""]
        part["sum"] += _part(row["amount"])
        part["products"].add(row["product_id"])
        part["clients"].add(row["client_id"])
    whole = sum((part["sum"] for part in groups.values()), Decimal(0))
    found = [{"group": key, "shipped_sum": part["sum"], "share": percent(part["sum"], whole),
              "products_sold": len(part["products"]), "buyers": len(part["clients"])}
             for key, part in groups.items()]  # fmt: skip
    return sorted(found, key=lambda row: (-row["shipped_sum"], row["group"]))


def top_products(lines) -> list[dict]:
    """Главные товары: сумма строк, доля в продажах, число покупателей."""
    sums = defaultdict(Decimal)
    clients = defaultdict(set)
    names = {}
    for row in lines:
        sums[row["product_id"]] += _part(row["amount"])
        clients[row["product_id"]].add(row["client_id"])
        names[row["product_id"]] = (row["product"], row["group"])
    whole = sum(sums.values(), Decimal(0))
    found = [{"product": names[key][0], "group": names[key][1], "shipped_sum": value,
              "share": percent(value, whole), "buyers": len(clients[key])}
             for key, value in sums.items()]  # fmt: skip
    return sorted(found, key=lambda row: (-row["shipped_sum"], row["product"]))


def discount(lines) -> dict:
    """Скидка строки: (цена прайса − цена заказа) × количество, если цена заказа ниже прайса.

    Доля скидки — скидка ÷ сумма тех же строк по цене прайса. Цена выше прайса — не скидка."""
    given, listed, count = Decimal(0), Decimal(0), 0
    for row in lines:
        if row["list_price"] is None or row["price"] is None:
            continue
        listed += row["list_price"] * row["quantity"]
        if row["price"] < row["list_price"]:
            given += (row["list_price"] - row["price"]) * row["quantity"]
            count += 1
    return {"discount_sum": _round(given, "0.01"), "discount_share": percent(given, listed),
            "discount_lines": count}  # fmt: skip


def lost(lines) -> dict:
    """Упущенный спрос: сумма, количество, число строк (отказы и «Товара нет»), клиенты."""
    return {
        "lost_sum": sum((_part(row["amount"]) for row in lines), Decimal(0)),
        "lost_quantity": sum((_part(row["quantity"]) for row in lines), Decimal(0)),
        "lost_lines": len(lines),
        "lost_clients": len({row["client_id"] for row in lines}),
    }


# Отметка склада «Товара нет» при сборке — своя причина рядом с 5 причинами отказа.
MISSING_REASON = "missing"


def lost_by_product(lines) -> list[dict]:
    """Упущенный спрос по товарам: больше клиентов — выше, затем больше сумма.

    Товар вне каталога («нет в ассортименте») — по названию, как его назвал клиент."""
    parts = defaultdict(list)
    for row in lines:
        parts[row["product_id"] or ("name", row["product"])].append(row)
    found = [{"product": part[0]["product"], "group": part[0]["group"], **lost(part)}
             for part in parts.values()]  # fmt: skip
    found.sort(key=lambda row: (-row["lost_clients"], -row["lost_sum"], row["product"]))
    return found


def lost_by_reason(lines) -> list[dict]:
    """Упущенный спрос по причинам (S35): больше сумма — выше."""
    parts = defaultdict(list)
    for row in lines:
        parts[row.get("reason") or MISSING_REASON].append(row)
    found = [{"reason": reason, **lost(part)} for reason, part in parts.items()]
    found.sort(key=lambda row: (-row["lost_sum"], -row["lost_lines"], row["reason"]))
    return found


def still(last: dict, end: date, days: int) -> list[dict]:
    """Товары без движения: продавались за год, но без отгрузок за последние N дней периода.

    Раньше последняя отгрузка — выше в списке."""
    edge = end - timedelta(days=days - 1)
    found = [{"product": row["product"], "group": row["group"], "last_shipped": row["last"]}
             for row in last.values() if row["last"] < edge]  # fmt: skip
    return sorted(found, key=lambda row: (row["last_shipped"], row["product"]))


def has_cost(line: dict) -> bool:
    """1С посчитала себестоимость строки. Товар продан раньше прихода — в 1С стоит 0, пока
    бухгалтер не проведёт приход: вся выручка выглядела маржой (D-244)."""
    return bool(line["cost"]) or not line["revenue"]


def line_margin(line: dict) -> Decimal:
    return line["revenue"] - line["cost"] if has_cost(line) else Decimal("0.00")


def without_cost(lines) -> Decimal:
    """Выручка строк, у которых в 1С ещё нет себестоимости."""
    return sum((row["revenue"] for row in lines if not has_cost(row)), Decimal("0.00"))


def margin(lines) -> dict:
    """Маржа 1С (S58, D-103): выручка без НДС − себестоимость 1С; доля — маржа ÷ выручка.
    Строка без себестоимости в маржу не входит; нет ни одной с себестоимостью — маржи нет.

    Возврат идёт со знаком минус: он уменьшает и выручку, и себестоимость. Выручка 0 или меньше
    (за период только возвраты) — доли нет: деление на минус дало бы ложную долю."""
    revenue = sum((row["revenue"] for row in lines), Decimal("0.00"))
    known = [row for row in lines if has_cost(row)]
    if lines and not known:
        return {"revenue_1c": revenue, "cost_1c": None, "margin_1c": None, "margin_share": None}
    cost = sum((row["cost"] for row in known), Decimal("0.00"))
    base = sum((row["revenue"] for row in known), Decimal("0.00"))
    return {"revenue_1c": revenue, "cost_1c": cost, "margin_1c": base - cost,
            "margin_share": percent(base - cost, base) if base > 0 else None}  # fmt: skip


def _margin_key(row: dict, field: str):
    if field == "client":  # карточка CRM, а без неё — контрагент 1С
        if row["client_id"]:
            return ("client", row["client_id"]), {"client": row["client"],
                                                  "client_id": row["client_id"]}  # fmt: skip
        return ("party", row["party_id"]), {"client": row["client"], "client_id": None}
    if field == "product":
        return row["product_id"], {"product": row["product"], "group": row["group"]}
    return row["group"] or "", {"group": row["group"] or ""}


def margin_by(lines, field: str) -> list[dict]:
    """Маржа 1С по группе, клиенту или товару. Больше маржа — выше, без маржи — в конце.
    У товара — и количество."""
    parts: dict = defaultdict(list)
    labels = {}
    for row in lines:
        key, labels[key] = _margin_key(row, field)
        parts[key].append(row)
    found = []
    for key, part in parts.items():
        sold = {"sold_qty": sum((row["quantity"] for row in part), Decimal(0))}
        found.append({**labels[key], **(sold if field == "product" else {}), **margin(part)})
    found.sort(key=lambda row: (row["margin_1c"] is None, -(row["margin_1c"] or 0), row[field]))
    return found


def low_margin(rows: list[dict]) -> list[dict]:
    """Товары с самой низкой долей маржи: сначала убыток. Товар без выручки или себестоимости —
    вне списка."""
    found = [row for row in rows if row["revenue_1c"] > 0 and row["margin_share"] is not None]
    return sorted(found, key=lambda row: (row["margin_share"], row["product"]))


NO_SEGMENT = ""


def quantile(values: list[Decimal], share: float) -> Decimal | None:
    """Квантиль по отсортированным значениям, между соседями — по прямой. Пусто — нет числа."""
    if not values:
        return None
    place = Decimal(len(values) - 1) * Decimal(str(share))
    low = int(place)
    high = min(low + 1, len(values) - 1)
    return values[low] + (values[high] - values[low]) * (place - low)


def market(sums: dict[int, Decimal], segment_of: dict[int, str], months: Decimal) -> dict:
    """Рынок по сегментам (S60): закуп клиента в месяц за период и потенциал.

    Верхняя четверть сегмента — закуп в месяц, выше которого 25 % покупателей сегмента.
    Рост постоянных — сколько добавят покупатели, если каждый станет как верхняя четверть.
    Потенциал спящих — клиенты сегмента без закупа за период × медиана закупа покупателей."""
    members: dict[str, list[int]] = defaultdict(list)
    for client, segment in segment_of.items():
        members[segment].append(client)
    rows, gaps = [], []
    for segment, ids in members.items():
        monthly = {client: sums[client] / months for client in ids if sums.get(client, 0) > 0}
        ordered = sorted(monthly.values())
        top, middle = quantile(ordered, 0.75), quantile(ordered, 0.5)
        revenue = sum((sums.get(client, Decimal(0)) for client in ids), Decimal(0))
        lift = sum((max(top - value, Decimal(0)) for value in ordered), Decimal(0))
        lift = lift if top is not None else Decimal(0)
        sleeping = (len(ids) - len(monthly)) * middle if middle else Decimal(0)
        rows.append({"segment": segment, "clients": len(ids), "buyers": len(monthly),
                     "shipped_sum": revenue,
                     "month_avg": _round(revenue / months / len(monthly), "0.01")
                     if monthly else None,
                     "month_q3": _round(top, "0.01") if top is not None else None,
                     "lift": _round(Decimal(lift), "0.01"),
                     "sleeping_potential": _round(sleeping, "0.01")})  # fmt: skip
        for client, value in monthly.items():
            if top is not None and top > value:
                gaps.append({"client_id": client, "segment": segment,
                             "month_now": _round(value, "0.01"), "month_q3": _round(top, "0.01"),
                             "gap": _round(top - value, "0.01")})  # fmt: skip
    rows.sort(key=lambda row: (row["segment"] == NO_SEGMENT, -row["shipped_sum"], row["segment"]))
    gaps.sort(key=lambda row: (-row["gap"], row["client_id"]))
    total = len(segment_of)
    known = sum(1 for segment in segment_of.values() if segment != NO_SEGMENT)
    return {"segments": rows, "gaps": gaps, "segmented_share": percent(known, total)}


def hours_since(moment, now):
    """Задержка обмена: часы с последнего прогона, 1 знак. Прогона не было — нет числа."""
    if moment is None:
        return None
    return _round(Decimal((now - moment).total_seconds()) / 3600)


def fold(items: list[dict], limit: int, other: str) -> list[dict]:
    """Полосы: первые limit − 1 строк и строка other с суммой остальных, если строк больше."""
    if len(items) <= limit:
        return items
    rest = sum((item["value"] for item in items[limit - 1 :]), Decimal(0))
    return [*items[: limit - 1], {"key": other, "value": rest}]


def month_index(day: date) -> int:
    return day.year * 12 + day.month - 1


def month_key(index: int) -> str:
    return f"{index // 12}-{index % 12 + 1:02d}"


def full_month(end: date) -> int:
    """Последний полный месяц к дню end: месяц end, если end — его последний день, иначе
    месяц раньше. Неполный месяц занижает сумму и удержание."""
    tomorrow = end + timedelta(days=1)
    return month_index(end) if tomorrow.month != end.month else month_index(end) - 1


def xyz(orders, end: date) -> dict[int, str]:
    """Класс XYZ клиента: разброс сумм отгрузок за 6 полных месяцев до конца периода.

    Месяц без отгрузки — 0. Коэффициент вариации = стандартное отклонение ÷ среднее × 100."""
    last = full_month(end)
    sums = defaultdict(lambda: [Decimal(0)] * XYZ_MONTHS)
    for row in orders:
        offset = last - month_index(row["shipped_on"])
        if 0 <= offset < XYZ_MONTHS:
            sums[row["client_id"]][offset] += row["total"] or Decimal(0)
    found = {}
    for client, values in sums.items():
        mean = sum(values, Decimal(0)) / XYZ_MONTHS
        if not mean:
            continue
        spread = pstdev(values) / mean * 100
        found[client] = next((name for name, limit in XYZ_LIMITS if spread <= limit), "Z")
    return found


def last_shipped(orders, end: date) -> dict[int, dict]:
    """Последняя отгрузка каждого клиента до конца периода включительно: день и заказ."""
    found = {}
    for row in orders:
        if row["shipped_on"] <= end:
            known = found.get(row["client_id"])
            if known is None or row["shipped_on"] >= known["shipped_on"]:
                found[row["client_id"]] = row
    return found


def churned(orders, start: date, end: date, lost_days: int) -> dict[int, dict]:
    """Ушедшие за период: последняя отгрузка + срок «потерянного» (ритм) попали в период.

    Срок берёт настройка ритма (180 дней): та же граница, что статус «потерянный»."""
    gap = timedelta(days=lost_days)
    return {client: row for client, row in last_shipped(orders, end).items()
            if start <= row["shipped_on"] + gap <= end}  # fmt: skip


def churn(orders, gone, start: date, lost_days: int):
    """Отток: кто из клиентов на начало периода ушёл за период ÷ клиенты на начало периода.

    Клиент на начало — отгрузка за срок «потерянного» до начала. Прежняя база, 30 дней, не
    содержала самих ушедших (у них 180 дней без отгрузки): отток показывал больше 100% (D-251)."""
    since = start - timedelta(days=lost_days)
    base = {row["client_id"] for row in orders if since <= row["shipped_on"] < start}
    return percent(len(base & set(gone)), len(base))


def client_value(orders, end: date) -> dict[int, Decimal]:
    """Ценность клиента: сумма отгрузок за 12 месяцев до конца периода. Маржа придёт из 1С."""
    since = end - timedelta(days=364)
    found = defaultdict(Decimal)
    for row in orders:
        if since <= row["shipped_on"] <= end:
            found[row["client_id"]] += row["total"] or Decimal(0)
    return found


def cohorts(orders, firsts: dict, end: date) -> list[dict]:
    """Удержание по когортам: когорта — месяц первой отгрузки клиента, 12 последних когорт.

    Месяц N: доля клиентов когорты с отгрузкой через N месяцев. Месяц N не прошёл полностью —
    нет числа. Когорта текущего неполного месяца в таблице есть: её размер уже известен."""
    last = month_index(end)
    done = full_month(end)
    months = defaultdict(set)
    for row in orders:
        months[row["client_id"]].add(month_index(row["shipped_on"]))
    groups = defaultdict(list)
    for client, first in firsts.items():
        index = month_index(first)
        if last - COHORTS < index <= last:
            groups[index].append(client)
    found = []
    for index in sorted(groups, reverse=True):
        members = groups[index]
        row = {"cohort": month_key(index), "cohort_size": len(members)}
        for n in COHORT_MONTHS:
            kept = sum(1 for client in members if index + n in months[client])
            row[f"month_{n}"] = percent(kept, len(members)) if index + n <= done else None
        found.append(row)
    return found


def _human_out(row) -> bool:
    return row["direction"] == "out" and row["origin"] in HUMAN


def worked(messages, tasks, created) -> dict:
    """Отработанные клиенты сотрудника: клиенты, которым он написал или позвонил, по которым
    сделал задачу или создал заказ. Сотрудник → множество клиентов, имя и счётчики.

    Без сотрудника работы нет: задачу закрыла система, у номера нет ответственного."""
    found = defaultdict(lambda: {"clients": set(), "messages_out": 0, "tasks_done": 0,
                                 "orders_created": 0, "name": ""})  # fmt: skip
    for row in messages:
        if _human_out(row) and row["client_id"] and row["author_id"]:
            part = found[row["author_id"]]
            part["clients"].add(row["client_id"])
            part["messages_out"] += row["kind"] != "call"
            part["name"] = part["name"] or row["author"]
    for key, rows in (("tasks_done", tasks), ("orders_created", created)):
        for row in rows:
            if row["person_id"] is None:
                continue
            part = found[row["person_id"]]
            part["clients"].add(row["client_id"])
            part[key] += 1
            part["name"] = part["name"] or row["person"]
    return found


def calls(messages) -> dict:
    """Звонки WhatsApp по сотрудникам: входящие, не принятые, без обратной связи.

    Входящий звонок сотрудника — звонок на номер, где он ответственный. «Не перезвонили» —
    не принятый звонок, после которого в диалоге нет ответа человека до конца периода.
    Исходящих звонков шлюз не сообщает: такого числа нет."""
    found = defaultdict(lambda: {"calls_in": 0, "calls_missed": 0, "calls_not_returned": 0,
                                 "name": ""})  # fmt: skip
    waiting = {}
    lost = []
    for row in messages:
        dialog = row["dialog_id"]
        if _human_out(row):
            waiting.pop(dialog, None)
        if row["kind"] != "call" or row["direction"] != "in":
            continue
        part = found[row["author_id"]]
        part["name"] = part["name"] or row["author"]
        part["calls_in"] += 1
        if row["call_state"] in CALL_LOST:
            part["calls_missed"] += 1
            waiting.setdefault(dialog, row)
    for row in waiting.values():
        found[row["author_id"]]["calls_not_returned"] += 1
        lost.append({"client": row["title"], "client_id": row.get("client_id"),
                     "channel": row["channel"],
                     "owner": row["author"], "missed_at": row["sent_at"]})  # fmt: skip
    lost.sort(key=lambda row: row["missed_at"])
    return {"people": found, "not_returned": lost}


def new_by_owner(shipped, firsts) -> dict:
    """Новые клиенты по менеджерам: клиент новый у менеджера своей первой отгрузки."""
    found = defaultdict(set)
    for row in shipped:
        if row["shipped_on"] == firsts.get(row["client_id"]):
            found[row["owner_id"]].add(row["client_id"])
    return found


def completion(fact, target):
    """Выполнение плана: факт ÷ план. Плана нет — нет числа."""
    return percent(fact, target)


def elapsed(month: date, today: date):
    """Прошло месяца: дни с 1-го числа по today ÷ дни месяца. Будущий месяц — 0, прошлый — 100."""
    days = calendar.monthrange(month.year, month.month)[1]
    if today < month:
        return percent(0, days)
    passed = min((today - month).days + 1, days)
    return percent(passed, days)


def agent_first_reply(runs):
    """Время первого ответа агента: медиана минут от сообщения клиента до ответа агента.

    Время ответа есть только у ответа, который ушёл клиенту."""
    minutes = [(row["replied_at"] - row["asked_at"]).total_seconds() / 60
               for row in runs if row["replied_at"]]  # fmt: skip
    return _round(Decimal(median(minutes))) if minutes else None


def fast_share(messages, new_dialogs: set):
    """Новые обращения с ответом за 5 минут ÷ все новые обращения. Ответ — человек или агент."""
    asked, answered = {}, {}
    for row in messages:
        dialog = row["dialog_id"]
        if dialog not in new_dialogs:
            continue
        if row["origin"] == "client":
            asked.setdefault(dialog, row["sent_at"])
        elif row["direction"] == "out" and dialog in asked:
            answered.setdefault(dialog, row["sent_at"])
    quick = sum(1 for dialog, moment in answered.items()
                if (moment - asked[dialog]).total_seconds() <= FAST_MINUTES * 60)  # fmt: skip
    return percent(quick, len(asked))


def handoff_share(runs):
    """Передачи человеку: диалоги, которые агент передал ÷ все диалоги агента."""
    dialogs = {row["dialog_id"] for row in runs}
    handed = {row["dialog_id"] for row in runs if row["status"] in HANDED}
    return percent(len(handed), len(dialogs))


def drafts_clean(drafts):
    """Черновики без правок: черновики, принятые без правок ÷ черновики, закрытые ответом."""
    used = [row for row in drafts if row["used"]]
    return percent(sum(1 for row in used if not row["edited"]), len(used))


def _ordered(day, days) -> bool:
    return any(0 <= (later - day).days <= ORDER_DAYS for later in days)


def ordered_share(deals, clients: set | None, order_days: dict):
    """Доля сделок с заказом клиента за 30 дней после сделки. clients — только эти клиенты."""
    found = [row for row in deals if clients is None or row["client_id"] in clients]
    won = sum(1 for row in found
              if _ordered(row["created_on"], order_days.get(row["client_id"], ())))  # fmt: skip
    return percent(won, len(found))


def complaints(runs) -> int:
    """Жалобы в диалогах агента: скилл «Жалоба» или передача из-за жалобы."""
    return sum(1 for row in runs if row["skill"] == "complaint" or row["reason"] == "complaint")


def critical(runs) -> int:
    """Критичные ошибки агента: оценка разбора «критичная ошибка»."""
    return sum(1 for row in runs if row["review"] == "critical")


def tokens_per_dialog(runs, drafts):
    """Расход ИИ на 1 диалог: токены ответов и черновиков ÷ диалоги агента. Деньги — по
    цене модели в счёте компании: система цену не хранит."""
    dialogs = {row["dialog_id"] for row in runs}
    if not dialogs:
        return None
    tokens = sum(row["tokens"] for row in runs) + sum(row["tokens"] for row in drafts)
    return round(tokens / len(dialogs))


def agent_rows(runs, drafts, key: str) -> list[dict]:
    """Показатели агента по скиллам (key="skill") или номерам (key="channel_id")."""
    parts = defaultdict(lambda: {"runs": [], "drafts": []})
    for row in runs:
        parts[row[key]]["runs"].append(row)
    for row in drafts:
        if row[key] in parts:
            parts[row[key]]["drafts"].append(row)
    found = []
    for value, part in parts.items():
        found.append({
            key: value,
            "agent_dialogs": len({row["dialog_id"] for row in part["runs"]}),
            "agent_sent": sum(1 for row in part["runs"] if row["status"] == "sent"),
            "agent_first_reply": agent_first_reply(part["runs"]),
            "handoff_share": handoff_share(part["runs"]),
            "drafts_clean": drafts_clean(part["drafts"]),
            "complaints": complaints(part["runs"]),
            "critical": critical(part["runs"]),
            "tokens_per_dialog": tokens_per_dialog(part["runs"], part["drafts"]),
        })  # fmt: skip
    return sorted(found, key=lambda row: (-row["agent_dialogs"], str(row[key])))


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
                          "channel": row["channel"], "author_id": row.get("author_id"),
                          "author": row.get("author", ""), "minutes": minutes})  # fmt: skip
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
