"""Файл прайса: PDF для телефона клиента и Excel для работы с ценами.

Шрифт DejaVu Sans лежит рядом с кодом (лицензия: fonts/LICENSE.txt): казахские буквы
и знак ₸ выглядят одинаково на любом сервере.
"""

import io
from datetime import date
from decimal import Decimal
from pathlib import Path

FONTS = Path(__file__).resolve().parent / "fonts"
MIME = {
    "pdf": "application/pdf",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
NBSP = " "
CURRENCY = {"KZT": "₸", "RUB": "₽", "USD": "$", "EUR": "€", "": ""}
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


def pack_text(size: Decimal | None, unit: str) -> str:
    """«25.000» и «кг» → «25 кг». «0.500» → «0,5 кг»."""
    if size is None:
        return ""
    text = f"{size.normalize():f}".replace(".", ",")
    return f"{text} {unit}".strip()


def money(value: Decimal | None, currency: str = "") -> str:
    """12500.00 → «12 500», 99.5 → «99,50». Разряды разделяет неразрывный пробел."""
    if value is None:
        return NO_PRICE
    whole, _, cents = f"{value:.2f}".partition(".")
    sign = "-" if whole.startswith("-") else ""
    digits = whole.lstrip("-")
    groups = []
    while digits:
        groups.insert(0, digits[-3:])
        digits = digits[:-3]
    text = sign + NBSP.join(groups or ["0"])
    if cents != "00":
        text += f",{cents}"
    mark = CURRENCY.get(currency, currency)
    return f"{text}{NBSP}{mark}" if mark else text


def day(value: date | None) -> str:
    return f"{value:%d.%m.%Y}" if value else ""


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
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle

    for name, file in (("Sans", "DejaVuSans.ttf"), ("Sans-Bold", "DejaVuSans-Bold.ttf")):
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(name, str(FONTS / file)))
    ink = colors.HexColor("#1d2329")
    soft = colors.HexColor("#5a626c")
    line = colors.HexColor("#d5d9de")
    band = colors.HexColor("#eef1f4")
    text = ParagraphStyle("text", fontName="Sans", fontSize=8.5, leading=10.5, textColor=ink)
    head = ParagraphStyle("head", parent=text, fontName="Sans-Bold")
    title = ParagraphStyle("title", parent=text, fontName="Sans-Bold", fontSize=16, leading=20)
    small = ParagraphStyle("small", parent=text, fontSize=8, leading=10, textColor=soft)

    def esc(value) -> str:
        return str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    heads = _heads(doc)
    name_at = heads.index(HEADS["name"])
    width = A4[0] - 24 * mm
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

    def footer(canvas, page):
        canvas.saveState()
        canvas.setFont("Sans", 7.5)
        canvas.setFillColor(soft)
        canvas.drawString(12 * mm, 8 * mm, NOTICE)
        canvas.drawRightString(A4[0] - 12 * mm, 8 * mm, f"{doc['title']} · стр. {page.page}")
        canvas.restoreState()

    out = io.BytesIO()
    paper = SimpleDocTemplate(
        out,
        pagesize=A4,
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=14 * mm,
        title=doc["title"],
        author="AlmatyAgroExport",
    )
    story = [Paragraph("AlmatyAgroExport", small), Paragraph(esc(doc["title"]), title)]
    story += [Paragraph(esc(row), small) for row in _lines(doc)]
    if doc["manager"]:
        story.append(Paragraph(esc(f"Менеджер: {doc['manager']}"), small))
    story += [Spacer(1, 4 * mm), table]
    paper.build(story, onFirstPage=footer, onLaterPages=footer)
    return out.getvalue()


def xlsx(doc: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    book = Workbook()
    sheet = book.active
    sheet.title = "Прайс"
    heads = _heads(doc)
    bold = Font(bold=True)
    sheet.append(["AlmatyAgroExport"])
    sheet.append([doc["title"]])
    sheet["A2"].font = Font(bold=True, size=14)
    for row in _lines(doc):
        sheet.append([row])
    if doc["manager"]:
        sheet.append([f"Менеджер: {doc['manager']}"])
    sheet.append([])
    sheet.append(heads)
    top = sheet.max_row
    for cell in sheet[top]:
        cell.font = bold
    band = PatternFill("solid", fgColor="EEF1F4")
    first_price = len(heads) - len(doc["price_types"]) - (1 if "period" in doc["columns"] else 0)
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
            for offset, kind in enumerate(doc["price_types"]):
                cell = sheet.cell(row, first_price + offset + 1)
                if isinstance(cell.value, Decimal | int | float):
                    mark = CURRENCY.get(kind["currency"], kind["currency"])
                    cell.number_format = f'# ##0.00" {mark}"' if mark else "# ##0.00"
                    cell.alignment = Alignment(horizontal="right")
            if "period" in doc["columns"]:
                sheet.cell(row, len(heads)).number_format = "DD.MM.YYYY"
    sheet.append([])
    sheet.append([NOTICE])
    sheet.freeze_panes = sheet.cell(top + 1, 1)
    for column, name in enumerate(heads, start=1):
        size = 48 if name == HEADS["name"] else 14
        sheet.column_dimensions[get_column_letter(column)].width = size
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def make(fmt: str, doc: dict) -> bytes:
    return pdf(doc) if fmt == "pdf" else xlsx(doc)
