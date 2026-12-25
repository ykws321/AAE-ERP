"""Разбор файла клиентов: листы, заголовок, колонки, телефоны, даты, дубли. Без базы данных.

Формы строк взяты из рабочего файла отдела продаж. Имена и номера в тестах выдуманы.
"""

import io
from datetime import datetime

import pytest
from openpyxl import Workbook

from apps.clients import importer
from apps.clients.importer import Parsed, extract, plan
from config.errors import ApiProblem

HEADER = [
    "№",
    "Организация",
    "Контактное лицо (занимаемая должность)",
    "Телефон/адрес",
    "Деятельность компании",
    "Статус клиента",
    "Дата последнего контакта (д.м.г)",
    "Дата следующего контакта (д.м.г) и Задача",
    "Статус задачи",
    "Исполнитель",
    "Комментарии с датой",
]


def xlsx(sheets) -> bytes:
    """Книга из словаря {имя листа: строки}. Список строк даёт 1 лист «Клиенты»."""
    if isinstance(sheets, list):
        sheets = {"Клиенты": sheets}
    book = Workbook()
    book.remove(book.active)
    for title, rows in sheets.items():
        sheet = book.create_sheet(title)
        for row in rows:
            sheet.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def numbers(text, city=""):
    return [(p["number"], p["kind"], p["label"]) for p in extract(text, city).phones]


@pytest.mark.parametrize(
    ("digits", "plus", "city", "result"),
    [
        ("87010000001", False, "", ("+77010000001", "mobile")),
        ("77010000001", True, "", ("+77010000001", "mobile")),
        ("7010000001", False, "", ("+77010000001", "mobile")),
        ("877010000001", False, "", ("+77010000001", "mobile")),  # «8 7 701 …»
        ("87172000001", False, "", ("+77172000001", "landline")),
        ("89160000001", False, "", ("+79160000001", "mobile")),
        ("000001", False, "Астана", ("+77172000001", "landline")),
        ("2000001", False, "Алматы", ("+77272000001", "landline")),
        ("00001", False, "Рудный", ("+77143100001", "landline")),
        ("000001", False, "Қарағанды", ("+77212000001", "landline")),  # город как набрали
        ("000001", False, "г. астана", ("+77172000001", "landline")),
        ("000001", False, "Алматы", None),  # 6 цифр в Алматы: старый номер
        ("000001", False, "", None),  # город неизвестен
        ("000001", False, "Балхаш", None),  # кода города нет в таблице
        ("82720000001", False, "", None),  # код 272 не существует
        ("8701000000", False, "", None),  # не хватает цифры
        ("996555000001", True, "", ("+996555000001", "mobile")),
        ("996555000001", False, "", None),  # без «+» страну угадать нельзя
    ],
)
def test_phone_from_digits(digits, plus, city, result):
    assert importer.phone_from_digits(digits, plus, city) == result


