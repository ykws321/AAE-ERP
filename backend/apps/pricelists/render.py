"""Файл прайса: PDF для телефона клиента и Excel для работы с ценами.

Шрифт, деньги, даты и страница PDF — общие для всех файлов: модуль printing.
"""

import textwrap
from decimal import Decimal

from apps.printing import service as printing
from apps.printing.service import CURRENCY, NBSP, day, esc, pack_text

__all__ = ["NBSP", "day", "money", "pack_text"]

MIME = {
    "pdf": printing.PDF,
    "xlsx": printing.XLSX,
}
# Подписи колонок файла. Файл получает клиент: подписи на русском.
HEADS = {
    "code": "Код",
    "article": "Артикул",
    "name": "Товар",
    "pack": "Фасовка",
    "unit": "Ед.",
    "period": "Дата цены",
}
NO_PRICE = "по запросу"
NOTICE = "Цены зависят от курса и прихода товара. Уточняйте цену перед заказом."


def money(value: Decimal | None, currency: str = "") -> str:
    """Цена прайса. Товар без цены получает слова «по запросу»."""
    return NO_PRICE if value is None else printing.money(value, currency)


def _sections(doc: dict) -> list[tuple[str, list[dict]]]:
    """Строки по рубрикам. Прайс по алфавиту — 1 общий раздел без заголовка."""
    if doc.get("sort") == "name":
        return [("", doc["items"])]
    sections: list[tuple[str, list[dict]]] = []
    for item in doc["items"]:
        name = item["group"] or "Без рубрики"
        if not sections or sections[-1][0] != name:
            sections.append((name, []))
        sections[-1][1].append(item)
    return sections


def _heads(doc: dict) -> list[str]:
    columns = doc["columns"]
    heads = [HEADS[name] for name in ("code", "article") if name in columns]
    heads.append(HEADS["name"])
    heads += [HEADS[name] for name in ("pack", "unit") if name in columns]
    heads += [kind["name"] for kind in doc["price_types"]]
    if "period" in columns:
        heads.append(HEADS["period"])
    return heads


def _cells(doc: dict, item: dict, *, numbers: bool) -> list:
    columns = doc["columns"]
    cells = [item[name] for name in ("code", "article") if name in columns]
    cells.append(item["name"])
    cells += [item[name] for name in ("pack", "unit") if name in columns]
    for kind, value in zip(doc["price_types"], item["prices"], strict=True):
        if numbers:
            cells.append(value if value is not None else NO_PRICE)
        else:
            cells.append(money(value, kind["currency"]))
    if "period" in columns:
        cells.append(item["period"] if numbers else day(item["period"]))
    return cells


def _lines(doc: dict) -> list[str]:
    """Строки под заголовком: дата цен, индустрии, скидка, заметка."""
    lines = [f"Цены на {day(doc['price_date'] or doc['made_on'])}"]
    if doc["industries"]:
        lines.append("Для: " + ", ".join(doc["industries"]))
    if Decimal(doc["discount"]):
        lines.append(f"Скидка {money(Decimal(doc['discount']))}% учтена в ценах")
    if doc["note"]:
        lines.append(doc["note"])
    return lines


