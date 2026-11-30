"""Проба связи с 1С через COM-соединение V83.COMConnector.

Запуск на Windows, где стоит 1С и пакет pywin32:
    py -3.12 connector-1c\\probe_com.py --base C:\\1C\\TestBase --user Бухгалтер
    py -3.12 connector-1c\\probe_com.py --base C:\\1C\\TestBase --user Бухгалтер --create-test-goods

Проба только для тестовой базы. Пароль берётся из переменной среды ONEC_PASSWORD.
Результат: файл data/raw/1c/<дата>/probe.json в корне репозитория и короткая сводка на экране.
"""

import argparse
import json
import os
import sys
import time
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEST_GROUP = "CRM тест"
TEST_GOODS = [
    ("CRM тест: кунжут белый, мешок 25 кг", "CRM-T-001"),
    ("CRM тест: начинка вишня, ведро 12 кг", "CRM-T-002"),
    ("CRM тест: кокосовая стружка Файн, мешок 10 кг", "CRM-T-003"),
]


def connection_string(base: str, user: str, password: str = "") -> str:
    """Строка соединения с файловой базой. Кавычка в значении удваивается."""

    def quoted(value: str) -> str:
        return '"' + value.replace('"', '""') + '"'

    parts = [f"File={quoted(base)}", f"Usr={quoted(user)}"]
    if password:
        parts.append(f"Pwd={quoted(password)}")
    return ";".join(parts) + ";"


def safe_text(conn_str: str) -> str:
    """Строка соединения для журнала: пароль скрыт."""
    head = conn_str.split("Pwd=")[0]
    return head + ("Pwd=***;" if "Pwd=" in conn_str else "")


def items(collection):
    """Элементы коллекции метаданных 1С."""
    return [collection.Получить(index) for index in range(collection.Количество())]


def describe(conn, meta) -> dict:
    """Реквизиты и табличные части объекта метаданных."""
    result = {
        "имя": meta.Имя,
        "синоним": meta.Синоним,
        "реквизиты": [{"имя": a.Имя, "тип": conn.String(a.Тип)} for a in items(meta.Реквизиты)],
    }
    parts = getattr(meta, "ТабличныеЧасти", None)
    if parts is not None:
        result["табличные части"] = {
            part.Имя: [{"имя": a.Имя, "тип": conn.String(a.Тип)} for a in items(part.Реквизиты)]
            for part in items(parts)
        }
    return result


def count(conn, table: str) -> int:
    query = conn.NewObject("Запрос")
    query.Текст = f"ВЫБРАТЬ КОЛИЧЕСТВО(*) КАК Число ИЗ {table}"
    return int(query.Выполнить().Выгрузить().Получить(0).Число)


def names(collection) -> list[str]:
    return [item.Имя for item in items(collection)]


def read_structure(conn) -> dict:
    md = conn.Метаданные
    started = time.perf_counter()
    report = {
        "конфигурация": {"имя": md.Имя, "синоним": md.Синоним, "версия": md.Версия},
        "число": {},
        "объекты": {},
        "регистры": {},
    }
    for table in (
        "Справочник.Номенклатура",
        "Справочник.Склады",
        "Справочник.ТипыЦенНоменклатуры",
        "Справочник.Контрагенты",
    ):
        try:
            report["число"][table] = count(conn, table)
        except Exception as problem:  # проба: 1 сбой не должен скрыть остальные ответы
            report["число"][table] = f"ошибка: {problem}"
    for kind, name in (
        ("Справочники", "Номенклатура"),
        ("Справочники", "Склады"),
        ("Справочники", "ТипыЦенНоменклатуры"),
        ("Документы", "УстановкаЦенНоменклатуры"),
        ("Документы", "РеализацияТоваровУслуг"),
    ):
        try:
            report["объекты"][f"{kind}.{name}"] = describe(conn, getattr(getattr(md, kind), name))
        except Exception as problem:
            report["объекты"][f"{kind}.{name}"] = f"ошибка: {problem}"
    for kind in ("РегистрыСведений", "РегистрыНакопления", "РегистрыБухгалтерии"):
        all_names = names(getattr(md, kind))
        words = ("Цен", "Товар", "Номенклатур", "Запас", "Типов", "Хозрасчет")
        report["регистры"][kind] = {
            "всего": len(all_names),
            "про товары и цены": [n for n in all_names if any(word in n for word in words)],
        }
    report["секунд на чтение устройства"] = round(time.perf_counter() - started, 2)
    return report


