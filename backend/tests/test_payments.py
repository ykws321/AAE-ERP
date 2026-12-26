"""Оплаты покупателей из 1С (T10, D-167): сборка из сырого слоя, заказ оплаты, панель отчётов."""

from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone

from apps.clients.models import Client
from apps.ledger import service as ledger
from apps.ledger.models import Counterparty, Payment
from apps.onec.models import WriteTask
from apps.orders.models import Order
from apps.payments import service as payments

from . import test_channels as chat
from .test_orders import cafe, people  # noqa: F401

BANK = "Document_ПлатежноеПоручениеВходящее"
CASH = "Document_ПриходныйКассовыйОрдер"
CARD = "Document_ОплатаОтПокупателяПлатежнойКартой"
SALE_TYPE = "StandardODATA.Document_РеализацияТоваровУслуг"
KZT, USD = "kzt-ref", "usd-ref"
URL = "/api/v1/reports/payments"


def line(n, total, sale="", kind=SALE_TYPE):
    return {"LineNumber": str(n), "Сделка": sale, "Сделка_Type": kind, "СуммаПлатежа": total}


def pay(ref, day, total, *, who="party-1", posted=True, deleted=False,
        kind="ОплатаПокупателя", lines=(), currency=KZT, **extra):  # fmt: skip
    """Документ оплаты в виде ответа OData (проба на тестовой 1С 07.12.2026)."""
    item = {"Ref_Key": ref, "Number": ref.upper(), "Date": f"{day}T10:00:00", "Posted": posted,
            "DeletionMark": deleted, "ВидОперации": kind, "ВалютаДокумента_Key": currency,
            "СуммаДокумента": total, "РасшифровкаПлатежа": list(lines), **extra}  # fmt: skip
    if who is not None:
        item["Контрагент_Key"] = who
    return item


def book(**docs):
    data = {
        "Catalog_Контрагенты": [
            {"Ref_Key": "party-1", "Description": "ТОО Кафе", "IsFolder": False,
             "DeletionMark": False, "ИдентификационныйКодЛичности": "123456789012"},
        ],
        "Catalog_Валюты": [{"Ref_Key": KZT, "Code": "398"}, {"Ref_Key": USD, "Code": "840"}],
        BANK: [], CASH: [], CARD: [],
    }  # fmt: skip
    data.update(docs)
    # Записи официальной базы; вторая база пуста (T38).
    return lambda entity, base="main": iter(data.get(entity, []) if base == "main" else [])


def test_rebuild_keeps_posted_customer_payments_only(db):
    payloads = book(
        **{
            BANK: [
                pay(
                    "bank-1",
                    "2026-12-07",
                    62000,
                    НазначениеПлатежа="Оплата  по счёту,\nCRM №325",
                    lines=[
                        line(1, 50000, "sale-1"),
                        line(2, 12000, "sale-1"),
                        line(3, 1, "bill-1", "StandardODATA.Document_СчетНаОплату"),
                        line(4, 5, "00000000-0000-0000-0000-000000000000"),
                    ],
                ),
                pay("bank-2", "2026-12-07", 999, posted=False),  # не проведён
                pay("bank-3", "2026-12-07", 999, deleted=True),  # помечен на удаление
                pay("bank-4", "2026-12-07", 999, kind="ВозвратДенежныхСредствПоставщиком"),
                pay("bank-5", "2026-12-08", 100, currency=USD),
                pay("bank-6", "2026-12-08", 100, currency="lost-ref"),  # валюты нет в справочнике
            ],
            CASH: [
                pay(
                    "cash-1",
                    "2026-12-07",
                    3750,
                    who=None,
                    Контрагент="party-1",
                    Контрагент_Type="StandardODATA.Catalog_Контрагенты",
                    Основание="Оплата за товар",
                ),
                # Касса от сотрудника: ссылку CRM ищет только среди контрагентов, тип важнее ссылки.
                pay(
                    "cash-2",
                    "2026-12-07",
                    500,
                    who=None,
                    Контрагент="party-1",
                    Контрагент_Type="StandardODATA.Catalog_ФизическиеЛица",
                ),
            ],
            CARD: [
                pay("card-1", "2026-12-07", 700),
                pay("card-2", "2026-12-07", 700, kind="ВозвратДенежныхСредствПокупателю"),
            ],
        }  # fmt: skip
    )
    stats = ledger.rebuild(payloads)
    assert (stats["ledger_payments"], stats["ledger_paid"]) == (6, 6)
    rows = {row.onec_ref: row for row in Payment.objects.all()}
    assert set(rows) == {"bank-1", "bank-5", "bank-6", "cash-1", "cash-2", "card-1"}
    bank = rows["bank-1"]
    assert (bank.kind, bank.number, bank.day, bank.total, bank.currency) == (
        "bank",
        "BANK-1",
        date(2026, 12, 7),
        Decimal("62000.00"),
        "398",
    )
    assert bank.purpose == "Оплата по счёту, CRM №325"  # пробелы и перевод строки схлопнуты
    assert bank.sales == [{"sale": "sale-1", "sum": "62000.00"}]  # только реализации
    assert bank.counterparty.name == "ТОО Кафе"
    assert (rows["cash-1"].kind, rows["cash-1"].purpose) == ("cash", "Оплата за товар")
    assert rows["cash-1"].counterparty == bank.counterparty
    assert rows["cash-2"].counterparty is None  # касса от сотрудника — не покупатель
    assert (rows["card-1"].kind, rows["bank-5"].currency) == ("card", "840")
    assert rows["bank-6"].currency == "?"  # неизвестная валюта — не тенге (D-353)
    again = ledger.rebuild(payloads)
    assert again["ledger_paid"] == 0  # 1С не изменилась: оплаты не пишутся заново
    ledger.rebuild(book())
    assert not Payment.objects.exists()  # пропали из 1С — пропали из CRM


