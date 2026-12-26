"""Продажи, возвраты и закупки 1С (S58, D-103): строит таблицы из сырого слоя и отдаёт отчётам
выручку, себестоимость и маржу. В 1С модуль не пишет.

Выручка строки = «Сумма» регистра «Реализация ТМЗ» минус «НДС» регистра. Проба на тестовой базе
02.12.2026: при цене с НДС регистр хранит сумму с НДС (11 200) и НДС отдельно (1 200).
Себестоимость — «Стоимость» того же регистра: её считает 1С при проведении.

2 базы 1С (T38, D-171): модуль читает обе. Вторая база ведёт весь товар и все продажи, поэтому
продажи и закупки для отчётов берутся из неё, когда CRM уже прочла её продажи («книга»).
Официальная база — продажи с документами. Оплаты — из обеих баз: это разные деньги. Ссылка
документа второй базы наружу идёт с меткой «second:»: ссылки 2 баз не связаны.
"""

import hashlib
import json
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Count, F, Max, Min, Q, Sum
from django.utils import timezone

from apps.audit.service import named
from apps.catalog import service as catalog
from apps.clients import service as clients
from apps.printing import service as printing
from config.bases import Base
from config.errors import ApiProblem
from config.undo import need_undo

from .models import Counterparty, Payment, Purchase, PurchaseLine, Sale, SaleLine

named(Counterparty, "name", seen="clients")

SECOND_MARK = "second:"


def qualified(base: str, ref: str) -> str:
    """Ссылка документа 1С для других модулей: официальная база — как есть, вторая — с меткой."""
    return ref if base == Base.MAIN else f"{SECOND_MARK}{ref}"


def split_ref(ref: str) -> tuple[str, str]:
    """Ссылка с меткой базы (qualified) → база и ссылка 1С."""
    if ref.startswith(SECOND_MARK):
        return Base.SECOND, ref[len(SECOND_MARK) :]
    return Base.MAIN, ref


def _by_base(refs) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {base: set() for base in Base.values}
    for ref in refs:
        if ref:
            base, raw = split_ref(ref)
            found[base].add(raw)
    return found


def book(docs: str = "") -> str | None:
    """База продаж и закупок для отчёта. Все продажи — вторая база, если её продажи уже прочитаны,
    иначе официальная. «С документами» — официальная база. «Без документов» отдельно 1С не ведёт:
    None, отчёт такие числа не показывает."""
    if docs == "without":
        return None
    if docs == "with":
        return Base.MAIN
    return Base.SECOND if Sale.objects.filter(base=Base.SECOND).exists() else Base.MAIN


PARTIES = "Catalog_Контрагенты"
DEBTS = "AccountingRegister_Типовой_Долги"  # сальдо счетов 1210 и 3510 (T71, D-316)
SALES = "Document_РеализацияТоваровУслуг"
SALE_LINES = "AccumulationRegister_РеализацияТМЗ"
RETURNS = "Document_ВозвратТоваровОтПокупателя"
PURCHASES = "Document_ПоступлениеТоваровУслуг"
CURRENCIES = "Catalog_Валюты"
TENGE = ("398", "")  # пусто — 1С валюту не указала
UNKNOWN = "?"  # валюта указана, а в справочнике CRM её нет: за тенге не выдаём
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
    """Документ считается: проведён, не помечен на удаление, дата есть."""
    return bool(item.get("Posted") and item.get("Date")) and not item.get("DeletionMark")


def _codes(payloads) -> dict[str, str]:
    """Код классификатора каждой валюты 1С: 398 — тенге."""
    return {item["Ref_Key"]: str(item.get("Code") or "")[:3] for item in payloads(CURRENCIES)}


def _currency(item: dict, codes: dict[str, str]) -> str:
    ref = item.get("ВалютаДокумента_Key") or EMPTY
    return "" if ref == EMPTY else codes.get(ref) or UNKNOWN