@pytest.mark.parametrize(
    ("text", "city", "phones", "rest"),
    [
        ("8 (701) 000-00-01", "", [("+77010000001", "mobile", "")], ""),
        ("8701 000 00 01 Серик", "", [("+77010000001", "mobile", "Серик")], ""),
        (
            "8 705 000 0001 Айгерим 8 701 000 00 02 Айман",
            "",
            [("+77050000001", "mobile", "Айгерим"), ("+77010000002", "mobile", "Айман")],
            "",
        ),
        (
            "Володя технолог 8 701 000 00 01, Азамат дир. 8 701 000 00 02",
            "",
            [
                ("+77010000001", "mobile", "Володя технолог"),
                ("+77010000002", "mobile", "Азамат дир"),
            ],
            "",
        ),
        ("87010000001. ул.Гоголя,д.86", "", [("+77010000001", "mobile", "")], "ул.Гоголя, д.86"),
        ("8 776 000 00 01    Абая 117", "", [("+77760000001", "mobile", "")], "Абая 117"),
        ("7‒747‒000‒00‒01", "", [("+77470000001", "mobile", "")], ""),
        ("8\xa0776\xa0000 00 01", "", [("+77760000001", "mobile", "")], ""),
        ("8  777 000 00 01  Элла", "", [("+77770000001", "mobile", "Элла")], ""),
        (
            "000001        87000000002",
            "Астана",
            [("+77172000001", "landline", ""), ("+77000000002", "mobile", "")],
            "",
        ),
        (
            "8(7172)000001  факс 00 00 02",
            "Астана",
            [("+77172000001", "landline", ""), ("+77172000002", "landline", "факс")],
            "",
        ),
        (
            "8(7242)000001.ф.000002",
            "Кызылорда",
            [("+77242000001", "landline", ""), ("+77242000002", "landline", "факс")],
            "",
        ),
        ("200-00-01 (вн.103)", "Алматы", [("+77272000001", "landline", "")], "вн.103"),
        ("8 747 000 00 01 0533", "", [("+77470000001", "mobile", "")], ""),
        ("1)8-701-000-0001", "", [("+77010000001", "mobile", "")], ""),
        ("8 7777 000 00 01", "", [("+77770000001", "mobile", "")], ""),
        ("тел. 8 701 000 00 01", "", [("+77010000001", "mobile", "")], ""),
        ("ватсап: 8727 2000001", "", [("+77272000001", "landline", "")], ""),
        ("мкр.2 д40Г", "", [], "мкр.2 д40Г"),
        # Цифры полной ширины (клавиатура Китая) — тот же номер, как 0–9.
        ("８ ７０１ ０００ ００ ０１", "", [("+77010000001", "mobile", "")], ""),
        # Ссылка WhatsApp — тот же номер (T68). Текст после номера в ссылке к имени не относится.
        ("https://wa.me/77010000001", "", [("+77010000001", "mobile", "")], ""),
        ("Серик wa.me/+77010000001?text=Цена%20на", "", [("+77010000001", "mobile", "Серик")], ""),
        (
            "https://api.whatsapp.com/send?text=hi&phone=%2B77010000001&app=1, 8 701 000 00 02",
            "",
            [("+77010000001", "mobile", ""), ("+77010000002", "mobile", "")],
            "",
        ),
        ("https://wa.me/996555000001", "", [("+996555000001", "mobile", "")], ""),
        ("https://wa.me/message/ABCDEF", "", [], ""),  # ссылка без номера
        ("нет", "", [], "нет"),
        ("", "", [], ""),
    ],
)
def test_extract_phones_labels_and_rest(text, city, phones, rest):
    found = extract(text, city)
    assert [(p["number"], p["kind"], p["label"]) for p in found.phones] == phones
    assert found.rest == rest


def test_extract_takes_mail_and_links_out():
    found = extract("87470000001 mila_70@list.ru. 87070000002 https://example.kz/shop site.kz")
    assert [p["number"] for p in found.phones] == ["+77470000001", "+77070000002"]
    assert found.emails == ["mila_70@list.ru"]
    assert found.links == ["https://example.kz/shop", "site.kz"]
    assert found.rest == ""


def test_extract_keeps_numbers_it_cannot_read():
    found = extract("952266, 8701000000, ф: 2000001", "Алматы")
    assert numbers("952266, 8701000000, ф: 2000001", "Алматы") == [
        ("+77272000001", "landline", "факс")
    ]
    assert found.loose == ["952266", "8701000000"]


def test_same_number_is_taken_once():
    assert len(extract("87010000001 / 8 701 000 00 01").phones) == 1


