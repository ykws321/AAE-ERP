"""Запись в 1С по заданию CRM (S10, D-121): непроведённая «Реализация товаров и услуг» и «Счёт на
оплату покупателю» (T88).

Правила документа:
- образец — последняя проведённая реализация вида «Товары» этого контрагента, иначе последняя
  проведённая реализация вида «Товары» в базе. Из образца берутся организация, склад, тип цен,
  счета расчётов, флаги НДС и КПН;
- контрагент — ссылка из CRM. Клиента нет в 1С (S92, A-027): коннектор ищет контрагента по БИН,
  иначе создаёт его с БИН из CRM. Повтор задания находит его по БИН: дубля нет;
- договор — договор образца, если образец этого контрагента; иначе договор контрагента вида
  «С покупателем» или «Прочее» (в базе компании все договоры «Прочее», проба 04.12). Договора
  нет — коннектор создаёт его по договору образца: организация, валюта, вид;
  название «Без договора»;
- строка товара берёт счета из строки образца с тем же товаром, иначе из первой строки образца.
  Количество и цена — из заказа CRM; сумма = количество × цена; НДС — по ставке строки;
- последняя реализация клиента — прошлого года: ставка и флаги НДС — из последней реализации
  базы (T87). Ставки меняет закон с 1 января: в 2026 году 12 % стали 16 %;
- ответственный — пользователь 1С с именем менеджера заказа (T87): накладные готовят менеджеры,
  З-2 из 1С печатает это имя в графе «Ответственный за поставку». Нет такого — как в образце;
- доверенность, адрес, автор и ручная корректировка образца в документ не идут (T87);
- документ не проводится: проводит бухгалтерия (D-121). Режим «CRM проводит» (A-022, задание
  с post) проводит документ сразу; отказ 1С в проведении — документ остаётся, причина идёт в CRM;
- метка задания в комментарии: повтор задания находит готовый документ и не создаёт второй;
- дата документа не позже даты запрета изменения 1С — отказ closed_period до любой записи (S91);
- счёт на оплату (T88) собирается по тем же правилам и берёт из документа свои поля. Форма печатает
  банк из поля счёта, а не из карточки компании: коннектор ставит основной банковский счёт
  организации, иначе счёт последнего документа. Нет и его — отказ: платить по такому счёту некуда.

Коннектор не ставит свой код внутрь 1С (D-022): запись идёт снаружи, через OData.
"""

import base64
import re
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from printer import ActRefused

SALE = "Document_РеализацияТоваровУслуг"
BILL = "Document_СчетНаОплатуПокупателю"
DOCS = {"sale": SALE, "bill": BILL}  # вид задания CRM → документ 1С
PAPERS = {"sale": "Расходная накладная", "bill": "Счёт на оплату"}  # имя файла формы в заказе
EMPTY = "00000000-0000-0000-0000-000000000000"  # пустая ссылка 1С
GUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
BIN = re.compile(r"^[0-9]{12}$")
PARTY = "Catalog_Контрагенты"
SOLE_TRADER = "ИндивидуальныйПредпринимательАдвокатЧастныйНотариус"  # отметка «ИП» у физлица
CONTRACTS = "Catalog_ДоговорыКонтрагентов"
CURRENCIES = "Catalog_Валюты"
TENGE = "398"  # код тенге в классификаторе валют
# Виды договора, с которыми 1С проводит реализацию. Договор покупателя — первым.
CONTRACT_KINDS = ("СПокупателем", "Прочее")
# Поля договора образца, которые получает новый договор контрагента.
CONTRACT_COPY = ("ВидДоговора", "Организация_Key", "ВалютаВзаиморасчетов_Key",
                 "ВедениеВзаиморасчетов")  # fmt: skip
