"""Печать: PDF-файлы для клиента и склада, книги Excel. 1 шрифт, 1 запись денег, чисел и дат.

Шрифт DejaVu Sans лежит рядом с кодом (лицензия: fonts/LICENSE.txt): казахские буквы
и знак ₸ выглядят одинаково на любом сервере. Модуль не хранит данных.
"""

import io
import re
import threading
import unicodedata
from datetime import date
from decimal import Decimal
from pathlib import Path

FONTS = Path(__file__).resolve().parent / "fonts"
FONT_LOCK = threading.Lock()
PDF = "application/pdf"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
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


def drawn(value) -> str:
    """Текст, который шрифт PDF умеет нарисовать. Эмодзи из имени WhatsApp печатались в бумаге
    клиента пустыми квадратами (T62, круг 111). Фигурная буква «𝓐» становится обычной. Буква,
    которой в шрифте нет, остаётся: по квадрату видно, что слово напечатано не целиком."""
    text, font = str(value), _font("Sans-Bold").face.charToGlyph
    if all(ord(sign) in font for sign in text):
        return text
    plain = (sign if ord(sign) in font else unicodedata.normalize("NFKC", sign) for sign in text)
    kept = (sign for sign in "".join(plain)
            if ord(sign) in font or sign.isspace() or sign.isalnum())  # fmt: skip
    # Перенос строки в заметке остаётся, двойной пробел на месте эмодзи — нет.
    clean = "\n".join(re.sub(r"[ \t]+", " ", line).strip() for line in "".join(kept).split("\n"))
    return clean or text  # имя из одних эмодзи: пустая строка «Клиент» хуже квадрата


