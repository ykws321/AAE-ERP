"""Продажи, возвраты и закупки 1С (S58, D-103): строит таблицы из сырого слоя и отдаёт отчётам
выручку, себестоимость и маржу. В 1С модуль не пишет.

Выручка строки = «Сумма» регистра «Реализация ТМЗ» минус «НДС» регистра. Проба на тестовой базе
02.12.2026: при цене с НДС регистр хранит сумму с НДС (11 200) и НДС отдельно (1 200).
Себестоимость — «Стоимость» того же регистра: её считает 1С при проведении.
"""

import hashlib
import json
from collections import defaultdict
from collections.abc import Callable, Iterable
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Sum

from apps.catalog import service as catalog
from apps.clients import service as clients

from .models import Counterparty, Payment, Purchase, PurchaseLine, Sale, SaleLine

PARTIES = "Catalog_Контрагенты"
SALES = "Document_РеализацияТоваровУслуг"
SALE_LINES = "AccumulationRegister_РеализацияТМЗ"
RETURNS = "Document_ВозвратТоваровОтПокупателя"
PURCHASES = "Document_ПоступлениеТоваровУслуг"
CURRENCIES = "Catalog_Валюты"
# Оплаты покупателей (T10, D-167): документ 1С → вид оплаты и поле текста назначения.
PAYMENTS = {
    "Document_ПлатежноеПоручениеВходящее": (Payment.Kind.BANK, "НазначениеПлатежа"),
    "Document_ПриходныйКассовыйОрдер": (Payment.Kind.CASH, "Основание"),
    "Document_ОплатаОтПокупателяПлатежнойКартой": (Payment.Kind.CARD, ""),
}
CUSTOMER_PAYMENT = "ОплатаПокупателя"
SALE_TYPE = "StandardODATA.Document_РеализацияТоваровУслуг"
PARTY_TYPE = "StandardODATA.Catalog_Контрагенты"
EMPTY = "00000000-0000-0000-0000-000000000000"
CENT = Decimal("0.01")
ZERO = Decimal("0.00")
CHUNK = 5000
GRAM = Decimal("0.001")


def _money(value) -> Decimal:
    return Decimal(str(value or 0)).quantize(CENT, rounding=ROUND_HALF_UP)


def _qty(value) -> Decimal:
    return Decimal(str(value or 0)).quantize(GRAM, rounding=ROUND_HALF_UP)


def _day(text: str) -> date:
    return date.fromisoformat(str(text)[:10])


def _live(item: dict) -> bool:
    """Документ считается: проведён и не помечен на удаление."""
    return bool(item.get("Posted")) and not item.get("DeletionMark")


def _net(line: dict, included: bool) -> Decimal:
    """Сумма строки документа без НДС: цена с НДС — НДС внутри суммы, иначе сверху."""
    total = _money(line.get("Сумма"))
    return total - _money(line.get("СуммаНДС")) if included else total


def _digest(head: dict, lines: list[dict]) -> str:
    text = json.dumps([head, lines], sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode()).hexdigest()


def _parties(payloads) -> dict[str, int]:
    """Контрагенты 1С и связь с клиентом CRM по БИН или ИИН. Пропавший — неактивный."""
    bins = clients.ids_by_bin()
    known = {row.onec_ref: row for row in Counterparty.objects.all()}
    live = set()
    for item in payloads(PARTIES):
        if item.get("IsFolder"):
            continue
        ref = item["Ref_Key"]
        code = str(item.get("ИдентификационныйКодЛичности") or "").strip()[:12]
        values = {"name": str(item.get("Description") or "")[:255], "bin": code,
                  "client_id": bins.get(code) if code else None,
                  "is_active": not item.get("DeletionMark")}  # fmt: skip
        row = known.get(ref)
        if row is None:
            known[ref] = Counterparty.objects.create(onec_ref=ref, **values)
        elif any(getattr(row, name) != value for name, value in values.items()):
            Counterparty.objects.filter(pk=row.pk).update(**values)
        live.add(ref)
    Counterparty.objects.exclude(onec_ref__in=live).update(is_active=False)
    return {ref: row.pk for ref, row in known.items()}


def _line_number(record: dict) -> int:
    return int(record["LineNumber"])


