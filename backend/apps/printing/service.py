"""Печать: PDF-файлы для клиента и склада, книги Excel. 1 шрифт, 1 запись денег, чисел и дат.

Шрифт DejaVu Sans лежит рядом с кодом (лицензия: fonts/LICENSE.txt): казахские буквы
и знак ₸ выглядят одинаково на любом сервере. Модуль не хранит данных.
"""

import io
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

FONTS = Path(__file__).resolve().parent / "fonts"
PDF = "application/pdf"
COMPANY = "AlmatyAgroExport"
NBSP = "\u00a0"
CURRENCY = {"KZT": "₸", "RUB": "₽", "USD": "$", "EUR": "€", "": ""}


def _groups(digits: str) -> str:
    parts = []
    while digits:
        parts.insert(0, digits[-3:])
        digits = digits[:-3]
    return NBSP.join(parts or ["0"])


def money(value: Decimal, currency: str = "") -> str:
    """12500.00 → «12 500», 99.5 → «99,50». Разряды разделяет неразрывный пробел."""
    whole, _, cents = f"{value:.2f}".partition(".")
    sign = "-" if whole.startswith("-") else ""
    text = sign + _groups(whole.lstrip("-"))
    if cents != "00":
        text += f",{cents}"
    mark = CURRENCY.get(currency, currency)
    return f"{text}{NBSP}{mark}" if mark else text


def number(value: Decimal) -> str:
    """Количество без лишних нулей: 52.000 → «52», 1250.5 → «1 250,5»."""
    text = f"{value.normalize():f}"
    whole, _, part = text.partition(".")
    sign = "-" if whole.startswith("-") else ""
    result = sign + _groups(whole.lstrip("-"))
    return f"{result},{part}" if part else result


def pack_text(size: Decimal | None, unit: str) -> str:
    """«25.000» и «кг» → «25 кг». «0.500» → «0,5 кг»."""
    if size is None:
        return ""
    text = f"{size.normalize():f}".replace(".", ",")
    return f"{text} {unit}".strip()


def day(value: date | None) -> str:
    return f"{value:%d.%m.%Y}" if value else ""


def safe_name(title: str, fallback: str) -> str:
    """Имя файла без знаков пути и служебных знаков, до 120 знаков. Пустое имя — fallback."""
    clean = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", title)
    return " ".join(clean.split())[:120] or fallback


def esc(value) -> str:
    """Текст для абзаца PDF: знаки < > & не ломают разметку."""
    return str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def styles() -> dict:
    """Шрифты и стили абзацев PDF. Шрифт система регистрирует 1 раз."""
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    for name, file in (("Sans", "DejaVuSans.ttf"), ("Sans-Bold", "DejaVuSans-Bold.ttf")):
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(name, str(FONTS / file)))
    ink = colors.HexColor("#1d2329")
    soft = colors.HexColor("#5a626c")
    text = ParagraphStyle("text", fontName="Sans", fontSize=8.5, leading=10.5, textColor=ink)
    return {
        "ink": ink,
        "soft": soft,
        "line": colors.HexColor("#d5d9de"),
        "band": colors.HexColor("#eef1f4"),
        "text": text,
        "head": ParagraphStyle("head", parent=text, fontName="Sans-Bold"),
        "right": ParagraphStyle("right", parent=text, alignment=2),
        "title": ParagraphStyle(
            "title", parent=text, fontName="Sans-Bold", fontSize=16, leading=20
        ),
        "small": ParagraphStyle("small", parent=text, fontSize=8, leading=10, textColor=soft),
    }


def document(title: str, story: list, *, footer: str) -> bytes:
    """PDF A4: шапка компании идёт в story, внизу каждой страницы — footer и номер страницы."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate

    look = styles()

    def bottom(canvas, page):
        canvas.saveState()
        canvas.setFont("Sans", 7.5)
        canvas.setFillColor(look["soft"])
        canvas.drawString(12 * mm, 8 * mm, footer)
        canvas.drawRightString(A4[0] - 12 * mm, 8 * mm, f"{title} · стр. {page.page}")
        canvas.restoreState()

    out = io.BytesIO()
    paper = SimpleDocTemplate(
        out,
        pagesize=A4,
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=14 * mm,
        title=title,
        author=COMPANY,
    )
    paper.build(story, onFirstPage=bottom, onLaterPages=bottom)
    return out.getvalue()


def width() -> float:
    """Ширина текста страницы A4 между полями."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm

    return A4[0] - 24 * mm


def workbook_bytes(book) -> bytes:
    """Книга Excel в байты. Текст с «=» в начале остаётся текстом, а не формулой (T40).

    Имя клиента или товара вида «=HYPERLINK(...)» не запускает формулу у того, кто откроет файл.
    Система сама формулы в файлы не пишет.
    """
    for sheet in book.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                if cell.data_type == "f":
                    cell.data_type = "s"
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()