def esc(value) -> str:
    """Текст для абзаца PDF: знаки < > & не ломают разметку, строки заметки не слипаются."""
    text = drawn(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return "<br/>".join(text.splitlines())


def _font(name: str):
    """Шрифт PDF. Система регистрирует оба шрифта 1 раз."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    # Запросы идут потоками (D-241): шрифт, заменённый посреди чужого файла, испортил бы его буквы.
    with FONT_LOCK:
        for own, file in (("Sans", "DejaVuSans.ttf"), ("Sans-Bold", "DejaVuSans-Bold.ttf")):
            if own not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont(own, str(FONTS / file)))
    return pdfmetrics.getFont(name)


def styles() -> dict:
    """Стили абзацев PDF и их шрифты."""
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle

    _font("Sans")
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
        "head-right": ParagraphStyle("head-right", parent=text, fontName="Sans-Bold", alignment=2),
        "title": ParagraphStyle(
            "title", parent=text, fontName="Sans-Bold", fontSize=16, leading=20
        ),
        "small": ParagraphStyle("small", parent=text, fontSize=8, leading=10, textColor=soft),
    }


def width(wide: bool = False) -> float:
    """Ширина текста страницы A4 между полями. wide — лист лежит боком."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm

    return A4[1 if wide else 0] - 24 * mm


# Поле ячейки таблицы слева и справа, пункты. Столбец товара не уже 50 мм.
CELL_PAD = 6
GROW_LEAST = 142


def _column(cells: list[str], font: str, size: float) -> float:
    from reportlab.pdfbase.pdfmetrics import stringWidth

    return max((stringWidth(cell, font, size) for cell in set(cells)), default=0)


def _widths(
    rows: list[list[str]], grow: int, bands: set[int], total: bool
) -> tuple[list[float], bool]:
    """Ширина столбцов по содержимому. Товар забирает остаток, не хватило места — лист боком.

    Ширина из головы рвала код 1С на 2 строки, а прайс со всеми столбцами уходил за оба края
    листа (T62, круг 67). Заголовок переносится по словам, значение — нет.
    """
    size = styles()["text"].fontSize
    body = [row for at, row in enumerate(rows) if at and at not in bands]
    # Жирный текст шире обычного: сумма «Итого» рвалась на последней цифре.
    strong = rows[-1:] if total else []
    need = [
        0.0
        if at == grow
        else 2 * CELL_PAD
        + 1
        + max(_column(head.split(" ") + [row[at] for row in strong], "Sans-Bold", size),
              _column([row[at] for row in body], "Sans", size))
        for at, head in enumerate(rows[0])
    ]  # fmt: skip
    wide = sum(need) > width() - GROW_LEAST
    room = width(wide) - GROW_LEAST
    if sum(need) > room:
        need = [one * room / sum(need) for one in need]
    need[grow] = width(wide) - sum(need)
    return need, wide


def table(rows: list[list[str]], *, grow: int, right: tuple[int, ...] = (),
          bands: tuple[int, ...] = (), total: bool = False, box: int | None = None):  # fmt: skip
    """Таблица PDF и «лист боком» (True). rows[0] — заголовок, он повторяется на каждой странице.

    grow — столбец товара: берёт всё свободное место. right — числа по правому краю вместе со
    своим заголовком. bands — номера строк-рубрик: текст первой ячейки на всю ширину. total —
    последняя строка жирная. box — столбец с клетками, куда склад ставит отметку ручкой.
    """
    from reportlab.platypus import LongTable, Paragraph, TableStyle

    look = styles()
    marks = set(bands)
    widths, wide = _widths(rows, grow, marks, total)
    last = len(rows) - 1
    style = [
        ("LINEBELOW", (0, 0), (-1, 0), 0.8, look["ink"]),
        ("LINEBELOW", (0, 1), (-1, -1), 0.3, look["line"]),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("VALIGN", (0, 0), (-1, 0), "BOTTOM"),
        ("LEFTPADDING", (0, 0), (-1, -1), CELL_PAD),
        ("RIGHTPADDING", (0, 0), (-1, -1), CELL_PAD),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]
    cells = []
    for at, row in enumerate(rows):
        if at in marks:
            cells.append([Paragraph(esc(row[0]), look["head"])] + [""] * (len(rows[0]) - 1))
            style += [
                ("SPAN", (0, at), (-1, at)),
                ("BACKGROUND", (0, at), (-1, at), look["band"]),
            ]
            continue
        bold = at == 0 or (total and at == last)
        left, side = ("head", "head-right") if bold else ("text", "right")
        cells.append(
            [Paragraph(esc(cell), look[side if n in right else left]) for n, cell in enumerate(row)]
        )
    if box is not None:
        style.append(("GRID", (box, 1), (box, -1), 0.6, look["soft"]))
    sheet = LongTable(cells, colWidths=widths, repeatRows=1)
    sheet.setStyle(TableStyle(style))
    return sheet, wide


def _fit(text: str, room: float, font: str, size: float) -> str:
    """Текст, который влез в room: длинное имя прайса внизу страницы кончается на «…»."""
    from reportlab.pdfbase.pdfmetrics import stringWidth

    if stringWidth(text, font, size) <= room:
        return text
    while text and stringWidth(f"{text}…", font, size) > room:
        text = text[:-1]
    return f"{text.rstrip()}…"


def document(title: str, story: list, *, footer: str, wide: bool = False) -> bytes:
    """PDF A4: шапка компании идёт в story, внизу — footer и «стр. 2 из 7».

    Число страниц известно только в конце, поэтому низ страниц пишется перед сохранением: из
    7 листов сборки 1 потерянный видно сразу.
    """
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.platypus import SimpleDocTemplate

    look, title = styles(), drawn(title)
    size = landscape(A4) if wide else A4

    class Numbered(Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.ready: list[dict] = []

        def showPage(self):  # noqa: N802 — имя метода reportlab
            self.ready.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            for page in self.ready:
                self.__dict__.update(page)
                self._bottom(len(self.ready))
                super().showPage()
            super().save()

        def _bottom(self, count: int):
            self.saveState()
            self.setFont("Sans", 7.5)
            self.setFillColor(look["soft"])
            self.drawString(12 * mm, 8 * mm, footer)
            number = f" · стр. {self._pageNumber} из {count}"
            room = width(wide) - self.stringWidth(footer + number, "Sans", 7.5) - 6 * mm
            name = _fit(title, room, "Sans", 7.5)
            self.drawRightString(size[0] - 12 * mm, 8 * mm, name + number)
            self.restoreState()

    out = io.BytesIO()
    paper = SimpleDocTemplate(
        out,
        pagesize=size,
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=14 * mm,
        title=title,
        author=COMPANY,
    )
    paper.build(story, canvasmaker=Numbered)
    return out.getvalue()


# Формат числа в Excel. Запятая здесь — «разделитель разрядов»: Excel ставит знак своего языка,
# у нас пробел. Пробел в самом формате («# ##0») делит только последние 3 цифры: 1 652 500 было
# видно как «1652 500» (T62).
EXCEL_COUNT = "#,##0"
EXCEL_MONEY = "#,##0.00"
EXCEL_PART = "#,##0.0##"
# Лист шире этого числа знаков печатается боком.
WIDE_SHEET = 100


def sheet_width(sheet) -> float:
    """Ширина листа в знаках: сумма ширины заданных столбцов."""
    return sum(column.width for column in sheet.column_dimensions.values())


def sheet_name(title: str) -> str:
    """Имя листа: Excel берёт 31 знак и не берёт []:*?/\\ и апостроф по краям."""
    return re.sub(r"[\[\]:*?/\\]", " ", title).strip("' ")[:31].rstrip("' ") or "1"


def _print_setup(sheet) -> None:
    """Печать: A4, все столбцы на 1 странице. Иначе цены уходили на лист без товаров (T62)."""
    from openpyxl.worksheet.properties import PageSetupProperties

    page = sheet.page_setup
    page.paperSize = sheet.PAPERSIZE_A4
    page.orientation = "landscape" if sheet_width(sheet) > WIDE_SHEET else "portrait"
    page.fitToWidth, page.fitToHeight = 1, 0
    sheet.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    edges = sheet.page_margins
    edges.left = edges.right = 0.4
    edges.top, edges.bottom = 0.5, 0.6
    sheet.oddFooter.right.text = "&P из &N"


def workbook_bytes(book) -> bytes:
    """Книга Excel в байты. Текст с «=» в начале остаётся текстом, а не формулой (T40).

    Имя клиента или товара вида «=HYPERLINK(...)» не запускает формулу у того, кто откроет файл.
    Система сама формулы в файлы не пишет.
    """
    for sheet in book.worksheets:
        _print_setup(sheet)
        for row in sheet.iter_rows():
            for cell in row:
                if cell.data_type == "f":
                    cell.data_type = "s"
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()