def _sales(payloads, parties, products) -> dict[str, tuple[dict, list[dict]]]:
    """Реализации: шапка проведённого документа и строки регистра «Реализация ТМЗ»."""
    heads = {item["Ref_Key"]: item for item in payloads(SALES) if _live(item)}
    found: dict[str, tuple[dict, list[dict]]] = {}
    lines = defaultdict(list)
    for record in payloads(SALE_LINES):
        if record.get("Active", True) and record.get("Recorder") in heads:
            lines[record["Recorder"]].append(record)
    for ref, item in heads.items():
        rows = [{"line": int(record["LineNumber"]), "product_ref": record["Номенклатура_Key"],
                 "product_id": products.get(record["Номенклатура_Key"]),
                 "quantity": _qty(record.get("Количество")),
                 "revenue": _money(record.get("Сумма")) - _money(record.get("НДС")),
                 "vat": _money(record.get("НДС")), "cost": _money(record.get("Стоимость"))}
                for record in sorted(lines[ref], key=_line_number)]  # fmt: skip
        found[ref] = (_head(item, Sale.Kind.SALE, parties), rows)
    return found


def _returns(payloads, parties, products) -> dict[str, tuple[dict, list[dict]]]:
    """Возвраты от покупателя: строки документа со знаком минус, себестоимость — из строки."""
    found = {}
    for item in payloads(RETURNS):
        if not _live(item):
            continue
        included = bool(item.get("СуммаВключаетНДС"))
        rows = [{"line": int(line["LineNumber"]),
                 "product_ref": line.get("Номенклатура_Key") or EMPTY,
                 "product_id": products.get(line.get("Номенклатура_Key")),
                 "quantity": -_qty(line.get("Количество")), "revenue": -_net(line, included),
                 "vat": -_money(line.get("СуммаНДС")), "cost": -_money(line.get("Себестоимость"))}
                for line in item.get("Товары") or []]  # fmt: skip
        found[item["Ref_Key"]] = (_head(item, Sale.Kind.RETURN, parties), rows)
    return found


def _head(item: dict, kind: str, parties: dict) -> dict:
    return {"kind": kind, "number": str(item.get("Number") or "")[:40], "day": _day(item["Date"]),
            "counterparty_id": parties.get(item.get("Контрагент_Key")),
            "total": _money(item.get("СуммаДокумента"))}  # fmt: skip


def _store(model, line_model, owner: str, docs: dict) -> int:
    """Пишет документы и строки: новый или изменённый документ — строки заново, пропавший —
    удаляется. Отдаёт число записанных документов."""
    known = {row.onec_ref: row for row in model.objects.only("pk", "onec_ref", "digest")}
    written = 0
    for ref, (head, rows) in docs.items():
        digest = _digest(head, rows)
        row = known.get(ref)
        if row is not None and row.digest == digest:
            continue
        if row is None:
            row = model.objects.create(onec_ref=ref, digest=digest, **head)
        else:
            model.objects.filter(pk=row.pk).update(digest=digest, **head)
            line_model.objects.filter(**{owner: row.pk}).delete()
        line_model.objects.bulk_create([line_model(**{owner: row.pk}, **line) for line in rows])
        written += 1
    gone = [known[ref].pk for ref in set(known) - set(docs)]
    for start in range(0, len(gone), CHUNK):  # куски: у запроса базы есть предел параметров
        model.objects.filter(pk__in=gone[start : start + CHUNK]).delete()
    return written


def _purchases(payloads, parties, products) -> dict[str, tuple[dict, list[dict]]]:
    """Поступления от поставщиков: цена закупки без НДС за единицу."""
    found = {}
    for item in payloads(PURCHASES):
        if not _live(item):
            continue
        included = bool(item.get("СуммаВключаетНДС"))
        rows = []
        for line in item.get("Товары") or []:
            quantity, amount = _qty(line.get("Количество")), _net(line, included)
            rows.append({"line": int(line["LineNumber"]),
                         "product_ref": line.get("Номенклатура_Key") or EMPTY,
                         "product_id": products.get(line.get("Номенклатура_Key")),
                         "quantity": quantity, "amount": amount,
                         "price": _money(amount / quantity) if quantity else ZERO})  # fmt: skip
        head = _head(item, "", parties)
        head.pop("kind")
        head["supplier_id"] = head.pop("counterparty_id")
        found[item["Ref_Key"]] = (head, rows)
    return found