@pytest.mark.parametrize(
    ("text", "day", "rest"),
    [
        ("2024-06-10", "2024-06-10", ""),
        ("10.06.2024", "2024-06-10", ""),
        ("09.09..24", "2024-09-09", ""),
        ("06 июня 2024 г.", "2024-06-06", ""),
        ("5 декабря 2024", "2024-12-05", ""),
        ("28.октября 2024", "2024-10-28", ""),
        ("24 мая 2024", "2024-05-24", ""),
        ("3 марта 2025", "2025-03-03", ""),
        ("15.01.25 отправить прайс", "2025-01-15", "отправить прайс"),
        ("позвонить после праздников", "", "позвонить после праздников"),
        ("31.02.2024", "", "31.02.2024"),  # такой даты нет: текст остаётся
        ("", "", ""),
    ],
)
def test_parse_date(text, day, rest):
    assert importer.parse_date(text) == (day, rest)


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("Работаем", "active"),
        ("Сделал 1 заказ", "active"),
        ("Отказ", "refused"),
        ("В обработке", "in_progress"),
        ("Ожидаем ответа", "waiting"),
        ("думает", ""),
        ("", ""),
    ],
)
def test_parse_status(text, code):
    assert importer.parse_status(text) == code


@pytest.mark.parametrize(
    ("sheet", "city"),
    [
        ("Алматы", "Алматы"),
        (" Талдыкорган", "Талдыкорган"),
        ("с.Жибек Жолы", "Жибек Жолы"),
        ("Усть-Каменогорск", "Усть-Каменогорск"),
        ("Лист1", ""),
        ("Sheet 2", ""),
        ("Клиенты", ""),
        ("", ""),
    ],
)
def test_city_from_sheet(sheet, city):
    assert importer.city_from_sheet(sheet) == city


def test_float_and_date_cells_become_text():
    assert importer.cell_text(87011234567.0) == "87011234567"
    assert importer.cell_text(12.5) == "12.5"
    assert importer.cell_text(datetime(2024, 6, 10)) == "2024-06-10"
    assert importer.cell_text(None) == ""


@pytest.mark.parametrize(
    ("name", "key"),
    [
        ('ТОО "Алтын Дән"', "алтын дән"),
        ("ИП Иванов И.И.", "иванов и и"),
        ("«Сладкий мир» ТОО", "сладкий мир"),
        ("ТООЛС", "тоолс"),  # «ТОО» внутри слова не трогаем
        ("𝙍𝙚𝙨𝙩𝙖𝙪𝙧𝙖𝙣𝙩 Ынтымақ", "restaurant ынтымақ"),  # фигурные буквы
    ],
)
def test_name_key(name, key):
    assert importer.name_key(name) == key


def test_mapping_of_the_working_file_header():
    found = importer.guess_mapping(HEADER)
    assert [found[name] for name in ("name", "contact", "phone", "activity", "status")] == [
        1,
        2,
        3,
        4,
        5,
    ]
    assert [found[name] for name in ("last_contact", "next_contact", "task_status")] == [6, 7, 8]
    assert (found["manager"], found["note"]) == (9, 10)
    assert (found["city"], found["bin"], found["address"], found["email"]) == (None,) * 4


def test_mapping_gives_1_column_to_1_field():
    # «Контактный телефон» не должен занять поле «контакт».
    found = importer.guess_mapping(["Клиент", "Контактный телефон"])
    assert (found["phone"], found["contact"]) == (1, None)


def test_book_drops_rows_that_hold_only_a_row_number():
    data = xlsx([HEADER[:4], [1, "Ромашка", None, 87010000001.0], [2], [None], [3, None, " "]])
    sheets = importer.read_book(data, "Клиенты.XLSX")
    assert [sheet.name for sheet in sheets] == ["Клиенты"]
    assert sheets[0].rows[1:] == [(2, ["1", "Ромашка", "", "87010000001"])]


