"""Продажи, возвраты и закупки 1С (S58, D-103): окно чтения, таблицы, маржа в отчётах."""

from datetime import date
from decimal import Decimal

from django.utils import timezone

from apps.catalog import service as catalog
from apps.catalog.models import Product
from apps.clients import service as clients
from apps.clients.models import Client
from apps.ledger import service as ledger
from apps.ledger.models import Counterparty, Purchase, PurchaseLine, Sale, SaleLine
from apps.onec import service as onec
from apps.onec.models import RawRecord
from apps.reports import metrics as m
from apps.reports import service as report_service

from . import test_channels as chat
from .test_channels import gateway_settings, gw, staff  # noqa: F401
from .test_onec import DATA, FINISH, INGEST, RUN, key, send  # noqa: F401
from .test_onec import KEYS as ONEC_KEYS
from .test_onec_bases import SECOND_RUN, second_data

URL = "/api/v1/reports"
PERIOD = {"day_from": "2026-11-01", "day_to": "2026-11-30"}
CAFE_BIN = "123456789012"
SALES, LINES = "Document_РеализацияТоваровУслуг", "AccumulationRegister_РеализацияТМЗ"
RETURNS, PURCHASES = "Document_ВозвратТоваровОтПокупателя", "Document_ПоступлениеТоваровУслуг"
PARTIES = "Catalog_Контрагенты"
KEYS = {**ONEC_KEYS, LINES: ("Recorder", "LineNumber")}


def party(ref, name, code="", **extra):
    return {"Ref_Key": ref, "Description": name, "IsFolder": False, "DeletionMark": False,
            "ИдентификационныйКодЛичности": code, **extra}  # fmt: skip


def doc(ref, day, who, total, *, posted=True, deleted=False, included=True, goods=None):
    item = {"Ref_Key": ref, "Number": ref.upper(), "Date": f"{day}T12:00:00", "Posted": posted,
            "DeletionMark": deleted, "Контрагент_Key": who, "СуммаДокумента": total,
            "СуммаВключаетНДС": included}  # fmt: skip
    if goods is not None:
        item["Товары"] = goods
    return item


def tmz(sale, line, good, quantity, amount, vat, cost, day, active=True):
    """Строка регистра «Реализация ТМЗ»: сумма с НДС, НДС и себестоимость (проба 02.12.2026)."""
    return {"Recorder": sale, "Recorder_Type": f"StandardODATA.{SALES}",
            "Period": f"{day}T12:00:00", "LineNumber": str(line), "Active": active,
            "Номенклатура_Key": good, "Количество": quantity, "Сумма": amount, "НДС": vat,
            "Стоимость": cost}  # fmt: skip


def goods_line(line, good, quantity, amount, vat, **extra):
    return {"LineNumber": str(line), "Номенклатура_Key": good, "Количество": quantity,
            "Сумма": amount, "СуммаНДС": vat, **extra}  # fmt: skip


BOOK = {
    PARTIES: [
        party("party-1", "ТОО Кафе", CAFE_BIN),
        party("party-2", "ИП Пекарь"),
        party("party-3", "ТОО Поставщик"),
        {"Ref_Key": "folder-1", "Description": "Покупатели", "IsFolder": True},
    ],
    SALES: [
        doc("sale-1", "2026-11-10", "party-1", 14200),
        doc("sale-2", "2026-11-12", "party-2", 5600),
        doc("sale-3", "2026-11-11", "party-2", 999, posted=False),  # не проведена
        doc("sale-4", "2026-11-11", "party-2", 999, deleted=True),  # помечена на удаление
    ],
    LINES: [
        tmz("sale-1", 1, "p-1", 2, 11200, 1200, 7000, "2026-11-10"),
        tmz("sale-1", 2, "p-2", 1, 3000, 0, 2500, "2026-11-10"),
        tmz("sale-1", 3, "p-2", 9, 9000, 0, 9000, "2026-11-10", active=False),
        tmz("sale-2", 1, "p-1", 1, 5600, 600, 3500, "2026-11-12"),
        tmz("sale-3", 1, "p-1", 1, 999, 0, 1, "2026-11-11"),
        tmz("sale-4", 1, "p-1", 1, 999, 0, 1, "2026-11-11"),
    ],
    RETURNS: [
        doc(
            "return-1",
            "2026-11-15",
            "party-1",
            5600,
            goods=[goods_line(1, "p-1", 1, 5600, 600, Себестоимость=3500)],
        ),  # fmt: skip
    ],
    PURCHASES: [
        doc(
            "buy-1",
            "2026-11-01",
            "party-3",
            33600,
            included=False,
            goods=[goods_line(1, "p-1", 10, 30000, 3600)],
        ),
        doc(
            "buy-2",
            "2026-11-20",
            "party-3",
            21280,
            goods=[goods_line(1, "p-1", 5, 16800, 1800), goods_line(2, "p-2", 2, 4480, 480)],
        ),
    ],  # fmt: skip
}


