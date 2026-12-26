"""Коннектор 1С → CRM. Читает 1С через OData и передаёт записи в CRM.

Правила нагрузки на 1С (решение D-022):
- страница не больше 500 записей, пауза между страницами;
- ответ 1С медленнее 5 секунд останавливает чтение;
- первое полное чтение идёт вне рабочего времени;
- коннектор читает 1С; пишет только накладные по заданиям CRM (S10, writer.py) и печатает
  их форму в заказ (S90, printer.py).

Запуск:  python agent.py                  читает 1С и шлёт записи в CRM
         python agent.py --changes        только изменения справочников и срез цен (T15)
         python agent.py --dump ПАПКА     читает 1С и пишет страницы в папку
         python agent.py --replay ПАПКА   шлёт в CRM страницы из папки
Настройки берутся из окружения: ONEC_ODATA_URL, ONEC_USER, ONEC_PASSWORD, CRM_URL, CRM_TOKEN;
ONEC_COM — база для печати форм через COM (S90, printer.py), без неё форм нет.
CRM_CA — файл корня сертификата CRM, когда CRM в сети офиса по HTTPS со своим центром Caddy (D-185).
Пароль и ключ не пишутся в журнал и в файлы.
"""

import argparse
import base64
import http.client
import json
import os
import re
import ssl
import sys
import time
import urllib.parse
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

import printer
import writer

PAGE = 500
PAUSE_SECONDS = 0.3
SLOW_SECONDS = 5.0
EMPTY_REF = "00000000-0000-0000-0000-000000000000"
# Сущность в CRM, путь OData, поля ключа, поля чтения, поле даты. Пустой список полей = все поля.
# Поле даты (S58): документы и регистр продаж растут каждый день. Обычное чтение берёт записи за
# WINDOW_DAYS до сегодня. Первое чтение такой сущности — полное и идёт вне рабочего времени.
DOC_FIELDS = ["Ref_Key", "DataVersion", "Number", "Date", "Posted", "DeletionMark",
              "Контрагент_Key", "Склад_Key", "Ответственный_Key", "ВидОперации", "СуммаДокумента",
              "СуммаВключаетНДС",
              # Закупка у поставщика бывает в рублях и долларах: CRM считает в тенге (D-353).
              "ВалютаДокумента_Key", "КурсВзаиморасчетов", "КратностьВзаиморасчетов"]  # fmt: skip
PAY_FIELDS = ["Ref_Key", "DataVersion", "Number", "Date", "Posted", "DeletionMark", "ВидОперации",
              "ВалютаДокумента_Key", "СуммаДокумента", "РасшифровкаПлатежа"]  # fmt: skip