def test_table_joins_sheets_by_header_titles():
    book = {
        "Алматы": [HEADER[:4], [1, "Ромашка", "Айгуль", "87010000001"]],
        # Во втором листе колонки стоят в другом порядке и есть новая колонка.
        "Астана": [["Телефон/адрес", "Организация", "Сайт"], ["000001", "Лютик", "lutik.kz"]],
        "Пустой": [],
        # В третьем листе нет заголовка: колонки стоят как в главном листе.
        "Актау": [[1, "Мак", "Олег", "87010000003"]],
    }
    table = importer.build_table(importer.read_book(xlsx(book), "b.xlsx"))
    assert table.columns == [*HEADER[:4], "Сайт"]
    assert table.rows == [
        ("Алматы", 2, ["1", "Ромашка", "Айгуль", "87010000001"]),
        ("Астана", 2, ["", "Лютик", "", "000001", "lutik.kz"]),
        ("Актау", 1, ["1", "Мак", "Олег", "87010000003"]),
    ]
    assert (table.mapping["name"], table.mapping["phone"]) == (1, 3)
    assert table.sheets == [
        {"name": "Алматы", "rows": 1, "header": True},
        {"name": "Астана", "rows": 1, "header": True},
        {"name": "Актау", "rows": 1, "header": False},
    ]


def test_header_is_found_below_a_title_row():
    rows = [(1, ["База клиентов 2026"]), (3, ["Компания", "Тел"]), (4, ["Ромашка", "87010000001"])]
    assert importer.find_header(rows) == 1


def test_file_without_header_gets_columns_by_content():
    rows = [[n, name, phone, ""] for n, name, phone in [
        (1, "Кондитерский дом", 87010000001), (2, "Айман", 87010000002), (3, None, 87010000003),
        (4, "Оксана Ш", 87010000004),
    ]]  # fmt: skip
    table = importer.build_table(importer.read_book(xlsx({"Лист1": rows}), "b.xlsx"))
    assert (table.mapping["name"], table.mapping["phone"]) == (1, 2)
    assert table.sheets == [{"name": "Лист1", "rows": 4, "header": False}]


def test_csv_in_windows_encoding_with_semicolons():
    data = "Название;Телефон\nРомашка;8 701 000 00 01\n".encode("cp1251")
    sheets = importer.read_book(data, "clients.csv")
    assert sheets[0].rows[1] == (2, ["Ромашка", "8 701 000 00 01"])


@pytest.mark.parametrize(
    ("data", "name", "code"),
    [
        (b"x", "clients.xls", "xls_not_supported"),
        (b"x", "clients.pdf", "bad_file_type"),
        (b"not a zip", "clients.xlsx", "bad_file"),
        (b"", "clients.csv", "empty_file"),
        (b"1\n2\n", "clients.csv", "empty_file"),  # только номера строк
    ],
)
def test_bad_files(data, name, code):
    with pytest.raises((importer.TableError, ApiProblem)) as caught:
        importer.read_book(data, name)
    assert caught.value.code == code


def test_too_many_rows(monkeypatch):
    monkeypatch.setattr(importer, "MAX_ROWS", 2)
    with pytest.raises(importer.TableError) as caught:
        importer.read_book("Название\nа\nб\nв\n".encode(), "c.csv")
    assert caught.value.code == "too_many_rows"
    assert len(importer.read_book("Название\nа\nб\n".encode(), "c.csv")[0].rows) == 3


MAPPING = importer.guess_mapping(HEADER)


def test_working_file_row_is_split_into_fields():
    cells = [
        "7", 'ТОО  "Ромашка"', "Айгуль - технолог, 87010000009",
        "8 701 000 00 01 Серик, ул. Абая 5",
        "кондитерский цех", "Сделал 1 заказ", "06 июня 2024 г.", "10.07.24 выслать прайс",
        "Отработать", "Зульфира", "12.01.24 дозвон",
    ]  # fmt: skip
    row = importer.parse_row(cells, MAPPING, "Алматы")
    assert (row.name, row.key, row.city) == ('ТОО "Ромашка"', "ромашка", "Алматы")
    assert [(p["number"], p["label"]) for p in row.phones] == [
        ("+77010000001", "Серик"),
        ("+77010000009", ""),
    ]
    assert (row.contact, row.address) == ("Айгуль - технолог", "ул. Абая 5")
    assert (row.activity, row.status, row.status_text) == (
        "кондитерский цех",
        "active",
        "Сделал 1 заказ",
    )
    assert (row.last_contact, row.next_contact, row.next_step) == (
        "2024-06-06",
        "2024-07-10",
        "выслать прайс",
    )
    assert (row.task_status, row.manager, row.note) == ("Отработать", "Зульфира", "12.01.24 дозвон")
    assert (row.problems, row.print) == ([], "")