def _rate(item: dict, codes: dict[str, str]) -> Decimal | None:
    """Сколько тенге стоит единица валюты документа: курс из самого документа (D-353).

    Документ в тенге — 1, даже если договор в валюте: курс тогда относится к договору.
    Валюта есть, а курса нет — None: сумма в тенге неизвестна."""
    if _currency(item, codes) in TENGE:
        return Decimal(1)
    rate = Decimal(str(item.get("КурсВзаиморасчетов") or 0))
    times = Decimal(str(item.get("КратностьВзаиморасчетов") or 1))
    return rate / times if rate > 0 and times > 0 else None


def _net(line: dict, included: bool) -> Decimal:
    """Сумма строки документа без НДС: цена с НДС — НДС внутри суммы, иначе сверху."""
    total = _money(line.get("Сумма"))
    return total - _money(line.get("СуммаНДС")) if included else total


def _digest(head: dict, lines: list[dict]) -> str:
    text = json.dumps([head, lines], sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode()).hexdigest()


def _parties(payloads, base: str) -> dict[str, int]:
    """Контрагенты 1С базы и связь с клиентом CRM: ответ человека (T72), иначе БИН или ИИН.
    Пропавший — неактивный. Ответ общий для 2 баз: ссылки общих записей совпадают (T43)."""
    bins = clients.ids_by_bin()
    chosen = dict(
        Counterparty.objects.filter(decision=Counterparty.Decision.LINK, client__isnull=False)
        .values_list("onec_ref", "client_id")
    )  # fmt: skip
    known = {row.onec_ref: row for row in Counterparty.objects.filter(base=base)}
    owed = {item["Контрагент_Key"]: _money(item.get("Сумма")) for item in payloads(DEBTS)}
    live = set()
    for item in payloads(PARTIES):
        if item.get("IsFolder"):
            continue
        ref = item["Ref_Key"]
        code = str(item.get("ИдентификационныйКодЛичности") or "").strip()[:12]
        values = {"name": str(item.get("Description") or "")[:255], "bin": code,
                  "client_id": chosen.get(ref) or (bins.get(code) if code else None),
                  "is_active": not item.get("DeletionMark"),
                  # Среза нет — долга CRM не знает; срез есть, а строки нет — клиент в расчёте.
                  "owed": owed.get(ref, Decimal(0)) if owed else None}  # fmt: skip
        row = known.get(ref)
        if row is None:
            known[ref] = Counterparty.objects.create(base=base, onec_ref=ref, **values)
        elif any(getattr(row, name) != value for name, value in values.items()):
            Counterparty.objects.filter(pk=row.pk).update(**values)
        live.add(ref)
    # Покупателя в 1С больше нет: прежний долг не стоит как нынешний.
    lost = Counterparty.objects.filter(base=base).exclude(onec_ref__in=live)
    lost.update(is_active=False, owed=None)
    return {ref: row.pk for ref, row in known.items()}


def _line_number(record: dict) -> int:
    return int(record["LineNumber"])


def _sales(payloads, parties, products) -> dict[str, tuple[dict, list[dict]]]:
    """Реализации: шапка проведённого документа и строки регистра «Реализация ТМЗ»."""
    codes = _codes(payloads)
    heads = {item["Ref_Key"]: item for item in payloads(SALES) if _live(item)}
    found: dict[str, tuple[dict, list[dict]]] = {}
    lines = defaultdict(list)
    for record in payloads(SALE_LINES):
        if record.get("Active", True) and record.get("Recorder") in heads:
            lines[record["Recorder"]].append(record)
    for ref, item in heads.items():
        rows = [{"line": int(record["LineNumber"]),
                 "product_ref": record.get("Номенклатура_Key") or EMPTY,
                 "product_id": products.get(record.get("Номенклатура_Key")),
                 "quantity": _qty(record.get("Количество")),
                 "revenue": _money(record.get("Сумма")) - _money(record.get("НДС")),
                 "vat": _money(record.get("НДС")), "cost": _money(record.get("Стоимость"))}
                for record in sorted(lines[ref], key=_line_number)]  # fmt: skip
        rate = _rate(item, codes)
        head = _head(item, Sale.Kind.SALE, parties, rate)
        if rate is None:  # курса нет, а регистр 1С ведёт в тенге: сумма — из него, не ноль
            head["total"] = sum((row["revenue"] + row["vat"] for row in rows), ZERO)
        found[ref] = (head, rows)
    return found