ENTITIES = [
    ("Catalog_КлассификаторЕдиницИзмерения", "Catalog_КлассификаторЕдиницИзмерения",
     ["Ref_Key"], ["Ref_Key", "Code", "Description", "DeletionMark"], None),
    ("Catalog_Валюты", "Catalog_Валюты", ["Ref_Key"], ["Ref_Key", "Code", "Description"], None),
    ("Catalog_ТипыЦенНоменклатуры", "Catalog_ТипыЦенНоменклатуры", ["Ref_Key"],
     ["Ref_Key", "DeletionMark", "Code", "Description", "ВалютаЦены_Key", "ЦенаВключаетНДС"],
     None),
    ("Catalog_Номенклатура", "Catalog_Номенклатура", ["Ref_Key"],
     ["Ref_Key", "DataVersion", "DeletionMark", "Parent_Key", "IsFolder", "Code", "Description",
      "Артикул", "БазоваяЕдиницаИзмерения_Key", "НаименованиеПолное", "Услуга", "ВесНетто"], None),
    ("InformationRegister_ЦеныНоменклатуры",
     "InformationRegister_ЦеныНоменклатуры_RecordType/SliceLast()",
     ["Организация_Key", "Номенклатура_Key", "ТипЦен_Key"],
     ["Period", "Active", "Организация_Key", "Номенклатура_Key", "ТипЦен_Key", "Валюта_Key",
      "Цена"], None),
    # Продажи, возвраты и закупки (S58, D-103): выручка, себестоимость и цена закупки из 1С.
    ("Catalog_Контрагенты", "Catalog_Контрагенты", ["Ref_Key"],
     ["Ref_Key", "DataVersion", "DeletionMark", "IsFolder", "Code", "Description",
      "ИдентификационныйКодЛичности"], None),
    ("Document_РеализацияТоваровУслуг", "Document_РеализацияТоваровУслуг", ["Ref_Key"],
     DOC_FIELDS, "Date"),
    ("AccumulationRegister_РеализацияТМЗ", "AccumulationRegister_РеализацияТМЗ_RecordType",
     ["Recorder", "LineNumber"],
     ["Recorder", "Recorder_Type", "Period", "LineNumber", "Active", "Номенклатура_Key",
      "Склад_Key", "Сумма", "НДС", "Стоимость", "Количество"], "Period"),
    # Возврат называет свою реализацию (Сделка): он уменьшает долг по ней (T78).
    ("Document_ВозвратТоваровОтПокупателя", "Document_ВозвратТоваровОтПокупателя", ["Ref_Key"],
     [*DOC_FIELDS, "Сделка", "Сделка_Type", "ДокументОснование", "ДокументОснование_Type",
      "Товары"], "Date"),
    ("Document_ПоступлениеТоваровУслуг", "Document_ПоступлениеТоваровУслуг", ["Ref_Key"],
     [*DOC_FIELDS, "Товары"], "Date"),
    # Оплаты покупателей (T10, D-167): банк, касса и платёжная карта. Строка расшифровки
    # называет реализацию (Сделка), которую закрывает оплата.
    ("Document_ПлатежноеПоручениеВходящее", "Document_ПлатежноеПоручениеВходящее", ["Ref_Key"],
     [*PAY_FIELDS, "Контрагент_Key", "НазначениеПлатежа"], "Date"),
    ("Document_ПриходныйКассовыйОрдер", "Document_ПриходныйКассовыйОрдер", ["Ref_Key"],
     [*PAY_FIELDS, "Контрагент", "Контрагент_Type", "Основание"], "Date"),
    ("Document_ОплатаОтПокупателяПлатежнойКартой", "Document_ОплатаОтПокупателяПлатежнойКартой",
     ["Ref_Key"], [*PAY_FIELDS, "Контрагент_Key"], "Date"),
]  # fmt: skip
WINDOW_DAYS = 62
# Документы днём (D-318): оплата, проводка и возврат видны в CRM через 5 минут, а не ночью.
# В тестовой базе за 10 дней около 150 реализаций: 1 страница на сущность.
DAY_WINDOW = 10
# Полное чтение документов повторяется раз в 7 дней вне рабочего времени: правка старого
# документа в 1С (перепроведение прошлого месяца) не теряется за окном.
FULL_EVERY_DAYS = 7
# Рабочее время офиса: день недели (0 = понедельник) -> начало и конец в минутах.
WORK_HOURS = {day: (8 * 60 + 30, 17 * 60 + 30) for day in range(5)} | {5: (9 * 60, 13 * 60)}


# Изменения (T15, D-108): справочник с DataVersion читается в 2 шага — ключи с версиями, потом
# только изменённые записи по BATCH ключей. Срез цен — целиком: 2 лёгкие страницы.
# Изменённых записей больше CHANGE_LIMIT — дешевле прочитать справочник страницами целиком.
CHANGE_ENTITIES = ("Catalog_Номенклатура", "Catalog_Контрагенты")
CHANGE_PRICES = "InformationRegister_ЦеныНоменклатуры"
BATCH = 20
CHANGE_LIMIT = 100
# Остатки товаров (S03, D-112): регистр бухгалтерии «Типовой», счета товаров и материалов.
# Субконто 1 — номенклатура, субконто 2 — склад. Склады и остатки читаются целиком каждый
# прогон, и в режиме изменений тоже: остаток меняется за день. Остатки — 1 запрос (тестовая
# база: 3 007 строк за 0,6 с). Строка пропала из среза — остаток стал нулём.
WAREHOUSES = ("Catalog_Склады", "Catalog_Склады", ["Ref_Key"],
              ["Ref_Key", "DeletionMark", "Code", "Description"], None)  # fmt: skip