def test_row_keeps_text_the_system_cannot_read():
    row = importer.parse_row(
        ["1", "Лютик", "", "952266, a@b.kz, c@d.kz", "", "", "скоро"], MAPPING, "Алматы"
    )
    assert row.problems == ["bad_phone", "no_phone"]
    assert row.email == "a@b.kz"
    assert row.note.split("\n") == [
        "Ещё из файла: c@d.kz",
        "Номер не разобран: 952266",
        "Последний контакт: скоро",
    ]
    assert len(row.print) == 32


def test_mobile_phone_goes_first_and_contact_text_is_not_an_address():
    row = importer.parse_row(
        ["1", "Мак", "Олег-закупщик ,000-001", "Олег-закупщик ,000-001, 87010000001"],
        MAPPING,
        "Астана",
    )
    assert row.numbers == ["+77010000001", "+77172000001"]
    assert (row.contact, row.address) == ("Олег-закупщик", "")


def test_row_without_name_takes_the_contact_or_the_phone():
    assert importer.parse_row(["1", "", "Лаура", "87010000001"], MAPPING).name == "Лаура"
    row = importer.parse_row(["1", "", "", "87010000001"], MAPPING)
    assert (row.name, row.problems) == ("+77010000001", ["no_name"])


def test_zero_in_the_name_column_is_not_a_name():
    row = importer.parse_row(["2", "0", "Петр", "87010000001"], MAPPING)
    assert (row.name, row.problems, row.note) == ("Петр", ["no_name"], "Название в файле: 0")
    assert importer.parse_row(["2", "5 звёзд", "", "87010000001"], MAPPING).name == "5 звёзд"
    assert importer.parse_row(["2", "777", "", "87010000001"], MAPPING).name == "777"


@pytest.mark.parametrize(
    ("text", "city"),
    [
        ("Қарағанды", "Караганда"),
        ("караганды", "Караганда"),
        ("г. Ақтөбе", "Актобе"),
        ("Өскемен", "Усть-Каменогорск"),
        ("Нұр-Сұлтан", "Астана"),
        ("Қызылорда", "Кызылорда"),
        ("Түркістан", "Туркестан"),
        ("Орал", "Уральск"),
        ("Қостанай", "Костанай"),
        ("Көкшетау", "Кокшетау"),
        ("Петропавл", "Петропавловск"),
        ("Ақтау", "Актау"),
        ("Жезқазған", "Жезказган"),
        ("Талдықорған", "Талдыкорган"),
        ("Қонаев", "Конаев"),
        ("Капчагай", "Конаев"),
        ("Екібастұз", "Экибастуз"),
        ("Теміртау", "Темиртау"),
        ("Қаскелең", "Каскелен"),
        ("Бурабай", "Бурабай"),  # города нет в списке: остаётся как написан
        ("ұзынағаш", "Ұзынағаш"),
        ("Городец", "Городец"),  # «город» — только целое слово
        ("город Семей", "Семей"),
    ],
)
def test_a_city_has_one_name(text, city):
    """«Қарағанды» и «Караганда» были 2 городами: фильтр и рассылка по региону видели половину
    клиентов, а городской номер не получал код (T62, круг 108)."""
    assert importer.normalize_city(text) == city
    assert importer.normalize_city(city) == city


def test_every_city_with_a_code_has_one_name():
    for city in importer.CITY_CODES:
        assert importer.normalize_city(city.lower()) == city