def pdf(doc: dict) -> bytes:
    from reportlab.lib.units import mm
    from reportlab.platypus import LongTable, Paragraph, Spacer, TableStyle

    look = printing.styles()
    ink, line, band = look["ink"], look["line"], look["band"]
    text, head, title, small = look["text"], look["head"], look["title"], look["small"]

    heads = _heads(doc)
    name_at = heads.index(HEADS["name"])
    width = printing.width()
    fixed = {HEADS["code"]: 18, HEADS["article"]: 22, HEADS["pack"]: 20, HEADS["unit"]: 12,
             HEADS["period"]: 20}  # fmt: skip
    widths = [fixed.get(cell, 26) * mm for cell in heads]
    widths[name_at] = 0
    widths[name_at] = max(width - sum(widths), 50 * mm)
    first_price = len(heads) - len(doc["price_types"]) - (1 if "period" in doc["columns"] else 0)

    rows = [[Paragraph(esc(cell), head) for cell in heads]]
    style = [
        ("LINEBELOW", (0, 0), (-1, 0), 0.8, ink),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("ALIGN", (first_price, 0), (first_price + len(doc["price_types"]) - 1, -1), "RIGHT"),
    ]
    for section, items in _sections(doc):
        if section:
            at = len(rows)
            rows.append([Paragraph(esc(section), head)] + [""] * (len(heads) - 1))
            style += [("SPAN", (0, at), (-1, at)), ("BACKGROUND", (0, at), (-1, at), band)]
        for item in items:
            cells = _cells(doc, item, numbers=False)
            rows.append([Paragraph(esc(cell), text) for cell in cells])
            style.append(("LINEBELOW", (0, len(rows) - 1), (-1, len(rows) - 1), 0.3, line))
    table = LongTable(rows, colWidths=widths, repeatRows=1)
    table.setStyle(TableStyle(style))

    story = [Paragraph(printing.COMPANY, small), Paragraph(esc(doc["title"]), title)]
    story += [Paragraph(esc(row), small) for row in _lines(doc)]
    if doc["manager"]:
        story.append(Paragraph(esc(f"Менеджер: {doc['manager']}"), small))
    story += [Spacer(1, 4 * mm), table]
    return printing.document(doc["title"], story, footer=NOTICE)


def xlsx(doc: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    book = Workbook()
    sheet = book.active
    sheet.title = "Прайс"
    heads = _heads(doc)
    prices = len(doc["price_types"])
    first_price = len(heads) - prices - (1 if "period" in doc["columns"] else 0)
    bold = Font(bold=True)
    sheet.append([printing.COMPANY])
    sheet.append([doc["title"]])
    sheet["A2"].font = Font(bold=True, size=14)
    for column, name in enumerate(heads, start=1):
        size = 48 if name == HEADS["name"] else 14
        sheet.column_dimensions[get_column_letter(column)].width = size
    # Длинная заметка идёт строками по ширине таблицы: на печати она уходила за край листа (T62).
    wide = int(printing.sheet_width(sheet))
    lines = [*_lines(doc), *([f"Менеджер: {doc['manager']}"] if doc["manager"] else [])]
    for text in lines:
        for part in textwrap.wrap(text, wide) or [""]:
            sheet.append([part])
    sheet.append([])
    sheet.append(heads)
    top = sheet.max_row
    for number, cell in enumerate(sheet[top]):
        cell.font = bold
        side = "right" if number >= first_price and number < first_price + prices else None
        cell.alignment = Alignment(horizontal=side, vertical="top", wrap_text=True)
    band = PatternFill("solid", fgColor="EEF1F4")
    for section, items in _sections(doc):
        if section:
            sheet.append([section])
            row = sheet.max_row
            sheet.cell(row, 1).font = bold
            for column in range(1, len(heads) + 1):
                sheet.cell(row, column).fill = band
        for item in items:
            sheet.append(_cells(doc, item, numbers=True))
            row = sheet.max_row
            for cell in sheet[row]:
                cell.alignment = Alignment(vertical="top", wrap_text=isinstance(cell.value, str))
            for offset, kind in enumerate(doc["price_types"]):
                cell = sheet.cell(row, first_price + offset + 1)
                if isinstance(cell.value, Decimal | int | float):
                    mark = CURRENCY.get(kind["currency"], kind["currency"])
                    base = printing.EXCEL_MONEY
                    cell.number_format = f'{base}" {mark}"' if mark else base
                    cell.alignment = Alignment(horizontal="right", vertical="top")
            if "period" in doc["columns"]:
                sheet.cell(row, len(heads)).number_format = "DD.MM.YYYY"
    sheet.append([])
    for part in textwrap.wrap(NOTICE, wide):
        sheet.append([part])
    sheet.freeze_panes = sheet.cell(top + 1, 1)
    sheet.print_title_rows = f"{top}:{top}"
    return printing.workbook_bytes(book)


def make(fmt: str, doc: dict) -> bytes:
    return pdf(doc) if fmt == "pdf" else xlsx(doc)