STOCK = "AccountingRegister_Типовой_Остатки"
STOCK_ACCOUNTS = ("1310", "1320", "1330")
# Долг покупателей (T71, D-316): тот же срез по счетам расчётов, что у акта сверки, субконто 1 —
# контрагент. Аванс (3510) стоит в 1С с минусом и уменьшает долг. Тестовая база: 1 833 строки
# за 0,3 с. Строка пропала из среза — клиент в расчёте.
DEBTS = "AccountingRegister_Типовой_Долги"
DEBT_ACCOUNTS = printer.ACT_ACCOUNTS
GUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


class Stop(Exception):
    """Коннектор остановил работу. Текст — причина для человека, status — код ответа HTTP."""

    def __init__(self, text: str = "", *, status: int = 0):
        super().__init__(text)
        self.status = status


def in_work_hours(now: datetime) -> bool:
    span = WORK_HOURS.get(now.weekday())
    return span is not None and span[0] <= now.hour * 60 + now.minute < span[1]


def odata_path(path: str, query: dict, safe: str = "/()") -> str:
    """Адрес OData только из знаков ASCII: русские имена идут в виде %D0%…, пробел — %20."""
    tail = urllib.parse.urlencode(query, safe="$,", quote_via=urllib.parse.quote)
    return urllib.parse.quote(path, safe=safe) + "?" + tail


def balance_path(accounts: list[str]) -> str:
    """Адрес среза остатков по счетам. Ключ счёта — GUID; кавычка в условии удвоена."""
    for key in accounts:
        if not GUID.match(key):
            raise Stop(f"Ключ счёта 1С не похож на GUID: {key[:40]}")
    condition = " or ".join(f"Account_Key eq guid''{key}''" for key in accounts)
    path = f"AccountingRegister_Типовой/Balance(AccountCondition='{condition}')"
    return odata_path(path, {"$format": "json"}, safe="/()'=")


def stock_records(rows: list[dict]) -> list[dict]:
    """Строки среза → записи «товар|склад|счёт». Строки с тем же ключом (партии) складываются."""
    out: dict[str, dict] = {}
    for item in rows:
        if not str(item.get("ExtDimension1_Type", "")).endswith("Catalog_Номенклатура"):
            continue
        store = item.get("ExtDimension2", "")
        if not str(item.get("ExtDimension2_Type", "")).endswith("Catalog_Склады"):
            store = ""
        key = f"{item['ExtDimension1']}|{store}|{item['Account_Key']}"
        record = out.setdefault(key, {"Account_Key": item["Account_Key"],
                                      "Номенклатура_Key": item["ExtDimension1"], "Склад_Key": store,
                                      "Количество": 0, "Сумма": 0})  # fmt: skip
        record["Количество"] = round(record["Количество"] + (item.get("КоличествоBalance") or 0), 3)
        record["Сумма"] = round(record["Сумма"] + (item.get("СуммаBalance") or 0), 2)
    return [{"key": key, "data": data} for key, data in out.items()]


def debt_records(rows: list[dict]) -> list[dict]:
    """Строки среза → записи «контрагент — сальдо». Договоры и счета контрагента складываются."""
    out: dict[str, dict] = {}
    for item in rows:
        if not str(item.get("ExtDimension1_Type", "")).endswith("Catalog_Контрагенты"):
            continue
        key = item["ExtDimension1"]
        record = out.setdefault(key, {"Контрагент_Key": key, "Сумма": 0})
        record["Сумма"] = round(record["Сумма"] + (item.get("СуммаBalance") or 0), 2)
    return [{"key": key, "data": data} for key, data in out.items()]


def read_balance(get_json, sink, entity, codes, records_of, what, *, log=print) -> list[str]:
    """Срез регистра «Типовой» по счетам codes целиком. Отдаёт сущности, прочитанные целиком.

    В плане счетов нет этих счетов — срез не читается, журнал называет причину."""
    where = " or ".join(f"Code eq '{code}'" for code in codes)
    data, _ = get_json(
        odata_path(
            "ChartOfAccounts_Типовой",
            {"$format": "json", "$select": "Ref_Key,Code", "$filter": where},
        )
    )
    accounts = sorted(row["Ref_Key"] for row in data.get("value", []))
    if not accounts:
        log(f"  {what}: в плане счетов 1С нет счетов {', '.join(codes)}. {what} не прочитаны.")
        return []
    data, seconds = get_json(balance_path(accounts))
    if seconds > SLOW_SECONDS:
        raise Stop(
            f"1С ответила за {seconds:.1f} с. Предел {SLOW_SECONDS:.0f} с. Чтение остановлено."
        )
    records = records_of(data.get("value", []))
    log(f"  {entity}: записи {len(records)}, {seconds:.2f} с")
    for start in range(0, len(records), PAGE):
        sink(entity, records[start : start + PAGE], "")
    return [entity]