def test_city_column_wins_over_the_sheet_name():
    mapping = {"name": 0, "city": 1}
    assert importer.parse_row(["Мак", "г. Астана"], mapping, "Алматы").city == "Астана"
    assert importer.parse_row(["Мак", ""], mapping, "Алматы").city == "Алматы"


def test_short_row_and_empty_row():
    assert importer.parse_row(["1", "Ромашка"], MAPPING).problems == ["no_phone"]
    assert importer.parse_row(["1", "", "", "", "пекарня"], MAPPING).problems == ["empty"]


def row(name="", phones=(), city="", bin="", mark=""):
    return Parsed(
        name=name,
        key=importer.name_key(name),
        phones=[{"number": phone, "kind": "mobile", "label": ""} for phone in phones],
        city=city,
        bin=bin,
        print=mark,
    )


def test_plan_merges_by_phone_inside_the_file():
    steps = plan(
        [(0, row("Ромашка", ["+71"])), (1, row("Ромашка 2", ["+72", "+71"]))], {}, {}, {}, {}
    )
    assert (steps[0].action, steps[1].action, steps[1].target) == ("new", "merge_file", "0")
    assert steps[1].matched_by == "phone"


def test_plan_merges_with_the_database_by_phone_then_by_bin():
    rows = [(0, row("А", ["+71"])), (1, row("Б", ["+79"], bin="111111111111"))]
    steps = plan(rows, {"+71": 10}, {"111111111111": 20}, {}, {})
    assert (steps[0].action, steps[0].target, steps[0].matched_by) == (
        "merge_existing",
        "10",
        "phone",
    )
    assert (steps[1].action, steps[1].target, steps[1].matched_by) == (
        "merge_existing",
        "20",
        "bin",
    )


def test_plan_same_name_never_merges_clients():
    # 2 пекарни с названием «Пекарня» в 1 городе — 2 клиента. Вторая строка получает метку.
    rows = [
        (0, row("Пекарня", [], "Алматы", mark="a")),
        (1, row("Пекарня", [], "Алматы", mark="b")),
    ]
    steps = plan(rows, {}, {}, {}, {})
    assert (steps[1].action, steps[1].twin) == ("new", "file:0")
    assert plan(rows[:1], {}, {}, {}, {("пекарня", "Алматы"): 7})[0].twin == "db:7"


def test_plan_same_row_without_phone_is_recognised_by_its_print():
    rows = [
        (0, row("Пекарня", [], "Алматы", mark="a")),
        (1, row("Пекарня", [], "Алматы", mark="a")),
    ]
    steps = plan(rows, {}, {}, {}, {})
    assert (steps[1].action, steps[1].matched_by, steps[1].target) == ("merge_file", "row", "0")
    again = plan(rows[:1], {}, {}, {"a": 5}, {})
    assert (again[0].action, again[0].target) == ("merge_existing", "5")


def test_plan_phone_of_another_client_is_a_conflict():
    # Строка относится к клиенту 10 по первому телефону. Второй телефон принадлежит клиенту 20.
    steps = plan([(0, row("А", ["+71", "+72"]))], {"+71": 10, "+72": 20}, {}, {}, {})
    assert (steps[0].target, steps[0].conflicts) == ("10", ["+72"])


def test_plan_new_phone_of_a_database_client_is_remembered():
    # Строка 0 даёт клиенту 10 новый телефон +72. Строка 1 с этим телефоном идёт к клиенту 10.
    rows = [(0, row("А", ["+71", "+72"])), (1, row("Б", ["+72"]))]
    steps = plan(rows, {"+71": 10}, {}, {}, {})
    assert (steps[1].action, steps[1].target) == ("merge_existing", "10")


def test_plan_skips_empty_rows():
    assert plan([(0, Parsed(problems=["empty"]))], {}, {}, {}, {})[0].action == "skip"
