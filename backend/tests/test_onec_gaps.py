"""Пустое поле в 1 записи 1С (T62, круг 62): сборка таблиц идёт одной сделкой с базой, и 1 такая
запись останавливала бы весь обмен. Тест пустит поле каждой записи по очереди."""

import copy

from django.db import transaction

from apps.catalog import service as catalog
from apps.catalog.models import Price, Product
from apps.ledger import service as ledger
from apps.ledger.models import Payment, Sale, SaleLine

from .test_ledger import BOOK
from .test_onec import DATA
from .test_payments import BANK, line, pay

KEYS = ("Ref_Key", "Recorder", "LineNumber")  # без них записи нет в сыром слое
MISSING = object()
RECORDS = {
    **DATA,
    **BOOK,
    "Catalog_Склады": [{"Ref_Key": "w-1", "Description": "Склад", "DeletionMark": False}],
    "AccountingRegister_Типовой_Остатки": [
        {"Номенклатура_Key": "p-1", "Склад_Key": "w-1", "Количество": 5}
    ],
    BANK: [pay("bank-1", "2026-11-10", 100, НазначениеПлатежа="Счёт 1", lines=[line(1, 100, "s")])],
}


def build(records):
    def payloads(entity, base="main"):
        return iter(records.get(entity, []) if base == "main" else [])

    catalog.rebuild(payloads)
    ledger.rebuild(payloads)


def spots(item, path=()):
    """Путь к каждому полю записи и к полям строк её таблиц."""
    for name, value in item.items():
        if name in KEYS:
            continue
        yield (*path, name)
        for number, row in enumerate(value if isinstance(value, list) else []):
            yield from spots(row, (*path, name, number))


def spoiled(entity, number, path, value):
    records = {**RECORDS, entity: copy.deepcopy(RECORDS[entity])}
    place = records[entity][number]
    for step in path[:-1]:
        place = place[step]
    if value is MISSING:
        del place[path[-1]]
    else:
        place[path[-1]] = value
    return records


def test_no_empty_field_stops_the_exchange(db):
    build(RECORDS)
    tried, failed = 0, []
    for entity, items in RECORDS.items():
        for number, item in enumerate(items[:2]):  # вторая запись каталога — товар, не группа
            for path in spots(item):
                for value in (None, "", MISSING):
                    tried += 1
                    try:
                        with transaction.atomic():
                            build(spoiled(entity, number, path, value))
                            transaction.set_rollback(True)
                    except Exception as problem:
                        failed.append((entity, path, value, type(problem).__name__))
    assert tried > 200
    assert failed == []


def test_record_with_a_gap_is_skipped_and_the_rest_is_built(db):
    """Без даты документа и цены нет, без товара строка продажи остаётся: сумма верна."""
    prices, sales = "InformationRegister_ЦеныНоменклатуры", "Document_РеализацияТоваровУслуг"
    build(RECORDS)
    count, paid = Price.objects.count(), Payment.objects.count()
    for path in (("Цена",), ("Period",)):
        build(spoiled(prices, 0, path, None))
        assert Price.objects.count() == count - 1
    build(spoiled(sales, 0, ("Date",), None))
    assert not Sale.objects.filter(onec_ref="sale-1").exists()
    assert Sale.objects.filter(onec_ref="sale-2").exists()
    build(spoiled(BANK, 0, ("Date",), None))
    assert (paid, Payment.objects.count()) == (1, 0)
    build(spoiled("AccumulationRegister_РеализацияТМЗ", 0, ("Номенклатура_Key",), None))
    row = SaleLine.objects.get(sale__onec_ref="sale-1", line=1)
    assert (row.product_id, row.product_ref, row.revenue) == (None, ledger.EMPTY, 10000)
    build(spoiled("Catalog_Номенклатура", 1, ("Артикул",), None))
    assert Product.objects.get(onec_ref="p-1").article == ""