# Название нового договора: так названы договоры компании вне нагрузочных данных (проба 04.12).
CONTRACT_NAME = "Без договора"
# Поля шапки образца, которые документ не копирует: ключи, номер, проведение, итоги, строки.
SKIP_HEAD = {"Ref_Key", "DataVersion", "Number", "Date", "Posted", "DeletionMark", "Комментарий",
             "СуммаДокумента", "Товары", "Услуги", "УчастникиСовместнойДеятельности",
             "НомераГТД", "ДокументОснование", "ДокументОснование_Type", "Сделка",
             "Сделка_Type", "ДатаПодписанияГЗ", "НомерДокументаГЗ", "ДатаДокументаГЗ",
             "ДоверенностьНомер", "ДоверенностьДата", "ДоверенностьВыдана", "ДоверенностьЛицо",
             "АдресДоставки", "ПереченьДокументации", "ДатаНачалаОтчетногоПериода",
             "ДатаОкончанияОтчетногоПериода", "РучнаяКорректировка", "Автор_Key"}  # fmt: skip
SKIP_LINE = {"Ref_Key", "LineNumber"}
# Поля НДС: их берут из последней реализации базы, если образец клиента — прошлого года.
VAT_HEAD = ("УчитыватьНДС", "СуммаВключаетНДС")
VAT_LINE = ("СтавкаНДС_Key", "НДСВидОперацииРеализации_Key", "СчетУчетаНДСПоРеализации_Key")
# Поля счёта на оплату: все они есть и у реализации (проба 25.12). Прочие поля счёт не примет.
BILL_HEAD = ("Организация_Key", "СтруктурноеПодразделение_Key", "Контрагент_Key", "Склад_Key",
             "ДоговорКонтрагента_Key", "ТипЦен_Key", "ВалютаДокумента_Key", "КурсВзаиморасчетов",
             "КратностьВзаиморасчетов", "Ответственный_Key", "УчитыватьНДС", "СуммаВключаетНДС",
             "УчитыватьАкциз", "СуммаВключаетАкциз", "Date", "Posted", "Комментарий",
             "СуммаДокумента")  # fmt: skip
BILL_LINE = ("LineNumber", "Номенклатура_Key", "ЕдиницаИзмерения_Key", "Коэффициент",
             "Количество", "Цена", "Сумма", "СтавкаНДС_Key", "СуммаНДС", "СтавкаАкциза_Key",
             "СуммаАкциза")  # fmt: skip
COMPANIES = "Catalog_Организации"
BANK_TYPE = "StandardODATA.Catalog_БанковскиеСчета"
USERS = "Catalog_Пользователи"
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


def with_vat_of(sample: dict, latest: dict) -> dict:
    """Образец с НДС последней реализации базы, если сам он — другого года. Чистая функция."""
    lines = latest.get("Товары") or []
    if str(sample.get("Date"))[:4] == str(latest.get("Date"))[:4] or not lines:
        return sample
    same = {row["Номенклатура_Key"]: row for row in lines}
    rows = []
    for row in sample.get("Товары") or []:
        source = same.get(row["Номенклатура_Key"], lines[0])
        rows.append({**row, **{k: source[k] for k in VAT_LINE if k in source}})
    head = {k: latest[k] for k in VAT_HEAD if k in latest}
    return {**sample, **head, "Товары": rows}


# Казахские буквы в 1С набирают русскими: «Әсем» и «Асем» — 1 имя. То же правило держит
# backend/config/text.py (fold); коннектор стоит отдельно и код сервера не берёт.
FOLD = str.maketrans("әғқңөұүһіёi", "агкноуухиеи")


def same_person(one: str, two: str) -> int:
    """Имя человека в CRM и в 1С: «Анна Пак» — это «Пак Анна», «Пак А.» и «Анна».
    Отдаёт число совпавших полных слов; 0 — другой человек."""
    short, long = sorted((re.findall(r"\w+", name.lower().translate(FOLD))
                          for name in (one, two)), key=len)  # fmt: skip
    left, whole = list(long), 0
    for word in sorted(short, key=len, reverse=True):
        match = next((w for w in left if w == word), None) or next(
            (w for w in left if 1 in (len(w), len(word)) and w[0] == word[0]), None)  # fmt: skip
        if match is None:
            return 0
        left.remove(match)
        whole += match == word and len(word) > 1
    return whole


