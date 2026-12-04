"""Запись в 1С по заданию CRM (S10, D-121): непроведённая «Реализация товаров и услуг».

Правила документа:
- образец — последняя проведённая реализация вида «Товары» этого контрагента, иначе последняя
  проведённая реализация вида «Товары» в базе. Из образца берутся организация, склад, тип цен,
  счета расчётов, флаги НДС и КПН;
- договор — договор образца, если образец этого контрагента; иначе договор контрагента вида
  «С покупателем». Договора нет — 1С не получает документ, CRM видит причину;
- строка товара берёт счета из строки образца с тем же товаром, иначе из первой строки образца.
  Количество и цена — из заказа CRM; сумма = количество × цена; НДС — по ставке строки;
- документ не проводится: проводит бухгалтерия (D-121). Режим «CRM проводит» (A-022, задание
  с post) проводит документ сразу; отказ 1С в проведении — документ остаётся, причина идёт в CRM;
- метка задания в комментарии: повтор задания находит готовый документ и не создаёт второй.

Коннектор не ставит свой код внутрь 1С (D-022): запись идёт снаружи, через OData.
"""

import re
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

SALE = "Document_РеализацияТоваровУслуг"
GUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
# Поля шапки образца, которые документ не копирует: ключи, номер, проведение, итоги, строки.
SKIP_HEAD = {"Ref_Key", "DataVersion", "Number", "Date", "Posted", "DeletionMark", "Комментарий",
             "СуммаДокумента", "Товары", "Услуги", "УчастникиСовместнойДеятельности",
             "НомераГТД", "ДокументОснование", "ДокументОснование_Type", "Сделка",
             "Сделка_Type", "ДатаПодписанияГЗ"}  # fmt: skip
SKIP_LINE = {"Ref_Key", "LineNumber"}
CENT = Decimal("0.01")
# Повтор задания ищет свой документ за столько дней: задание старше не выдаётся (RETAKE в CRM).
SEEN_DAYS = 30


class Refused(Exception):
    """1С не получит документ. code — код для CRM, text — причина для человека."""

    def __init__(self, code: str, text: str):
        super().__init__(text)
        self.code, self.text = code, text


def marker(task_id: int) -> str:
    return f"[crm-task-{int(task_id)}]"


def guid(value: str, what: str) -> str:
    if not GUID.match(str(value)):
        raise Refused("onec_refused", f"{what}: ключ не похож на GUID")
    return value


def money(value: Decimal) -> float:
    return float(value.quantize(CENT, rounding=ROUND_HALF_UP))


def build_sale(task: dict, *, sample: dict, contract: str, units: dict, rates: dict,
               now: datetime) -> dict:  # fmt: skip
    """Тело документа для OData. Чистая функция: 1С здесь не читается.

    units — товар → единица измерения; rates — ставка НДС строки → процент."""
    client = task["client"]
    head = {k: v for k, v in sample.items() if k not in SKIP_HEAD and "@" not in k}
    head["Контрагент_Key"] = client
    head["Грузополучатель_Key"] = client
    head["ДоговорКонтрагента_Key"] = contract
    head["Date"] = now.strftime("%Y-%m-%dT%H:%M:%S")
    head["Posted"] = False
    head["Комментарий"] = f"{task.get('comment', '')} {marker(task['id'])}".strip()
    by_product = {row["Номенклатура_Key"]: row for row in sample.get("Товары", [])}
    first = (sample.get("Товары") or [None])[0]
    if first is None:
        raise Refused("no_sample", "В образце реализации нет строк товаров")
    with_vat = bool(sample.get("СуммаВключаетНДС"))
    rows, total = [], Decimal(0)
    for number, line in enumerate(task["lines"], start=1):
        product = line["product"]
        base = by_product.get(product, first)
        row = {k: v for k, v in base.items() if k not in SKIP_LINE and "@" not in k}
        old = base["Номенклатура_Key"]
        for k, v in list(row.items()):  # субконто «товар» образца → товар этой строки
            if v == old:
                row[k] = product
        quantity, price = Decimal(line["quantity"]), Decimal(line["price"])
        amount = (quantity * price).quantize(CENT, rounding=ROUND_HALF_UP)
        rate = Decimal(str(rates.get(row.get("СтавкаНДС_Key"), 0)))
        vat = amount * rate / (100 + rate) if with_vat else amount * rate / 100
        row.update({"LineNumber": str(number), "Номенклатура_Key": product,
                    "ЕдиницаИзмерения_Key": units[product], "Количество": float(quantity),
                    "Коэффициент": 1, "Цена": money(price), "Сумма": money(amount),
                    "СуммаНДС": money(vat), "КлючСвязи": str(number)})  # fmt: skip
        rows.append(row)
        total += amount if with_vat else amount + vat.quantize(CENT, rounding=ROUND_HALF_UP)
    head["Товары"] = rows
    head["СуммаДокумента"] = money(total)
    return head