def _payer(item: dict) -> str:
    """Контрагент оплаты: у кассы поле составное, контрагентом бывает и сотрудник."""
    if "Контрагент_Key" in item:
        return item.get("Контрагент_Key") or ""
    if item.get("Контрагент_Type") != PARTY_TYPE:
        return ""
    return item.get("Контрагент") or ""


def _paid_sales(item: dict) -> list[dict]:
    """Реализации 1С из расшифровки платежа и сумма на каждую. Строки без реализации — аванс."""
    found: dict[str, Decimal] = {}
    for line in item.get("РасшифровкаПлатежа") or []:
        ref = line.get("Сделка") or ""
        if line.get("Сделка_Type") == SALE_TYPE and ref and ref != EMPTY:
            found[ref] = found.get(ref, ZERO) + _money(line.get("СуммаПлатежа"))
    return [{"sale": ref, "sum": str(total)} for ref, total in sorted(found.items())]


def _payments(payloads, parties) -> dict[str, dict]:
    """Оплаты покупателей: проведённый документ с видом операции «Оплата покупателя».
    Возврат денег покупателю и прочие поступления — не оплата."""
    codes = {item["Ref_Key"]: str(item.get("Code") or "")[:3] for item in payloads(CURRENCIES)}
    found = {}
    for entity, (kind, text_field) in PAYMENTS.items():
        for item in payloads(entity):
            if not _live(item) or item.get("ВидОперации") != CUSTOMER_PAYMENT:
                continue
            purpose = str(item.get(text_field) or "") if text_field else ""
            found[item["Ref_Key"]] = {
                "kind": kind, "number": str(item.get("Number") or "")[:40],
                "day": _day(item["Date"]), "counterparty_id": parties.get(_payer(item)),
                "total": _money(item.get("СуммаДокумента")),
                "currency": codes.get(item.get("ВалютаДокумента_Key"), ""),
                "purpose": " ".join(purpose.split())[:500], "sales": _paid_sales(item),
            }  # fmt: skip
    return found


def _store_payments(docs: dict[str, dict]) -> int:
    """Пишет оплаты: новая или изменённая — заново, пропавшая из 1С — удаляется."""
    known = {row.onec_ref: row for row in Payment.objects.only("pk", "onec_ref", "digest")}
    written = 0
    for ref, head in docs.items():
        digest = _digest(head, [])
        row = known.get(ref)
        if row is not None and row.digest == digest:
            continue
        if row is None:
            Payment.objects.create(onec_ref=ref, digest=digest, **head)
        else:
            Payment.objects.filter(pk=row.pk).update(digest=digest, **head)
        written += 1
    gone = [known[ref].pk for ref in set(known) - set(docs)]
    for start in range(0, len(gone), CHUNK):
        Payment.objects.filter(pk__in=gone[start : start + CHUNK]).delete()
    return written


def rebuild(payloads: Callable[[str], Iterable[dict]]) -> dict:
    """Строит контрагентов, продажи, возвраты, закупки и оплаты из сырого слоя. Повтор не меняет
    таблиц: документ с тем же отпечатком не пишется заново."""
    with transaction.atomic():
        parties = _parties(payloads)
        products = catalog.ids_by_ref()
        sales = {**_sales(payloads, parties, products), **_returns(payloads, parties, products)}
        written = _store(Sale, SaleLine, "sale_id", sales)
        bought = _store(Purchase, PurchaseLine, "purchase_id",
                        _purchases(payloads, parties, products))  # fmt: skip
        payments = _payments(payloads, parties)
        paid = _store_payments(payments)
    return {"ledger_sales": len(sales), "ledger_written": written,
            "ledger_purchases": Purchase.objects.count(), "ledger_bought": bought,
            "ledger_payments": len(payments), "ledger_paid": paid}  # fmt: skip


# ---------- Чтение для отчётов ----------