def find_user(onec, name: str, *, log=print) -> str:
    """Ссылка пользователя 1С с именем менеджера или "": подошли двое — CRM не угадывает."""
    from agent import odata_path

    if not name:
        return ""
    try:
        fields = "Ref_Key,Description,DeletionMark,Недействителен"
        data, _ = onec.get_json(odata_path(USERS, {"$format": "json", "$select": fields}))
    except Exception as problem:  # справочника нет в публикации OData: накладная важнее
        log(f"  Пользователи 1С не прочитаны: {problem}")
        return ""
    scores = {row["Ref_Key"]: same_person(name, row.get("Description") or "")
              for row in data.get("value", [])
              if not row.get("DeletionMark") and not row.get("Недействителен")}  # fmt: skip
    best = max(scores.values(), default=0)
    found = [ref for ref, score in scores.items() if best and score == best]
    if len(found) != 1:
        log(f"  Менеджер заказа в 1С: подходит {len(found)}. Ответственный — как в образце.")
        return ""
    return found[0]


def build_sale(task: dict, *, sample: dict, contract: str, units: dict, rates: dict,
               now: datetime, responsible: str = "") -> dict:  # fmt: skip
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
    if responsible:
        head["Ответственный_Key"] = responsible
    # Документ и договор в тенге: курс 1. Курс образца был бы ещё и вчерашним.
    head.update({key: value for key, value in (("КурсВзаиморасчетов", 1),
                                               ("КратностьВзаиморасчетов", "1"))
                 if key in head})  # fmt: skip
    by_product = {row["Номенклатура_Key"]: row for row in sample.get("Товары", [])}
    first = (sample.get("Товары") or [None])[0]
    if first is None:
        raise Refused("no_sample", "В образце реализации нет строк товаров")
    # Сумма заказа — то, на что согласился клиент: НДС внутри неё, как бы ни был введён образец.
    # «НДС сверху» дал бы счёт дороже заказа (D-354).
    taxed = bool(sample.get("УчитыватьНДС", True))
    if "СуммаВключаетНДС" in head:
        head["СуммаВключаетНДС"] = taxed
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
        rate = Decimal(str(rates.get(row.get("СтавкаНДС_Key"), 0))) if taxed else Decimal(0)
        vat = amount * rate / (100 + rate)
        row.update({"LineNumber": str(number), "Номенклатура_Key": product,
                    "ЕдиницаИзмерения_Key": units[product], "Количество": float(quantity),
                    "Коэффициент": 1, "Цена": money(price), "Сумма": money(amount),
                    "СуммаНДС": money(vat), "КлючСвязи": str(number)})  # fmt: skip
        rows.append(row)
        total += amount
    head["Товары"] = rows
    head["СуммаДокумента"] = money(total)
    return head


def bill_of(sale: dict, bank: dict) -> dict:
    """Счёт на оплату из тела реализации и реквизитов оплаты. Чистая функция."""
    head = {key: sale[key] for key in BILL_HEAD if key in sale}
    rows = [{key: row[key] for key in BILL_LINE if key in row} for row in sale["Товары"]]
    return {**head, **bank, "Товары": rows}


def _read_bills(onec, entity: str, query: dict) -> list[dict]:
    """Чтение для счёта. Объекта нет в публикации OData — отказ этому счёту, а не остановка всего
    обмена: накладные и остатки от счетов не зависят."""
    from agent import odata_path

    try:
        data, _ = onec.get_json(odata_path(entity, {"$format": "json", **query}))
    except Exception as problem:  # agent.Stop: agent запущен как __main__, его класс здесь другой
        if getattr(problem, "status", 0) not in (400, 404):
            raise
        text = f"В публикации OData 1С нет объекта {entity}"
        raise Refused("bill_not_published", text) from None
    return data.get("value", [])


def pay_details(onec, organization: str) -> dict:
    """Куда платить по счёту: основной банковский счёт организации, иначе — счёт последнего
    документа. Код назначения платежа — как в последнем счёте."""
    mine = f"Организация_Key eq guid'{guid(organization, 'Организация')}' and DeletionMark eq false"
    last = _read_bills(onec, BILL, {"$top": "1", "$orderby": "Date desc", "$filter": mine})
    last = last[0] if last else {}
    rows = _read_bills(onec, COMPANIES, {"$filter": f"Ref_Key eq guid'{organization}'"})
    account = (rows[0].get("ОсновнойБанковскийСчет_Key") if rows else "") or EMPTY
    if account == EMPTY and last.get("СтруктурнаяЕдиница_Type") == BANK_TYPE:
        account = last.get("СтруктурнаяЕдиница") or EMPTY
    if account == EMPTY:
        text = "В карточке организации 1С нет основного банковского счёта"
        raise Refused("no_bank_account", text)
    return {"СтруктурнаяЕдиница": account, "СтруктурнаяЕдиница_Type": BANK_TYPE,
            "КодНазначенияПлатежа": last.get("КодНазначенияПлатежа") or ""}  # fmt: skip