def load(client, key, data, run=RUN, complete=None, windows=None):  # noqa: F811
    for entity, items in data.items():
        fields = KEYS.get(entity, ("Ref_Key",))
        records = [{"key": "|".join(item[name] for name in fields), "data": item} for item in items]
        answer = send(client, key, INGEST, {"run": run, "entity": entity, "records": records})
        assert answer.status_code == 200, answer.content
    body = {"run": run, "complete": list(data) if complete is None else complete}
    if windows is not None:
        body["windows"] = windows
    return send(client, key, FINISH, body)


def full(client, key, run=RUN):  # noqa: F811
    cafe = Client.objects.get_or_create(name="Проба кафе", name_key="проба кафе", bin=CAFE_BIN)
    answer = load(client, key, {**DATA, **BOOK}, run=run)
    assert answer.status_code == 200, answer.content
    return cafe[0], answer.json()


def abroad(row, code, rate=None, times="1"):
    """Документ 1С в валюте: ключ валюты, курс и кратность (D-353)."""
    money = {"ВалютаДокумента_Key": code}
    if rate is not None:
        money |= {"КурсВзаиморасчетов": rate, "КратностьВзаиморасчетов": times}
    return {**row, **money}


def test_documents_in_another_currency_are_counted_in_tenge(client, key):  # noqa: F811
    """Поставщик выставил 250 ₽ за кг: отчёт «Закуп» показывал 250 ₸ (D-353, T62, круг 126)."""
    codes = {"rub": "643", "usd": "840", "kzt": "398"}
    goods = [goods_line(1, "p-1", 10, 2800, 300)]
    book = {
        **BOOK,
        "Catalog_Валюты": [{"Ref_Key": ref, "Code": code, "Description": ref}
                           for ref, code in codes.items()],
        PURCHASES: [
            abroad(doc("buy-1", "2026-11-01", "party-3", 2800, goods=goods), "rub", 5.5),
            # Курс стоит за 100 единиц валюты.
            abroad(doc("buy-2", "2026-11-02", "party-3", 2800, goods=goods), "rub", 550, "100"),
            # Договор в долларах, а документ в тенге: курс договора сумму документа не меняет.
            abroad(doc("buy-3", "2026-11-03", "party-3", 2800, goods=goods), "kzt", 520),
        ],
        SALES: [abroad(doc("sale-1", "2026-11-10", "party-1", 20), "usd", 520), BOOK[SALES][1]],
        RETURNS: [
            abroad(doc("return-1", "2026-11-15", "party-1", 10,
                       goods=[goods_line(1, "p-1", 1, 11.2, 1.2, Себестоимость=3500)]), "usd", 520)
        ],
    }  # fmt: skip
    Client.objects.create(name="Проба кафе", name_key="проба кафе", bin=CAFE_BIN)
    assert load(client, key, {**DATA, **book}).status_code == 200
    rows = PurchaseLine.objects.order_by("purchase__day").values_list(
        "price", "amount", "purchase__total"
    )
    assert list(rows) == [
        (Decimal("1375.00"), Decimal("13750.00"), Decimal("15400.00")),
        (Decimal("1375.00"), Decimal("13750.00"), Decimal("15400.00")),
        (Decimal("250.00"), Decimal("2500.00"), Decimal("2800.00")),
    ]  # fmt: skip
    assert Sale.objects.get(onec_ref="sale-1").total == Decimal("10400.00")
    # Строки продажи 1С держит в тенге сама (регистр), себестоимость возврата — тоже.
    assert SaleLine.objects.get(sale__onec_ref="sale-1", line=1).revenue == Decimal("10000.00")
    back = SaleLine.objects.get(sale__onec_ref="return-1")
    assert (back.sale.total, back.revenue, back.vat, back.cost) == (
        Decimal("5200.00"), Decimal("-5200.00"), Decimal("-624.00"),
        Decimal("-3500.00"))  # fmt: skip


