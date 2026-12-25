"""Разбор файла клиентов. Функции этого файла не трогают базу данных.

Порядок: read_book -> build_table -> parse_row -> plan.
Правило: текст из файла не теряется. Что система не поняла, она кладёт в заметку.
"""

import csv
import hashlib
import io
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import date, datetime

from config.text import ascii_digits, file_text, fold, number_text

MAX_ROWS = 20_000
MAX_SCAN = 200_000  # столько строк книги читаем, вместе с пустыми
FIELDS = (
    "name", "contact", "phone", "city", "address", "activity", "status", "last_contact",
    "next_contact", "task_status", "manager", "note", "bin", "email",
)  # fmt: skip
SYNONYMS = {
    "name": [
        "организация", "наименование", "название", "клиент", "компания", "контрагент",
        "покупатель", "фирма",
    ],
    "phone": [
        "телефон адрес", "телефон", "тел", "whatsapp", "ватсап", "вотсап", "сотовый",
        "мобильный", "номер телефона", "номер",
    ],
    "contact": ["контактное лицо", "контакт", "фио", "имя", "представитель"],
    "city": ["город", "населенный пункт", "регион", "область"],
    "bin": ["бин", "иин", "бин иин", "иин бин"],
    "address": ["адрес"],
    "activity": [
        "деятельность компании", "деятельность", "вид деятельности", "тип клиента", "тип",
        "категория", "сегмент",
    ],
    "status": ["статус клиента", "статус"],
    "last_contact": ["дата последнего контакта", "последний контакт"],
    "next_contact": ["дата следующего контакта", "следующий контакт"],
    "task_status": ["статус задачи"],
    "note": ["комментарии с датой", "комментарии", "комментарий", "примечание", "заметка"],
    "manager": ["исполнитель", "менеджер", "ответственный"],
    "email": ["email", "e mail", "почта", "электронная почта"],
}  # fmt: skip
# Ключ — без казахских букв: «Қарағанды» и «Караганда» — 1 город (T62, круг 108).
CITIES = {
    "алматы": "Алматы", "алма ата": "Алматы", "алмата": "Алматы",
    "астана": "Астана", "нур султан": "Астана", "нурсултан": "Астана",
    "шымкент": "Шымкент", "чимкент": "Шымкент",
    "караганда": "Караганда", "караганды": "Караганда",
    "актобе": "Актобе", "актюбинск": "Актобе", "атырау": "Атырау", "актау": "Актау",
    "костанай": "Костанай", "кустанай": "Костанай", "кокшетау": "Кокшетау",
    "петропавловск": "Петропавловск", "петропавл": "Петропавловск", "павлодар": "Павлодар",
    "кызылорда": "Кызылорда", "кзылорда": "Кызылорда", "тараз": "Тараз", "семей": "Семей",
    "талдыкорган": "Талдыкорган", "туркестан": "Туркестан", "туркистан": "Туркестан",
    "уральск": "Уральск", "орал": "Уральск", "жезказган": "Жезказган", "рудный": "Рудный",
    "темиртау": "Темиртау", "экибастуз": "Экибастуз", "екибастуз": "Экибастуз",
    "щучинск": "Щучинск", "конаев": "Конаев", "капчагай": "Конаев", "капшагай": "Конаев",
    "каскелен": "Каскелен", "жанаозен": "Жанаозен",
    "усть каменогорск": "Усть-Каменогорск", "оскемен": "Усть-Каменогорск",
    "бишкек": "Бишкек",
}  # fmt: skip
# Код города для местного номера. Код и номер вместе дают 10 цифр.
CITY_CODES = {
    "Алматы": "727", "Астана": "7172", "Караганда": "7212", "Павлодар": "7182",
    "Петропавловск": "7152", "Кокшетау": "7162", "Шымкент": "7252", "Актобе": "7132",
    "Актау": "7292", "Атырау": "7122", "Кызылорда": "7242", "Тараз": "7262",
    "Талдыкорган": "7282", "Усть-Каменогорск": "7232", "Семей": "7222", "Костанай": "7142",
    "Жезказган": "7102", "Рудный": "71431", "Темиртау": "7213", "Уральск": "7112",
    "Экибастуз": "7187", "Щучинск": "71636",
}  # fmt: skip
MOBILE_CODES = {
    "700", "701", "702", "703", "704", "705", "706", "707", "708", "709", "747", "750", "751",
    "760", "761", "762", "763", "764", "771", "775", "776", "777", "778",
}  # fmt: skip
# Замечания к строке. Экран берёт текст каждого кода из strings.ts.
PROBLEMS = (
    "empty", "no_phone", "no_name", "bad_phone", "bad_bin", "phone_conflict",
    "possible_duplicate", "bad_date", "unknown_manager",
)  # fmt: skip
LEGAL_FORMS = {"тоо", "ип", "ао", "чп", "кх", "ооо", "llp", "тдо"}
SHEET_NOT_CITY = {"лист", "sheet", "клиенты", "база", "прайс", "данные"}
STATUS_WORDS = [
    ("отказ", "refused"),
    ("работа", "active"),
    ("сделал", "active"),
    ("ожида", "waiting"),
    ("обработк", "in_progress"),
]
# «мар» стоит раньше, чем «ма»: «марта» — март, «мая» и «май» — май.
MONTHS = ["янв", "фев", "мар", "апр", "ма", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"]
ADDRESS_WORDS = {
    "ул", "улица", "пр", "проспект", "мкр", "мн", "м", "д", "дом", "уг", "угол", "тракт", "г",
    "район", "участок", "этаж", "павильон", "рынок", "базар", "офис", "кв", "тц", "бц", "трц",
    "село", "пос", "корпус", "цех", "точка",
}  # fmt: skip
LABEL_NOISE = {"тел", "т", "моб", "сот", "номер", "whatsapp", "ватсап", "вотсап", "wa"}
FAX_WORDS = {"ф", "факс", "fax"}

CHAR_FIX = str.maketrans({"\xa0": " ", "​": "", "‒": "-", "–": "-", "—": "-", "‑": "-"})
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# wa.me/77010000001, api.whatsapp.com/send?phone=%2B77010000001&text=…
WHATSAPP_LINK = re.compile(
    r"(?:https?://)?(?:www\.)?"
    r"(?:wa\.me/|(?:api|web)\.whatsapp\.com/send/?\?(?:\S*&)?phone=)(?:\+|%2B)?(\d{10,15})\S*",
    re.IGNORECASE,
)
LINK = re.compile(r"(?:https?://|www\.)\S+|\b[\w-]+\.(?:kz|com|ru|net|org)\b(?:/\S*)?", re.I)
# Номер: цифры, скобки, дефисы и 1–2 пробела внутри. 3 пробела и буква делят номера.
NUMBER = re.compile(r"\+?[\d(](?:[\d()\-]| {1,2}(?=[\d(]))*\d")
DATE_DMY = re.compile(r"(?<!\d)(\d{1,2})[./-]+(\d{1,2})[./-]+(\d{4}|\d{2})(?!\d)")
DATE_WORD = re.compile(r"(?<!\d)(\d{1,2})[.\s]+([а-я]{3,})\.?\s+(\d{4})(?:\s*г\.?)?", re.I)
DATE_ISO = re.compile(r"^(\d{4})-(\d\d)-(\d\d)(?:[ T][\d:.]+)?")


class TableError(Exception):
    """Файл нельзя прочитать. Поле code — код ошибки для экрана."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


# --- Чтение файла -----------------------------------------------------------------


def cell_text(value) -> str:
    """Значение ячейки как строка. Число 87011234567.0 становится «87011234567»."""
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).translate(CHAR_FIX).strip()


def _values(sheet):
    return sheet.iter_rows(values_only=True)


@dataclass
class Sheet:
    name: str
    rows: list[tuple[int, list[str]]]  # номер строки в листе и ячейки


def read_book(data: bytes, file_name: str) -> list[Sheet]:
    """Читает .xlsx или .csv. Отдаёт листы с непустыми строками и их номерами в файле."""
    lowered = file_name.lower()
    if lowered.endswith(".xlsx"):
        from openpyxl import load_workbook

        try:
            book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        except Exception as problem:  # любой сбой чтения значит плохой файл
            raise TableError("bad_file") from problem
        sources = [
            (sheet.title.strip(), (list(map(cell_text, row)) for row in _values(sheet)))
            for sheet in book.worksheets
        ]
    elif lowered.endswith(".csv"):
        text = file_text(data)
        if text is None:
            raise TableError("bad_file")
        delimiter = max(";,\t", key=text.split("\n", 1)[0].count)
        reader = csv.reader(io.StringIO(text), delimiter=delimiter)
        sources = [("", ([cell_text(cell) for cell in row] for row in reader))]
    elif lowered.endswith(".xls"):
        raise TableError("xls_not_supported")
    else:
        raise TableError("bad_file_type")
    sheets, scanned, kept = [], 0, 0
    for name, source in sources:
        rows = []
        for number, row in enumerate(source, start=1):
            scanned += 1
            if scanned > MAX_SCAN:
                raise TableError("too_many_rows")
            while row and not row[-1]:
                row.pop()
            # Строка только с порядковым номером — пустая строка шаблона.
            if not any(cell for cell in row if number_text(cell, 6) is None):
                continue
            rows.append((number, row))
            kept += 1
            if kept > MAX_ROWS + len(sources):  # запас на строки заголовков
                raise TableError("too_many_rows")
        if rows:
            sheets.append(Sheet(name, rows))
    if not sheets:
        raise TableError("empty_file")
    return sheets


# --- Заголовок и колонки -------------------------------------------------------------


def clean(text: str) -> str:
    """Нижний регистр, «ё» как «е», знаки как пробел."""
    # NFKC превращает фигурные буквы «𝙍𝙚𝙨𝙩𝙖𝙪𝙧𝙖𝙣𝙩» в обычные «Restaurant».
    lowered = unicodedata.normalize("NFKC", text).lower().replace("ё", "е")
    return " ".join(re.sub(r"[^0-9a-zа-яәғқңөұүһі]+", " ", lowered).split())


def header_score(cell: str, field_name: str) -> int:
    text = clean(cell)
    if not text:
        return 0
    best = 0
    for word in SYNONYMS[field_name]:
        if text == word:
            best = max(best, 3 + len(word))
        elif text.startswith(word + " ") or text.endswith(" " + word):
            best = max(best, 2 + len(word))
        elif f" {word} " in f" {text} ":
            best = max(best, 1 + len(word))
    return best


def guess_mapping(header: list[str]) -> dict[str, int | None]:
    """Для каждого поля ищет лучшую колонку. 1 колонка служит 1 полю.

    Длинное слово сильнее короткого: «статус задачи» побеждает «статус».
    """
    scores = sorted(
        (
            (header_score(cell, name), -index, name)
            for index, cell in enumerate(header)
            for name in FIELDS
        ),
        reverse=True,
    )
    mapping: dict[str, int | None] = dict.fromkeys(FIELDS)
    used = set()
    for score, negative_index, name in scores:
        index = -negative_index
        if score and mapping[name] is None and index not in used:
            mapping[name] = index
            used.add(index)
    return mapping


def find_header(rows: list[tuple[int, list[str]]]) -> int | None:
    """Место строки заголовка в списке rows: ищем среди первых 20 строк.

    Заголовок — строка, где есть колонка названия или телефона. Нет такой строки — None.
    """
    best_index, best_count = None, 0
    for index, (_, row) in enumerate(rows[:20]):
        found = guess_mapping(row)
        if found["name"] is None and found["phone"] is None:
            continue
        count = sum(value is not None for value in found.values())
        if count > best_count:
            best_index, best_count = index, count
    if best_index is None and len(rows) > 1 and not _has_number(rows[0][1]):
        # Слова заголовка незнакомы. Строка без чисел над строками с числами — тоже заголовок.
        if any(_has_number(cells) for _, cells in rows[1:20]):
            return 0
    return best_index


def _has_number(cells: list[str]) -> bool:
    return any(len(ascii_digits(cell)) >= 5 for cell in cells)


def guess_by_content(rows: list[list[str]], width: int) -> dict[str, int | None]:
    """Файл без заголовка: ищет колонку телефонов и колонку названий по содержимому."""
    mapping: dict[str, int | None] = dict.fromkeys(FIELDS)
    sample = rows[:200]
    if not sample:
        return mapping
    phone_share, text_share = [], []
    for index in range(width):
        cells = [row[index] for row in sample if index < len(row) and row[index]]
        phones = sum(1 for cell in cells if extract(cell).phones)
        texts = sum(1 for cell in cells if re.search(r"[^\W\d_]{3,}", cell))
        phone_share.append(phones / len(sample))
        text_share.append((texts - phones) / len(sample))
    best_phone = max(range(width), key=lambda index: phone_share[index])
    if phone_share[best_phone] >= 0.5:
        mapping["phone"] = best_phone
    others = [index for index in range(width) if index != mapping["phone"]]
    if others:
        best_text = max(others, key=lambda index: (text_share[index], -index))
        if text_share[best_text] >= 0.5:
            mapping["name"] = best_text
    return mapping


@dataclass
class Table:
    """Все листы книги в 1 наборе колонок."""

    columns: list[str]
    mapping: dict
    rows: list[tuple[str, int, list[str]]]  # лист, номер строки, ячейки
    sheets: list[dict]  # имя, число строк, найден ли заголовок


def build_table(sheets: list[Sheet]) -> Table:
    """Находит заголовок каждого листа и сводит листы к колонкам главного листа."""
    headers = {id(sheet): find_header(sheet.rows) for sheet in sheets}
    with_header = [sheet for sheet in sheets if headers[id(sheet)] is not None]
    main = max(with_header or sheets, key=lambda sheet: len(sheet.rows))
    columns = list(main.rows[headers[id(main)]][1]) if with_header else []
    keys = {
        clean(title): index for index, title in reversed(list(enumerate(columns))) if clean(title)
    }
    rows, report = [], []
    for sheet in sheets:
        at = headers[id(sheet)]
        body = sheet.rows if at is None else sheet.rows[at + 1 :]
        target: dict[int, int] = {}
        if at is not None:
            for index, title in enumerate(sheet.rows[at][1]):
                key = clean(title)
                if key in keys:
                    target[index] = keys[key]
                elif key:
                    columns.append(title)
                    keys[key] = target[index] = len(columns) - 1
        for number, cells in body:
            out: list[str] = []
            for index, cell in enumerate(cells):
                place = target.get(index, index)
                if cell:
                    out.extend([""] * (place + 1 - len(out)))
                    # 2 ячейки листа попали в 1 колонку: текст не теряем.
                    out[place] = f"{out[place]} {cell}".strip()
            rows.append((sheet.name, number, out))
        report.append({"name": sheet.name, "rows": len(body), "header": at is not None})
    width = max([len(columns), *(len(cells) for _, _, cells in rows)], default=0)
    columns += [""] * (width - len(columns))
    if with_header:
        mapping = guess_mapping(columns)
    else:
        mapping = guess_by_content([cells for _, _, cells in rows], width)
    return Table(columns, mapping, rows, report)


# --- Разбор ячеек ---------------------------------------------------------------------


@dataclass
class Extract:
    phones: list[dict] = field(default_factory=list)  # number, kind, label
    emails: list[str] = field(default_factory=list)
    links: list[str] = field(default_factory=list)
    rest: str = ""  # текст, который остался после телефонов, почты и ссылок
    loose: list[str] = field(default_factory=list)  # цифры, которые система не разобрала


def phone_from_digits(digits: str, plus: bool, city: str) -> tuple[str, str] | None:
    """Номер и вид («mobile» или «landline») по цифрам. Плохие цифры — None."""
    if len(digits) == 12 and digits.startswith("87"):
        digits = digits[1:]  # «8 7 701 …»: человек набрал и 8, и 7
    national = ""
    if len(digits) == 11 and digits[0] in "78":
        national = digits[1:]
    elif len(digits) == 10 and digits[0] in "79" and not plus:
        national = digits
    elif 5 <= len(digits) <= 7 and not plus:
        code = CITY_CODES.get(normalize_city(city), "")
        if len(code) + len(digits) != 10:
            return None
        return "+7" + code + digits, "landline"
    if national:
        if national[0] == "9" or national[:3] in MOBILE_CODES:
            return "+7" + national, "mobile"
        if national[0] == "7":
            return "+7" + national, "landline"
        return None
    if plus and 11 <= len(digits) <= 15 and digits[0] != "7":
        return "+" + digits, "mobile"
    return None


def _label(piece: str) -> str | None:
    """Подпись телефона из соседнего текста: имя или должность. Адрес — None."""
    text = piece.strip(" .:-()")
    words = clean(text).split()
    if not words:
        return ""
    words = [word for word in words if word not in LABEL_NOISE]
    if not words:
        return ""
    if all(word in FAX_WORDS for word in words):
        return "факс"
    if len(words) > 4 or len(text) > 40 or re.search(r"\d", text):
        return None
    if any(word in ADDRESS_WORDS for word in words):
        return None
    return text


def open_whatsapp(text: str) -> str:
    """Ссылка WhatsApp → номер из неё: клиент присылает ссылку, а не цифры (T68)."""
    return WHATSAPP_LINK.sub(r" +\1, ", text)


def extract(text: str, city: str = "") -> Extract:
    """Делит ячейку на телефоны с подписями, почту, ссылки и остаток текста."""
    found = Extract()
    text = open_whatsapp(text.translate(CHAR_FIX))
    found.emails = EMAIL.findall(text)
    text = EMAIL.sub(" , ", text)
    found.links = [link.rstrip(".,;") for link in LINK.findall(text)]
    text = LINK.sub(" , ", text)
    rest: list[str] = []
    for segment in re.split(r"[,;\n]", text):
        pieces: list[list] = []  # [вид, текст]: «text», «phone» или «label»
        cursor = 0
        for match in NUMBER.finditer(segment):
            raw = match.group()
            digits = ascii_digits(raw)
            if len(digits) < 5:
                continue
            plus = raw.startswith("+")
            phone, tail = phone_from_digits(digits, plus, city), ""
            if phone is None and len(digits) > 11:
                head = phone_from_digits(digits[:11], plus, city) if digits[0] in "78" else None
                last = phone_from_digits(digits[-11:], plus, city) if len(digits) <= 13 else None
                if head and head[1] == "mobile":
                    phone, tail = head, digits[11:]  # «8 747 160 05 53 0533»
                elif last and last[1] == "mobile":
                    phone = last  # «1)8-701-740-0251»
            if phone is None:
                continue  # цифры остаются в тексте
            pieces.append(["text", segment[cursor : match.start()]])
            pieces.append(["phone", phone])
            cursor = match.end()
            if tail:
                pieces.append(["text", tail])
        pieces.append(["text", segment[cursor:]])
        # Подпись стоит перед номером («Жанна 8701…») или после него («8701… Серик»).
        # Сегмент начинается с подписи — значит, подписи стоят перед номерами.
        at = [index for index, piece in enumerate(pieces) if piece[0] == "phone"]
        lead = pieces[at[0] - 1][1] if at else ""
        before = bool(lead.strip(" .:-()")) and _label(lead) is not None
        labels = dict.fromkeys(at, "")
        for order, index in enumerate(at):
            near = index - 1 if before else index + 1
            candidate = _label(pieces[near][1])
            if candidate is None:
                continue  # адрес или длинный текст: остаётся в тексте
            pieces[near][0] = "label"
            # «факс» между 2 номерами относится к номеру после слова.
            if candidate == "факс" and not before and order + 1 < len(at):
                labels[at[order + 1]] = candidate
            elif candidate:
                labels[index] = labels[index] or candidate
        for index in at:
            number, phone_kind = pieces[index][1]
            if number not in [item["number"] for item in found.phones]:
                found.phones.append(
                    {"number": number, "kind": phone_kind, "label": labels[index][:120]}
                )
        for kind, value in pieces:
            if kind != "text":
                continue
            piece = " ".join(value.split()).strip(" .:;-()")
            if not piece:
                continue
            if re.search(r"[^\W\d_]{2,}", piece):
                rest.append(piece)
            elif len(ascii_digits(piece)) >= 4:
                found.loose.append(piece)  # «952266»: номер без кода города
            else:
                rest.append(piece)
    found.rest = ", ".join(rest)
    return found


def name_key(name: str) -> str:
    return " ".join(word for word in clean(name).split() if word not in LEGAL_FORMS)


def normalize_city(text: str) -> str:
    stripped = re.sub(r"^\s*(г\.|город\b|с\.|село\b|пос\.)\s*", "", text.strip(), flags=re.I)
    key = fold(clean(stripped))
    if not key:
        return ""
    return CITIES.get(key, " ".join(word[:1].upper() + word[1:] for word in stripped.split()))


def city_from_sheet(name: str) -> str:
    """Город из имени листа. «Лист1» и «Клиенты» — не города."""
    key = clean(name)
    if not key or re.sub(r"[\d ]", "", key) in SHEET_NOT_CITY:
        return ""
    return normalize_city(name)


def parse_status(text: str) -> str:
    key = clean(text)
    for word, code in STATUS_WORDS:
        if word in key:
            return code
    return ""


def parse_date(text: str) -> tuple[str, str]:
    """Дата в виде ГГГГ-ММ-ДД и остаток текста. Нет даты — пустая строка и весь текст."""
    text = " ".join(text.split())
    for pattern in (DATE_ISO, DATE_DMY, DATE_WORD):
        match = pattern.search(text)
        if not match:
            continue
        first, second, third = match.groups()
        try:
            if pattern is DATE_ISO:
                found = date(int(first), int(second), int(third))
            elif pattern is DATE_DMY:
                year = int(third) + (2000 if len(third) == 2 else 0)
                found = date(year, int(second), int(first))
            else:
                word = second.lower()
                month = next(
                    (number for number, stem in enumerate(MONTHS, 1) if word.startswith(stem)), 0
                )
                found = date(int(third), month, int(first))
        except ValueError:
            continue
        rest = (text[: match.start()] + " " + text[match.end() :]).strip(" .,;-")
        return found.isoformat(), " ".join(rest.split())
    return "", text


def broken_date(text: str) -> bool:
    """В тексте стоит дата, которой нет в календаре: «31.02.2026» (T62, круг 77)."""
    found = any(pattern.search(text) for pattern in (DATE_ISO, DATE_DMY, DATE_WORD))
    return found and not parse_date(text)[0]


@dataclass
class Parsed:
    name: str = ""
    key: str = ""
    phones: list[dict] = field(default_factory=list)
    contact: str = ""
    city: str = ""
    bin: str = ""
    address: str = ""
    email: str = ""
    site: str = ""
    activity: str = ""
    status: str = ""
    status_text: str = ""
    last_contact: str = ""
    next_contact: str = ""
    next_step: str = ""
    task_status: str = ""
    note: str = ""
    manager: str = ""
    print: str = ""  # отпечаток строки без телефона и БИН
    problems: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return asdict(self)

    @property
    def numbers(self) -> list[str]:
        return [phone["number"] for phone in self.phones]


def parse_row(cells: list[str], mapping: dict, sheet_city: str = "") -> Parsed:
    def value(name: str) -> str:
        index = mapping.get(name)
        return " ".join(cells[index].split()) if index is not None and index < len(cells) else ""

    def raw(name: str) -> str:
        index = mapping.get(name)
        return cells[index] if index is not None and index < len(cells) else ""

    row = Parsed(
        name=value("name")[:255],
        city=(normalize_city(value("city")) or sheet_city)[:120],
        activity=value("activity")[:255],
        status_text=value("status")[:80],
        task_status=value("task_status")[:80],
        manager=value("manager")[:120],
    )
    row.status = parse_status(row.status_text)
    notes = [value("note")] if value("note") else []
    in_phone = extract(raw("phone"), row.city)
    in_contact = extract(raw("contact"), row.city)
    in_email = extract(raw("email"), row.city)
    for source in (in_phone, in_contact):
        for phone in source.phones:
            if phone["number"] not in row.numbers:
                row.phones.append(phone)
    row.phones.sort(key=lambda phone: phone["kind"] != "mobile")  # мобильный номер — первый
    # Имя ушло в подпись телефона («Марат 8701…»): контактное лицо берём из подписей.
    labels = dict.fromkeys(p["label"] for p in in_contact.phones if p["label"] != "факс")
    row.contact = (in_contact.rest or ", ".join(filter(None, labels)))[:255]
    # Текст колонки телефона, который повторяет контактное лицо, в адрес не идёт.
    known = clean(row.contact)
    place = [part for part in in_phone.rest.split(", ") if part and clean(part) not in known]
    row.address = ", ".join([*filter(None, [value("address")]), *place])[:255]
    emails = in_email.emails + in_phone.emails + in_contact.emails
    links = in_phone.links + in_contact.links
    row.email = emails[0][:120] if emails else ""
    row.site = links[0][:200] if links else ""
    extra = emails[1:] + links[1:] + ([in_email.rest] if in_email.rest else [])
    if extra:
        notes.append("Ещё из файла: " + ", ".join(extra))
    loose = in_phone.loose + in_contact.loose
    if loose:
        row.problems.append("bad_phone")
        notes.append("Номер не разобран: " + ", ".join(loose))
    row.last_contact, left = parse_date(value("last_contact"))
    if left:
        notes.append("Последний контакт: " + left)
    row.next_contact, row.next_step = parse_date(value("next_contact"))
    row.next_step = row.next_step[:255]
    if broken_date(value("last_contact")) or broken_date(value("next_contact")):
        row.problems.append("bad_date")
    digits = ascii_digits(value("bin"))
    if len(digits) == 12:
        row.bin = digits
    elif digits:
        row.problems.append("bad_bin")
        notes.append("БИН из файла: " + value("bin"))
    row.note = "\n".join(notes)
    if not any([row.name, row.phones, row.contact, row.address, row.email]):
        row.problems = ["empty"]
        return row
    if not row.phones:
        row.problems.append("no_phone")
    if row.name and not re.search(r"[^\W\d_]", row.name) and len(row.name) < 3:
        # «0» или «-» в колонке названия — не название. Текст уходит в заметку.
        row.note = (row.note + "\nНазвание в файле: " + row.name).strip()
        row.name = ""
    if not row.name:
        row.problems.append("no_name")
        row.name = (row.contact or (row.numbers[0] if row.phones else row.address))[:255]
    row.key = name_key(row.name) or clean(row.name)
    if not row.phones and not row.bin:
        parts = [row.key, row.city, clean(row.contact), clean(row.address), clean(row.activity)]
        row.print = hashlib.sha256("|".join(parts).encode()).hexdigest()[:32]
    return row


# --- План загрузки ---------------------------------------------------------------------


@dataclass
class Step:
    """Что загрузка сделает со строкой."""

    action: str  # new, merge_existing, merge_file, skip
    matched_by: str = ""  # phone, bin, row
    target: str = ""  # id клиента в базе или место строки-владельца в файле
    conflicts: list[str] = field(default_factory=list)  # телефоны другого клиента
    twin: str = ""  # похожий клиент: «db:<id>» или «file:<место строки>»


def plan(
    rows: list[tuple[int, Parsed]], by_phone: dict, by_bin: dict, by_print: dict, by_key: dict
) -> dict[int, Step]:
    """Решает судьбу каждой строки. Словари by_* дают id клиента в базе.

    Пара строки: телефон, затем БИН. Строка без телефона и БИН сливается только
    с такой же строкой (отпечаток). Одинаковое название не сливает клиентов:
    2 пекарни с названием «Пекарня» — 2 клиента. Такая строка получает метку twin.
    Название сравнивается без казахских букв: «Нан уйи» похож на «Нан Үйі».
    Владелец клиента — пара («db», id клиента) или («file», место строки).
    """
    phone_owner = {phone: ("db", client_id) for phone, client_id in by_phone.items()}
    bin_owner = {value: ("db", client_id) for value, client_id in by_bin.items()}
    print_owner = {value: ("db", client_id) for value, client_id in by_print.items()}
    key_owner = {
        (fold(name), fold(city)): ("db", client_id) for (name, city), client_id in by_key.items()
    }
    steps: dict[int, Step] = {}

    for place, row in rows:
        if row.problems == ["empty"]:
            steps[place] = Step("skip")
            continue
        key = (fold(row.key), fold(row.city))
        owner, matched_by = None, ""
        for number in row.numbers:
            if number in phone_owner:
                owner, matched_by = phone_owner[number], "phone"
                break
        if owner is None and row.bin in bin_owner:
            owner, matched_by = bin_owner[row.bin], "bin"
        if owner is None and row.print in print_owner:
            owner, matched_by = print_owner[row.print], "row"
        if owner is None:
            step = Step("new")
            if key in key_owner:
                step.twin = f"{key_owner[key][0]}:{key_owner[key][1]}"
            owner = ("file", place)
        else:
            action = "merge_existing" if owner[0] == "db" else "merge_file"
            step = Step(action, matched_by, str(owner[1]))
        for number in row.numbers:
            if phone_owner.setdefault(number, owner) != owner:
                step.conflicts.append(number)
        if row.bin:
            bin_owner.setdefault(row.bin, owner)
        if row.print:
            print_owner.setdefault(row.print, owner)
        key_owner.setdefault(key, owner)
        steps[place] = step
    return steps
