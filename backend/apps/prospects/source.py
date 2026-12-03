"""Файл компаний для поиска (S78): выгрузка 2ГИС (Excel) или CSV. Только чтение строк."""

import csv
import io
import re
from decimal import Decimal, InvalidOperation

# Те же пределы и коды ошибок, что у загрузки клиентов из Excel: 1 текст ошибки на экране.
MAX_FILE = 10 * 1024 * 1024
MAX_ROWS = 20000

# Заголовок файла → поле. Колонки выгрузки 2ГИС и простые названия.
HEADERS = {
    "название": "name",
    "компания": "name",
    "name": "name",
    "рубрика 2гис": "rubric",
    "рубрика": "rubric",
    "категория": "category",
    "индустрия": "industry",
    "телефон": "phone",
    "phone": "phone",
    "whatsapp": "whatsapp",
    "instagram": "instagram",
    "почта": "email",
    "email": "email",
    "e-mail": "email",
    "сайт": "site",
    "site": "site",
    "адрес": "address",
    "город": "city",
    "city": "city",
    "рейтинг": "rating",
    "отзывов": "reviews",
    "отзывы": "reviews",
    "подписчиков": "followers",
    "подписчики": "followers",
    "филиалов": "branches",
    "2гис": "link",
    "ссылка": "link",
}


class FileError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _text(value) -> str:
    return " ".join(str(value or "").split())


def _number(value) -> int | None:
    digits = re.sub(r"\D", "", str(value if value is not None else ""))
    return int(digits) if digits and len(digits) <= 9 else None


def _rating(value) -> Decimal | None:
    try:
        rating = Decimal(str(value).replace(",", ".")) if value not in (None, "") else None
    except InvalidOperation:
        return None
    return rating if rating is not None and Decimal(0) <= rating <= Decimal(5) else None


def _handle(value) -> str:
    """Instagram: ник из ссылки или из «@ника». Ссылка не на Instagram — пусто."""
    text = _text(value)
    found = re.search(r"instagram\.com/([A-Za-z0-9._]{1,30})", text)
    if found:
        return found.group(1).lower()
    text = text.removeprefix("@")
    return text.lower() if re.fullmatch(r"[A-Za-z0-9._]{1,30}", text) else ""


def _row(head: list[str], values) -> dict | None:
    raw = {}
    for name, value in zip(head, values, strict=False):
        if name and name not in raw:
            raw[name] = value
    name = _text(raw.get("name"))[:200]
    if not name:
        return None
    rubric = ", ".join(_text(raw.get(key)) for key in ("rubric", "category", "industry")
                       if _text(raw.get(key)))  # fmt: skip
    return {
        "name": name,
        "rubric": rubric[:300],
        "phone": _text(raw.get("phone"))[:60],
        "whatsapp": _text(raw.get("whatsapp"))[:60],
        "instagram": _handle(raw.get("instagram")),
        "email": _text(raw.get("email")).lower()[:200],
        "site": _text(raw.get("site"))[:300],
        "address": _text(raw.get("address"))[:300],
        "city": _text(raw.get("city"))[:80],
        "rating": _rating(raw.get("rating")),
        "reviews": _number(raw.get("reviews")),
        "followers": _number(raw.get("followers")),
        "branches": _number(raw.get("branches")),
        "link": _text(raw.get("link"))[:300],
    }


def _table(rows) -> list[dict] | None:
    """Строки 1 листа: первая строка — заголовки. Лист без колонки «Название» — None."""
    head = None
    found = []
    for values in rows:
        if head is None:
            head = [HEADERS.get(_text(value).lower(), "") for value in values]
            if "name" not in head:
                return None
            continue
        row = _row(head, values)
        if row is not None:
            found.append(row)
    return found


def read(name: str, data: bytes) -> list[dict]:
    """Строки файла. Excel: все листы (2ГИС кладёт рубрики на разные листы). CSV: 1 таблица."""
    if len(data) > MAX_FILE:
        raise FileError("file_too_large")
    lower = name.lower()
    if lower.endswith(".csv"):
        text = data.decode("utf-8-sig", errors="replace")
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
        except csv.Error:
            raise FileError("bad_file") from None
        tables = [_table(csv.reader(io.StringIO(text), dialect))]
    elif lower.endswith(".xlsx"):
        from openpyxl import load_workbook

        try:
            book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        except Exception:  # noqa: BLE001 — повреждённый файл: 1 понятная ошибка
            raise FileError("bad_file") from None
        tables = [_table(sheet.iter_rows(values_only=True)) for sheet in book.worksheets]
        book.close()
    else:
        raise FileError("bad_file_type")
    if all(table is None for table in tables):
        raise FileError("prospect_no_name")
    rows = [row for table in tables if table for row in table]
    if not rows:
        raise FileError("empty_file")
    if len(rows) > MAX_ROWS:
        raise FileError("too_many_rows")
    return rows