def sales_lines(start, end) -> list[dict]:
    """Строки продаж и возвратов 1С за период по дням: товар, группа, клиент, выручка без НДС,
    себестоимость. Возврат — со знаком минус."""
    rows = (
        SaleLine.objects.filter(sale__day__gte=start, sale__day__lte=end)
        .select_related("sale__counterparty__client", "product")
        .order_by("sale__day", "sale_id", "line")
    )
    found = []
    for row in rows:
        party = row.sale.counterparty
        name = party.name if party else ""
        if party and party.client:
            name = party.client.name
        found.append({
            "sale_id": row.sale_id,
            "day": row.sale.day,
            "kind": row.sale.kind,
            "client_id": party.client_id if party else None,
            "client": name,
            "party_id": party.pk if party else None,
            "product_id": row.product_id,
            "product": row.product.name if row.product else "",
            "group": row.product.group_name if row.product else "",
            "quantity": row.quantity,
            "revenue": row.revenue,
            "cost": row.cost,
        })  # fmt: skip
    return found


def last_purchases() -> dict[int, dict]:
    """Последняя закупка товара: цена без НДС за единицу, поставщик, день (S58)."""
    rows = (
        PurchaseLine.objects.exclude(product=None)
        .select_related("purchase__supplier")
        .order_by("product_id", "-purchase__day", "-purchase_id", "-line")
    )
    found: dict[int, dict] = {}
    for row in rows:
        if row.product_id in found:
            continue
        supplier = row.purchase.supplier
        found[row.product_id] = {"price": row.price, "day": row.purchase.day,
                                 "supplier": supplier.name if supplier else ""}  # fmt: skip
    return found


def receipts_after(since: dict[int, date]) -> dict[int, list[dict]]:
    """Поступления 1С с самого раннего дня since (S65, D-147): {товар: [{"day", "number"}]}.

    Строка заказа сама выбирает первое поступление не раньше своего дня отметки «Заказали»."""
    if not since:
        return {}
    rows = (
        PurchaseLine.objects.filter(
            product_id__in=list(since), purchase__day__gte=min(since.values())
        )
        .select_related("purchase")
        .order_by("purchase__day", "purchase_id", "line")
    )
    found: dict[int, list[dict]] = {}
    for row in rows:
        found.setdefault(row.product_id, []).append(
            {"day": row.purchase.day, "number": row.purchase.number}
        )
    return found


def bought_between(start, end) -> Decimal:
    """Закупки за период без НДС: сумма строк проведённых поступлений 1С."""
    total = PurchaseLine.objects.filter(purchase__day__gte=start, purchase__day__lte=end).aggregate(
        total=Sum("amount")
    )["total"]
    return total or ZERO


def sale_docs(end) -> list[tuple]:
    """Реализации 1С по день end (S59, бонус): номер, клиент CRM, контрагент, день. По дню и
    номеру: первая покупка клиента и номер каждой покупки. Возврат — не покупка."""
    rows = Sale.objects.filter(kind=Sale.Kind.SALE, day__lte=end).order_by("day", "id")
    return list(rows.values_list("pk", "counterparty__client_id", "counterparty_id", "day"))


def client_sales(client_id: int) -> list[dict]:
    """Реализации 1С клиента CRM для ритма (A-045): день, сумма, товары. Возврат — не покупка."""
    rows = (
        Sale.objects.filter(kind=Sale.Kind.SALE, counterparty__client_id=client_id)
        .prefetch_related("lines")
        .order_by("day", "id")
    )
    return [
        {"day": row.day, "total": row.total,
         "product_ids": {line.product_id for line in row.lines.all() if line.product_id}}
        for row in rows
    ]  # fmt: skip


# История клиента в карточке (S06): строк за 1 запрос.
HISTORY_PAGE = 20