def test_receipt_without_a_rate_has_no_price(client, key):  # noqa: F811
    """Валюта есть, курса нет: цена в тенге неизвестна, а не равна рублям (D-353)."""
    rub = {"Ref_Key": "rub", "Code": "643", "Description": "RUB"}
    book = {**BOOK, "Catalog_Валюты": [rub]}
    goods = [goods_line(1, "p-1", 10, 2800, 300)]
    book[PURCHASES] = [
        abroad(doc("buy-1", "2026-11-01", "party-3", 2800, goods=goods), "rub", 0),
        BOOK[PURCHASES][1],
    ]
    assert load(client, key, {**DATA, **book}).status_code == 200
    assert set(PurchaseLine.objects.values_list("purchase__onec_ref", flat=True)) == {"buy-2"}


def test_sale_without_a_rate_takes_its_total_from_the_register(client, key):  # noqa: F811
    """Курса нет: сумма документа — из регистра 1С, он в тенге. Ноль закрыл бы долг (D-353)."""
    book = {
        **BOOK,
        "Catalog_Валюты": [{"Ref_Key": "usd", "Code": "840", "Description": "USD"}],
        SALES: [
            abroad(doc("sale-1", "2026-11-10", "party-1", 27), "usd", 0),
            # Валюты нет в справочнике: курс документа есть — считаем по нему, а не «1 к 1».
            abroad(doc("sale-2", "2026-11-12", "party-2", 10), "lost", 500),
        ],
        PURCHASES: [
            abroad(doc("buy-1", "2026-11-01", "party-3", 2800,
                       goods=[goods_line(1, "p-1", 10, 2800, 300)]), "lost"),
            abroad(doc("buy-2", "2026-11-02", "party-3", 2800,
                       goods=[goods_line(1, "p-1", 10, 2800, 300)]), ledger.EMPTY),
        ],
    }  # fmt: skip
    assert load(client, key, {**DATA, **book}).status_code == 200
    totals = dict(Sale.objects.filter(kind="sale").values_list("onec_ref", "total"))
    assert totals == {"sale-1": Decimal("14200.00"), "sale-2": Decimal("5000.00")}
    # Валюта неизвестна и курса нет: цены нет. Пустая ссылка 1С — валюту не указали, это тенге.
    assert set(PurchaseLine.objects.values_list("purchase__onec_ref", flat=True)) == {"buy-2"}


def test_finish_builds_sales_returns_and_purchases(client, key):  # noqa: F811
    cafe, stats = full(client, key)
    assert (stats["ledger_sales"], stats["ledger_written"]) == (3, 3)  # 2 продажи и возврат
    assert (stats["ledger_purchases"], stats["ledger_bought"]) == (2, 2)
    assert Counterparty.objects.get(onec_ref="party-1").client == cafe  # связь по БИН
    assert Counterparty.objects.get(onec_ref="party-2").client is None
    assert not Counterparty.objects.filter(onec_ref="folder-1").exists()
    glaze = Product.objects.get(onec_ref="p-1")
    rows = SaleLine.objects.order_by("sale__day", "line")
    found = [(row.sale.number, row.line, row.product_id, row.quantity, row.revenue, row.vat,
              row.cost) for row in rows]  # fmt: skip
    vanilla = Product.objects.get(onec_ref="p-2").pk
    assert found == [
        ("SALE-1", 1, glaze.pk, Decimal("2.000"), Decimal("10000.00"), Decimal("1200.00"),
         Decimal("7000.00")),
        ("SALE-1", 2, vanilla, Decimal("1.000"), Decimal("3000.00"), Decimal("0.00"),
         Decimal("2500.00")),
        ("SALE-2", 1, glaze.pk, Decimal("1.000"), Decimal("5000.00"), Decimal("600.00"),
         Decimal("3500.00")),
        ("RETURN-1", 1, glaze.pk, Decimal("-1.000"), Decimal("-5000.00"), Decimal("-600.00"),
         Decimal("-3500.00")),
    ]  # fmt: skip
    assert Sale.objects.get(onec_ref="return-1").kind == Sale.Kind.RETURN
    last = ledger.last_purchases()
    assert last[glaze.pk] == {"price": Decimal("3000.00"), "day": date(2026, 11, 20),
                              "supplier": "ТОО Поставщик"}  # fmt: skip
    assert last[vanilla]["price"] == Decimal("2000.00")
    # Без НДС: 30 000 сверху НДС, 15 000 и 4 000 — НДС внутри суммы.
    assert ledger.bought_between(date(2026, 11, 1), date(2026, 11, 30)) == Decimal("49000.00")
    assert ledger.bought_between(date(2026, 11, 2), date(2026, 11, 19)) == Decimal("0.00")
    assert Purchase.objects.get(onec_ref="buy-1").supplier.name == "ТОО Поставщик"