def tenge_of(onec) -> str:
    """Ссылка 1С на тенге. Образец и договор берём только в тенге: суммы заказа — в тенге, и по
    образцу экспорта накладная на 14 200 ₸ стала бы накладной на 14 200 $ (D-353)."""
    from agent import odata_path

    data, _ = onec.get_json(odata_path(CURRENCIES, {"$format": "json", "$select": "Ref_Key,Code"}))
    for row in data.get("value", []):
        if str(row.get("Code") or "").strip() == TENGE:
            return row["Ref_Key"]
    raise Refused("no_sample", f"В справочнике валют 1С нет тенге: кода {TENGE}")


def _last_sale(onec, where: str, tenge: str) -> dict | None:
    """Последняя проведённая реализация вида «Товары» в тенге с условием where."""
    from agent import odata_path

    data, _ = onec.get_json(odata_path(SALE, {
        "$format": "json", "$top": "1", "$orderby": "Date desc",
        "$filter": f"Posted eq true and DeletionMark eq false and ВидОперации eq 'Товары'"
                   f" and ВалютаДокумента_Key eq guid'{guid(tenge, 'Валюта')}'"
                   f"{where}"}))  # fmt: skip
    return data["value"][0] if data.get("value") else None


def write_document(onec, task: dict, *, now=None, log=print, guard=None) -> dict:
    """Создаёт документ задания в 1С: накладную или счёт на оплату. Отдаёт {"ref", "number"};
    отказ — исключение Refused.

    onec.get_json(path) и onec.post_json(path, body) — как у agent.OneC. guard — COM-доступ
    printer.Printer: дата запрета изменения 1С (S91). Без него запрет проверяет сама 1С."""
    from agent import odata_path  # общий адрес OData; импорт здесь: agent импортирует writer

    moment = now or datetime.now()
    entity = DOCS[task["kind"]]
    client, found = ensure_client(onec, task, log=log)
    # Повтор задания: документ с меткой у этого контрагента за SEEN_DAYS. 1С не применяет
    # substringof к комментарию и отдаёт все строки (проба 04.12), поэтому метку ищем здесь.
    tag = marker(task["id"])
    since = (moment - timedelta(days=SEEN_DAYS)).strftime("%Y-%m-%dT00:00:00")
    recent = f"Контрагент_Key eq guid'{client}' and Date ge datetime'{since}'"
    query = {"$select": "Ref_Key,Number,Posted,DeletionMark,Комментарий", "$filter": recent}
    if entity == BILL:
        found_docs = _read_bills(onec, BILL, query)
    else:
        found_docs = onec.get_json(odata_path(SALE, {"$format": "json", **query}))[0]["value"]
    alive = [row for row in found_docs
             if tag in (row.get("Комментарий") or "") and not row.get("DeletionMark")]  # fmt: skip
    extra = {"client": client} if found else {}
    if alive:
        log(f"  Задание {task['id']}: документ уже есть, № {alive[0]['Number']}")
        done = {"ref": alive[0]["Ref_Key"], "number": alive[0]["Number"], **extra}
        return _posted(onec, task, done, bool(alive[0].get("Posted")), log)

    _open_period(guard, moment, log)  # до записи в 1С; повтор выше находит готовый документ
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

    tenge = tenge_of(onec)
    own, latest = (_last_sale(onec, where, tenge)
                   for where in (f" and Контрагент_Key eq guid'{client}'", ""))  # fmt: skip
    if latest is None:
        raise Refused("no_sample", "В 1С нет проведённой реализации-образца в тенге")
    sample = with_vat_of(own, latest) if own else latest

    contract = ensure_contract(onec, client, sample, task, tenge, log=log)

    rate_keys = sorted({row.get("СтавкаНДС_Key") for row in sample.get("Товары", [])} - {None})
    rates = {}
    if rate_keys:
        cond = " or ".join(f"Ref_Key eq guid'{guid(key, 'Ставка НДС')}'" for key in rate_keys)
        data, _ = onec.get_json(odata_path("Catalog_СтавкиНДС", {
            "$format": "json", "$select": "Ref_Key,Ставка", "$filter": cond}))  # fmt: skip
        rates = {row["Ref_Key"]: row.get("Ставка") or 0 for row in data.get("value", [])}

    body = build_sale({**task, "client": client}, sample=sample, contract=contract, units=units,
                      rates=rates, now=moment,
                      responsible=find_user(onec, task.get("manager", ""), log=log))  # fmt: skip
    if entity == BILL:
        body = bill_of(body, pay_details(onec, body.get("Организация_Key", "")))
    created = onec.post_json(odata_path(entity, {"$format": "json"}), body)
    log(f"  Задание {task['id']}: создан документ № {created.get('Number', '')}")
    done = {"ref": created["Ref_Key"], "number": created.get("Number", ""), **extra}
    return _posted(onec, task, done, False, log)