def find_by_name(catalog, name: str):
    found = catalog.НайтиПоНаименованию(name, True)
    return None if found.Пустая() else found


def create_test_goods(conn) -> dict:
    """Создаёт группу и 3 товара. Повторный запуск ничего не дублирует."""
    catalog = conn.Справочники.Номенклатура
    group = find_by_name(catalog, TEST_GROUP)
    created = []
    if group is None:
        new_group = catalog.СоздатьГруппу()
        new_group.Наименование = TEST_GROUP
        new_group.Записать()
        group = new_group.Ссылка
        created.append(TEST_GROUP)
    for name, article in TEST_GOODS:
        if find_by_name(catalog, name) is not None:
            continue
        item = catalog.СоздатьЭлемент()
        item.Родитель = group
        item.Наименование = name
        item.НаименованиеПолное = name
        item.Артикул = article
        item.Записать()
        created.append(name)
    started = time.perf_counter()
    query = conn.NewObject("Запрос")
    query.Текст = (
        "ВЫБРАТЬ Код, Артикул, Наименование ИЗ Справочник.Номенклатура "
        "ГДЕ Родитель = &Группа И НЕ ЭтоГруппа УПОРЯДОЧИТЬ ПО Артикул"
    )
    query.УстановитьПараметр("Группа", group)
    table = query.Выполнить().Выгрузить()
    rows = [
        {"код": table.Получить(i).Код, "артикул": table.Получить(i).Артикул, "наименование": table.Получить(i).Наименование}
        for i in range(table.Количество())
    ]
    return {
        "создано в этом запуске": created,
        "товары группы": rows,
        "секунд на чтение товаров": round(time.perf_counter() - started, 3),
    }


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Проба связи с тестовой базой 1С через COM")
    parser.add_argument("--base", required=True, help="каталог файловой базы")
    parser.add_argument("--user", required=True, help="пользователь 1С")
    parser.add_argument("--create-test-goods", action="store_true", help="создать группу и 3 тестовых товара")
    args = parser.parse_args()

    import win32com.client  # пакет pywin32; импорт здесь, чтобы тесты шли без Windows

    conn_str = connection_string(args.base, args.user, os.environ.get("ONEC_PASSWORD", ""))
    print("Соединение:", safe_text(conn_str))
    started = time.perf_counter()
    conn = win32com.client.Dispatch("V83.COMConnector").Connect(conn_str)
    report = {
        "время": datetime.now().isoformat(timespec="seconds"),
        "база": args.base,
        "секунд на соединение": round(time.perf_counter() - started, 2),
    }
    report.update(read_structure(conn))
    if args.create_test_goods:
        report["тестовые товары"] = create_test_goods(conn)

    out = ROOT / "data" / "raw" / "1c" / date.today().isoformat()
    out.mkdir(parents=True, exist_ok=True)
    (out / "probe.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("Конфигурация:", report["конфигурация"])
    print("Соединение, с:", report["секунд на соединение"], "| устройство, с:", report["секунд на чтение устройства"])
    print("Число записей:", report["число"])
    for key, value in report["объекты"].items():
        size = len(value["реквизиты"]) if isinstance(value, dict) else value
        print(f"  {key}: реквизитов {size}")
    for key, value in report["регистры"].items():
        print(f"  {key}: всего {value['всего']}; про товары и цены: {value['про товары и цены']}")
    if "тестовые товары" in report:
        print("Тестовые товары:", json.dumps(report["тестовые товары"], ensure_ascii=False))
    print("Файл:", out / "probe.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