def test_repeat_run_writes_nothing_and_changes_follow_1c(client, key):  # noqa: F811
    full(client, key)
    again = load(client, key, {**DATA, **BOOK}, run=RUN.replace("aaaa", "bbbb")).json()
    assert again["skipped"] is True  # 1С не изменилась: сборка не нужна (T15)
    # В 1С поправили строку sale-2, удалили sale-1, контрагент 2 пропал из справочника.
    changed = {**BOOK, SALES: [BOOK[SALES][1]],
               LINES: [tmz("sale-2", 1, "p-1", 1, 6720, 720, 3500, "2026-11-12")],
               PARTIES: BOOK[PARTIES][:1] + BOOK[PARTIES][2:]}  # fmt: skip
    stats = load(client, key, changed, run=RUN.replace("aaaa", "cccc")).json()
    assert (stats["ledger_sales"], stats["ledger_written"]) == (2, 1)
    assert not Sale.objects.filter(onec_ref="sale-1").exists()
    assert SaleLine.objects.get(sale__onec_ref="sale-2").revenue == Decimal("6000.00")
    assert Counterparty.objects.get(onec_ref="party-2").is_active is False


def test_second_base_book_keeps_its_parties_and_its_own_products(client, key):  # noqa: F811
    """Вторая база — копия официальной (T38): те же ссылки контрагентов — 2 записи, по 1 на базу.
    Товар, которого нет в официальной базе, в строке продажи второй базы не теряется."""
    cafe, _ = full(client, key)
    second_key = onec.issue_token("office-pc-2", "second")
    cash = doc("cash-9", "2026-11-13", "party-2", 800)
    line = tmz("cash-9", 1, "p-9", 1, 800, 0, 500, "2026-11-13")
    data = {**second_data(), **BOOK, SALES: [*BOOK[SALES], cash], LINES: [*BOOK[LINES], line]}
    stats = load(client, second_key, data, run=SECOND_RUN).json()
    assert stats["ledger_written"] == 4  # 2 продажи, возврат и продажа без документов
    rows = Counterparty.objects.filter(onec_ref="party-1").order_by("base")
    assert [(row.base, row.client_id) for row in rows] == [("main", cafe.pk), ("second", cafe.pk)]
    poppy = Product.objects.get(base="second", onec_ref="p-9")
    line = SaleLine.objects.get(sale__base="second", sale__onec_ref="cash-9")
    assert (line.product_id, line.revenue) == (poppy.pk, Decimal("800.00"))
    assert Sale.objects.filter(base="main").count() == 3  # официальная база не тронута


DEBTS = "AccountingRegister_Типовой_Долги"


def debts(client, key, run, *rows, complete=(DEBTS,)):  # noqa: F811
    items = [{"Ref_Key": ref, "Контрагент_Key": ref, "Сумма": amount} for ref, amount in rows]
    answer = load(client, key, {DEBTS: items}, run=RUN.replace("aaaa", run), complete=complete)
    assert answer.status_code == 200, answer.content