def client_history(client_id: int, *, offset: int = 0) -> dict:
    """Реализации и возвраты 1С клиента CRM за всё время (S06): итоги по годам и страница строк.

    Возврат идёт со знаком минус. Себестоимость и маржа сюда не попадают: это экран менеджера."""
    rows = Sale.objects.filter(counterparty__client_id=client_id)
    years: dict[int, dict] = {}
    for kind, day, total in rows.values_list("kind", "day", "total"):
        year = years.setdefault(day.year, {"year": day.year, "sales": 0, "sum": Decimal(0)})
        sign = -1 if kind == Sale.Kind.RETURN else 1
        year["sales"] += 1 if kind == Sale.Kind.SALE else 0
        year["sum"] += sign * total
    page = (
        rows.select_related("counterparty")
        .prefetch_related("lines__product")
        .order_by("-day", "-id")[offset : offset + HISTORY_PAGE]
    )
    items = []
    for sale in page:
        sign = -1 if sale.kind == Sale.Kind.RETURN else 1
        lines = [{"product": line.product.name if line.product else "", "quantity": line.quantity,
                  "unit": line.product.unit if line.product else ""}
                 for line in sorted(sale.lines.all(), key=lambda line: line.line)]  # fmt: skip
        items.append({"id": sale.pk, "kind": sale.kind, "day": sale.day, "number": sale.number,
                      "total": sign * sale.total, "lines": lines})  # fmt: skip
    count = rows.count()
    return {"years": sorted(years.values(), key=lambda year: -year["year"]), "count": count,
            "rows": items, "more": offset + len(items) < count}  # fmt: skip


def sale_totals(refs) -> dict[str, Decimal]:
    """Проведённые реализации 1С по ссылкам: ссылка → сумма документа."""
    rows = Sale.objects.filter(kind=Sale.Kind.SALE, onec_ref__in=list(refs))
    return dict(rows.values_list("onec_ref", "total"))


def client_onec_ref(client_id: int) -> str:
    """Контрагент 1С клиента CRM, связанный по БИН (S92): живой, первый по порядку. Нет — пусто."""
    rows = Counterparty.objects.filter(client_id=client_id, is_active=True).order_by("pk")
    return rows.values_list("onec_ref", flat=True).first() or ""


def sale_client_ids() -> set[int]:
    """Клиенты CRM, у которых есть реализация 1С."""
    rows = Sale.objects.filter(kind=Sale.Kind.SALE, counterparty__client__isnull=False)
    return set(rows.values_list("counterparty__client_id", flat=True))


def payments_between(start, end) -> list[dict]:
    """Оплаты покупателей 1С за период (T10): день, вид, номер, клиент CRM, сумма, валюта,
    назначение и реализации 1С, которые закрывает оплата."""
    rows = (
        Payment.objects.filter(day__gte=start, day__lte=end)
        .select_related("counterparty__client")
        .order_by("day", "id")
    )
    found = []
    for row in rows:
        party = row.counterparty
        client = party.client if party else None
        found.append({
            "id": row.pk, "kind": row.kind, "number": row.number, "day": row.day,
            "client_id": client.pk if client else None,
            "client": client.name if client else party.name if party else "",
            "total": row.total, "currency": row.currency, "purpose": row.purpose,
            "sales": [item["sale"] for item in row.sales],
            "sale_sums": {item["sale"]: Decimal(item["sum"]) for item in row.sales},
            "ref": row.onec_ref,
        })  # fmt: skip
    return found


def payments_by_refs(refs) -> list[dict]:
    """Оплаты 1С по ссылкам документов (T35): вид, номер, день, сумма, валюта. Удалённой в 1С
    оплаты нет в ответе."""
    rows = Payment.objects.filter(onec_ref__in=list(refs)).order_by("day", "id")
    return [
        {"kind": row.kind, "number": row.number, "day": row.day, "total": row.total,
         "currency": row.currency, "ref": row.onec_ref}
        for row in rows
    ]  # fmt: skip


def sales_since(day) -> list[dict]:
    """Реализации 1С с дня day (T32): ссылка, номер, день, клиент CRM, контрагент, сумма.
    Возврат — не отгрузка."""
    rows = (
        Sale.objects.filter(kind=Sale.Kind.SALE, day__gte=day)
        .select_related("counterparty")
        .order_by("day", "id")
    )
    return [
        {"ref": row.onec_ref, "number": row.number, "day": row.day, "total": row.total,
         "client_id": row.counterparty.client_id if row.counterparty else None,
         "party": row.counterparty.name if row.counterparty else ""}
        for row in rows
    ]  # fmt: skip


def has_sales() -> bool:
    """Продажи 1С уже прочитаны: до первого чтения панели не показывают нули маржи."""
    return Sale.objects.exists()
