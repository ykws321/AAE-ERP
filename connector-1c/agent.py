"""Коннектор 1С → CRM. Читает 1С через OData и передаёт записи в CRM.

Правила нагрузки на 1С (решение D-022):
- страница не больше 500 записей, пауза между страницами;
- ответ 1С медленнее 5 секунд останавливает чтение;
- первое полное чтение идёт вне рабочего времени;
- коннектор только читает 1С.

Запуск:  python agent.py                  читает 1С и шлёт записи в CRM
         python agent.py --dump ПАПКА     читает 1С и пишет страницы в папку
         python agent.py --replay ПАПКА   шлёт в CRM страницы из папки
Настройки берутся из окружения: ONEC_ODATA_URL, ONEC_USER, ONEC_PASSWORD, CRM_URL, CRM_TOKEN.
Пароль и ключ не пишутся в журнал и в файлы.
"""

import argparse
import base64
import http.client
import json
import os
import sys
import time
import urllib.parse
import uuid
from datetime import datetime
from pathlib import Path

PAGE = 500
PAUSE_SECONDS = 0.3
SLOW_SECONDS = 5.0
EMPTY_REF = "00000000-0000-0000-0000-000000000000"
# Сущность в CRM, путь OData, поля ключа, поля чтения. Пустой список полей = все поля.
ENTITIES = [
    ("Catalog_КлассификаторЕдиницИзмерения", "Catalog_КлассификаторЕдиницИзмерения",
     ["Ref_Key"], ["Ref_Key", "Code", "Description", "DeletionMark"]),
    ("Catalog_Валюты", "Catalog_Валюты", ["Ref_Key"], ["Ref_Key", "Code", "Description"]),
    ("Catalog_ТипыЦенНоменклатуры", "Catalog_ТипыЦенНоменклатуры", ["Ref_Key"],
     ["Ref_Key", "DeletionMark", "Code", "Description", "ВалютаЦены_Key", "ЦенаВключаетНДС"]),
    ("Catalog_Номенклатура", "Catalog_Номенклатура", ["Ref_Key"],
     ["Ref_Key", "DataVersion", "DeletionMark", "Parent_Key", "IsFolder", "Code", "Description",
      "Артикул", "БазоваяЕдиницаИзмерения_Key", "НаименованиеПолное", "Услуга", "ВесНетто"]),
    ("InformationRegister_ЦеныНоменклатуры",
     "InformationRegister_ЦеныНоменклатуры_RecordType/SliceLast()",
     ["Организация_Key", "Номенклатура_Key", "ТипЦен_Key"],
     ["Period", "Active", "Организация_Key", "Номенклатура_Key", "ТипЦен_Key", "Валюта_Key",
      "Цена"]),
]  # fmt: skip
# Рабочее время офиса: день недели (0 = понедельник) -> начало и конец в минутах.
WORK_HOURS = {day: (8 * 60 + 30, 17 * 60 + 30) for day in range(5)} | {5: (9 * 60, 13 * 60)}


class Stop(Exception):
    """Коннектор остановил работу. Текст — причина для человека."""


def in_work_hours(now: datetime) -> bool:
    span = WORK_HOURS.get(now.weekday())
    return span is not None and span[0] <= now.hour * 60 + now.minute < span[1]


def odata_path(path: str, query: dict) -> str:
    """Адрес OData только из знаков ASCII: русские имена идут в виде %D0%…"""
    return urllib.parse.quote(path, safe="/()") + "?" + urllib.parse.urlencode(query, safe="$,")


def page_path(path: str, fields: list[str], order: list[str], skip: int) -> str:
    """Адрес 1 страницы OData. Порядок по ключу делает страницы устойчивыми."""
    query = {"$format": "json", "$top": str(PAGE), "$skip": str(skip), "$orderby": ",".join(order)}
    if fields:
        query["$select"] = ",".join(fields)
    return odata_path(path, query)


def record_key(item: dict, key_fields: list[str]) -> str:
    return "|".join(str(item[name]) for name in key_fields)


def strip(item: dict) -> dict:
    """Убирает служебные ссылки OData: они не несут данных."""
    return {name: value for name, value in item.items() if "@" not in name}


