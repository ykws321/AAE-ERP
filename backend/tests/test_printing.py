"""Таблицы PDF: заказ, лист сборки, прайс (T62, круг 67).

Ширина столбцов стояла числом: код 1С из 11 цифр и слово «Собрано» рвались на 2 строки, прайс
со всеми столбцами уходил за оба края листа, цены стояли не под своим заголовком.
"""

import io
from datetime import date, datetime
from decimal import Decimal

import pytest

from apps.orders import render as order_files
from apps.pricelists import render as price_files
from apps.printing import service as printing


def pages(data: bytes) -> list[str]:
    """Текст страниц. Неразрывный пробел в файле выглядит обычным."""
    import pypdf

    return [
        page.extract_text().replace(printing.NBSP, " ")
        for page in pypdf.PdfReader(io.BytesIO(data)).pages
    ]


def paper(count: int, **changes) -> dict:
    line = {"code": "00000100722", "unit": "кг", "packs": None, "pack_label": "",
            "quantity": Decimal(2), "price": Decimal(1500), "amount": Decimal(3000)}  # fmt: skip
    return {
        **{"number": 318, "docs": "with", "client": "Проба", "city": "Алматы", "note": ""},
        **{"made_on": date(2026, 12, 23), "created_on": date(2026, 12, 23), "manager": ""},
        "made_at": datetime(2026, 12, 23, 9, 5),
        **{"deferral_days": 0, "currency": "KZT", "total": Decimal(1890000)},
        **{"ship_on": None, "ship_way": "", "ship_to": ""},
        "lines": [{**line, "position": at, "name": f"Товар {at}"} for at in range(1, count + 1)],
        **changes,
    }


def price(columns: list[str], kinds: int, **item) -> dict:
    row = {"code": "00000100722", "article": "CRM-T-003", "name": "Какао порошок", "pack": "25 кг",
           "unit": "кг", "group": "Какао", "period": date(2026, 11, 30),
           "prices": [Decimal(1234500)] * kinds}  # fmt: skip
    return {
        **{"title": "Прайс", "columns": columns, "sort": "group", "price_date": None},
        **{"made_on": date(2026, 12, 23), "industries": [], "discount": "0", "note": ""},
        "price_types": [{"name": f"Тип {at}", "currency": "KZT"} for at in range(kinds)],
        **{"manager": "", "items": [{**row, **item}] * 3},
    }


def test_pick_list_keeps_codes_and_heads_whole_and_counts_its_pages():
    sheets = pages(order_files.picking_pdf(paper(120)))
    assert len(sheets) == 3
    for at, text in enumerate(sheets, start=1):
        assert "Собрано" in text and f"стр. {at} из 3" in text
    whole = "\n".join(sheets).split("\n")
    assert sum("00000100722" in row for row in whole) == 120
    assert any(row.split()[0] == "120" for row in whole if row.strip())


def test_order_copy_shows_the_whole_total_and_no_sum_without_a_price():
    lines = paper(1)["lines"]
    lines.append({**lines[0], "position": 2, "price": None, "amount": Decimal(0)})
    text = pages(order_files.order_pdf(paper(1, lines=lines)))[0]
    assert "1 890 000 ₸" in text
    assert text.count("—") == 2 and "0 ₸" not in text.replace("00 ₸", "")


ALL = ["code", "article", "pack", "unit", "period"]


@pytest.mark.parametrize(
    ("columns", "kinds", "wide"), [([], 1, False), (["code", "pack"], 2, False), (ALL, 3, True)]
)
def test_price_list_fits_the_sheet_and_turns_it_when_columns_are_many(columns, kinds, wide):
    import pypdf

    data = price_files.pdf(price(columns, kinds))
    page = pypdf.PdfReader(io.BytesIO(data)).pages[0]
    assert (page.mediabox.width > page.mediabox.height) is wide
    text = pages(data)[0]
    assert text.count("1 234 500 ₸") == 3 * kinds
    for name, value in (("code", "00000100722"), ("period", "30.11.2026")):
        assert text.count(value) == (3 if name in columns else 0)


def grid(rows, **options):
    sheet, wide = printing.table(rows, **options)
    return sheet, wide, sheet._colWidths


def test_columns_follow_the_content_and_never_leave_the_sheet():
    heads = ["Код", "Товар", "Дата последней цены", "Опт"]
    row = ["00000100722", "Соль", "30.11.2026", "1 500"]
    _, wide, sizes = grid([heads, row], grow=1)
    assert not wide and sum(sizes) == pytest.approx(printing.width())
    # Заголовок переносится по словам: широкое имя столбца не отнимает место у товара.
    assert sizes[2] < 85 and sizes[1] > 300
    # Рубрика идёт на всю ширину и столбец кода не расширяет.
    _, _, same = grid([heads, ["Очень длинная рубрика прайса " * 3], row], grow=1, bands=(1,))
    assert same == sizes
    # Артикул в 60 знаков без пробела: лист боком, столбцы сжаты, товару остаётся место.
    _, wide, tight = grid([heads, ["A" * 160, "Соль", "30.11.2026", "1 500"]], grow=1)
    assert wide and sum(tight) == pytest.approx(printing.width(True))
    assert tight[1] == pytest.approx(printing.GROW_LEAST)