def owed(ref, base="main"):
    return Counterparty.objects.get(base=base, onec_ref=ref).owed


def test_debt_of_a_buyer_follows_1c(client, key):  # noqa: F811
    """T71: 1С долгов не присылала — «не знаем», прислала без строки покупателя — «должен 0»."""
    cafe, _ = full(client, key)
    assert owed("party-1") is None and ledger.debts() == {}
    debts(client, key, "bbb1", ("party-1", 1500.4), ("party-3", -70))
    assert (owed("party-1"), owed("party-2"), owed("party-3")) == (Decimal("1500.40"), 0, -70)
    # Покупатель без карточки клиентом не считается.
    assert ledger.debts() == {cafe.pk: {"main": Decimal("1500.40")}}
    assert ledger.debts([cafe.pk]) == ledger.debts() and ledger.debts([cafe.pk + 1]) == {}
    # Второй покупатель 1С той же карточки: долги складываются.
    Counterparty.objects.filter(onec_ref="party-2").update(client=cafe, decision="link")
    debts(client, key, "bbb2", ("party-1", 500), ("party-2", 25.5))
    assert ledger.debts() == {cafe.pk: {"main": Decimal("525.50")}}
    # Покупателя из 1С удалили совсем: его прежний долг не стоит как нынешний.
    left = {PARTIES: [BOOK[PARTIES][0], BOOK[PARTIES][2]]}
    load(client, key, left, run=RUN.replace("aaaa", "bbb4"))
    assert owed("party-2") is None and ledger.debts() == {cafe.pk: {"main": Decimal(500)}}
    # 1С перестала отдавать долги: старое число не стоит как нынешнее.
    debts(client, key, "bbb3")
    assert owed("party-1") is None and ledger.debts() == {}


def test_debts_of_two_bases_are_not_summed(client, key):  # noqa: F811
    cafe, _ = full(client, key)
    debts(client, key, "bbb1", ("party-1", 1000))
    second_key = onec.issue_token("office-pc-2", "second")
    assert load(client, second_key, {**second_data(), **BOOK}, run=SECOND_RUN).status_code == 200
    assert owed("party-1", "second") is None  # вторая база долгов ещё не прислала
    debts(client, second_key, "bbb2", ("party-1", 3000))
    assert ledger.debts() == {cafe.pk: {"main": Decimal(1000), "second": Decimal(3000)}}


def test_return_knows_its_sale(client, key):  # noqa: F811
    """T78: возврат по накладной уменьшает долг по ней. Чей возврат — говорит сам документ 1С."""
    empty = "00000000-0000-0000-0000-000000000000"
    kind, order_kind = f"StandardODATA.{SALES}", "StandardODATA.Document_СчетНаОплатуПокупателю"

    def back(ref, total, **links):
        return {**doc(ref, "2026-11-15", "party-1", total, goods=[]), **links}

    returns = [
        back("back-1", 100, Сделка="sale-1", Сделка_Type=kind),
        back("back-2", 30, Сделка="sale-1", Сделка_Type=kind),
        back("back-3", 7, Сделка=empty, Сделка_Type=kind, ДокументОснование="sale-2",
             ДокументОснование_Type=kind),
        back("back-4", 5, Сделка="sale-2", Сделка_Type=order_kind),  # сделка — не реализация
        back("back-5", 5),  # коннектор старой версии: полей ещё нет
    ]  # fmt: skip
    load(client, key, {**DATA, **BOOK, RETURNS: returns})
    assert dict(Sale.objects.filter(kind="return").values_list("onec_ref", "sale_ref")) == {
        "back-1": "sale-1", "back-2": "sale-1", "back-3": "sale-2", "back-4": "", "back-5": "",
    }  # fmt: skip
    assert set(Sale.objects.filter(kind="sale").values_list("sale_ref", flat=True)) == {""}
    assert ledger.returned_totals(["sale-1", "sale-2", "sale-9", ""]) == {
        "sale-1": Decimal(130), "sale-2": Decimal(7)}  # fmt: skip
    # Вторая база 1С — копия: ссылки совпадают, а возврат у каждой свой.
    Sale.objects.create(base="second", onec_ref="back-1", kind="return", day=date(2026, 11, 15),
                        total=Decimal(9), sale_ref="sale-1", digest="0")  # fmt: skip
    assert ledger.returned_totals(["sale-1"]) == {"sale-1": Decimal(130)}
    assert ledger.returned_totals(["second:sale-1"]) == {"second:sale-1": Decimal(9)}