def read_stock(get_json, sink, *, sleep=None, log=print) -> list[str]:
    """Склады, остатки товаров и долги покупателей целиком: они меняются за день."""
    sleep = sleep or time.sleep
    entity, path, key_fields, fields, _ = WAREHOUSES
    for records in read_entity(get_json, path, key_fields, fields, sleep=sleep, log=log):
        sink(entity, records, "")
    done = [entity]
    sleep(PAUSE_SECONDS)
    done += read_balance(get_json, sink, STOCK, STOCK_ACCOUNTS, stock_records, "Остатки", log=log)
    sleep(PAUSE_SECONDS)
    done += read_balance(get_json, sink, DEBTS, DEBT_ACCOUNTS, debt_records, "Долги", log=log)
    return done


def page_path(path: str, fields: list[str], order: list[str], skip: int, where: str = "") -> str:
    """Адрес 1 страницы OData. Порядок по ключу делает страницы устойчивыми."""
    query = {"$format": "json", "$top": str(PAGE), "$skip": str(skip), "$orderby": ",".join(order)}
    if fields:
        query["$select"] = ",".join(fields)
    if where:
        query["$filter"] = where
    return odata_path(path, query)


def window_filter(field: str, since: date) -> str:
    """Условие окна: записи с даты since. Время 1С — без пояса, как в базе."""
    return f"{field} ge datetime'{since.isoformat()}T00:00:00'"


def keys_filter(keys: list[str]) -> str:
    """Условие «ключ из списка». Ключ 1С — GUID: другое значение в адрес не идёт."""
    for key in keys:
        if not GUID.match(key):
            raise Stop(f"Ключ 1С не похож на GUID: {key[:40]}")
    return " or ".join(f"Ref_Key eq guid'{key}'" for key in keys)


def record_key(item: dict, key_fields: list[str]) -> str:
    return "|".join(str(item[name]) for name in key_fields)


def strip(item: dict) -> dict:
    """Убирает служебные ссылки OData: они не несут данных."""
    return {name: value for name, value in item.items() if "@" not in name}