def _returns(payloads, parties, products) -> dict[str, tuple[dict, list[dict]]]:
    """Возвраты от покупателя: строки документа со знаком минус, себестоимость — из строки."""
    codes = _codes(payloads)
    found = {}
    for item in payloads(RETURNS):
        if not _live(item):
            continue
        included, rate = bool(item.get("СуммаВключаетНДС")), _rate(item, codes)
        rows = [{"line": int(line["LineNumber"]),
                 "product_ref": line.get("Номенклатура_Key") or EMPTY,
                 "product_id": products.get(line.get("Номенклатура_Key")),
                 "quantity": -_qty(line.get("Количество")),
                 "revenue": -_tenge(_net(line, included), rate),
                 "vat": -_tenge(_money(line.get("СуммаНДС")), rate),
                 "cost": -_money(line.get("Себестоимость"))}
                for line in item.get("Товары") or []]  # fmt: skip
        head = {**_head(item, Sale.Kind.RETURN, parties, rate), "sale_ref": _returned_sale(item)}
        found[item["Ref_Key"]] = (head, rows)
    return found


def _returned_sale(item: dict) -> str:
    """Реализация, по которой возврат: «Сделка», иначе «Документ основание». Нет — пусто."""
    for name in ("Сделка", "ДокументОснование"):
        ref = item.get(name) or ""
        if item.get(f"{name}_Type") == SALE_TYPE and ref != EMPTY:
            return ref[:36]
    return ""


def _tenge(amount: Decimal, rate: Decimal | None) -> Decimal:
    return _money(amount * rate) if rate is not None else ZERO


def _head(item: dict, kind: str, parties: dict, rate: Decimal | None) -> dict:
    return {"kind": kind, "number": str(item.get("Number") or "")[:40], "day": _day(item["Date"]),
            "counterparty_id": parties.get(item.get("Контрагент_Key")),
            "total": _tenge(_money(item.get("СуммаДокумента")), rate)}  # fmt: skip


def _store(model, line_model, owner: str, docs: dict, base: str) -> int:
    """Пишет документы базы и строки: новый или изменённый документ — строки заново, пропавший —
    удаляется. Отдаёт число записанных документов."""
    rows = model.objects.filter(base=base).only("pk", "onec_ref", "digest")
    known = {row.onec_ref: row for row in rows}
    written = 0
    for ref, (head, rows) in docs.items():
        digest = _digest(head, rows)
        row = known.get(ref)
        if row is not None and row.digest == digest:
            continue
        if row is None:
            row = model.objects.create(base=base, onec_ref=ref, digest=digest, **head)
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
    """Поступления от поставщиков: цена закупки без НДС за единицу, в тенге."""
    codes = _codes(payloads)
    found = {}
    for item in payloads(PURCHASES):
        if not _live(item):
            continue
        included, rate = bool(item.get("СуммаВключаетНДС")), _rate(item, codes)
        rows = []
        # Курса нет: рубли за тенге не выдаём, прежняя цена закупки товара остаётся последней.
        for line in (item.get("Товары") or []) if rate is not None else []:
            quantity = _qty(line.get("Количество"))
            amount = _tenge(_net(line, included), rate)
            rows.append({"line": int(line["LineNumber"]),
                         "product_ref": line.get("Номенклатура_Key") or EMPTY,
                         "product_id": products.get(line.get("Номенклатура_Key")),
                         "quantity": quantity, "amount": amount,
                         "price": _money(amount / quantity) if quantity else ZERO})  # fmt: skip
        head = _head(item, "", parties, rate)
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
    codes = _codes(payloads)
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
                "currency": _currency(item, codes),
                "purpose": " ".join(purpose.split())[:500], "sales": _paid_sales(item),
            }  # fmt: skip
    return found