def test_window_marks_gone_only_inside_the_window(client, key):  # noqa: F811
    full(client, key)
    window = {SALES: "2026-11-11", LINES: "2026-11-11"}
    part = {SALES: [BOOK[SALES][1]], LINES: [BOOK[LINES][3]]}
    stats = load(client, key, part, run=RUN.replace("aaaa", "dddd"), complete=[],
                 windows=window).json()  # fmt: skip
    # sale-3 и sale-4 в окне не пришли: пропали. sale-1 за окном (10 ноября) остаётся.
    assert stats["gone"] == 4
    assert set(Sale.objects.values_list("onec_ref", flat=True)) == {"sale-1", "sale-2",
                                                                     "return-1"}  # fmt: skip
    empty = load(client, key, {SALES: [], LINES: []}, run=RUN.replace("aaaa", "eeee"),
                 complete=[], windows=window).json()  # fmt: skip
    assert empty["gone"] == 2  # шапка и строка sale-2
    assert set(Sale.objects.values_list("onec_ref", flat=True)) == {"sale-1", "return-1"}
    assert RawRecord.objects.filter(entity=SALES, key="sale-1", gone=False).exists()


def test_finish_refuses_a_bad_window(client, key):  # noqa: F811
    for windows, code in (({SALES: "12.11.2026"}, "bad_window"), ({SALES: ""}, "bad_window"),
                          ({"Catalog_Валюты": "2026-11-01"}, "unknown_entity")):  # fmt: skip
        answer = send(client, key, FINISH, {"run": RUN, "complete": [], "windows": windows})
        assert (answer.status_code, answer.json()) == (422, {"error": code}), windows
    assert not Sale.objects.exists()


def test_ids_by_bin_and_by_ref_pick_the_main_record(db):
    first = Client.objects.create(name="Кафе 1", name_key="кафе 1", bin=CAFE_BIN)
    Client.objects.create(name="Кафе 2", name_key="кафе 2", bin=CAFE_BIN)  # дубль БИН
    Client.objects.create(name="Без БИН", name_key="без бин")
    assert clients.ids_by_bin() == {CAFE_BIN: first.pk}
    now = timezone.now()
    main = Product.objects.create(onec_ref="r-1", code="1", name="А", name_key="а", synced_at=now)
    twin = Product.objects.create(onec_ref="r-2", code="2", name="А", name_key="а", synced_at=now,
                                  duplicate_of=main)  # fmt: skip
    assert catalog.ids_by_ref() == {"r-1": main.pk, "r-2": main.pk}
    assert twin.pk != main.pk


def test_margin_by_group_client_and_product():
    rows = [{"client_id": 1, "party_id": 10, "client": "Кафе", "product_id": 1, "product": "А",
             "group": "Мак", "quantity": Decimal(2), "revenue": Decimal(1000),
             "cost": Decimal(600)},
            {"client_id": None, "party_id": 11, "client": "ИП", "product_id": 2, "product": "Б",
             "group": "", "quantity": Decimal(1), "revenue": Decimal(500), "cost": Decimal(550)},
            {"client_id": None, "party_id": 12, "client": "ИП 2", "product_id": 1, "product": "А",
             "group": "Мак", "quantity": Decimal(-1), "revenue": Decimal(-500),
             "cost": Decimal(-300)}]  # fmt: skip
    assert m.margin(rows) == {"revenue_1c": Decimal(1000), "cost_1c": Decimal(850),
                              "margin_1c": Decimal(150),
                              "margin_share": Decimal("15.0")}  # fmt: skip
    assert [(row["group"], row["margin_1c"]) for row in m.margin_by(rows, "group")] == [
        ("Мак", Decimal(200)), ("", Decimal(-50))]  # fmt: skip
    # Контрагенты без карточки — разные строки, хотя у обоих нет клиента CRM: маржа −50 и −200.
    assert [row["client"] for row in m.margin_by(rows, "client")] == ["Кафе", "ИП", "ИП 2"]
    products = m.margin_by(rows, "product")
    assert [(row["product"], row["sold_qty"], row["margin_share"]) for row in products] == [
        ("А", Decimal(1), Decimal("40.0")), ("Б", Decimal(1), Decimal("-10.0"))]  # fmt: skip
    assert [row["product"] for row in m.low_margin(products)] == ["Б", "А"]
    assert m.low_margin([{**products[0], "revenue_1c": Decimal(0)}]) == []
    assert m.margin([])["margin_share"] is None
    # Только возврат за период: −7 952 ÷ −63 400 не доля маржи.
    assert m.margin([rows[2]]) == {"revenue_1c": Decimal(-500), "cost_1c": Decimal(-300),
                                   "margin_1c": Decimal(-200), "margin_share": None}  # fmt: skip
    # 2 контрагента 1С с 1 БИН ведут к 1 клиенту CRM: 1 строка.
    twins = [rows[0], {**rows[0], "party_id": 13}]
    assert [(row["client"], row["margin_1c"]) for row in m.margin_by(twins, "client")] == [
        ("Кафе", Decimal(800))]  # fmt: skip