def order(cafe, owner, total, *, stage=Order.Stage.PAYMENT, deferral=0, paid=False, days=0):  # noqa: F811
    now = timezone.now()
    row = Order.objects.create(client=cafe, owner=owner, stage=stage, stage_at=now,
                               total=Decimal(total), deferral_days=deferral,
                               paid_at=now if paid else None)  # fmt: skip
    Order.objects.filter(pk=row.pk).update(created_at=now - timedelta(days=days))
    row.refresh_from_db()
    return row


def payment(n, party, total, *, day=None, purpose="", sales=(), currency="398"):
    return Payment.objects.create(
        onec_ref=f"pay-{n}", kind="bank", number=f"{n:05d}", day=day or timezone.localdate(),
        counterparty=party, total=Decimal(total), currency=currency, purpose=purpose,
        sales=[{"sale": ref, "sum": "1"} for ref in sales], digest="0",
    )  # fmt: skip


def test_payment_finds_its_order_by_sale_number_then_amount(db, people, cafe):  # noqa: F811
    me, other = people["manager"], people["other"]
    party = Counterparty.objects.create(onec_ref="party-1", name="ТОО Кафе", client=cafe)
    stranger = Client.objects.create(name="Чужой", name_key="чужой")
    alien = Counterparty.objects.create(onec_ref="party-2", name="Чужой", client=stranger)
    by_sale = order(cafe, me, "62000", paid=True, stage=Order.Stage.SHIPMENT, days=3)
    WriteTask.objects.create(order_id=by_sale.pk, status="done", payload={}, onec_ref="sale-1")
    by_number = order(cafe, me, "100", days=3)
    by_amount = order(cafe, other, "3750", stage=Order.Stage.RESERVE, days=3)
    twin_a = order(cafe, me, "900", days=3)
    twin_b = order(cafe, me, "900", days=3)
    later = order(cafe, me, "555")  # создан сегодня, оплата вчера — не он
    deferred = order(cafe, me, "777", stage=Order.Stage.RESERVE, deferral=10, days=3)
    yesterday = timezone.localdate() - timedelta(days=1)
    payment(1, party, "62000", sales=["sale-1"], purpose=f"CRM №{by_number.pk}")
    payment(2, party, "100", purpose=f"оплата по счёту, срм № {by_number.pk}")
    payment(3, alien, "100", purpose=f"CRM №{by_number.pk}")  # чужой клиент: номер не его
    payment(4, party, "3750", currency="840")  # та же сумма не в тенге: заказ не её
    payment(5, party, "3750")
    payment(6, party, "900")  # 2 заказа на эту сумму — не угадываем
    payment(7, party, "555", day=yesterday)
    payment(8, party, "3750")  # заказ уже взят оплатой 5
    payment(9, None, "777")
    found = payments.view(timezone.localdate() - timedelta(days=1), timezone.localdate())
    pays = {row["pay_doc"]: (row["match"], row["orders"], row["pay_state"])
            for row in found["payments"]}  # fmt: skip
    assert pays == {
        "00001": ("sale", str(by_sale.pk), "marked"),
        "00002": ("number", str(by_number.pk), "not_marked"),
        "00003": ("", "", ""),
        "00004": ("", "", ""),
        "00005": ("amount", str(by_amount.pk), "not_marked"),
        "00006": ("", "", ""),
        "00007": ("", "", ""),
        "00008": ("", "", ""),
        "00009": ("", "", ""),
    }
    # Свежая оплата первая: человек проверяет сегодняшний день, а не начало периода (T62, круг 143).
    listed = [row["pay_doc"] for row in found["payments"]]
    assert (listed[0], listed[-1]) == ("00009", "00007")
    waiting = {row["order"]: row["pay_number"] for row in found["waiting"]}
    # Отсрочка до отгрузки оплату не ждёт; оплаченный заказ — тоже.
    assert waiting == {by_number.pk: "00002", by_amount.pk: "00005", twin_a.pk: "",
                       twin_b.pk: "", later.pk: ""}  # fmt: skip
    assert deferred.pk not in waiting
    mine = payments.view(yesterday, timezone.localdate(), owner_id=other.pk)
    assert [row["pay_doc"] for row in mine["payments"]] == ["00005"]
    assert [row["order"] for row in mine["waiting"]] == [by_amount.pk]
    # Оплата за прошлый период не входит в таблицу, но заказ её находит.
    earlier = payments.view(yesterday - timedelta(days=5), yesterday - timedelta(days=1))
    assert earlier["payments"] == []
    assert {row["order"]: row["pay_number"] for row in earlier["waiting"]}[by_amount.pk] == "00005"