def _open_period(guard, moment: datetime, log) -> None:
    """Закрытый период 1С (S91, A-034): документ на дату не позже даты запрета не создаётся."""
    if guard is None:
        return
    try:
        until = guard.closed_until()
    except Exception as problem:  # сбой COM: проверку делает сама 1С при записи
        log(f"  Дата запрета 1С не прочитана: {type(problem).__name__}")
        return
    if until is not None and moment.date() <= until:
        raise Refused("closed_period", f"Период по {until:%d.%m.%Y} закрыт в 1С")


def ensure_client(onec, task: dict, *, log=print) -> tuple[str, bool]:
    """Контрагент задания и признак «найден по БИН»: CRM запомнит ссылку (S92, A-027).

    Ссылка из CRM — контрагент должен быть живым. Ссылки нет — поиск по БИН, иначе новый
    контрагент. 1С применяет условие по БИН (проба 04.12); совпадение проверяем и здесь."""
    from agent import odata_path

    if task.get("client"):
        client = guid(task["client"], "Контрагент")
        data, _ = onec.get_json(odata_path(PARTY, {
            "$format": "json", "$select": "Ref_Key,DeletionMark",
            "$filter": f"Ref_Key eq guid'{client}'"}))  # fmt: skip
        rows = data.get("value", [])
        if not rows or rows[0].get("DeletionMark"):
            raise Refused("client_not_in_onec", "Контрагента заказа нет в 1С")
        return client, False
    new = task.get("client_new") or {}
    code = str(new.get("bin") or "")
    if not BIN.match(code):
        raise Refused("client_not_in_onec", "Клиента нет в 1С, и у него нет БИН")
    data, _ = onec.get_json(odata_path(PARTY, {
        "$format": "json", "$select": "Ref_Key,DeletionMark,IsFolder,ИдентификационныйКодЛичности",
        "$filter": f"ИдентификационныйКодЛичности eq '{code}'"}))  # fmt: skip
    same = sorted(row["Ref_Key"] for row in data.get("value", [])
                  if row.get("ИдентификационныйКодЛичности") == code
                  and not row.get("DeletionMark") and not row.get("IsFolder"))  # fmt: skip
    if same:
        log(f"  Задание {task['id']}: контрагент найден по БИН")
        return same[0], True
    name = " ".join(str(new.get("name") or "").split()) or code
    # 5-я цифра: у БИН — вид юрлица, 4–6; у ИИН — десятки дня рождения, 0–3 (D-331).
    sole = code[4] in "0123"
    body = {
        "Description": name[:100], "НаименованиеПолное": name[:1000],
        "ИдентификационныйКодЛичности": code, "ЮрФизЛицо": "ФизЛицо" if sole else "ЮрЛицо",
        "Комментарий": f"Создан CRM {marker(task['id'])}"}  # fmt: skip
    if sole and name.upper().startswith("ИП "):
        body[SOLE_TRADER] = True
    created = onec.post_json(odata_path(PARTY, {"$format": "json"}), body)
    log(f"  Задание {task['id']}: создан контрагент «{name[:100]}»")
    return created["Ref_Key"], True