def sold(product, revenue, cost, quantity=1):
    return {"client_id": 1, "party_id": 1, "client": "Кафе", "product_id": product,
            "product": f"Т{product}", "group": "Мак" if product < 3 else "Соль",
            "quantity": Decimal(quantity), "revenue": Decimal(revenue),
            "cost": Decimal(cost)}  # fmt: skip


def test_sale_without_cost_is_not_a_margin():
    """Товар продан раньше прихода: в 1С себестоимость 0, и вся выручка выглядела маржой."""
    rows = [sold(1, 1000, 600), sold(2, 5000, 0), sold(2, -500, 0, -1), sold(3, 700, 0)]
    # 1000 − 600 = 400, доля от 1000, а не от 6200: иначе маржа вышла бы 5600 и 90 %.
    assert m.margin(rows) == {"revenue_1c": Decimal(6200), "cost_1c": Decimal(600),
                              "margin_1c": Decimal(400),
                              "margin_share": Decimal("40.0")}  # fmt: skip
    assert m.without_cost(rows) == Decimal(5200)
    assert [m.line_margin(row) for row in rows] == [Decimal(400), 0, 0, 0]
    # Без единой себестоимости маржи нет, а не «100 %»: такая строка внизу и не «самая низкая».
    products = m.margin_by(rows, "product")
    figures = [tuple(row[name] for name in ("product", "cost_1c", "margin_1c", "margin_share"))
               for row in products]  # fmt: skip
    assert figures == [("Т1", Decimal(600), Decimal(400), Decimal("40.0")),
                       ("Т2", None, None, None), ("Т3", None, None, None)]  # fmt: skip
    assert [row["product"] for row in m.low_margin(products)] == ["Т1"]
    # Убыток выше строки без маржи: о нём известно, о ней — нет.
    loss = m.margin_by([*rows, sold(4, 100, 300)], "product")
    assert [row["product"] for row in loss] == ["Т1", "Т4", "Т2", "Т3"]
    # Подарок: выручки нет, себестоимости тоже. Это не «нет себестоимости».
    assert m.margin([sold(1, 0, 0)])["margin_1c"] == 0 and m.without_cost([sold(1, 0, 0)]) == 0