def write_sale(onec, task: dict, *, now=None, log=print) -> dict:
    """Создаёт документ задания в 1С. Отдаёт {"ref", "number"}; отказ — исключение Refused.

    onec.get_json(path) и onec.post_json(path, body) — как у agent.OneC."""
    from agent import odata_path  # общий адрес OData; импорт здесь: agent импортирует writer

    # Повтор задания: документ с меткой у этого контрагента за SEEN_DAYS. 1С не применяет
    # substringof к комментарию и отдаёт все строки (проба 04.12), поэтому метку ищем здесь.
    client = guid(task["client"], "Контрагент")
    tag, moment = marker(task["id"]), now or datetime.now()
    since = (moment - timedelta(days=SEEN_DAYS)).strftime("%Y-%m-%dT00:00:00")
    found, _ = onec.get_json(odata_path(SALE, {
        "$format": "json", "$select": "Ref_Key,Number,Posted,DeletionMark,Комментарий",
        "$filter": f"Контрагент_Key eq guid'{client}' and Date ge datetime'{since}'"}))  # fmt: skip
    alive = [row for row in found.get("value", [])
             if tag in (row.get("Комментарий") or "") and not row.get("DeletionMark")]  # fmt: skip
    if alive:
        log(f"  Задание {task['id']}: документ уже есть, № {alive[0]['Number']}")
        done = {"ref": alive[0]["Ref_Key"], "number": alive[0]["Number"]}
        return _posted(onec, task, done, bool(alive[0].get("Posted")), log)

    data, _ = onec.get_json(odata_path("Catalog_Контрагенты", {
        "$format": "json", "$select": "Ref_Key,DeletionMark",
        "$filter": f"Ref_Key eq guid'{client}'"}))  # fmt: skip
    rows = data.get("value", [])
    if not rows or rows[0].get("DeletionMark"):
        raise Refused("client_not_in_onec", "Контрагента заказа нет в 1С")

    products = sorted({guid(line["product"], "Товар") for line in task["lines"]})
    keys = " or ".join(f"Ref_Key eq guid'{key}'" for key in products)
    data, _ = onec.get_json(odata_path("Catalog_Номенклатура", {
        "$format": "json", "$select": "Ref_Key,DeletionMark,БазоваяЕдиницаИзмерения_Key",
        "$filter": keys}))  # fmt: skip
    units = {row["Ref_Key"]: row["БазоваяЕдиницаИзмерения_Key"] for row in data.get("value", [])
             if not row.get("DeletionMark")}  # fmt: skip
    missing = [key for key in products if key not in units]
    if missing:
        raise Refused("product_not_in_onec", f"Товаров заказа нет в 1С: {len(missing)}")

    sample = None
    for where in (f" and Контрагент_Key eq guid'{client}'", ""):
        data, _ = onec.get_json(odata_path(SALE, {
            "$format": "json", "$top": "1", "$orderby": "Date desc",
            "$filter": f"Posted eq true and DeletionMark eq false and ВидОперации eq 'Товары'"
                       f"{where}"}))  # fmt: skip
        if data.get("value"):
            sample = data["value"][0]
            break
    if sample is None:
        raise Refused("no_sample", "В 1С нет проведённой реализации-образца")

    if sample.get("Контрагент_Key") == client and sample.get("ДоговорКонтрагента_Key"):
        contract = sample["ДоговорКонтрагента_Key"]
    else:
        data, _ = onec.get_json(odata_path("Catalog_ДоговорыКонтрагентов", {
            "$format": "json", "$top": "1", "$select": "Ref_Key",
            "$filter": f"Owner_Key eq guid'{client}' and DeletionMark eq false"
                       " and ВидДоговора eq 'СПокупателем'"}))  # fmt: skip
        if not data.get("value"):
            raise Refused("no_contract", "У контрагента в 1С нет договора с покупателем")
        contract = data["value"][0]["Ref_Key"]

    rate_keys = sorted({row.get("СтавкаНДС_Key") for row in sample.get("Товары", [])} - {None})
    rates = {}
    if rate_keys:
        cond = " or ".join(f"Ref_Key eq guid'{guid(key, 'Ставка НДС')}'" for key in rate_keys)
        data, _ = onec.get_json(odata_path("Catalog_СтавкиНДС", {
            "$format": "json", "$select": "Ref_Key,Ставка", "$filter": cond}))  # fmt: skip
        rates = {row["Ref_Key"]: row.get("Ставка") or 0 for row in data.get("value", [])}

    body = build_sale(task, sample=sample, contract=contract, units=units, rates=rates,
                      now=moment)  # fmt: skip
    created = onec.post_json(odata_path(SALE, {"$format": "json"}), body)
    log(f"  Задание {task['id']}: создан документ № {created.get('Number', '')}")
    done = {"ref": created["Ref_Key"], "number": created.get("Number", "")}
    return _posted(onec, task, done, False, log)


def _posted(onec, task: dict, done: dict, posted: bool, log) -> dict:
    """Режим «CRM проводит» (A-022): проводит документ. Отказ — документ без проведения."""
    from agent import odata_path

    if not task.get("post") or posted:
        return {**done, "posted": posted}
    path = odata_path(f"{SALE}(guid'{guid(done['ref'], 'Документ')}')/Post()",
                      {"PostingModeOperational": "false"}, safe="/()'")  # fmt: skip
    try:
        onec.post_json(path, {})
    except Refused as problem:
        log(f"  Задание {task['id']}: 1С не провела документ — {problem.text}")
        return {**done, "posted": False, "text": problem.text}
    return {**done, "posted": True}


def run_writes(onec, crm, *, log=print) -> int:
    """Берёт задания CRM, пишет их в 1С и шлёт итог. Отдаёт число заданий."""
    tasks = crm.get("tasks").get("tasks", [])
    for task in tasks:
        if task.get("kind") != "sale":
            continue
        try:
            result = write_sale(onec, task, log=log)
        except Refused as problem:
            log(f"  Задание {task['id']}: отказ — {problem.text}")
            crm.post(f"tasks/{int(task['id'])}", {"error": problem.code, "text": problem.text})
            continue
        crm.post(f"tasks/{int(task['id'])}", result)
    return len(tasks)