def ensure_contract(onec, client: str, sample: dict, task: dict, tenge: str, *, log=print) -> str:
    """Договор документа в тенге: договор образца этого контрагента, иначе живой договор
    контрагента вида из CONTRACT_KINDS, иначе новый договор по договору образца.

    Курс образца не 1 — его договор в валюте: такой документу не подходит (D-353)."""
    from agent import odata_path

    plain = Decimal(str(sample.get("КурсВзаиморасчетов") or 1)) == 1
    if plain and sample.get("Контрагент_Key") == client and sample.get("ДоговорКонтрагента_Key"):
        return sample["ДоговорКонтрагента_Key"]
    data, _ = onec.get_json(odata_path(CONTRACTS, {
        "$format": "json",
        "$select": "Ref_Key,ВидДоговора,DeletionMark,IsFolder,ВалютаВзаиморасчетов_Key",
        "$filter": f"Owner_Key eq guid'{client}' and DeletionMark eq false"}))  # fmt: skip
    usable = [row for row in data.get("value", [])
              if row.get("ВидДоговора") in CONTRACT_KINDS and not row.get("DeletionMark")
              and not row.get("IsFolder")
              and (row.get("ВалютаВзаиморасчетов_Key") or EMPTY) in (tenge, EMPTY)]  # fmt: skip
    if usable:
        usable.sort(key=lambda row: (CONTRACT_KINDS.index(row["ВидДоговора"]), row["Ref_Key"]))
        return usable[0]["Ref_Key"]
    base_ref = sample.get("ДоговорКонтрагента_Key") or ""
    rows = []
    if GUID.match(base_ref):
        data, _ = onec.get_json(odata_path(CONTRACTS, {
            "$format": "json", "$filter": f"Ref_Key eq guid'{base_ref}'"}))  # fmt: skip
        rows = data.get("value", [])
    if not rows:
        raise Refused("no_contract", "У контрагента в 1С нет договора, образца договора нет")
    body = {key: rows[0][key] for key in CONTRACT_COPY if key in rows[0]}
    if "ВалютаВзаиморасчетов_Key" in body:
        body["ВалютаВзаиморасчетов_Key"] = tenge
    body.update({"Owner_Key": client, "Description": CONTRACT_NAME,
                 "Комментарий": f"Создан CRM {marker(task['id'])}"})  # fmt: skip
    created = onec.post_json(odata_path(CONTRACTS, {"$format": "json"}), body)
    log(f"  Задание {task['id']}: создан договор «{body.get('Description', '')}»")
    return created["Ref_Key"]


def _posted(onec, task: dict, done: dict, posted: bool, log) -> dict:
    """Режим «CRM проводит» (A-022): проводит накладную. Отказ — документ без проведения."""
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


def run_writes(onec, crm, *, log=print, printer=None) -> int:
    """Берёт задания CRM, пишет их в 1С и шлёт итог. Отдаёт число заданий.

    Задание print (S90): печатная форма созданного документа в заказ. printer — printer.Printer;
    нет печати на этом ПК — задание ждёт другой запуск, CRM просит его сутки. Создали документ —
    берём задания ещё раз: его форму печатаем сразу, а не через 5 минут (T88)."""
    tasks = crm.get("tasks").get("tasks", [])
    if _run(tasks, onec, crm, log=log, printer=printer) and printer is not None:
        more = crm.get("tasks").get("tasks", [])
        _run(more, onec, crm, log=log, printer=printer)
        tasks = tasks + more
    return len(tasks)


def _run(tasks: list[dict], onec, crm, *, log, printer) -> int:
    """Выполняет задания по порядку. Отдаёт число созданных документов."""
    made = 0
    for task in tasks:
        if task.get("kind") == "print":
            _print(crm, task, printer, log)
            continue
        if task.get("kind") == "act":
            _act(crm, task, printer, log)
            continue
        if task.get("kind") == "look":
            try:
                crm.post(f"tasks/{int(task['id'])}/look", look_sale(onec, task, log=log))
            except Refused as problem:
                log(f"  Задание {task['id']}: накладная не прочитана — {problem.text}")
            continue
        if task.get("kind") not in DOCS:
            continue
        try:
            result = write_document(onec, task, log=log, guard=printer)
        except Refused as problem:
            log(f"  Задание {task['id']}: отказ — {problem.text}")
            crm.post(f"tasks/{int(task['id'])}", {"error": problem.code, "text": problem.text})
            continue
        crm.post(f"tasks/{int(task['id'])}", result)
        made += 1
    return made


