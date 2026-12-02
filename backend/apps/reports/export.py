"""Выгрузка панели в Excel (S50): плитки, полосы и таблицы панели на 1 листе.

Подписи файла даёт веб-приложение: тексты экрана лежат только в web/src/strings.ts.
Ключ подписи: метрика или столбец; "table:<ключ>", "bar:<ключ>"; "item:<полоса>:<ключ>";
"value:<столбец>:<значение>" для кодов в ячейках; "title", "period", "docs", "panel".
"""

import io
from datetime import date, datetime
from decimal import Decimal

from django.utils import timezone

FORMATS = {
    "money": "# ##0.00",
    "count": "# ##0",
    "percent": '0.0" %"',
    "days": "0.0",
    "minutes": "0.0",
    "hours": "0.0",
    "date": "DD.MM.YYYY",
    "datetime": "DD.MM.YYYY HH:MM",
}
MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _label(labels: dict, key: str) -> str:
    return labels.get(key) or key


def _text(labels: dict, column: str, value) -> str:
    text = "" if value is None else str(value)
    return labels.get(f"value:{column}:{text}") or text


def _put(sheet, row: int, column: int, value, kind: str, labels: dict, key: str):
    """Ячейка: число или дата со своим форматом; текст — всегда текст.

    Текст, который начинается с «=», Excel не считает формулой: тип ячейки — строка."""
    cell = sheet.cell(row, column)
    if kind in FORMATS and isinstance(value, Decimal | int | float | date):
        if isinstance(value, datetime) and value.tzinfo:
            # Excel не хранит часовой пояс: время пишем местное.
            value = timezone.localtime(value).replace(tzinfo=None)
        cell.value = value
        cell.number_format = FORMATS[kind]
        return
    cell.value = _text(labels, key, value)
    cell.data_type = "s"


def build(panel: dict, labels: dict, *, dated: bool = True) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    book = Workbook()
    sheet = book.active
    sheet.title = "1"
    bold = Font(bold=True)
    _put(sheet, 1, 1, _label(labels, "title"), "text", {}, "")
    sheet.cell(1, 1).font = Font(bold=True, size=14)
    period = f"{panel['end']:%d.%m.%Y}"
    if dated:
        period = f"{panel['start']:%d.%m.%Y} – {period}"
    _put(sheet, 2, 1, f"{_label(labels, 'period')}: {period}", "text", {}, "")
    row = 3
    if labels.get("docs"):
        _put(sheet, row, 1, labels["docs"], "text", {}, "")
        row += 1
    row += 1
    for tile in panel["tiles"]:
        _put(sheet, row, 1, _label(labels, tile["key"]), "text", {}, "")
        _put(sheet, row, 2, tile["value"], tile["kind"], labels, tile["key"])
        row += 1
    for bar in panel["bars"]:
        row += 1
        _put(sheet, row, 1, _label(labels, f"bar:{bar['key']}"), "text", {}, "")
        sheet.cell(row, 1).font = bold
        row += 1
        for item in bar["items"]:
            name = labels.get(f"item:{bar['key']}:{item['key']}") or item["key"]
            _put(sheet, row, 1, name, "text", {}, "")
            _put(sheet, row, 2, item["value"], bar["kind"], labels, bar["key"])
            row += 1
    for table in panel["tables"]:
        row += 1
        _put(sheet, row, 1, _label(labels, f"table:{table['key']}"), "text", {}, "")
        sheet.cell(row, 1).font = bold
        row += 1
        for column, head in enumerate(table["columns"], start=1):
            _put(sheet, row, column, _label(labels, head["key"]), "text", {}, "")
            sheet.cell(row, column).font = bold
        for item in table["rows"]:
            row += 1
            for column, head in enumerate(table["columns"], start=1):
                key = head["key"]
                _put(sheet, row, column, item.get(key), head["kind"], labels, key)
        row += 1
    sheet.column_dimensions[get_column_letter(1)].width = 44
    for column in range(2, 9):
        sheet.column_dimensions[get_column_letter(column)].width = 18
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()
