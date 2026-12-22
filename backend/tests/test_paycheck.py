"""Проверка оплат отгрузок (T32, D-168): строки, отметка CRM по 1С, отметка человека, перенос."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.clients.models import Client
from apps.ledger import service as ledger
from apps.ledger.models import Counterparty, Payment, Sale
from apps.onec.models import WriteTask
from apps.orders import service as order_service
from apps.orders.models import Order
from apps.payments import service as payments
from apps.payments.models import Check, Setting
from config.errors import ApiProblem

from . import test_channels as chat
from .conftest import post_json
from .test_orders import cafe, people  # noqa: F401

URL = "/api/v1/payments/checks"
ATTENTION = "/api/v1/payments/attention"
ORDER = "/api/v1/payments/order"
Stage = Order.Stage


@pytest.fixture
def cashier(make_user):
    return make_user(email="cash@example.kz", role=Role.CASHIER)


def order(cafe, owner, total, *, docs="with", stage=Stage.PAYMENT, deferral=0, shipped=0):  # noqa: F811
    """Заказ CRM. shipped — дней назад отгружен; None — не отгружен."""
    now = timezone.now()
    ship = None if shipped is None else now - timedelta(days=shipped)
    # Как mark_shipped: у отгруженного заказа срок оплаты есть и при отсрочке 0.
    due = timezone.localdate() + timedelta(days=deferral) if ship else None
    row = Order.objects.create(client=cafe, owner=owner, stage=stage, stage_at=now, docs=docs,
                               total=Decimal(total), deferral_days=deferral, shipped_at=ship,
                               packed_at=ship, due_on=due)  # fmt: skip
    Order.objects.filter(pk=row.pk).update(created_at=now - timedelta(days=5))
    return row


def sale(ref, party, total, days=0, base="main"):
    return Sale.objects.create(base=base, onec_ref=ref, kind="sale", number=ref.upper(),
                               counterparty=party,
                               day=timezone.localdate() - timedelta(days=days),
                               total=Decimal(total), digest="0")  # fmt: skip


def done(order_row, ref):
    WriteTask.objects.create(order_id=order_row.pk, status="done", payload={}, onec_ref=ref)


def paid(ref, party, total, *, kind="bank", sales=(), purpose="", days=0, base="main"):
    return Payment.objects.create(
        base=base, onec_ref=ref, kind=kind, number=ref.upper(), counterparty=party,
        total=Decimal(total),
        day=timezone.localdate() - timedelta(days=days), currency="398", purpose=purpose,
        sales=[{"sale": key, "sum": amount} for key, amount in sales], digest="0",
    )  # fmt: skip


@pytest.fixture
def book(db, people, cafe):  # noqa: F811
    me, party = people["manager"], ledger_party(cafe)
    rows = {
        "a": order(cafe, me, "62000"),  # накладная из CRM, оплата по реализации
        # Без документов: накладная — во второй базе 1С; здесь второй базы нет (D-119).
        "b": order(cafe, me, "5000", docs="without"),
        "d": order(cafe, me, "800", deferral=10),  # отсрочка 10 дней
        "e": order(cafe, me, "7777"),  # оплата на ту же сумму без связи — подсказка
        "f": order(cafe, me, "4400"),  # накладная вложена файлом: связи с 1С нет
        "g": order(cafe, me, "999", stage=Stage.CANCELLED),
        "h": order(cafe, me, "300", shipped=None),  # не отгружен, накладной нет
    }
    done(rows["a"], "sale-a")
    sale("sale-a", party, "61500")  # в 1С сумму поправили: строка берёт сумму 1С
    sale("sale-c", party, "3000")  # реализация 1С без заказа CRM
    sale("sale-f", party, "4400", days=1)
    sale("sale-old", party, "100", days=3)  # раньше дня первой сборки
    paid("pay-1", party, "62000", sales=[("sale-a", "62000")])
    paid("pay-2", party, "1000", kind="cash", sales=[("sale-c", "1000")])  # часть суммы
    paid("pay-3", party, "7777")
    return {"party": party, **rows}


def state(key):
    row = Check.objects.get(key=key)
    return (row.state, row.method, row.source)


def test_sync_builds_shipments_and_marks_what_1c_paid(book, people):  # noqa: F811
    stats = payments.sync()
    keys = set(Check.objects.values_list("key", flat=True))
    a, b, d, e, f = (book[name].pk for name in "abdef")
    assert keys == {f"o:{a}", f"o:{b}", f"o:{d}", f"o:{e}", f"o:{f}", "s:sale-c"}
    assert (stats["new"], stats["auto_paid"]) == (6, 1)
    assert state(f"o:{a}") == ("paid", "bank", "onec")
    assert Check.objects.get(key=f"o:{a}").total == Decimal("61500.00")
    order_a = Order.objects.get(pk=a)
    assert order_a.paid_at is not None and order_a.stage == Stage.CLOSED  # отгружен и оплачен
    assert state(f"o:{b}") == ("new", "", "")
    row_c = Check.objects.get(key="s:sale-c")
    assert (row_c.state, row_c.onec_paid, row_c.total) == ("new", Decimal("1000.00"),
                                                           Decimal("3000.00"))  # fmt: skip
    assert row_c.owner == people["manager"]  # накладная без заказа — менеджер клиента
    row_d = Check.objects.get(key=f"o:{d}")
    assert (row_d.state, row_d.source) == ("waiting", "terms")
    assert row_d.wait_until == timezone.localdate() + timedelta(days=10)
    row_e = Check.objects.get(key=f"o:{e}")
    assert (row_e.state, row_e.hint) == ("new", "PAY-3")  # только сумма: CRM не ставит сама
    assert Order.objects.get(pk=e).paid_at is None
    row_f = Check.objects.get(key=f"o:{f}")
    assert (row_f.sale_ref, row_f.number) == ("sale-f", "SALE-F")  # файл A-025 связан по сумме
    assert AuditLog.objects.filter(action="payments.auto_paid").count() == 1
    again = payments.sync()
    assert (again["new"], again["auto_paid"], again["gone"]) == (0, 0, 0)
    Sale.objects.filter(onec_ref="sale-c").delete()
    assert payments.sync()["gone"] == 1  # накладную удалили в 1С
    assert Check.objects.get(key="s:sale-c").gone is True


def test_order_window_shows_the_found_1c_payment(client, book, people):  # noqa: F811
    """T35: окно заказа показывает отметку и оплату 1С рядом с «Отметить оплату»."""
    payments.sync()
    chat.login(client, people["accountant"])
    data = client.get(f"{ORDER}/{book['a'].pk}").json()
    assert (data["check"]["state"], data["check"]["source"]) == ("paid", "onec")
    assert [(pay["number"], pay["total"], pay["kind"]) for pay in data["payments"]] == [
        ("PAY-1", "62000.00", "bank")
    ]
    data = client.get(f"{ORDER}/{book['e'].pk}").json()
    assert (data["check"]["hint"], data["payments"]) == ("PAY-3", [])  # только сумма — подсказка
    assert client.get(f"{ORDER}/{book['h'].pk}").json() == {"check": None, "payments": []}
    chat.login(client, people["other"])
    assert client.get(f"{ORDER}/{book['a'].pk}").status_code == 404  # чужой заказ
    chat.login(client, people["marketer"])
    assert client.get(f"{ORDER}/{book['a'].pk}").status_code == 403


def test_person_changes_any_mark_and_crm_does_not_repeat_it(client, book, people, cashier):  # noqa: F811
    payments.sync()
    a, b = book["a"].pk, book["b"].pk
    row_a, row_b = Check.objects.get(key=f"o:{a}"), Check.objects.get(key=f"o:{b}")
    chat.login(client, people["accountant"])
    answer = post_json(client, f"{URL}/{row_a.pk}", {"state": "unpaid", "note": "не наша оплата"})
    assert answer.status_code == 200, answer.content
    assert (answer.json()["state"], answer.json()["checked_by"]) == ("unpaid", "acc@example.kz")
    order_a = Order.objects.get(pk=a)
    assert (order_a.paid_at, order_a.stage, order_a.closed_at) == (None, Stage.PAYMENT, None)
    assert AuditLog.objects.filter(action="orders.unpaid").exists()
    payments.sync()
    assert state(f"o:{a}") == ("unpaid", "", "person")  # та же оплата 1С снова не ставится
    paid("pay-4", book["party"], "62000", sales=[("sale-a", "62000")])
    payments.sync()
    assert state(f"o:{a}") == ("paid", "bank", "onec")  # новая оплата 1С — снова «Оплачено»
    assert Check.objects.get(key=f"o:{a}").checked_by is None  # отметила CRM, не бухгалтер

    row_d = Check.objects.get(key=f"o:{book['d'].pk}")
    assert post_json(client, f"{URL}/{row_d.pk}", {"state": "unpaid"}).status_code == 200
    payments.sync()
    assert state(f"o:{book['d'].pk}") == ("unpaid", "", "person")  # отсрочка не спорит с человеком

    chat.login(client, cashier)
    today = timezone.localdate()
    tomorrow, yesterday = today + timedelta(days=1), today - timedelta(days=1)
    for body, code in (({"state": "paid"}, "bad_method"), ({"state": "late"}, "bad_status"),
                       ({"state": "new"}, "bad_status"),
                       ({"state": "waiting", "wait_until": str(yesterday)}, "bad_date"),
                       ({"state": "waiting"}, "bad_date"),
                       ({"state": "waiting", "wait_until": str(tomorrow + timedelta(days=60))},
                        "bad_date"),
                       ({"state": "unpaid", "note": "я" * 256}, "too_long")):  # fmt: skip
        answer = post_json(client, f"{URL}/{row_b.pk}", body)
        assert (answer.status_code, answer.json()) == (422, {"error": code}), body
    answer = post_json(client, f"{URL}/{row_b.pk}", {"state": "paid", "method": "kaspi_qr"})
    assert answer.json()["method"] == "kaspi_qr"
    assert Order.objects.get(pk=b).stage == Stage.CLOSED
    answer = post_json(
        client, f"{URL}/{row_b.pk}", {"state": "waiting", "wait_until": str(tomorrow)}
    )
    assert (answer.json()["state"], answer.json()["wait_until"]) == ("waiting", str(tomorrow))
    assert answer.json()["method"] == ""  # способ — только у «Оплачено»
    assert Order.objects.get(pk=b).paid_at is None  # «Ждём» снимает оплату заказа
    promise = {"state": "waiting", "note": "  обещал  завтра ", "wait_until": str(tomorrow),
               "method": "cash"}  # fmt: skip
    answer = post_json(client, f"{URL}/{row_b.pk}", promise)
    assert (answer.json()["note"], answer.json()["method"]) == ("обещал завтра", "")
    for until in (today, today + timedelta(days=60)):  # границы срока обещания
        body = {"state": "waiting", "wait_until": str(until)}
        assert post_json(client, f"{URL}/{row_b.pk}", body).json()["wait_until"] == str(until)
    answer = post_json(client, f"{URL}/{row_b.pk}", {"state": "paid", "method": "cash",
                                                     "wait_until": str(tomorrow)})  # fmt: skip
    assert answer.json()["note"] == "обещал завтра"  # отметка без заметки её не стирает
    assert answer.json()["wait_until"] is None  # срок — только у «Ждём»
    answer = post_json(client, f"{URL}/{row_b.pk}", {"state": "paid", "method": "cash", "note": ""})
    assert answer.json()["note"] == ""

    chat.login(client, people["other"])  # чужой менеджер: строки не видит
    assert post_json(client, f"{URL}/{row_b.pk}", {"state": "unpaid"}).status_code == 404
    chat.login(client, people["manager"])
    assert post_json(client, f"{URL}/{row_b.pk}", {"state": "unpaid"}).status_code == 200
    chat.login(client, people["marketer"])
    assert client.get(URL).status_code == 403
    assert post_json(client, f"{URL}/{row_b.pk}", {"state": "unpaid"}).status_code == 403


def make(key, cafe, owner, state, *, days, wait=None, total="100", hint=""):  # noqa: F811
    return Check.objects.create(key=key, day=timezone.localdate() - timedelta(days=days),
                                client=cafe, owner=owner, state=state, total=Decimal(total),
                                wait_until=wait, hint=hint)  # fmt: skip


def test_day_list_puts_carried_rows_first_and_counts(client, people, cafe, cashier):  # noqa: F811
    me, today = people["manager"], timezone.localdate()
    make("s:today-new", cafe, me, "new", days=0)
    make("s:today-paid", cafe, me, "paid", days=0)
    make("s:old-new", cafe, me, "new", days=2)
    make("s:promised", cafe, me, "waiting", days=3, wait=today)
    make("s:later", cafe, me, "waiting", days=1, wait=today + timedelta(days=1))
    make("s:debt", cafe, me, "unpaid", days=4)
    stranger = Client.objects.create(name="Чужой", name_key="чужой")
    make("s:other", stranger, people["other"], "new", days=0)
    make("s:today-hint", cafe, me, "new", days=0, hint="PAY-9")  # подсказка 1С — выше
    chat.login(client, cashier)
    data = client.get(URL).json()
    assert [(row["id"], row["carried"]) for row in data["rows"]] == [
        (Check.objects.get(key=key).pk, carried)
        for key, carried in (("s:promised", True), ("s:old-new", True), ("s:today-hint", False),
                             ("s:today-new", False), ("s:other", False), ("s:today-paid", False))
    ]  # fmt: skip
    # «Ждём оплату» считает все обещания, а не только сегодняшние: число капсулы = число строк.
    assert data["counts"] == {"new": 4, "due": 1, "waiting": 2, "unpaid": 1, "paid": 1}
    waiting = client.get(URL, {"scope": "waiting"}).json()["rows"]
    assert [row["wait_until"] for row in waiting] == [str(today), str(today + timedelta(days=1))]
    assert len(client.get(URL, {"scope": "unpaid"}).json()["rows"]) == 1
    assert client.get(URL, {"scope": "all"}).json() == {"error": "bad_view"}
    tomorrow = client.get(URL, {"day": str(today + timedelta(days=1))}).json()
    carried = ["s:later", "s:promised", "s:old-new", "s:today-new", "s:other", "s:today-hint"]
    assert {row["id"] for row in tomorrow["rows"] if row["carried"]} == set(
        Check.objects.filter(key__in=carried).values_list("pk", flat=True)
    )
    chat.login(client, people["manager"])  # свои строки: чужого клиента нет
    assert len(client.get(URL).json()["rows"]) == 5
    assert client.get("/api/v1/today").json()["payments"] == 4  # 3 без отметки и 1 обещание
    # Плашка раз в час во всей CRM: те же числа.
    assert client.get(ATTENTION).json() == {"new": 3, "due": 1}
    chat.login(client, people["marketer"])
    assert client.get(ATTENTION).status_code == 403
    chat.login(client, people["purchaser"])  # экран дня есть, проверки оплат нет
    assert client.get("/api/v1/today").json()["payments"] is None


def test_order_number_is_a_link_only_for_an_order_the_person_opens(client, people, cafe):  # noqa: F811
    """Строка оплаты осталась у менеджера, а заказ ведёт другой: ссылка вела бы в «не найдено»."""
    me = people["manager"]
    mine, alien = order(cafe, me, "100"), order(cafe, people["other"], "200")
    for row in (mine, alien):
        check = make(f"o:{row.pk}", cafe, me, "new", days=0)
        Check.objects.filter(pk=check.pk).update(order_id=row.pk)
    make("s:no-order", cafe, me, "new", days=0)

    def links():
        return {row["order_id"]: row["order_open"] for row in client.get(URL).json()["rows"]}

    chat.login(client, me)
    assert links() == {mine.pk: True, alien.pk: False, None: False}
    assert client.get(f"/api/v1/orders/{alien.pk}").status_code == 404
    check = Check.objects.get(order_id=alien.pk)
    marked = post_json(client, f"{URL}/{check.pk}", {"state": "unpaid"})
    assert (marked.status_code, marked.json()["order_open"]) == (200, False)
    chat.login(client, people["accountant"])
    assert links() == {mine.pk: True, alien.pk: True, None: False}


def ledger_party(cafe):  # noqa: F811
    Setting.objects.create(
        key="start", value=(timezone.localdate() - timedelta(days=2)).isoformat()
    )
    return Counterparty.objects.create(onec_ref="party-1", name="ТОО Кафе", client=cafe)


def test_sync_does_not_guess_and_follows_the_order(people, cafe):  # noqa: F811
    me, party, accountant = people["manager"], ledger_party(cafe), people["accountant"]
    m, n = order(cafe, me, "2500"), order(cafe, me, "2500")
    w = order(cafe, me, "5000", docs="without")
    e = order(cafe, me, "7000")
    sale("sale-mn", party, "2500")  # 2 заказа на эту сумму: CRM не выбирает
    sale("sale-w", party, "5000")  # накладная официальной базы — не заказа без документов
    paid("pay-e", party, "7000", days=2)  # предоплата: после заказа, до отгрузки
    payments.sync()
    assert Check.objects.get(key="s:sale-mn").owner == me
    assert [Check.objects.get(key=f"o:{row.pk}").sale_ref for row in (m, n, w)] == ["", "", ""]
    assert Check.objects.get(key=f"o:{e.pk}").hint == "PAY-E"
    order_service.set_paid(e.pk, paid=True, actor=accountant)  # отметка в окне заказа
    payments.sync()
    row_e = Check.objects.get(key=f"o:{e.pk}")
    assert (row_e.state, row_e.source, row_e.hint) == ("paid", "order", "")
    assert row_e.checked_by == accountant
    payments.mark(accountant, Check.objects.get(key=f"o:{w.pk}").pk, state="paid", method="cash")
    paid("pay-w", party, "5000")  # та же сумма: оплаченная строка подсказку не берёт
    payments.sync()
    assert Check.objects.get(key="s:sale-w").hint == "PAY-W"
    assert Check.objects.get(key=f"o:{w.pk}").hint == ""


def test_mark_moves_from_the_waybill_to_its_order(people, cafe, cashier):  # noqa: F811
    me, party = people["manager"], ledger_party(cafe)
    k = order(cafe, me, "3300", shipped=None)  # отгрузку в CRM ещё не отметили
    sale("sale-k", party, "3300")
    payments.sync()
    row = Check.objects.get(key="s:sale-k")
    payments.mark(cashier, row.pk, state="paid", method="kaspi_qr", note="QR на кассе")
    Order.objects.filter(pk=k.pk).update(shipped_at=timezone.now())
    payments.sync()
    assert Check.objects.get(key="s:sale-k").gone is True
    moved = Check.objects.get(key=f"o:{k.pk}")
    assert (moved.sale_ref, moved.state, moved.method, moved.source, moved.note) == (
        "sale-k", "paid", "kaspi_qr", "person", "QR на кассе"
    )  # fmt: skip
    assert moved.checked_by == cashier
    assert Order.objects.get(pk=k.pk).paid_at is not None  # отметка кассы дошла до заказа


def test_mark_needs_the_check_right_in_the_service(people, cafe):  # noqa: F811
    """Право проверяет сам сервис, не только маршрут: другой модуль позовёт mark напрямую."""
    row = make("s:any", cafe, people["manager"], "new", days=0)
    with pytest.raises(ApiProblem) as problem:
        payments.mark(people["marketer"], row.pk, state="unpaid")
    assert (problem.value.status, problem.value.code) == (403, "forbidden")
    assert Check.objects.get(pk=row.pk).state == "new"
    sold = order(cafe, people["manager"], "100")
    with pytest.raises(ApiProblem) as problem:  # окно заказа (T35): то же право
        payments.order_payment(people["marketer"], sold.pk)
    assert (problem.value.status, problem.value.code) == (403, "forbidden")


def test_set_paid_keeps_cancelled_and_repeated_orders(people, cafe):  # noqa: F811
    me = people["manager"]
    gone = order(cafe, me, "999", stage=Stage.CANCELLED)
    assert order_service.set_paid(gone.pk, paid=True) is False
    Order.objects.filter(pk=gone.pk).update(paid_at=timezone.now())  # оплатили, потом отменили
    assert order_service.set_paid(gone.pk, paid=False) is False
    assert Order.objects.get(pk=gone.pk).stage == Stage.CANCELLED
    live = order(cafe, me, "500", shipped=None)  # предоплата: идёт к отгрузке
    assert order_service.set_paid(live.pk, paid=True, source="onec") is True
    assert Order.objects.get(pk=live.pk).stage == Stage.SHIPMENT
    assert order_service.set_paid(live.pk, paid=True, source="onec") is False
    assert AuditLog.objects.filter(action="orders.paid").count() == 1


def test_cashier_sees_only_the_payments_screen(client, cashier):
    chat.login(client, cashier)
    me = client.get("/api/v1/me").json()
    assert me["menu"] == ["payments", "audit"]
    assert client.get("/api/v1/orders/list").status_code == 403
    assert client.get("/api/v1/clients").status_code == 403


# --- 2 базы 1С (T38, D-171) ------------------------------------------------------------------


def second_party(cafe):  # noqa: F811
    """Контрагент второй базы с той же ссылкой, что в официальной: вторая база — копия первой."""
    return Counterparty.objects.create(base="second", onec_ref="party-1", name="ТОО Кафе",
                                       bin="123456789012", client=cafe)  # fmt: skip


def test_second_base_payment_marks_an_order_without_documents(people, cafe):  # noqa: F811
    """Заказ без документов: накладная и касса — во второй базе. «Оплачено» CRM ставит сама."""
    row = order(cafe, people["manager"], "5000", docs="without")
    main_party, party = ledger_party(cafe), second_party(cafe)
    # Та же ссылка в официальной базе — другой документ: базы не смешиваются.
    sale("sale-1", main_party, "9999")
    paid("pay-1", main_party, "9999", sales=[("sale-1", "9999")])
    sale("sale-1", party, "5000", base="second")
    paid("pay-1", party, "5000", kind="cash", sales=[("sale-1", "5000")], base="second")
    stats = payments.sync()
    assert set(Check.objects.values_list("key", flat=True)) == {f"o:{row.pk}"}
    check = Check.objects.get(key=f"o:{row.pk}")
    assert (check.sale_ref, check.total, check.onec_paid) == (
        "second:sale-1", Decimal("5000.00"), Decimal("5000.00"),
    )  # fmt: skip
    assert (check.state, check.method, check.source) == ("paid", "cash", "onec")
    assert check.seen == ["second:pay-1"] and stats["auto_paid"] == 1
    assert Order.objects.get(pk=row.pk).paid_at is not None
    pays = ledger.payments_by_refs(check.seen)
    assert [(pay["number"], pay["total"]) for pay in pays] == [("PAY-1", Decimal("5000.00"))]


def test_book_counts_each_sale_once_with_2_bases(people, cafe):  # noqa: F811
    """Вторая база ведёт все продажи (D-171): отчёт берёт её, официальная — «с документами»."""
    main_party = ledger_party(cafe)
    sale("doc-1", main_party, "1000")  # продажа с документами в официальной базе
    assert ledger.book() == "main"
    assert ledger.client_history(cafe.pk)["years"][0]["sum"] == Decimal("1000.00")
    party = second_party(cafe)
    sale("doc-1", party, "1000", base="second")  # та же продажа во второй базе
    sale("cash-1", party, "500", base="second")  # продажа без документов
    assert (ledger.book(), ledger.book("with"), ledger.book("without")) == ("second", "main", None)
    history = ledger.client_history(cafe.pk)
    assert (history["count"], history["years"][0]["sum"]) == (2, Decimal("1500.00"))
    assert len(ledger.sale_docs(timezone.localdate())) == 2
    assert ledger.sale_totals(["doc-1", "second:cash-1", "second:nope"]) == {
        "doc-1": Decimal("1000.00"), "second:cash-1": Decimal("500.00"),
    }  # fmt: skip
    assert [row["ref"] for row in ledger.sales_since(timezone.localdate())] == [
        "second:doc-1", "second:cash-1",
    ]  # fmt: skip
    # Накладные и акты сверки идут в официальную базу: контрагент — её.
    Counterparty.objects.filter(pk=main_party.pk).update(onec_ref="party-main")
    assert ledger.client_onec_ref(cafe.pk) == "party-main"
    Counterparty.objects.filter(pk=main_party.pk).update(is_active=False)
    assert ledger.client_onec_ref(cafe.pk) == ""  # только контрагент второй базы — некуда
    # Документ одной базы не находится по ссылке другой.
    sale("doc-2", main_party, "700")
    assert ledger.sale_totals(["second:doc-2", "doc-2"]) == {"doc-2": Decimal("700.00")}


def test_waybill_without_link_takes_the_nearest_order_by_day(people, cafe):  # noqa: F811
    """T44 (проба T38): 2 накладные по 3000 за 2 дня и 2 заказа по 3000. Каждая накладная берёт
    заказ своего дня, а не остаётся без заказа из-за 2 подходящих."""
    me, party = people["manager"], ledger_party(cafe)
    old, new = order(cafe, me, "3000", shipped=2), order(cafe, me, "3000", shipped=0)
    sale("sale-old", party, "3000", days=2)
    sale("sale-new", party, "3000", days=0)
    payments.sync()
    assert Check.objects.get(key=f"o:{old.pk}").sale_ref == "sale-old"
    assert Check.objects.get(key=f"o:{new.pk}").sale_ref == "sale-new"
    assert not Check.objects.filter(key__startswith="s:").exists()


def test_exact_day_wins_over_the_order_of_waybills(people, cafe):  # noqa: F811
    """Пары накладная — заказ идут от ближних к дальним по всем строкам: накладная дня −1 берёт
    заказ дня −1, хотя накладная дня −2 идёт в книге раньше."""
    me, party = people["manager"], ledger_party(cafe)
    x, y = order(cafe, me, "4100", shipped=1), order(cafe, me, "4100", shipped=0)
    sale("sale-2", party, "4100", days=2)
    sale("sale-1", party, "4100", days=1)
    payments.sync()
    assert Check.objects.get(key=f"o:{x.pk}").sale_ref == "sale-1"
    assert Check.objects.get(key=f"o:{y.pk}").sale_ref == "sale-2"


def test_two_waybills_for_one_order_on_one_day_stay_apart(people, cafe):  # noqa: F811
    """Ничья: 2 накладные одного дня и 1 заказ той же суммы. CRM не выбирает накладную."""
    me, party = people["manager"], ledger_party(cafe)
    row = order(cafe, me, "3700", shipped=0)
    sale("sale-p", party, "3700")
    sale("sale-q", party, "3700")
    payments.sync()
    assert Check.objects.get(key=f"o:{row.pk}").sale_ref == ""
    assert Check.objects.filter(key__in=["s:sale-p", "s:sale-q"]).count() == 2


def test_waybill_further_than_near_days_stays_alone(people, cafe):  # noqa: F811
    """День накладной дальше NEAR_DAYS от отгрузки — это другая отгрузка, пары нет."""
    me, party = people["manager"], ledger_party(cafe)
    Setting.objects.filter(key="start").update(
        value=(timezone.localdate() - timedelta(days=10)).isoformat()
    )
    row = order(cafe, me, "5100", shipped=payments.NEAR_DAYS + 1)
    sale("sale-far", party, "5100")
    payments.sync()
    assert Check.objects.get(key=f"o:{row.pk}").sale_ref == ""
    assert Check.objects.filter(key="s:sale-far").exists()
