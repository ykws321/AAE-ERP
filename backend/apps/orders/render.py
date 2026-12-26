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
    """«4 × 13 кг = 52 кг» или «52 кг». Число и единица стоят на 1 строке."""
    base = f"{printing.number(line['quantity'])}{printing.NBSP}{line['unit']}".strip()
    if line["packs"] is None:
        return base
    label = line["pack_label"].replace(" ", printing.NBSP)
    return f"{printing.number(line['packs'])} × {label} = {base}"


def _price(line: dict, currency: str) -> str:
    """«1 000 ₸ за кг»: у ведра 13 кг цена без единицы читалась как цена ведра (T62)."""
    if line["price"] is None:
        return "—"
    price = printing.money(line["price"], currency)
    if not line["unit"]:
        return price
    return f"{price} за{printing.NBSP}{line['unit']}"


def _terms(paper: dict) -> str:
    days = paper["deferral_days"]
    return "Оплата: предоплата" if days == 0 else f"Оплата: отсрочка {days} дн. от отгрузки"


def _shipping(paper: dict) -> str:
    """«Отгрузка: 25.12.2026. Доставка: Алматы, Абая 5». Ничего не указано — пустая строка."""
    parts = [f"Отгрузка: {printing.day(paper['ship_on'])}"] if paper["ship_on"] else []
    if paper["ship_way"]:
        parts.append("Самовывоз" if paper["ship_way"] == "pickup" else
                     f"Доставка: {paper['ship_to']}")  # fmt: skip
    return ". ".join(parts)


def order_pdf(paper: dict) -> bytes:
    """Копия заказа для клиента: товары, количество, цена, сумма, условия оплаты."""
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, Spacer

    look = printing.styles()
    title = f"Заказ № {paper['number']}"
    currency = paper["currency"]
    rows = [["№", "Товар", "Количество", "Цена", "Сумма"]]
    for line in paper["lines"]:
        rows.append(
            [
                str(line["position"]),
                line["name"],
                _quantity(line),
                _price(line, currency),
                # Цены нет — нет и суммы: «0» читался как «бесплатно» (T62, круг 67).
                printing.money(line["amount"], currency) if line["price"] is not None else "—",
            ]
        )
    rows.append(["", "Итого", "", "", printing.money(paper["total"], currency)])
    table, wide = printing.table(rows, grow=1, right=(3, 4), total=True)
    story = [
        Paragraph(printing.COMPANY, look["small"]),
        Paragraph(printing.esc(title), look["title"]),
        Paragraph(printing.esc(f"от {printing.day(paper['created_on'])}"), look["small"]),
        Paragraph(printing.esc(f"Клиент: {paper['client']}"), look["text"]),
        Paragraph(printing.esc(_terms(paper)), look["small"]),
    ]
    if _shipping(paper):
        story.append(Paragraph(printing.esc(_shipping(paper)), look["small"]))
    if paper["manager"]:
        story.append(Paragraph(printing.esc(f"Менеджер: {paper['manager']}"), look["small"]))
    story += [Spacer(1, 4 * mm), table]
    return printing.document(title, story, footer=NOTICE, wide=wide)


def picking_pdf(paper: dict) -> bytes:
    """Лист сборки: склад, товар, упаковки, количество, отметка «собрано». Цен нет."""
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, Spacer

    look = printing.styles()
    title = f"Сборка заказа № {paper['number']}"
    rows = [["№", "Код", "Товар", "Количество", "Собрано"]]
    for line in paper["lines"]:
        rows.append([str(line["position"]), line["code"], line["name"], _quantity(line), ""])
    table, wide = printing.table(rows, grow=2, box=4)
    where = [part for part in (paper["client"], paper["city"]) if part]
    story = [
        Paragraph(printing.COMPANY, look["small"]),
        Paragraph(printing.esc(title), look["title"]),
        Paragraph(printing.esc(DOCS.get(paper["docs"], "")), look["head"]),
        Paragraph(printing.esc(f"Клиент: {', '.join(where)}"), look["text"]),
        # Со временем: состав сменили в тот же день — видно, какой из 2 листов свежий (D-307).
        Paragraph(f"Распечатан {paper['made_at']:%d.%m.%Y в %H:%M}", look["small"]),
    ]
    if _shipping(paper):
        story.append(Paragraph(printing.esc(_shipping(paper)), look["head"]))
    if paper["note"]:
        story.append(Paragraph(printing.esc(f"Заметка: {paper['note']}"), look["text"]))
    story += [Spacer(1, 4 * mm), table]
    return printing.document(title, story, footer=PICK_NOTICE, wide=wide)