def test_payments_panel_for_sales_and_accounting(client, people, cafe):  # noqa: F811
    party = Counterparty.objects.create(onec_ref="party-1", name="ТОО Кафе", client=cafe)
    mine = order(cafe, people["manager"], "3750", days=3)
    payment(1, party, "3750")
    payment(2, party, "100", currency="840")
    chat.login(client, people["marketer"])
    assert client.get(URL).status_code == 403
    chat.login(client, people["accountant"])
    data = client.get(URL).json()
    tiles = {tile["key"]: tile["value"] for tile in data["tiles"]}
    assert tiles == {"pay_count": 2, "pay_total": "3750.00", "pay_matched": 1, "pay_unmatched": 1,
                     "pay_not_marked": 1, "pay_waiting": 1}  # fmt: skip
    assert [table["key"] for table in data["tables"]] == ["payments_list", "payments_wait"]
    # 100 $ стояли в столбце «Сумма» как 100 ₸ (D-353). Сумма в валюте — в своём столбце.
    listed = {row["pay_doc"]: (row["pay_sum"], row["pay_abroad"])
              for row in data["tables"][0]["rows"]}  # fmt: skip
    assert listed == {"00001": ("3750.00", ""), "00002": (None, "100\u00a0$")}
    assert "pay_abroad" in {column["key"] for column in data["tables"][0]["columns"]}
    Payment.objects.filter(currency="840").delete()
    data_kzt = client.get(URL).json()
    assert "pay_abroad" not in {column["key"] for column in data_kzt["tables"][0]["columns"]}
    payment(2, party, "100", currency="840")
    assert data["tables"][1]["rows"][0]["order"] == mine.pk
    chat.login(client, people["other"])  # чужой менеджер: ни оплат, ни заказов
    data = client.get(URL).json()
    assert [len(table["rows"]) for table in data["tables"]] == [0, 0]
    chat.login(client, people["manager"])  # своя оплата и оплата в долларах своего клиента
    assert [len(table["rows"]) for table in client.get(URL).json()["tables"]] == [2, 1]


def test_manager_sees_only_own_orders_of_a_shared_payment(db, people, cafe):  # noqa: F811
    """1 оплата закрывает заказы 2 менеджеров: чужой номер менеджер не открыл бы."""
    party = Counterparty.objects.create(onec_ref="party-1", name="ТОО Кафе", client=cafe)
    mine = order(cafe, people["manager"], "3000", days=3)
    alien = order(cafe, people["other"], "2000", days=3)
    for row, ref in ((mine, "sale-m"), (alien, "sale-o")):
        WriteTask.objects.create(order_id=row.pk, status="done", payload={}, onec_ref=ref)
    payment(1, party, "5000", sales=("sale-m", "sale-o"))
    today = timezone.localdate()

    def numbers(owner):
        return [row["orders"] for row in payments.view(today, today, owner_id=owner)["payments"]]

    assert numbers(None) == [f"{mine.pk}, {alien.pk}"]
    assert numbers(people["manager"].pk) == [str(mine.pk)]
    assert numbers(people["other"].pk) == [str(alien.pk)]