def look_sale(onec, task: dict, *, log=print) -> dict:
    """Накладная, которую бухгалтерия исправляет или удаляет (T82, D-319): что в ней сейчас.

    Количество — в базовой единице, как в CRM. Строка услуги тоже идёт в состав: накладная с
    услугой — уже не та, что заказ."""
    from agent import odata_path

    data, _ = onec.get_json(odata_path(SALE, {
        "$format": "json", "$select": "Ref_Key,DeletionMark,Товары,Услуги",
        "$filter": f"Ref_Key eq guid'{guid(task['ref'], 'Документ')}'"}))  # fmt: skip
    doc = next(iter(data.get("value", [])), None)
    if doc is None or doc.get("DeletionMark"):
        log(f"  Задание {task['id']}: накладная в 1С удалена")
        return {"gone": True}
    lines = []
    for row in [*(doc.get("Товары") or []), *(doc.get("Услуги") or [])]:
        rate = Decimal(str(row.get("Коэффициент") or 1))
        quantity, price = (Decimal(str(row.get(name) or 0)) for name in ("Количество", "Цена"))
        price = (price / rate).quantize(CENT, rounding=ROUND_HALF_UP)
        lines.append({"product": row.get("Номенклатура_Key") or "",
                      "quantity": str(quantity * rate), "price": str(price)})  # fmt: skip
    return {"gone": False, "lines": lines}


def paper_name(title: str, number: str) -> str:
    """Имя файла формы. Номер — как на самой бумаге: «4772», а не «00000004772»."""
    clean = re.sub(r"[^0-9A-Za-zА-Яа-я-]", "", number)
    short = re.sub(r"^0+(?=[0-9])", "", clean)
    return f"{title} {short}.pdf"


def _act(crm, task: dict, printer, log) -> None:
    """Акт сверки (A-031): 1С заполняет и печатает акт, PDF уходит в карточку клиента.

    Нет печати на этом ПК или сбой 1С — задание ждёт: CRM выдаст его снова через 15 минут.
    Отказ по существу (клиента нет в 1С) — ответ с кодом, менеджер видит причину."""
    act_id = int(task["id"])
    if printer is None:
        log(f"  Акт {act_id}: печати на этом ПК нет (ONEC_COM), акт позже")
        return
    try:
        start, end = date.fromisoformat(task["start"]), date.fromisoformat(task["end"])
        number, data = printer.act(task["client"], start, end, f"[crm-act-{act_id}]",
                                   today=date.today())  # fmt: skip
    except ActRefused as problem:
        log(f"  Акт {act_id}: отказ — {problem.text}")
        crm.post(f"acts/{act_id}", {"error": problem.code, "text": problem.text})
        return
    except Exception as problem:  # сбой 1С: следующий запуск повторит
        log(f"  Акт {act_id}: 1С не сформировала акт — {problem}")
        return
    name = paper_name("Акт сверки", number)
    crm.post(f"acts/{act_id}", {"number": number, "name": name,
                                "data": base64.b64encode(data).decode("ascii")})  # fmt: skip
    log(f"  Акт {act_id}: готов, № {number}")


def _print(crm, task: dict, printer, log) -> None:
    """Печать 1 документа в заказ. Сбой печати не останавливает остальные задания."""
    doc = task.get("doc", "sale")
    if printer is None:
        log(f"  Задание {task['id']}: печати на этом ПК нет (ONEC_COM), форма позже")
        return
    try:
        data = printer.pdf(task["ref"], doc)
    except Exception as problem:  # сбой 1С при печати: следующий запуск повторит
        log(f"  Задание {task['id']}: 1С не напечатала форму — {problem}")
        return
    name = paper_name(PAPERS[doc], str(task.get("number", "")))
    crm.post(f"tasks/{int(task['id'])}/file",
             {"name": name, "data": base64.b64encode(data).decode("ascii")})  # fmt: skip
    log(f"  Задание {task['id']}: форма в заказе")
