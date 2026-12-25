"""Выгрузка панели в Excel (S50): плитки, полосы и таблицы панели на 1 листе.

Подписи файла даёт веб-приложение: тексты экрана лежат только в web/src/strings.ts.
Ключ подписи: метрика или столбец; "table:<ключ>", "bar:<ключ>"; "item:<полоса>:<ключ>";
"value:<столбец>:<значение>" для кодов в ячейках; "title", "period", "docs", "panel";
"sheet:onec" — оговорка экрана: обмен с 1С стоит, документов после этого времени в файле нет.
"""

from datetime import date, datetime
from decimal import Decimal

from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

from apps.printing import service as printing

# Единица стоит в формате: ячейка остаётся числом, а «21,5» читается как минуты, а не как дни.
FORMATS = {
    "money": f'{printing.EXCEL_MONEY}" ₸"',
    "count": printing.EXCEL_COUNT,
    "qty": printing.EXCEL_COUNT,
    "percent": '0.0" %"',
    "days": '#,##0.0" дн."',
    "minutes": '#,##0.0" мин"',
    "hours": '#,##0.0" ч"',
    "date": "DD.MM.YYYY",
    "datetime": "DD.MM.YYYY HH:MM",
}
# Ширина столбца в знаках. Первый столбец — имя: товар, клиент, менеджер.
FIRST, TEXT, WIDTHS = 44, 22, {"money": 19, "datetime": 17}
NUMBER = 14
BOLD = Font(bold=True)
TOP = Alignment(vertical="top")
WRAP = Alignment(vertical="top", wrap_text=True)
WRAP_NEXT = Alignment(horizontal="left", vertical="top", wrap_text=True, indent=1)
NUMBER_HEAD = Alignment(horizontal="right", vertical="top", wrap_text=True)


def _label(labels: dict, key: str) -> str:
    return labels.get(key) or key


def _text(labels: dict, column: str, value) -> str:
    text = "" if value is None else str(value)
    return labels.get(f"value:{column}:{text}") or text


def _put(sheet, row: int, column: int, value, kind: str, labels: dict, key: str):
    """Ячейка: число или дата со своим форматом; текст — всегда текст.

    Текст, который начинается с «=», Excel не считает формулой: printing.workbook_bytes."""
    cell = sheet.cell(row, column)
    cell.alignment = TOP
    if kind in FORMATS and isinstance(value, Decimal | int | float | date):
        if isinstance(value, datetime) and value.tzinfo:
            # Excel не хранит часовой пояс: время пишем местное.
            value = timezone.localtime(value).replace(tzinfo=None)
        cell.value = value
        # Количество 6,7 — с дробью, 36 — без: «36,0» в столбце шума не нужно.
        part = kind == "qty" and value != int(value)
        cell.number_format = printing.EXCEL_PART if part else FORMATS[kind]
        return
    if key in ("order", "orders") and str(value).isdecimal():
        # Номер заказа — число: текстом заказ 9 вставал после 10, и Excel метил ячейку ошибкой.
        # Отчёт отдаёт его и числом (order), и строкой: в orders бывает «325, 326».
        cell.value, cell.number_format = int(value), "0"
        return
    cell.value = _text(labels, key, value)


def _head(sheet, row: int, columns: list[dict], labels: dict) -> None:
    """Заголовки таблицы. Длинный переносится: соседний столбец закрывал его конец (T62)."""
    for column, head in enumerate(columns, start=1):
        _put(sheet, row, column, _label(labels, head["key"]), "text", {}, "")
        cell = sheet.cell(row, column)
        cell.font = BOLD
        cell.alignment = NUMBER_HEAD if head["kind"] in FORMATS else _text_side(column)


def _text_side(column: int):
    """Текст переносится по словам. После числа слева нужен зазор: «62 000 ₸По номеру» слипалось."""
    return WRAP if column == 1 else WRAP_NEXT


def _repeated(tables: list[dict], rows: list[int]) -> int | None:
    """Чья шапка повторяется на страницах печати: Excel держит только 1 (T62).

    У таблиц одни столбцы («Что закупить») — шапка первой верна для всех. Столбцы разные —
    последней: Excel ставит шапку только на страницы после неё."""
    if not rows:
        return None
    heads = [[column["key"] for column in table["columns"]] for table in tables]
    return rows[0] if all(head == heads[0] for head in heads) else rows[-1]


def _widths(sheet, tables: list[dict]) -> None:
    """Ширина столбцов по видам значений. Столбец общий у всех таблиц листа: берём большую."""
    sheet.column_dimensions["A"].width = FIRST
    count = max([2, *(len(table["columns"]) for table in tables)])
    for column in range(2, count + 1):
        kinds = [t["columns"][column - 1]["kind"] for t in tables if len(t["columns"]) >= column]
        sizes = [WIDTHS.get(kind, NUMBER if kind in FORMATS else TEXT) for kind in kinds]
        # Плитки листа стоят в столбце B: сумма плитки должна поместиться.
        sizes.append(WIDTHS["money"] if column == 2 else NUMBER)
        sheet.column_dimensions[get_column_letter(column)].width = max(sizes)


def build(panel: dict, labels: dict, *, dated: bool = True) -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.title = printing.sheet_name(_label(labels, "title"))
    _put(sheet, 1, 1, _label(labels, "title"), "text", {}, "")
    sheet.cell(1, 1).font = Font(bold=True, size=14)
    period = f"{panel['end']:%d.%m.%Y}"
    if dated:
        period = f"{panel['start']:%d.%m.%Y} – {period}"
    _put(sheet, 2, 1, f"{_label(labels, 'period')}: {period}", "text", {}, "")
    row = 3
    for key in ("docs", "sheet:onec"):
        if labels.get(key):
            _put(sheet, row, 1, labels[key], "text", {}, "")
            row += 1
    row += 1
    for tile in panel["tiles"]:
        _put(sheet, row, 1, _label(labels, tile["key"]), "text", {}, "")
        _put(sheet, row, 2, tile["value"], tile["kind"], labels, tile["key"])
        row += 1
    for bar in panel["bars"]:
        row += 1
        _put(sheet, row, 1, _label(labels, f"bar:{bar['key']}"), "text", {}, "")
        sheet.cell(row, 1).font = BOLD
        row += 1
        for item in bar["items"]:
            name = labels.get(f"item:{bar['key']}:{item['key']}") or item["key"]
            _put(sheet, row, 1, name, "text", {}, "")
            _put(sheet, row, 2, item["value"], bar["kind"], labels, bar["key"])
            row += 1
    heads: list[int] = []
    for table in panel["tables"]:
        row += 1
        _put(sheet, row, 1, _label(labels, f"table:{table['key']}"), "text", {}, "")
        sheet.cell(row, 1).font = BOLD
        row += 1
        _head(sheet, row, table["columns"], labels)
        heads.append(row)
        for item in table["rows"]:
            row += 1
            for column, head in enumerate(table["columns"], start=1):
                key, kind, value = head["key"], head["kind"], item.get(head["key"])
                _put(sheet, row, column, value, kind, labels, key)
                if kind not in FORMATS:
                    sheet.cell(row, column).alignment = _text_side(column)
        row += 1
    if top := _repeated(panel["tables"], heads):
        sheet.print_title_rows = f"{top}:{top}"
    _widths(sheet, panel["tables"])
    return printing.workbook_bytes(book)