def test_numbers_stand_under_their_head_and_the_total_is_bold():
    rows = [["Товар", "Сумма"], ["Соль", "1 500"], ["Итого", "1 500"]]
    sheet, _, _ = grid(rows, grow=0, right=(1,), total=True)
    looks = [[cell.style for cell in row] for row in sheet._cellvalues]
    assert [[one.alignment for one in row] for row in looks] == [[0, 2]] * 3
    assert [[one.fontName for one in row] for row in looks] == [
        ["Sans-Bold"] * 2, ["Sans"] * 2, ["Sans-Bold"] * 2
    ]  # fmt: skip


def test_bold_total_is_wider_than_the_same_plain_number():
    from reportlab.pdfbase.pdfmetrics import stringWidth

    _, _, sizes = grid([["Товар", "Сумма"], ["Итого", "1 890 000 000,00"]],
                       grow=0, right=(1,), total=True)  # fmt: skip
    assert sizes[1] >= stringWidth("1 890 000 000,00", "Sans-Bold", 8.5) + 2 * printing.CELL_PAD


def test_storekeeper_gets_a_box_to_tick_in_every_row(monkeypatch):
    seen = []

    def spy(rows, **options):
        sheet, wide = printing_table(rows, **options)
        seen.append((rows[0][options["box"]], [cmd[:3] for cmd in sheet._linecmds]))
        return sheet, wide

    printing_table = printing.table
    monkeypatch.setattr(printing, "table", spy)
    order_files.picking_pdf(paper(3))
    [(head, lines)] = seen
    assert head == "Собрано" and ("GRID", (4, 1), (4, -1)) in lines


def test_long_title_at_the_page_bottom_does_not_cover_the_note():
    from reportlab.platypus import Paragraph

    def sheet(title: str) -> str:
        story = [Paragraph("Текст", printing.styles()["text"])]
        return pages(printing.document(title, story, footer="Цены на дату."))[0]

    text = sheet("Прайс для кондитеров " * 6)
    bottom = next(row for row in text.split("\n") if "стр. 1 из 1" in row)
    assert "…" in bottom and len(bottom) < 125
    assert "Прайс · стр. 1 из 1" in sheet("Прайс")


def test_files_made_at_the_same_time_keep_their_own_text():
    """Сервер отвечает потоками (D-241): 12 файлов сразу, у каждого свой текст и свои цифры."""
    from concurrent.futures import ThreadPoolExecutor

    def make(at: int) -> tuple[int, str]:
        if at % 2:
            doc = price(ALL, 3, name=f"Какао сорт {at * 1111}")
            return at, pages(price_files.pdf(doc))[0]
        lines = [{**line, "name": f"Соль сорт {at * 1111}"} for line in paper(8)["lines"]]
        return at, pages(order_files.picking_pdf(paper(8, lines=lines, number=at)))[0]

    with ThreadPoolExecutor(12) as pool:
        for at, text in pool.map(make, range(1, 13)):
            assert text.count(f"сорт {at * 1111}") == (3 if at % 2 else 8), at


def test_signs_the_font_has_not_do_not_become_boxes():
    """Имя из WhatsApp — «Айгуль 🌸»: в копии заказа на его месте стоял пустой квадрат (T62)."""
    for raw, seen in {
        "Айгуль 🌸 Кафе": "Айгуль Кафе",
        "🔥 ТОО «Қазақ нан» ✅": "ТОО «Қазақ нан»",
        "𝓐𝓲𝓷𝓾𝓻": "Ainur",
        "𝖠𝗂𝗇𝗎𝗋": "Ainur",  # эти буквы есть только в обычном шрифте, в жирном их нет
        "№ 5 — 1 000 ₸, 25 °C": "№ 5 — 1 000 ₸, 25 °C",
        "Мука  в/с": "Мука  в/с",  # всё есть в шрифте — текст не трогаем
        "食品 Мука 🙂": "食品 Мука",  # буквы остаются: видно, что напечатано не всё
        "🌸": "🌸",
    }.items():
        assert printing.drawn(raw) == seen, raw
    import pypdf

    # Город стоит через запятую: «Кафе «Арай» Алматы» читалось как 1 название (T62, круг 129).
    assert "Клиент: Проба, Алматы" in pages(order_files.picking_pdf(paper(1)))[0]
    assert "Клиент: Проба\n" in pages(order_files.picking_pdf(paper(1, city="")))[0]
    names = {"client": "Айгуль 🌸 Кафе", "manager": "Дана 🙂"}
    for make in (order_files.order_pdf, order_files.picking_pdf):
        text = pages(make(paper(1, **names)))[0]
        assert "Клиент: Айгуль Кафе" in text and "🌸" not in text and "\x00" not in text
    data = price_files.pdf(price([], 1, name="Какао 🍫 порошок") | {"title": "Прайс 🎄"})
    assert "Какао порошок" in pages(data)[0] and "🎄" not in pages(data)[0]
    # То же имя стоит внизу страницы и на вкладке браузера.
    assert pypdf.PdfReader(io.BytesIO(data)).metadata.title == "Прайс"


def test_lines_of_a_note_do_not_run_together():
    """Заметка складу в 2 строки: «1 мешок» и «2 ведра» печатались одной строкой (T62)."""
    text = pages(order_files.picking_pdf(paper(1, note="1 мешок\n🙂 2 ведра <целых>")))[0]
    assert "Заметка: 1 мешок\n2 ведра <целых>" in text