class Http:
    """1 соединение с сервером. Умеет Basic и Bearer, держит cookie сеанса 1С.

    side — имя стороны в тексте ошибки: 1С и CRM могут жить на 1 ПК с адресом localhost."""

    def __init__(self, base_url: str, headers: dict, side: str, timeout: float = 60,
                 ca_file: str = ""):  # fmt: skip
        parts = urllib.parse.urlsplit(base_url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise Stop(f"Плохой адрес {side}: {base_url}")
        self.parts, self.headers, self.timeout = parts, dict(headers), timeout
        self.side = side
        self.connection = None
        # Свой корень сертификата (D-185): CRM в сети офиса по HTTPS со своим центром Caddy.
        self.context = None
        if ca_file:
            if not Path(ca_file).is_file():
                raise Stop(f"Нет файла корня сертификата {side}: {ca_file}")
            self.context = ssl.create_default_context(cafile=ca_file)

    def request(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict, bytes]:
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode()
        headers = dict(self.headers)
        if data is not None:
            headers["Content-Type"] = "application/json; charset=utf-8"
        for attempt in (1, 2):  # 1 повтор: сервер мог закрыть простое соединение
            try:
                if self.connection is None:
                    if self.parts.scheme == "https":
                        self.connection = http.client.HTTPSConnection(
                            self.parts.hostname, self.parts.port, timeout=self.timeout,
                            context=self.context,
                        )  # fmt: skip
                    else:
                        self.connection = http.client.HTTPConnection(
                            self.parts.hostname, self.parts.port, timeout=self.timeout
                        )
                self.connection.request(method, self.parts.path.rstrip("/") + path, data, headers)
                response = self.connection.getresponse()
                return response.status, dict(response.getheaders()), response.read()
            except (OSError, http.client.HTTPException) as problem:
                self.close()
                if attempt == 2:
                    raise Stop(
                        f"Нет связи с {self.side} ({self.parts.hostname}): {problem}"
                    ) from problem
                time.sleep(1)
        raise AssertionError("unreachable")

    def close(self):
        if self.connection is not None:
            self.connection.close()
            self.connection = None


class Meter:
    """Нагрузка на 1С за прогон (S63): запросы, время ответов, самый долгий ответ.

    Числа уходят в CRM с концом прогона: владелец видит их в консоли, раздел «1С».
    """

    def __init__(self, onec):
        self.onec, self.requests, self.seconds, self.slowest = onec, 0, 0.0, 0.0

    def get_json(self, path: str) -> tuple[dict, float]:
        data, seconds = self.onec.get_json(path)
        self.requests += 1
        self.seconds += seconds
        self.slowest = max(self.slowest, seconds)
        return data, seconds

    def post_json(self, path: str, body: dict) -> dict:
        self.requests += 1
        return self.onec.post_json(path, body)

    def close(self):
        self.onec.close()

    def report(self, mode: str, records: int) -> dict:
        return {"mode": mode, "requests": self.requests, "seconds": round(self.seconds, 2),
                "slowest": round(self.slowest, 2), "limit": SLOW_SECONDS,
                "records": records}  # fmt: skip


class OneC:
    """Чтение 1С. get_json(path) отдаёт разобранный ответ и время ответа в секундах."""

    def __init__(self, url: str, user: str, password: str):
        token = base64.b64encode(f"{user}:{password}".encode()).decode()
        # IBSession: start просит 1С держать 1 сеанс на все запросы коннектора.
        self.http = Http(url, {"Authorization": "Basic " + token, "Accept": "application/json",
                               "IBSession": "start"}, "1С")  # fmt: skip

    def get_json(self, path: str) -> tuple[dict, float]:
        started = time.monotonic()
        status, headers, body = self.http.request("GET", "/" + path)
        seconds = time.monotonic() - started
        cookie = headers.get("Set-Cookie", "")
        if "ibsession=" in cookie:
            self.http.headers["Cookie"] = cookie.split(";")[0]
            self.http.headers.pop("IBSession", None)
        if status == 401:
            raise Stop("1С не приняла имя или пароль (ONEC_USER, ONEC_PASSWORD).")
        if status != 200:
            text = f"1С ответила кодом {status} на {urllib.parse.unquote(path)[:80]}"
            raise Stop(text, status=status)
        return json.loads(body), seconds

    def post_json(self, path: str, body: dict) -> dict:
        """Создание записи 1С (S10). Отказ 1С — writer.Refused с текстом 1С для человека."""
        status, _, raw = self.http.request("POST", "/" + path, body)
        if status == 401:
            raise Stop("1С не приняла имя или пароль (ONEC_USER, ONEC_PASSWORD).")
        if status not in (200, 201, 204):
            text = raw.decode("utf-8", errors="replace")
            try:
                text = json.loads(text)["odata.error"]["message"]["value"]
            except (ValueError, KeyError, TypeError):
                pass
            raise writer.Refused("onec_refused", f"1С отказала ({status}): {text}"[:500])
        return json.loads(raw) if raw.strip() else {}

    def close(self):
        if "Cookie" in self.http.headers:
            self.http.headers["IBSession"] = "finish"
            try:
                self.http.request("GET", "/?$format=json")
            except Stop:
                pass
        self.http.close()


def read_entity(get_json, path, key_fields, fields, *, where="", sleep=None, log=print):
    """Отдаёт страницы записей сущности. Медленный ответ 1С останавливает чтение."""
    sleep = sleep or time.sleep  # пауза читается при вызове: тест подменяет time.sleep
    skip = 0
    while True:
        data, seconds = get_json(page_path(path, fields, key_fields, skip, where))
        if seconds > SLOW_SECONDS:
            raise Stop(
                f"1С ответила за {seconds:.1f} с. Предел {SLOW_SECONDS:.0f} с. Чтение остановлено."
            )
        items = data.get("value", [])
        log(f"  {path.split('/')[0]}: записи {skip + 1}–{skip + len(items)}, {seconds:.2f} с")
        if items:
            yield [{"key": record_key(item, key_fields), "data": strip(item)} for item in items]
        if len(items) < PAGE:
            return
        skip += PAGE
        sleep(PAUSE_SECONDS)


# Отказы CRM, которые человек исправляет сам: текст вместо кода в журнале коннектора.
REFUSALS = {
    "onec_empty": "1С вернула 0 товаров или 0 строк остатка, CRM оставила прежние. Проверьте права "
    "пользователя 1С на чтение и адрес базы в ONEC_ODATA_URL.",
}


class Crm:
    def __init__(self, url: str, token: str, ca_file: str = ""):
        self.http = Http(
            url, {"Authorization": "Bearer " + token, "Accept": "application/json"}, "CRM",
            ca_file=ca_file,
        )  # fmt: skip

    def get(self, path: str) -> dict:
        status, _, raw = self.http.request("GET", "/api/v1/onec/" + path)
        if status != 200:
            raise Stop(
                f"CRM ответила кодом {status} на {path}: {raw[:120].decode(errors='replace')}"
            )
        return json.loads(raw)

    def post(self, path: str, body: dict) -> dict:
        status, _, raw = self.http.request("POST", "/api/v1/onec/" + path, body)
        for code, text in REFUSALS.items():
            if status == 409 and f'"{code}"'.encode() in raw:
                raise Stop(text)
        if status != 200:
            raise Stop(
                f"CRM ответила кодом {status} на {path}: {raw[:120].decode(errors='replace')}"
            )
        return json.loads(raw)


def run_read(onec, sink, *, full=None, today=None, sleep=None, log=print):
    """Читает все сущности и отдаёт страницы в sink(entity, records, since).

    full — сущности с полем даты, которые читаются целиком; остальные такие сущности читаются
    за окно WINDOW_DAYS. None — все целиком. Отдаёт (прочитано целиком, окна по сущностям)."""
    sleep = sleep or time.sleep
    # Первый запрос будит сеанс 1С. Его время не входит в предел.
    warm_up = odata_path("Catalog_Валюты", {"$format": "json", "$top": "1", "$select": "Ref_Key"})
    _, seconds = onec.get_json(warm_up)
    log(f"1С отвечает. Первый запрос: {seconds:.1f} с")
    since = (today or date.today()) - timedelta(days=WINDOW_DAYS)
    done, windows = [], {}
    for entity, path, key_fields, fields, day_field in ENTITIES:
        if day_field is not None and full is not None and entity not in full:
            windows |= read_window(onec, sink, since, only=entity, sleep=sleep, log=log)
            continue
        for records in read_entity(onec.get_json, path, key_fields, fields, sleep=sleep, log=log):
            sink(entity, records, "")
        done.append(entity)
        sleep(PAUSE_SECONDS)
    done += read_stock(onec.get_json, sink, sleep=sleep, log=log)
    return done, windows


def read_window(onec, sink, since: date, *, only="", sleep=None, log=print) -> dict:
    """Документы и регистр продаж с даты since: все такие сущности или 1 (only). Отдаёт окна:
    документ с датой внутри окна, которого нет в чтении, CRM считает удалённым из 1С."""
    sleep = sleep or time.sleep
    windows = {}
    for entity, path, key_fields, fields, day_field in ENTITIES:
        if day_field is None or only not in ("", entity):
            continue
        for records in read_entity(onec.get_json, path, key_fields, fields, sleep=sleep, log=log,
                                   where=window_filter(day_field, since)):  # fmt: skip
            sink(entity, records, since.isoformat())
        windows[entity] = since.isoformat()
        sleep(PAUSE_SECONDS)
    return windows


def _spec(entity: str):
    for name, path, key_fields, fields, _ in ENTITIES:
        if name == entity:
            return path, key_fields, fields
    raise KeyError(entity)


def read_changes(onec, sink, versions: dict, *, sleep=None, log=print) -> dict:
    """Изменения справочников с DataVersion и срез цен (T15). versions — версии прошлого
    чтения: {сущность: {ключ: версия}}. Отдаёт версии этого чтения."""
    sleep = sleep or time.sleep
    warm_up = odata_path("Catalog_Валюты", {"$format": "json", "$top": "1", "$select": "Ref_Key"})
    _, seconds = onec.get_json(warm_up)
    log(f"1С отвечает. Первый запрос: {seconds:.1f} с")
    found = {}
    for entity in CHANGE_ENTITIES:
        path, key_fields, fields = _spec(entity)
        now = {}
        for records in read_entity(onec.get_json, path, key_fields, ["Ref_Key", "DataVersion"],
                                   sleep=sleep, log=log):  # fmt: skip
            now.update((record["key"], record["data"].get("DataVersion", "")) for record in records)
        known = versions.get(entity)
        changed = None if known is None else sorted(k for k, v in now.items() if known.get(k) != v)
        if changed is None or len(changed) > CHANGE_LIMIT:
            log(f"  {entity}: читаю целиком")
            for records in read_entity(onec.get_json, path, key_fields, fields, sleep=sleep,
                                       log=log):  # fmt: skip
                sink(entity, records, "")
        else:
            log(f"  {entity}: изменено {len(changed)}")
            for start in range(0, len(changed), BATCH):
                query = {"$format": "json", "$select": ",".join(fields),
                         "$filter": keys_filter(changed[start : start + BATCH])}  # fmt: skip
                data, seconds = onec.get_json(odata_path(path, query))
                if seconds > SLOW_SECONDS:
                    raise Stop(f"1С ответила за {seconds:.1f} с. Чтение остановлено.")
                items = data.get("value", [])
                if items:
                    sink(entity, [{"key": record_key(item, key_fields), "data": strip(item)}
                                  for item in items], "")  # fmt: skip
                sleep(PAUSE_SECONDS)
        found[entity] = now
        sleep(PAUSE_SECONDS)
    path, key_fields, fields = _spec(CHANGE_PRICES)
    for records in read_entity(onec.get_json, path, key_fields, fields, sleep=sleep, log=log):
        sink(CHANGE_PRICES, records, "")
    return found


def open_printer(env):
    """Печать форм через COM (S90): ONEC_COM задан и 1С открылась. Иначе None и 1 строка."""
    if not env.get("ONEC_COM"):
        return None
    try:
        return printer.Printer.connect(env["ONEC_COM"], env.get("ONEC_USER", ""),
                                       env.get("ONEC_PASSWORD", ""))  # fmt: skip
    except printer.Unavailable as problem:
        print("Печать форм 1С недоступна:", problem, file=sys.stderr)
        return None


def main(argv=None, *, now=None) -> int:
    parser = argparse.ArgumentParser(description="Коннектор 1С → CRM")
    parser.add_argument("--dump", metavar="ПАПКА", help="писать страницы в папку, а не в CRM")
    parser.add_argument("--replay", metavar="ПАПКА", help="отправить в CRM страницы из папки")
    parser.add_argument(
        "--allow-work-hours",
        action="store_true",
        help="разрешить первое полное чтение в рабочее время (тестовая база)",
    )
    parser.add_argument(
        "--changes",
        action="store_true",
        help="изменения товаров и контрагентов, срез цен, документы последних дней: каждые 5 минут",
    )
    parser.add_argument("--state", default="connector-state.json", help="файл состояния")
    args = parser.parse_args(argv)
    env = os.environ
    run = datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:8]
    state_path = Path(args.state)
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
    try:
        if args.changes and (args.dump or args.replay):
            raise Stop("Ключ --changes не работает с --dump и --replay.")
        if args.changes and not state.get("full_read_done"):
            raise Stop("Сначала полное чтение: запуск без --changes вне рабочего времени.")
        crm = None
        if not args.dump:
            if not env.get("CRM_URL") or not env.get("CRM_TOKEN"):
                raise Stop("Задайте CRM_URL и CRM_TOKEN.")
            crm = Crm(env["CRM_URL"], env["CRM_TOKEN"], env.get("CRM_CA", ""))
        totals: dict[str, int] = {}
        meter = Meter(None)  # повтор страниц: 1С не читается, запросов 0

        seen_versions: dict[str, dict] = {}

        def send(entity, records):
            totals[entity] = totals.get(entity, 0) + len(records)
            if entity in CHANGE_ENTITIES:
                seen_versions.setdefault(entity, {}).update(
                    (record["key"], record["data"].get("DataVersion", "")) for record in records
                )
            if crm is not None:
                crm.post("ingest", {"run": run, "entity": entity, "records": records})

        dated = [entity for entity, *_, day_field in ENTITIES if day_field]
        if args.replay:
            files = sorted(Path(args.replay).glob("*.json"))
            if not files:
                raise Stop(f"В папке {args.replay} нет страниц.")
            done, windows = [], {}
            for file in files:
                page = json.loads(file.read_text(encoding="utf-8"))
                send(page["entity"], page["records"])
                if page.get("since"):
                    windows[page["entity"]] = page["since"]
                elif page["entity"] not in done:
                    done.append(page["entity"])
        else:
            if not env.get("ONEC_ODATA_URL") or not env.get("ONEC_USER"):
                raise Stop("Задайте ONEC_ODATA_URL и ONEC_USER. Пароль: ONEC_PASSWORD.")
            first_run = not state.get("full_read_done")
            if first_run and in_work_hours(now or datetime.now()) and not args.allow_work_hours:
                raise Stop(
                    "Первое полное чтение идёт вне рабочего времени: после 17:30 или в воскресенье."
                )
            counter = [0]

            def sink(entity, records, since=""):
                if args.dump:
                    counter[0] += 1
                    folder = Path(args.dump)
                    folder.mkdir(parents=True, exist_ok=True)
                    page = {"entity": entity, "records": records, "since": since}
                    (folder / f"{counter[0]:05d}.json").write_text(
                        json.dumps(page, ensure_ascii=False), encoding="utf-8"
                    )
                send(entity, records)

            # Полное чтение документов и регистра продаж — вне рабочего времени, раз в 7 дней.
            # В остальное время эти сущности читаются только за окно.
            moment = now or datetime.now()
            edge = (moment.date() - timedelta(days=FULL_EVERY_DAYS)).isoformat()
            fresh = {entity: day for entity, day in (state.get("full_on") or {}).items()
                     if day > edge}  # fmt: skip
            pending = [entity for entity in dated if entity not in fresh]
            full = pending if args.allow_work_hours or not in_work_hours(moment) else []
            for entity in sorted(set(pending) - set(full)) if not args.changes else []:
                print(f"{entity}: полное чтение пройдёт вне рабочего времени; сейчас — окно.")
            onec = Meter(
                OneC(env["ONEC_ODATA_URL"], env["ONEC_USER"], env.get("ONEC_PASSWORD", ""))
            )
            meter = onec
            try:
                if crm is not None:
                    # Задания записи (S10) — до чтения: срез остатков уже видит новый документ.
                    try:
                        writer.run_writes(onec, crm, printer=open_printer(env))
                    except Stop as problem:
                        print("Запись в 1С остановлена:", problem, file=sys.stderr)
                if args.changes:
                    # Изменения: справочники по версиям, срез цен, документы последних дней.
                    # Целиком — только склады, остатки и долги: пропавшие записи CRM ищет у них
                    # и у документов внутри окна.
                    seen_versions = read_changes(onec, sink, state.get("versions") or {})
                    done = read_stock(onec.get_json, sink)
                    windows = {}
                    day = moment.date() - timedelta(days=DAY_WINDOW)
                    try:
                        windows = read_window(onec, sink, day)
                    except Stop as problem:  # товары, цены и остатки из-за документов не ждут
                        print("Документы дня не прочитаны, придут ночью:", problem,
                              file=sys.stderr)  # fmt: skip
                else:
                    done, windows = run_read(onec, sink, full=full, today=moment.date())
            finally:
                onec.close()
        print("Прочитано:", ", ".join(f"{name} — {count}" for name, count in totals.items()))
        if crm is not None:
            mode = "replay" if args.replay else "changes" if args.changes else "full"
            read = meter.report(mode, sum(totals.values()))
            body = {"run": run, "complete": done, "windows": windows, "read": read}
            print("CRM:", crm.post("finish", body))
        if args.changes:
            state["versions"] = {**(state.get("versions") or {}), **seen_versions}
            state["last_changes"] = run
            state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        elif not args.replay:
            state["versions"] = {**(state.get("versions") or {}), **seen_versions}
            state["full_read_done"] = True
            today = moment.date().isoformat()
            state["full_on"] = {**fresh, **{entity: today for entity in done if entity in dated}}
            state.pop("full", None)  # список прошлой версии: без дат, читается заново
            state["last_run"] = run
            state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        return 0
    except Stop as problem:
        print("СТОП:", problem, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
