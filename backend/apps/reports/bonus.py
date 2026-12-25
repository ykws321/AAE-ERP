"""Расчёт бонуса по сетке (S59, D-105): 1 функция на все экраны — план, «Мои показатели»,
проверка сетки на истории.

Функции получают правила сетки и данные месяца и не читают базу. Бонус — справка: выплату
решает человек.

Данные месяца (month_data в reports.service):
- rows[база] — строки базы за месяц: owner_id, client, doc, day, amount; rows["settled"] — заказы
  CRM, которые в этом месяце стали и отгружены, и оплачены;
- first[источник] — день первой покупки клиента; seq[источник] — номер покупки клиента;
- targets — цель отгрузок человека; own_shipped — его отгрузки CRM за месяц (для порога плана);
- people — работающие сотрудники (правило «всем»).
"""

from decimal import ROUND_HALF_UP, Decimal

from .metrics import month_index

# База правила → источник: заказы CRM или документы 1С. Номер покупки и первая покупка клиента
# считаются в своём источнике.
SOURCE = {"shipped": "crm", "paid": "crm", "revenue_1c": "1c", "margin_1c": "1c"}
ZERO = Decimal("0.00")


def _rows(rule: dict, data: dict) -> list[dict]:
    """Строки базы для правила. «Ступени» и «Сумма за событие» от оплат платят за покупку: она
    засчитана, когда заказ и отгружен, и оплачен. По дню оплаты предоплата и отсрочка терялись:
    новый клиент давал бонус, только если оплатил в день отгрузки (T62, круг 117)."""
    settled = rule["base"] == "paid" and rule["kind"] != "percent"
    return data["rows"]["settled" if settled else rule["base"]]


def _money(value) -> Decimal:
    return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _gated(rule: dict, person, data: dict) -> bool:
    """Порог плана: выполнение плана отгрузок человека меньше порога — правило не платит.
    Плана нет — порог не пройден. Сравнение — с точным выполнением."""
    if not rule["gate"]:
        return False
    target = data["targets"].get(person)
    if not target:
        return True
    return data["own_shipped"].get(person, ZERO) * 100 / target < rule["gate"]


def _percent(rule: dict, person, rows: list[dict], company: Decimal) -> dict:
    """Процент от базы: своей (строки человека) или всей компании. Порог базы: база меньше
    порога — 0. Отрицательная база (маржа в минусе) — 0. Личная ставка заменяет общую."""
    if rule["scope"] == "company":
        value = company
    else:
        value = sum((row["amount"] for row in rows if row["owner_id"] == person), ZERO)
    rate = rule["rates"].get(str(person), rule["rate"])
    part = {"base_value": value, "rate": rate, "count": None, "note": ""}
    if rule["threshold"] and value < rule["threshold"]:
        return {**part, "amount": ZERO, "note": "threshold"}
    return {**part, "amount": max(value, ZERO) * rate / 100}


def _step(rule: dict, row: dict, data: dict) -> int | None:
    """Ступень строки: месяц с первой покупки клиента (1 — месяц первой покупки) или номер
    покупки клиента. Клиент без первой покупки в источнике — не новый."""
    source = SOURCE[rule["base"]]
    first = data["first"][source].get(row["client"])
    if first is None:
        return None
    if rule["unit"] == "month":
        return month_index(row["day"]) - month_index(first) + 1
    return data["seq"][source].get(row["doc"])


def _steps(rule: dict, person, rows: list[dict], data: dict) -> dict:
    """Ступени за нового клиента: например 25 %, 25 %, 10 % маржи клиента в 1-й, 2-й и 3-й
    месяц или с 1-й, 2-й и 3-й покупки. Сумма вместо процента платится 1 раз за ступень."""
    steps = rule["steps"]
    amount, base, clients = ZERO, ZERO, set()
    month_sums: dict = {}
    for row in rows:
        if row["owner_id"] != person:
            continue
        step = _step(rule, row, data)
        if step is None or not 1 <= step <= len(steps):  # 0 — оплата до первой отгрузки
            continue
        base += row["amount"]
        clients.add(row["client"])
        if rule["value"] == "percent":
            amount += row["amount"] * steps[step - 1] / 100
        elif rule["unit"] == "order":  # 1 строка базы = 1 покупка: заказ CRM или реализация 1С
            amount += steps[step - 1]
        else:
            key = (row["client"], step)
            month_sums[key] = month_sums.get(key, ZERO) + row["amount"]
    for (_client, step), value in month_sums.items():
        if value > 0:  # месяц с покупкой: возврат всей покупки ступень не даёт
            amount += steps[step - 1]
    return {"base_value": base, "rate": None, "count": len(clients), "note": "",
            "amount": max(amount, ZERO)}  # fmt: skip


def _fixed(rule: dict, person, rows: list[dict], data: dict) -> dict:
    """Сумма за событие: за нового клиента (его покупка № 1 у человека) или за каждую покупку
    (заказ CRM, реализацию 1С)."""
    seq = data["seq"][SOURCE[rule["base"]]]
    numbers = {row["doc"]: seq.get(row["doc"]) for row in rows if row["owner_id"] == person}
    if rule["event"] == "new_client":
        found = {doc for doc, number in numbers.items() if number == 1}
    else:
        found = {doc for doc, number in numbers.items() if number is not None}
    return {"base_value": None, "rate": None, "count": len(found), "note": "",
            "amount": rule["amount"] * len(found)}  # fmt: skip


KINDS = {"percent": _percent, "steps": _steps, "fixed": _fixed}


def receivers(rules: list[dict], data: dict) -> set:
    """Кто получает бонус по сетке: сотрудники, владельцы строк базы, люди из списков правил."""
    found = set()
    for rule in rules:
        if rule["who"] == "people":
            found |= set(rule["people"])
        else:
            found |= set(data["people"])
            found |= {row["owner_id"] for row in _rows(rule, data) if row["owner_id"]}
    return found


def month_bonus(rules: list[dict], data: dict) -> dict:
    """Бонус месяца по людям: части по правилам и итог. Правило «люди» платит только им."""
    company = {base: sum((row["amount"] for row in rows), ZERO)
               for base, rows in data["rows"].items()}  # fmt: skip
    found = {}
    for person in receivers(rules, data):
        parts, total = [], ZERO
        for number, rule in enumerate(rules, start=1):
            if rule["who"] == "people" and person not in rule["people"]:
                continue
            rows = _rows(rule, data)
            if rule["kind"] == "percent":
                part = _percent(rule, person, rows, company[rule["base"]])
            else:
                part = KINDS[rule["kind"]](rule, person, rows, data)
            amount = part["amount"]
            if rule["cap"] and amount > rule["cap"]:
                amount, part["note"] = rule["cap"], "cap"
            if _gated(rule, person, data):
                amount, part["note"] = ZERO, "gate"
            amount = _money(amount)
            parts.append({**part, "rule": number, "name": rule["name"], "kind": rule["kind"],
                          "amount": amount})  # fmt: skip
            total += amount
        found[person] = {"parts": parts, "total": _money(total)}
    return found