def test_report_names_the_sales_without_cost(client, key, staff, monkeypatch):  # noqa: F811
    full(client, key)
    monkeypatch.setattr(timezone, "now", lambda: timezone.make_aware(
        timezone.datetime(2026, 11, 25, 12, 0)))  # fmt: skip
    chat.login(client, staff["director"])
    keys = {tile["key"] for tile in client.get(f"{URL}/company", PERIOD).json()["tiles"]}
    assert "no_cost_1c" not in keys  # у всех продаж себестоимость есть: лишней плитки нет
    line = SaleLine.objects.filter(sale__kind="sale", sale__day__month=11).order_by("pk").first()
    SaleLine.objects.filter(pk=line.pk).update(cost=0)
    for panel in ("company", "products"):
        tiles = client.get(f"{URL}/{panel}", PERIOD).json()["tiles"]
        found = {tile["key"]: tile["value"] for tile in tiles}
        assert Decimal(found["no_cost_1c"]) == line.revenue, panel
        known = Decimal(found["revenue_1c"]) - line.revenue
        assert Decimal(found["margin_1c"]) == known - Decimal(found["cost_1c"]), panel
    # Разбор ИИ и бонус берут ту же маржу.
    ahead = [{"key": name, "rows": []} for name in
             ("horizons", "groups_ahead", "rising", "falling")]  # fmt: skip
    need = [{"product": "Мука", "order_qty": 36, "unit": "шт"},
            {"product": "Соль", "order_qty": 5, "unit": ""}]  # fmt: skip
    buy = {"tiles": [], "tables": [{"key": "purchase", "rows": need}]}
    lines = ledger.sales_lines(date(2026, 11, 1), date(2026, 11, 30))
    text = report_service._analysis_prompt({"tiles": [], "tables": ahead}, buy, lines)
    assert f"маржа по ней неизвестна: {line.revenue}" in text
    assert "- Мука: 36 шт\n- Соль: 5\n" in text  # без единицы ИИ гадал: 36 кг или 36 мешков
    # Группа совсем без себестоимости: ИИ не получает слово None вместо маржи.
    bare = [{**row, "cost": Decimal(0)} for row in lines]
    assert "None" not in report_service._analysis_prompt({"tiles": [], "tables": ahead}, buy, bare)
    docs = report_service._onec_source(date(2026, 11, 1), date(2026, 11, 30))["rows"]["margin_1c"]
    assert sum(row["amount"] for row in docs) == Decimal(found["margin_1c"])


def test_reports_show_margin_from_1c(client, key, staff, monkeypatch):  # noqa: F811
    chat.login(client, staff["director"])
    before = client.get(f"{URL}/company", PERIOD).json()
    assert "margin_1c" not in {tile["key"] for tile in before["tiles"]}  # 1С ещё не читали
    full(client, key)
    monkeypatch.setattr(timezone, "now", lambda: timezone.make_aware(
        timezone.datetime(2026, 11, 25, 12, 0)))  # fmt: skip
    data = client.get(f"{URL}/company", PERIOD).json()
    found = {tile["key"]: tile["value"] for tile in data["tiles"]}
    money = ("revenue_1c", "cost_1c", "margin_1c", "margin_share", "bought_1c")
    assert tuple(found[name] for name in money) == (
        "13000.00", "9500.00", "3500.00", "26.9", "49000.00")  # fmt: skip
    tables = {table["key"]: table["rows"] for table in data["tables"]}
    assert [(row["client"], row["margin_1c"]) for row in tables["margin_clients"]] == [
        ("Проба кафе", "2000.00"), ("ИП Пекарь", "1500.00")]  # fmt: skip
    assert len(tables["margin_groups"]) == 1
    without = client.get(f"{URL}/company", {**PERIOD, "docs": "without"}).json()
    assert "margin_1c" not in {tile["key"] for tile in without["tiles"]}
    assert "margin_groups" not in {table["key"] for table in without["tables"]}
    goods = client.get(f"{URL}/products", PERIOD).json()
    tables = {table["key"]: table["rows"] for table in goods["tables"]}
    assert [(row["product"], row["sold_qty"], row["margin_1c"], row["margin_share"])
            for row in tables["margin_products"]] == [
        ("Глазурь белая (25кг)", "2.000", "3000.00", "30.0"),
        ("Ванилин кристалл", "1.000", "500.00", "16.7")]  # fmt: skip
    low = [row["product"] for row in tables["margin_low"]]
    assert low == ["Ванилин кристалл", "Глазурь белая (25кг)"]
    october = client.get(f"{URL}/company", {"day_from": "2026-10-01", "day_to": "2026-10-31"})
    empty = {tile["key"]: tile["value"] for tile in october.json()["tiles"]}
    assert (empty["revenue_1c"], empty["cost_1c"], empty["margin_1c"], empty["margin_share"]) == (
        "0.00", "0.00", "0.00", None)  # fmt: skip