class Http:
    """1 соединение с сервером. Умеет Basic и Bearer, держит cookie сеанса 1С."""

    def __init__(self, base_url: str, headers: dict, timeout: float = 60):
        parts = urllib.parse.urlsplit(base_url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise Stop(f"Плохой адрес: {base_url}")
        self.parts, self.headers, self.timeout = parts, dict(headers), timeout
        self.connection = None

    def request(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict, bytes]:
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode()
        headers = dict(self.headers)
        if data is not None:
            headers["Content-Type"] = "application/json; charset=utf-8"
        for attempt in (1, 2):  # 1 повтор: сервер мог закрыть простое соединение
            try:
                if self.connection is None:
                    kind = (
                        http.client.HTTPSConnection
                        if self.parts.scheme == "https"
                        else http.client.HTTPConnection
                    )
                    self.connection = kind(
                        self.parts.hostname, self.parts.port, timeout=self.timeout
                    )
                self.connection.request(method, self.parts.path.rstrip("/") + path, data, headers)
                response = self.connection.getresponse()
                return response.status, dict(response.getheaders()), response.read()
            except (OSError, http.client.HTTPException) as problem:
                self.close()
                if attempt == 2:
                    raise Stop(f"Нет связи с {self.parts.hostname}: {problem}") from problem
                time.sleep(1)
        raise AssertionError("unreachable")

    def close(self):
        if self.connection is not None:
            self.connection.close()
            self.connection = None


class OneC:
    """Чтение 1С. get_json(path) отдаёт разобранный ответ и время ответа в секундах."""

    def __init__(self, url: str, user: str, password: str):
        token = base64.b64encode(f"{user}:{password}".encode()).decode()
        # IBSession: start просит 1С держать 1 сеанс на все запросы коннектора.
        self.http = Http(url, {"Authorization": "Basic " + token, "Accept": "application/json",
                               "IBSession": "start"})  # fmt: skip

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
            raise Stop(f"1С ответила кодом {status} на {urllib.parse.unquote(path)[:80]}")
        return json.loads(body), seconds

    def close(self):
        if "Cookie" in self.http.headers:
            self.http.headers["IBSession"] = "finish"
            try:
                self.http.request("GET", "/?$format=json")
            except Stop:
                pass
        self.http.close()


def read_entity(get_json, path, key_fields, fields, *, sleep=time.sleep, log=print):
    """Отдаёт страницы записей сущности. Медленный ответ 1С останавливает чтение."""
    skip = 0
    while True:
        data, seconds = get_json(page_path(path, fields, key_fields, skip))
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


class Crm:
    def __init__(self, url: str, token: str):
        self.http = Http(url, {"Authorization": "Bearer " + token, "Accept": "application/json"})

    def post(self, path: str, body: dict) -> dict:
        status, _, raw = self.http.request("POST", "/api/v1/onec/" + path, body)
        if status != 200:
            raise Stop(
                f"CRM ответила кодом {status} на {path}: {raw[:120].decode(errors='replace')}"
            )
        return json.loads(raw)


def run_read(onec, sink, *, sleep=time.sleep, log=print) -> list[str]:
    """Читает все сущности и отдаёт страницы в sink(entity, records)."""
    # Первый запрос будит сеанс 1С. Его время не входит в предел.
    warm_up = odata_path("Catalog_Валюты", {"$format": "json", "$top": "1", "$select": "Ref_Key"})
    _, seconds = onec.get_json(warm_up)
    log(f"1С отвечает. Первый запрос: {seconds:.1f} с")
    done = []
    for entity, path, key_fields, fields in ENTITIES:
        for records in read_entity(onec.get_json, path, key_fields, fields, sleep=sleep, log=log):
            sink(entity, records)
        done.append(entity)
        sleep(PAUSE_SECONDS)
    return done


def main(argv=None, *, now=None) -> int:
    parser = argparse.ArgumentParser(description="Коннектор 1С → CRM")
    parser.add_argument("--dump", metavar="ПАПКА", help="писать страницы в папку, а не в CRM")
    parser.add_argument("--replay", metavar="ПАПКА", help="отправить в CRM страницы из папки")
    parser.add_argument(
        "--allow-work-hours",
        action="store_true",
        help="разрешить первое полное чтение в рабочее время (тестовая база)",
    )
    parser.add_argument("--state", default="connector-state.json", help="файл состояния")
    args = parser.parse_args(argv)
    env = os.environ
    run = datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:8]
    state_path = Path(args.state)
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
    try:
        crm = None
        if not args.dump:
            if not env.get("CRM_URL") or not env.get("CRM_TOKEN"):
                raise Stop("Задайте CRM_URL и CRM_TOKEN.")
            crm = Crm(env["CRM_URL"], env["CRM_TOKEN"])
        totals: dict[str, int] = {}

        def send(entity, records):
            totals[entity] = totals.get(entity, 0) + len(records)
            if crm is not None:
                crm.post("ingest", {"run": run, "entity": entity, "records": records})

        if args.replay:
            files = sorted(Path(args.replay).glob("*.json"))
            if not files:
                raise Stop(f"В папке {args.replay} нет страниц.")
            done = []
            for file in files:
                page = json.loads(file.read_text(encoding="utf-8"))
                send(page["entity"], page["records"])
                if page["entity"] not in done:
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

            def sink(entity, records):
                if args.dump:
                    counter[0] += 1
                    folder = Path(args.dump)
                    folder.mkdir(parents=True, exist_ok=True)
                    page = {"entity": entity, "records": records}
                    (folder / f"{counter[0]:05d}.json").write_text(
                        json.dumps(page, ensure_ascii=False), encoding="utf-8"
                    )
                send(entity, records)

            onec = OneC(env["ONEC_ODATA_URL"], env["ONEC_USER"], env.get("ONEC_PASSWORD", ""))
            try:
                done = run_read(onec, sink)
            finally:
                onec.close()
        print("Прочитано:", ", ".join(f"{name} — {count}" for name, count in totals.items()))
        if crm is not None:
            print("CRM:", crm.post("finish", {"run": run, "complete": done}))
        if not args.replay:
            state["full_read_done"] = True
            state["last_run"] = run
            state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        return 0
    except Stop as problem:
        print("СТОП:", problem, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