def _store_payments(docs: dict[str, dict], base: str) -> int:
    """Пишет оплаты базы: новая или изменённая — заново, пропавшая из 1С — удаляется."""
    rows = Payment.objects.filter(base=base).only("pk", "onec_ref", "digest")
    known = {row.onec_ref: row for row in rows}
    written = 0
    for ref, head in docs.items():
        digest = _digest(head, [])
        row = known.get(ref)
        if row is not None and row.digest == digest:
            continue
        if row is None:
            Payment.objects.create(base=base, onec_ref=ref, digest=digest, **head)
        else:
            Payment.objects.filter(pk=row.pk).update(digest=digest, **head)
        written += 1
    gone = [known[ref].pk for ref in set(known) - set(docs)]
    for start in range(0, len(gone), CHUNK):
        Payment.objects.filter(pk__in=gone[start : start + CHUNK]).delete()
    return written


def rebuild(payloads: Callable[..., Iterable[dict]]) -> dict:
    """Строит контрагентов, продажи, возвраты, закупки и оплаты каждой базы из сырого слоя.
    Повтор не меняет таблиц: документ с тем же отпечатком не пишется заново.

    payloads(имя сущности, база) отдаёт записи 1С базы. Строка продажи второй базы идёт на
    главную запись товара (S69): товар 2 баз — 1 товар CRM."""
    stats = dict.fromkeys(("ledger_sales", "ledger_written", "ledger_bought", "ledger_payments",
                           "ledger_paid"), 0)  # fmt: skip
    with transaction.atomic():
        for base in Base.values:

            def read(entity, base=base):
                return payloads(entity, base)

            parties = _parties(read, base)
            products = catalog.ids_by_ref(base)
            sales = {**_sales(read, parties, products), **_returns(read, parties, products)}
            stats["ledger_sales"] += len(sales)
            stats["ledger_written"] += _store(Sale, SaleLine, "sale_id", sales, base)
            stats["ledger_bought"] += _store(Purchase, PurchaseLine, "purchase_id",
                                             _purchases(read, parties, products), base)  # fmt: skip
            payments = _payments(read, parties)
            stats["ledger_payments"] += len(payments)
            stats["ledger_paid"] += _store_payments(payments, base)
    return {**stats, "ledger_purchases": Purchase.objects.count()}


# ---------- Чтение для отчётов ----------


def sales_lines(start, end, *, docs: str = "", client_ids=None) -> list[dict]:
    """Строки продаж и возвратов 1С книги (book) за период по дням: товар, группа, клиент,
    выручка без НДС, НДС, себестоимость. Возврат — со знаком минус. client_ids — только их."""
    rows = SaleLine.objects.filter(sale__base=book(docs), sale__day__gte=start, sale__day__lte=end)
    if client_ids is not None:
        rows = rows.filter(sale__counterparty__client_id__in=list(client_ids))
    rows = (
        rows.order_by("sale__day", "sale_id", "line")
        .values_list(
            "sale_id", "sale__day", "sale__kind", "sale__counterparty_id",
            "sale__counterparty__name", "sale__counterparty__client_id",
            "sale__counterparty__client__name", "product_id", "product__name",
            "product__group_name", "quantity", "revenue", "vat", "cost",
        )
    )  # fmt: skip
    return [
        {
            "sale_id": sale,
            "day": day,
            "kind": kind,
            "client_id": client_id,
            "client": (client if client_id else party) or "",
            "party_id": party_id,
            "product_id": product_id,
            "product": product or "",
            "group": group or "",
            "quantity": quantity,
            "revenue": revenue,
            "vat": vat,
            "cost": cost,
        }
        for (sale, day, kind, party_id, party, client_id, client, product_id, product, group,
             quantity, revenue, vat, cost) in rows
    ]  # fmt: skip


def sales_between(start=None, end=None, *, docs: str = "", client_ids=None) -> list[dict]:
    """Реализации 1С книги (book) по дням: ссылка (qualified), номер, день, сумма с НДС, клиент
    CRM и контрагент. Возврат — не покупка. Без границ — вся история; client_ids — только их."""
    rows = Sale.objects.filter(base=book(docs), kind=Sale.Kind.SALE)
    if start is not None:
        rows = rows.filter(day__gte=start)
    if end is not None:
        rows = rows.filter(day__lte=end)
    if client_ids is not None:
        rows = rows.filter(counterparty__client_id__in=list(client_ids))
    return [
        {"sale_id": sale, "ref": qualified(base, ref), "number": number, "day": day,
         "total": total, "party_id": party_id, "client_id": client_id,
         "client": (client if client_id else party) or ""}
        for sale, base, ref, number, day, total, party_id, party, client_id, client in
        rows.order_by("day", "id").values_list(
            "pk", "base", "onec_ref", "number", "day", "total", "counterparty_id",
            "counterparty__name", "counterparty__client_id", "counterparty__client__name")
    ]  # fmt: skip


