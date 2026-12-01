"""Файлы заказа: копия заказа для клиента и лист сборки для склада.

Файл получает клиент или склад: подписи на русском. Шрифт и страница — модуль printing.
"""

from decimal import Decimal

from apps.printing import service as printing

MIME = printing.PDF
NOTICE = "Заказ не является счётом. Счёт и накладную пришлёт менеджер."
PICK_NOTICE = "Склад подтверждает упаковку при сборке. Расхождение — сообщить менеджеру."
DOCS = {"with": "Склад с документами", "without": "Склад без документов"}


def pack_label(size: Decimal | None, unit: str) -> str:
    """Подпись упаковки: «25 кг»."""
    return printing.pack_text(size, unit)


def _quantity(line: dict) -> str:
    """«4 уп. × 13 кг = 52 кг» или «52 кг»."""
    base = f"{printing.number(line['quantity'])} {line['unit']}".strip()
    if line["packs"] is None:
        return base
    return f"{printing.number(line['packs'])} × {line['pack_label']} = {base}"


def _terms(paper: dict) -> str:
    days = paper["deferral_days"]
    return "Оплата: предоплата" if days == 0 else f"Оплата: отсрочка {days} дн. от отгрузки"


def _table(rows: list[list], widths: list[float], *, right: tuple[int, ...] = ()):
    from reportlab.platypus import LongTable, Paragraph, TableStyle

    look = printing.styles()
    cells = []
    for number, row in enumerate(rows):
        style = look["head"] if number == 0 else look["text"]
        cells.append(
            [
                Paragraph(printing.esc(value), look["right"] if at in right and number else style)
                for at, value in enumerate(row)
            ]
        )
    table = LongTable(cells, colWidths=widths, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("LINEBELOW", (0, 0), (-1, 0), 0.8, look["ink"]),
                ("LINEBELOW", (0, 1), (-1, -1), 0.3, look["line"]),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    return table


def order_pdf(paper: dict) -> bytes:
    """Копия заказа для клиента: товары, количество, цена, сумма, условия оплаты."""
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, Spacer

    look = printing.styles()
    title = f"Заказ № {paper['number']}"
    currency = paper["currency"]
    rows = [["№", "Товар", "Количество", "Цена", "Сумма"]]
    for line in paper["lines"]:
        price = printing.money(line["price"], currency) if line["price"] is not None else "—"
        rows.append(
            [
                str(line["position"]),
                line["name"],
                _quantity(line),
                price,
                printing.money(line["amount"], currency),
            ]
        )
    rows.append(["", "Итого", "", "", printing.money(paper["total"], currency)])
    width = printing.width()
    widths = [8 * mm, 0, 46 * mm, 26 * mm, 28 * mm]
    widths[1] = width - sum(widths)
    story = [
        Paragraph(printing.COMPANY, look["small"]),
        Paragraph(printing.esc(title), look["title"]),
        Paragraph(printing.esc(f"от {printing.day(paper['created_on'])}"), look["small"]),
        Paragraph(printing.esc(f"Клиент: {paper['client']}"), look["text"]),
        Paragraph(printing.esc(_terms(paper)), look["small"]),
    ]
    if paper["manager"]:
        story.append(Paragraph(printing.esc(f"Менеджер: {paper['manager']}"), look["small"]))
    story += [Spacer(1, 4 * mm), _table(rows, widths, right=(3, 4))]
    return printing.document(title, story, footer=NOTICE)


def picking_pdf(paper: dict) -> bytes:
    """Лист сборки: склад, товар, упаковки, количество, отметка «собрано». Цен нет."""
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, Spacer

    look = printing.styles()
    title = f"Сборка заказа № {paper['number']}"
    rows = [["№", "Код", "Товар", "Количество", "Собрано"]]
    for line in paper["lines"]:
        rows.append([str(line["position"]), line["code"], line["name"], _quantity(line), ""])
    width = printing.width()
    widths = [8 * mm, 18 * mm, 0, 50 * mm, 18 * mm]
    widths[2] = width - sum(widths)
    story = [
        Paragraph(printing.COMPANY, look["small"]),
        Paragraph(printing.esc(title), look["title"]),
        Paragraph(printing.esc(DOCS.get(paper["docs"], "")), look["head"]),
        Paragraph(printing.esc(f"Клиент: {paper['client']} {paper['city']}".strip()), look["text"]),
        Paragraph(printing.esc(f"Распечатан {printing.day(paper['made_on'])}"), look["small"]),
    ]
    if paper["note"]:
        story.append(Paragraph(printing.esc(f"Заметка: {paper['note']}"), look["text"]))
    story += [Spacer(1, 4 * mm), _table(rows, widths)]
    return printing.document(title, story, footer=PICK_NOTICE)