def first_sales(docs: str = "") -> list[dict]:
    """Первая реализация 1С каждого контрагента: день, клиент CRM и контрагент."""
    rows = (
        Sale.objects.filter(base=book(docs), kind=Sale.Kind.SALE)
        .values_list("counterparty_id", "counterparty__client_id")
        .annotate(first=Min("day"))
        .order_by()
    )
    return [{"party_id": party, "client_id": client, "day": day} for party, client, day in rows]


def last_purchases() -> dict[int, dict]:
    """Последняя закупка товара: цена без НДС за единицу, поставщик, день (S58)."""
    rows = (
        PurchaseLine.objects.filter(purchase__base=book())
        .exclude(product=None)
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
            purchase__base=book(),
            product_id__in=list(since),
            purchase__day__gte=min(since.values()),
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


def bought_between(start, end, *, docs: str = "") -> Decimal:
    """Закупки книги (book) за период без НДС: сумма строк проведённых поступлений 1С."""
    rows = PurchaseLine.objects.filter(
        purchase__base=book(docs), purchase__day__gte=start, purchase__day__lte=end
    )
    total = rows.aggregate(total=Sum("amount"))["total"]
    return total or ZERO


def sale_docs(end) -> list[tuple]:
    """Реализации 1С по день end (S59, бонус): номер, клиент CRM, контрагент, день. По дню и
    номеру: первая покупка клиента и номер каждой покупки. Возврат — не покупка."""
    rows = Sale.objects.filter(base=book(), kind=Sale.Kind.SALE, day__lte=end).order_by("day", "id")
    return list(rows.values_list("pk", "counterparty__client_id", "counterparty_id", "day"))


def client_sales(client_id: int) -> list[dict]:
    """Реализации 1С клиента CRM для ритма (A-045): день, сумма, товары. Возврат — не покупка."""
    rows = (
        Sale.objects.filter(base=book(), kind=Sale.Kind.SALE, counterparty__client_id=client_id)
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
    rows = Sale.objects.filter(base=book(), counterparty__client_id=client_id)
    years: dict[int, dict] = {}
    for kind, day, total in rows.values_list("kind", "day", "total"):
        year = years.setdefault(
            day.year, {"year": day.year, "sales": 0, "returns": 0, "sum": Decimal(0)}
        )
        sign = -1 if kind == Sale.Kind.RETURN else 1
        year["returns" if kind == Sale.Kind.RETURN else "sales"] += 1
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
    found = {}
    for base, raw in _by_base(refs).items():
        rows = Sale.objects.filter(base=base, kind=Sale.Kind.SALE, onec_ref__in=raw)
        found.update({qualified(base, ref): total for ref, total in
                      rows.values_list("onec_ref", "total")})  # fmt: skip
    return found


def returned_totals(refs) -> dict[str, Decimal]:
    """Возвраты по реализациям 1С: ссылка реализации → сумма её возвратов (T78)."""
    found = {}
    for base, raw in _by_base(refs).items():
        rows = Sale.objects.filter(base=base, kind=Sale.Kind.RETURN, sale_ref__in=raw)
        sums = rows.values_list("sale_ref").annotate(sum=Sum("total")).order_by()
        found.update({qualified(base, ref): total for ref, total in sums})
    return found


def debts(client_ids=None) -> dict[int, dict[str, Decimal]]:
    """Долг клиентов по 1С (T71): {клиент: {база: сальдо}}. Минус — аванс клиента. Базы не
    складываем: вторая ведёт весь товар, а оплаты стоят в обеих. Клиента без покупателя 1С и
    клиента, о долге которого 1С молчит, в ответе нет. client_ids — только их."""
    rows = Counterparty.objects.filter(client__isnull=False, owed__isnull=False)
    if client_ids is not None:
        rows = rows.filter(client_id__in=client_ids)
    found: dict[int, dict[str, Decimal]] = defaultdict(dict)
    for row in rows.order_by().values("client_id", "base").annotate(total=Sum("owed")):
        found[row["client_id"]][row["base"]] = row["total"]
    return dict(found)


def client_onec_ref(client_id: int, base: str = Base.MAIN, same_ref: str = "") -> str:
    """Контрагент базы 1С base клиента CRM (S92): живой, сначала с БИН карточки, потом по порядку.
    Нет — живой контрагент базы со ссылкой same_ref: вторая база — копия официальной, ссылки
    общих записей совпадают (T43). Нет и его — пусто."""
    rows = Counterparty.objects.filter(base=base, is_active=True).order_by("pk")
    own = rows.filter(client_id=client_id)
    same_bin = own.exclude(bin="").filter(bin=F("client__bin"))
    # Во второй базе документ идёт на того же покупателя, что и в официальной.
    twin = own.filter(onec_ref=same_ref) if same_ref else own.none()
    found = (twin.first() or same_bin.first() or own.first() or Counterparty()).onec_ref
    if not found and same_ref:
        found = rows.filter(onec_ref=same_ref).values_list("onec_ref", flat=True).first()
    return found or ""


def buyer_ref(client) -> str:
    """Покупатель официальной 1С у карточки клиента. Пусто — карточка с 1С не связана.

    Покупателя в 1С удалили (дубль убрал бухгалтер) — берём живого: накладная и акт сверки шли
    на удалённого (T62). Обмен ссылку ещё не видел — она новая, верим ей."""
    if client.onec_ref and not buyer_deleted(client.onec_ref):
        return client.onec_ref
    return client_onec_ref(client.pk)


def buyers_of(client_id: int, base: str = Base.MAIN) -> list[Counterparty]:
    """Живые покупатели базы 1С у карточки: ТОО и ИП одного клиента — 2 покупателя. Записи 1С с
    одним БИН — 1 покупатель."""
    rows = Counterparty.objects.filter(base=base, client_id=client_id, is_active=True)
    found: dict[str, Counterparty] = {}
    for row in rows.order_by("pk"):
        found.setdefault(row.bin or f"#{row.pk}", row)
    return list(found.values())


def picked_buyer(client_id: int, base: str, buyer_id: int | None) -> Counterparty | None:
    """Покупатель, которого назвал человек, в базе base: он сам, запись с той же ссылкой или с тем
    же БИН. Покупателя убрали или отвязали от карточки — выбора нет."""
    pick = Counterparty.objects.filter(pk=buyer_id, client_id=client_id, is_active=True).first()
    if pick is None or pick.base == base:
        return pick
    rows = Counterparty.objects.filter(base=base, client_id=client_id, is_active=True)
    same = rows.filter(onec_ref=pick.onec_ref).first()
    return same or (rows.filter(bin=pick.bin).order_by("pk").first() if pick.bin else None)


def buyer_deleted(ref: str) -> bool:
    """Покупателя официальной базы пометили в 1С на удаление или убрали."""
    return Counterparty.objects.filter(base=Base.MAIN, onec_ref=ref, is_active=False).exists()


def sale_client_ids() -> set[int]:
    """Клиенты CRM, у которых есть реализация 1С."""
    rows = Sale.objects.filter(base=book(), kind=Sale.Kind.SALE, counterparty__client__isnull=False)
    return set(rows.values_list("counterparty__client_id", flat=True))


def abroad_text(total: Decimal, code: str) -> str:
    """Сумма не в тенге со своей валютой: «100 $». Сумма в тенге — пусто."""
    return "" if code in TENGE else printing.money(total, catalog.ISO.get(code, code))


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
        sales = {qualified(row.base, item["sale"]): Decimal(item["sum"]) for item in row.sales}
        found.append({
            "id": row.pk, "kind": row.kind, "number": row.number, "day": row.day,
            "client_id": client.pk if client else None,
            "client": client.name if client else party.name if party else "",
            "total": row.total, "currency": row.currency, "purpose": row.purpose,
            "sales": list(sales), "sale_sums": sales, "ref": qualified(row.base, row.onec_ref),
        })  # fmt: skip
    return found


def payments_by_refs(refs) -> list[dict]:
    """Оплаты 1С по ссылкам документов (T35): вид, номер, день, сумма, валюта. Удалённой в 1С
    оплаты нет в ответе."""
    wanted = _by_base(refs)
    rows = Payment.objects.none()
    for base, found in wanted.items():
        rows = rows | Payment.objects.filter(base=base, onec_ref__in=found)
    return [
        {"kind": row.kind, "number": row.number, "day": row.day, "total": row.total,
         "currency": row.currency, "ref": qualified(row.base, row.onec_ref)}
        for row in rows.order_by("day", "id")
    ]  # fmt: skip


def sales_since(day) -> list[dict]:
    """Реализации 1С книги (book) с дня day (T32): ссылка, база, номер, день, клиент CRM,
    контрагент, сумма. Возврат — не отгрузка."""
    rows = (
        Sale.objects.filter(base=book(), kind=Sale.Kind.SALE, day__gte=day)
        .select_related("counterparty")
        .order_by("day", "id")
    )
    return [
        {"ref": qualified(row.base, row.onec_ref), "base": row.base, "number": row.number,
         "day": row.day, "total": row.total,
         "client_id": row.counterparty.client_id if row.counterparty else None,
         "party": row.counterparty.name if row.counterparty else ""}
        for row in rows
    ]  # fmt: skip


def has_sales() -> bool:
    """Продажи 1С уже прочитаны: до первого чтения панели не показывают нули маржи."""
    return Sale.objects.exists()


# ---------- Покупки клиентов для личного прайса и «белых пятен» (S102, D-188) ----------


def _sold_since(since):
    """Строки реализаций книги продаж (book) с днём не раньше since и товаром CRM."""
    return SaleLine.objects.filter(sale__base=book(), sale__kind=Sale.Kind.SALE,
                                   sale__day__gte=since, product__isnull=False)  # fmt: skip


def client_products(client_id: int, since) -> Counter:
    """Товары клиента в реализациях 1С с дня since: товар → число строк."""
    rows = _sold_since(since).filter(sale__counterparty__client_id=client_id)
    return Counter(rows.values_list("product_id", flat=True))


def popular_products(since, limit: int) -> Counter:
    """Товары, которые с дня since брали больше всего разных клиентов 1С: товар → клиентов."""
    rows = (
        _sold_since(since).filter(sale__counterparty__client__isnull=False)
        .values("product_id")
        .annotate(clients=Count("sale__counterparty__client", distinct=True))
        .order_by("-clients", "product_id")[:limit]
    )  # fmt: skip
    return Counter({row["product_id"]: row["clients"] for row in rows})


def client_groups(since) -> dict[int, set[str]]:
    """Рубрики товаров, которые клиент брал в реализациях 1С с дня since: клиент → рубрики."""
    rows = (
        _sold_since(since).filter(sale__counterparty__client__isnull=False)
        .exclude(product__group_name="")
        .values_list("sale__counterparty__client_id", "product__group_name")
        .distinct()
    )  # fmt: skip
    found: dict[int, set[str]] = defaultdict(set)
    for client_id, group in rows:
        found[client_id].add(group)
    return dict(found)


def baskets_since(since) -> list[tuple]:
    """Строки реализаций с дня since для поиска пар товаров (S80): контрагент, документ, день,
    товар. Копия товара считается его главной записью."""
    rows = _sold_since(since).filter(sale__counterparty__isnull=False)
    return [
        (party, sale, day, main or product)
        for party, sale, day, product, main in rows.values_list(
            "sale__counterparty_id",
            "sale_id",
            "sale__day",
            "product_id",
            "product__duplicate_of_id",
        )
    ]


def buyers_since(since, product_ids=None) -> set[int]:
    """Клиенты CRM с реализацией 1С с дня since; product_ids — только с этими товарами."""
    rows = _sold_since(since).filter(sale__counterparty__client__isnull=False)
    if product_ids is not None:
        rows = rows.filter(product_id__in=list(product_ids))
    return set(rows.values_list("sale__counterparty__client_id", flat=True))


# ---------- Покупатели 1С без карточки (T72) ----------

BUYER_DAYS = 365  # Кто покупал за год, тому нужна карточка. Кто раньше — не мешает в списке.


def _loose_buyers():
    """Покупатели 1С за год, которых CRM не связала с карточкой, и человек ещё не ответил."""
    since = timezone.localdate() - timedelta(days=BUYER_DAYS - 1)
    # Карточку удалили после ответа — покупатель снова без карточки: смотрим на связь, не на ответ.
    year = Q(sales__kind=Sale.Kind.SALE, sales__day__gte=since)
    return (
        Counterparty.objects.filter(base=book(), client=None, is_active=True)
        .exclude(decision=Counterparty.Decision.SKIP)
        .annotate(year_sum=Sum("sales__total", filter=year), year_sales=Count("sales", filter=year),
                  last_on=Max("sales__day", filter=year))
        .filter(year_sales__gt=0)
    )  # fmt: skip


def loose_count() -> int:
    return _loose_buyers().count()


def loose_buyers(*, limit: int, offset: int = 0) -> tuple[list[Counterparty], int]:
    """Страница списка: крупные сверху."""
    rows = _loose_buyers().order_by("-year_sum", "pk")
    return list(rows[offset : offset + limit]), rows.count()


def decide_buyer(buyer_id: int, *, client_id: int | None, actor) -> Counterparty:
    """Ответ человека: карточка покупателя (client_id) или «карточка не нужна» (None).

    Пустой БИН карточки берётся из 1С: без него нет накладной и акта. Ответ — для обеих баз."""
    with transaction.atomic():
        buyer = Counterparty.objects.select_for_update().filter(pk=buyer_id).first()
        if buyer is None:
            raise ApiProblem(404, "not_found")
        # Новая карточка с этим БИН уже связана (follow_bin), человек ещё не отвечал: ответ с ней
        # же — не спор. Повтор ответа закрыт: он забрал бы «Вернуть» у того, кто ответил первым.
        taken = buyer.client_id is not None and (buyer.decision or buyer.client_id != client_id)
        if taken or buyer.decision == Counterparty.Decision.SKIP:
            raise ApiProblem(409, "buyer_closed")
        filled = client_id is not None and clients.fill_bin(client_id, buyer.bin)
        same = Counterparty.objects.filter(
            Q(client=None) | Q(client_id=client_id), onec_ref=buyer.onec_ref
        )
        kind = Counterparty.Decision.SKIP if client_id is None else Counterparty.Decision.LINK
        same.update(client_id=client_id, decision=kind, decided_by=actor,
                    decided_at=timezone.now(), filled_bin=filled)  # fmt: skip
    buyer.refresh_from_db()
    return buyer


def reopen_buyer(buyer_id: int, *, actor) -> Counterparty:
    """«Вернуть»: свой ответ, в течение часа. Отдаёт покупателя с прежней связью."""
    with transaction.atomic():
        buyer = Counterparty.objects.select_for_update().filter(pk=buyer_id).first()
        if buyer is None:
            raise ApiProblem(404, "not_found")
        if not buyer.decision:
            raise ApiProblem(409, "undo_gone")
        need_undo(actor, buyer.decided_by_id, buyer.decided_at)
        client_id = buyer.client_id
        if buyer.filled_bin and client_id is not None:
            clients.drop_bin(client_id, buyer.bin)
        Counterparty.objects.filter(
            onec_ref=buyer.onec_ref, decision=buyer.decision, client_id=client_id
        ).update(client=None, decision="", decided_by=None, decided_at=None, filled_bin=False)
    return buyer


def follow_bin(client_id: int, code: str) -> None:
    """БИН карточки изменился: связь с покупателем 1С — сразу, а не после обмена. Ответ человека
    не трогаем."""
    own = Counterparty.objects.filter(decision="")
    own.filter(client_id=client_id).exclude(bin=code or "-").update(client=None)
    if code:
        own.filter(client=None, bin=code).update(client_id=client_id)
