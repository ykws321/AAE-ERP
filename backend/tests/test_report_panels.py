"""Панели «Компания», «Товары», «Качество данных» и выгрузка в Excel (S50)."""

import io
from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone

from apps.audit.models import AuditLog
from apps.catalog.models import Price, PriceType, Product
from apps.clients.models import Client, ClientPair, Contact
from apps.orders import service as orders
from apps.orders.models import Line, Order
from apps.reports import metrics as m

from . import test_channels as chat
from .test_channels import gateway_settings, gw, staff  # noqa: F401
from .test_reports import DAY, at

URL = "/api/v1/reports"
PERIOD = {"day_from": "2026-11-01", "day_to": "2026-11-30"}


def line(product_id, amount, *, client=1, group="Глазурь", list_price=None, price=None,
         quantity="1", owner=1):  # fmt: skip
    return {"order_id": 1, "owner_id": owner, "owner": "Проба", "client_id": client,
            "product_id": product_id, "product": f"Товар {product_id}", "group": group,
            "quantity": Decimal(quantity), "amount": Decimal(amount),
            "list_price": None if list_price is None else Decimal(list_price),
            "price": None if price is None else Decimal(price)}  # fmt: skip


# --- Метрики ----------------------------------------------------------------------------------


def test_sales_by_group_and_top_products():
    lines = [line(1, "600", client=1), line(1, "200", client=2), line(2, "100", group=""),
             line(3, "100", group="Мак", client=3)]  # fmt: skip
    groups = m.by_group(lines)
    assert [(row["group"], row["shipped_sum"], row["share"], row["products_sold"], row["buyers"])
            for row in groups] == [("Глазурь", Decimal(800), Decimal("80.0"), 1, 2),
                                   ("", Decimal(100), Decimal("10.0"), 1, 1),
                                   ("Мак", Decimal(100), Decimal("10.0"), 1, 1)]  # fmt: skip
    top = m.top_products(lines)
    assert [(row["product"], row["shipped_sum"], row["buyers"]) for row in top] == [
        ("Товар 1", Decimal(800), 2), ("Товар 2", Decimal(100), 1),
        ("Товар 3", Decimal(100), 1)]  # fmt: skip
    assert m.by_group([]) == [] and m.top_products([]) == []


def test_discount_counts_only_prices_below_the_list():
    lines = [
        line(1, "180", list_price="100", price="90", quantity="2"),  # скидка 20 из 200
        line(2, "120", list_price="100", price="120"),  # цена выше прайса — не скидка
        line(3, "50", list_price=None, price="50"),  # нет цены прайса — не считаем
        line(4, "100", list_price="100", price="100"),
        line(5, "0", list_price="100", price=None),  # цена не задана — не считаем
    ]
    assert m.discount(lines) == {"discount_sum": Decimal("20.00"),
                                 "discount_share": Decimal("5.0"), "discount_lines": 1}  # fmt: skip
    assert m.discount([]) == {"discount_sum": Decimal("0.00"), "discount_share": None,
                              "discount_lines": 0}  # fmt: skip


def test_lost_demand_ranks_products_by_clients_then_sum():
    lines = [line(1, "100", client=1), line(1, "100", client=2), line(2, "900", client=1),
             line(2, "100", client=1)]  # fmt: skip
    assert m.lost(lines) == {"lost_sum": Decimal(1200), "lost_quantity": Decimal(4),
                             "lost_lines": 4, "lost_clients": 2}  # fmt: skip
    ranked = m.lost_by_product(lines)
    assert [(row["product"], row["lost_clients"], row["lost_sum"]) for row in ranked] == [
        ("Товар 1", 2, Decimal(200)), ("Товар 2", 1, Decimal(1000))]  # fmt: skip
    # Отказ с причиной (S35): «Товара нет» склада — причина «missing».
    lines.append({**line(None, "50", client=3, quantity="2.5"), "reason": "price"})
    assert [(row["reason"], row["lost_quantity"]) for row in m.lost_by_reason(lines)] == [
        ("missing", Decimal(4)), ("price", Decimal("2.5"))]  # fmt: skip


def test_still_products_have_an_exact_border():
    end = date(2026, 11, 30)
    edge = end - timedelta(days=89)  # 90 дней периода вместе с последним днём
    last = {1: {"product": "Б", "group": "", "last": edge},
            2: {"product": "А", "group": "", "last": edge - timedelta(days=1)},
            3: {"product": "В", "group": "", "last": edge - timedelta(days=200)}}  # fmt: skip
    assert [row["product"] for row in m.still(last, end, 90)] == ["В", "А"]


def test_fold_and_hours():
    items = [{"key": str(n), "value": Decimal(n)} for n in (5, 4, 3, 2)]
    assert m.fold(items, 4, "_other") == items
    assert m.fold(items, 3, "_other") == [*items[:2], {"key": "_other", "value": Decimal(5)}]
    now = timezone.now()
    assert m.hours_since(now - timedelta(minutes=90), now) == Decimal("1.5")
    assert m.hours_since(None, now) is None


# --- Строки заказов ---------------------------------------------------------------------------


def product(code, name, group="Глазурь"):
    return Product.objects.create(onec_ref=f"ref-{code}", code=code, name=name, name_key=name,
                                  group_name=group, synced_at=timezone.now())  # fmt: skip


def order(client, owner, *, shipped=None, stage="payment", docs="with", missing_on=None,
          items=()):  # fmt: skip
    row = Order.objects.create(client=client, owner=owner, stage=stage, stage_at=at(DAY),
                               docs=docs, shipped_at=at(shipped) if shipped else None)  # fmt: skip
    total = Decimal(0)
    for position, (good, amount, list_price, price) in enumerate(items, start=1):
        missing = missing_on is not None and position == 1
        Line.objects.create(order=row, position=position, product=good, name=good.name,
                            quantity=Decimal(1), amount=Decimal(amount), list_price=list_price,
                            price=price, missing=missing,
                            missing_at=at(missing_on) if missing else None)  # fmt: skip
        total += Decimal(amount)
    Order.objects.filter(pk=row.pk).update(total=total)
    return row


def goods(staff):  # noqa: F811
    cafe = Client.objects.create(name="Проба кафе", name_key="проба кафе", city="Алматы")
    bakery = Client.objects.create(name="Проба пекарня", name_key="проба пекарня")
    glaze, poppy, flour = product("G", "Глазурь"), product("P", "Мак", "Мак"), product("F", "Мука")
    m1 = staff["m1"]
    order(cafe, m1, shipped=DAY, items=[(glaze, "900", Decimal(1000), Decimal(900)),
                                         (poppy, "100", Decimal(100), Decimal(100))])  # fmt: skip
    # Пекарня — клиент Алии: у её строки нет цены прайса, в таблице скидок её нет.
    order(bakery, staff["m2"], shipped=DAY, docs="without",
          items=[(glaze, "500", None, Decimal(500))])  # fmt: skip
    # Отменённый после отгрузки заказ: не продажа и не последняя отгрузка мака.
    order(cafe, m1, shipped=DAY + timedelta(days=5), stage="cancelled",
          items=[(poppy, "50", Decimal(50), Decimal(50))])  # fmt: skip
    # Строка «Товара нет»: склад такой заказ не отгружает. Клиент отменил заказ — спрос упущен.
    order(bakery, m1, stage="cancelled", missing_on=DAY,
          items=[(flour, "700", Decimal(700), Decimal(700))])  # fmt: skip
    order(cafe, m1, shipped=DAY - timedelta(days=200),
          items=[(flour, "300", Decimal(300), Decimal(300))])  # fmt: skip
    return cafe, bakery


def test_shipped_lines_skip_missing_cancelled_and_other_docs(staff):  # noqa: F811
    goods(staff)
    start, end = date(2026, 11, 1), date(2026, 11, 30)
    lines = orders.shipped_lines(start, end)
    assert sorted((row["product"], row["amount"]) for row in lines) == [
        ("Глазурь", Decimal(500)), ("Глазурь", Decimal(900)), ("Мак", Decimal(100))]  # fmt: skip
    assert [row["amount"] for row in orders.shipped_lines(start, end, docs="without")] == [
        Decimal(500)]  # fmt: skip
    missing = orders.missing_between(start, end)
    assert [(row["product"], row["amount"]) for row in missing] == [("Мука", Decimal(700))]
    assert orders.missing_between(start, end, docs="without") == []
    last = orders.last_shipments(end - timedelta(days=364), end)
    assert {row["product"]: row["last"] for row in last.values()} == {
        "Глазурь": DAY, "Мак": DAY, "Мука": DAY - timedelta(days=200)}  # fmt: skip


# --- Панели -----------------------------------------------------------------------------------


def tiles(data):
    return {tile["key"]: tile["value"] for tile in data["tiles"]}


def table(data, key):
    return next(item for item in data["tables"] if item["key"] == key)


def test_products_and_company_panels(client, staff, monkeypatch):  # noqa: F811
    goods(staff)
    chat.login(client, staff["head"])
    setup = client.get(f"{URL}/setup").json()
    assert "products" in setup["panels"] and "company" not in setup["panels"]
    data = client.get(f"{URL}/products", PERIOD).json()
    found = tiles(data)
    assert (found["shipped_sum"], found["discount_sum"], found["discount_share"]) == (
        "1500.00",
        "100.00",
        "9.1",
    )  # скидка 100 из 1100 по прайсу; строка без прайса — вне
    assert (found["lost_sum"], found["lost_lines"], found["lost_clients"]) == ("700.00", 1, 1)
    assert found["still_products"] == 1  # мука: продажа 200 дней назад
    assert [row["group"] for row in table(data, "groups")["rows"]] == ["Глазурь", "Мак"]
    assert table(data, "lost")["rows"][0]["product"] == "Мука"
    # Отметка склада «Товара нет» — своя причина рядом с причинами отказа (S35).
    assert [row["reason"] for row in table(data, "lost_reasons")["rows"]] == ["missing"]
    assert table(data, "still")["rows"][0]["last_shipped"] == str(DAY - timedelta(days=200))
    assert [row["discount_lines"] for row in table(data, "discounts")["rows"]] == [1]
    assert data["bars"][0]["items"] == [{"key": "Глазурь", "value": "1400.00"},
                                        {"key": "Мак", "value": "100.00"}]  # fmt: skip
    only = tiles(client.get(f"{URL}/products", {**PERIOD, "docs": "without"}).json())
    assert (only["shipped_sum"], only["lost_lines"]) == ("500.00", 0)
    assert client.get(f"{URL}/company", PERIOD).json() == {"error": "forbidden"}

    chat.login(client, staff["director"])
    monkeypatch.setattr(timezone, "now", lambda: at(DAY + timedelta(days=1), 18))
    company = client.get(f"{URL}/company", PERIOD).json()
    found = tiles(company)
    assert (found["shipped_sum"], found["shipped_orders"], found["debt"]) == (
        "1500.00", 2, "1800.00")  # fmt: skip
    # 11 ноября: факт 1500 + база 1500 за 8 недель по вчера / 56 дней × 19 оставшихся дней.
    assert found["forecast"] == "2009"
    only = tiles(client.get(f"{URL}/company", {**PERIOD, "docs": "without"}).json())
    assert (only["forecast"], only["shipped_sum"]) == ("670", "500.00")
    assert [row["product"] for row in table(company, "products")["rows"]] == ["Глазурь", "Мак"]
    top = [row["client"] for row in table(company, "top")["rows"]]
    assert top == ["Проба кафе", "Проба пекарня"]
    assert client.get(f"{URL}/quality").json() == {"error": "forbidden"}


def test_quality_panel_counts_cards_catalog_and_exchange(client, staff):  # noqa: F811
    cafe = Client.objects.create(name="Проба кафе", name_key="проба кафе", city="Алматы",
                                 activity="Кафе")  # fmt: skip
    Contact.objects.create(client=cafe, phone="77010000001")
    other = Client.objects.create(name="Проба кафе 2", name_key="проба кафе 2", city="Алматы")
    ClientPair.objects.create(low=cafe, high=other, score=0.9)
    glaze = product("G", "Глазурь")
    product("G2", "Глазурь")
    Product.objects.filter(code="G2").update(duplicate_of=glaze)
    Product.objects.filter(pk=glaze.pk).update(pack_size=20, pack_unit="кг")
    product("X", "Мак", group="")
    kind = PriceType.objects.create(use="sale", onec_ref="pt", name="Опт")
    Price.objects.create(product=glaze, price_type=kind, value=Decimal(1), period=DAY)
    # Цена только неактивного типа в прайс не идёт: товар без цены.
    old = PriceType.objects.create(use="sale", onec_ref="old", name="Старый", is_active=False)
    Price.objects.create(product=product("C", "Кокос"), price_type=old, value=Decimal(1),
                         period=DAY)  # fmt: skip
    chat.login(client, staff["boss"])
    assert "quality" in client.get(f"{URL}/setup").json()["undated_panels"]
    data = client.get(f"{URL}/quality").json()
    found = tiles(data)
    assert (found["clients_total"], found["cards_full"], found["pairs_open"]) == (2, "50.0", 1)
    # Копия считается только «лишним кодом»: товаров столько же, сколько в разделе «Товары».
    assert (found["products_total"], found["extra_codes"], found["no_pack"]) == (3, 1, 2)
    assert (found["no_group"], found["no_price"]) == (1, 2)
    # Плитка ведёт в «Товары» с этим отбором: в списке ровно столько же (T62, круг 70).
    lists = {
        "no_pack": ["Кокос", "Мак"],
        "no_group": ["Мак"],
        "no_price": ["Кокос", "Мак"],
    }
    for lack, names in lists.items():
        page = client.get("/api/v1/products", {"lack": lack}).json()
        assert (page["total"], [row["name"] for row in page["items"]]) == (len(names), names)
    page = client.get("/api/v1/products", {"lack": "no_price", "q": "мак"}).json()
    assert [row["name"] for row in page["items"]] == ["Мак"]
    assert client.get("/api/v1/products", {"lack": "нет такого"}).status_code == 422
    assert (found["exchange"], found["exchange_hours"]) == ("never", None)
    fields = {row["field"]: (row["filled"], row["share"]) for row in table(data, "fields")["rows"]}
    assert fields["phone"] == (1, "50.0") and fields["city"] == (2, "100.0")
    assert fields["activity"] == (1, "50.0") and fields["onec_ref"] == (0, "0.0")
    chat.login(client, staff["head"])
    assert client.get(f"{URL}/quality").json() == {"error": "forbidden"}


def test_every_client_in_a_report_leads_to_the_card(client, staff, monkeypatch):  # noqa: F811
    """Имя клиента в таблице отчёта — ссылка: в строке стоит номер его карточки (T62, круг 23)."""
    cafe, bakery = goods(staff)
    ids = {cafe.name: cafe.pk, bakery.name: bakery.pk}
    chat.login(client, staff["boss"])
    monkeypatch.setattr(timezone, "now", lambda: at(DAY + timedelta(days=1), 18))
    checked = set()
    for panel in client.get(f"{URL}/setup").json()["panels"]:
        for item in client.get(f"{URL}/{panel}", PERIOD).json()["tables"]:
            names = [column["key"] for column in item["columns"]
                     if column["key"] in ("client", "client_name")]  # fmt: skip
            # Клиент называет строку: на телефоне первая колонка — заголовок карточки (круг 47).
            assert not names or item["columns"][0]["key"] == names[0], (panel, item["key"])
            for row in item["rows"] if names else ():
                assert row["client_id"] == ids[row[names[0]]], (panel, item["key"])
                checked.add((panel, item["key"]))
    assert {("debts", "clients"), ("clients", "top"), ("company", "top"),
            ("reconcile", "reconcile_docs"), ("payments", "payments_wait")} <= checked  # fmt: skip


# --- Выгрузка в Excel -------------------------------------------------------------------------


def post_file(client, name, **body):
    return client.post(f"{URL}/{name}/file", body, content_type="application/json")


def test_export_writes_the_panel_with_screen_labels(client, staff):  # noqa: F811
    from openpyxl import load_workbook

    cafe, _bakery = goods(staff)
    Client.objects.filter(pk=cafe.pk).update(name="=HYPERLINK(1)")
    chat.login(client, staff["head"])
    assert client.get(f"{URL}/setup").json()["export"] is True
    labels = {"title": "Отдел продаж", "period": "Период", "shipped_sum": "Отгружено",
              "table:managers": "По менеджерам", "owner": "Менеджер"}  # fmt: skip
    answer = post_file(client, "sales", **PERIOD, labels=labels)
    assert answer.status_code == 200
    assert answer["Content-Type"].startswith("application/vnd.openxmlformats")
    assert "30.11.2026.xlsx" in answer["Content-Disposition"]
    sheet = load_workbook(io.BytesIO(answer.content)).active
    cells = [[cell.value for cell in row] for row in sheet.iter_rows()]
    assert cells[0][0] == "Отдел продаж" and cells[1][0] == "Период: 01.11.2026 – 30.11.2026"
    assert ["Отгружено", Decimal("1500.00")] == [cells[3][0], Decimal(str(cells[3][1]))]
    assert ["Менеджер"] == [row[0] for row in cells if row[0] == "Менеджер"]
    event = AuditLog.objects.get(action="reports.exported")
    assert event.data == {"panel": "sales", "start": "2026-11-01", "end": "2026-11-30",
                          "docs": "", "rows": 2}  # fmt: skip

    chat.login(client, staff["director"])
    labels = {"value:group:Мак": "Мак, группа", "item:groups:Мак": "Мак, полоса"}
    answer = post_file(client, "company", **PERIOD, labels=labels)
    # Нет подписи названия — имя файла по ключу панели.
    assert "company 30.11.2026.xlsx" in answer["Content-Disposition"]
    sheet = load_workbook(io.BytesIO(answer.content)).active
    # Название с «=» остаётся текстом: Excel не считает его формулой.
    found = next(cell for row in sheet.iter_rows() for cell in row
                 if cell.value == "=HYPERLINK(1)")  # fmt: skip
    assert found.data_type == "s"
    texts = [cell.value for row in sheet.iter_rows() for cell in row]
    assert {"Мак, группа", "Мак, полоса"} <= set(texts)  # товар «Мак» остаётся «Мак»
    # Панель на сегодня: в файле 1 дата, без периода.
    answer = post_file(client, "debts", labels={"period": "На дату"})
    first = [row[0].value for row in load_workbook(io.BytesIO(answer.content)).active.iter_rows()]
    assert first[1] == f"На дату: {timezone.localdate():%d.%m.%Y}" and first[2] is None
    # Файл пересылают без экрана: оговорка об остановке обмена стоит и в нём (T62).
    labels = {"docs": "Режим", "sheet:onec": "Обмен с 1С стоит."}
    answer = post_file(client, "debts", labels=labels)
    first = [row[0].value for row in load_workbook(io.BytesIO(answer.content)).active.iter_rows()]
    assert first[2:5] == ["Режим", "Обмен с 1С стоит.", None]


def test_export_reads_as_numbers_and_prints_on_one_page_wide():
    """Файл открывают в Excel (T62): миллионы по разрядам, количество — число, единица на месте."""
    from openpyxl import load_workbook

    from apps.reports import export

    def column(key, kind):
        return {"key": key, "kind": kind}

    columns = [column("product", "text"), column("onec_stock", "qty"), column("sum", "money"),
               column("client_name", "text"), column("lines", "count"),
               *(column(f"more{n}", "count") for n in range(5))]  # fmt: skip
    rows = [{"product": "Мак", "onec_stock": Decimal("1668.000"), "sum": Decimal("1652500"),
             "client_name": "Кафе с очень длинным названием", "lines": 3},
            {"product": "Кунжут", "onec_stock": Decimal("6.70"), "sum": None}]  # fmt: skip
    panel = {
        "start": date(2026, 11, 1), "end": date(2026, 11, 30), "bars": [],
        "tiles": [{"key": "reply", "kind": "minutes", "value": Decimal("21.5")},
                  {"key": "term", "kind": "days", "value": Decimal("4")},
                  {"key": "age", "kind": "hours", "value": 2}],
        "tables": [{"key": "stock", "columns": columns, "rows": rows}],
    }  # fmt: skip
    labels = {"title": "Остатки: склад/офис", "sum": "Отгружено на сумму"}
    sheet = load_workbook(io.BytesIO(export.build(panel, labels))).active
    assert sheet.title == "Остатки  склад офис"  # Excel не берёт «:» и «/» в имя листа
    assert [sheet.cell(row, 2).number_format for row in (4, 5, 6)] == [
        '#,##0.0" мин"', '#,##0.0" дн."', '#,##0.0" ч"']  # fmt: skip
    head = next(row for row in range(1, 20) if sheet.cell(row, 1).value == "product")
    first, second = head + 1, head + 2
    assert (sheet.cell(first, 2).value, sheet.cell(first, 2).number_format) == (1668, "#,##0")
    assert (sheet.cell(second, 2).value, sheet.cell(second, 2).number_format) == (6.7, "#,##0.0##")
    # Запятая делит все разряды. С пробелом в формате 1 652 500 читалось как «1652 500».
    assert sheet.cell(first, 3).number_format == '#,##0.00" ₸"'
    assert sheet.cell(second, 3).value in (None, "")
    # Заголовок не прячется за соседом, длинное имя переносится, число прижато вправо.
    assert sheet.cell(head, 3).alignment.wrap_text and sheet.cell(first, 4).alignment.wrap_text
    assert sheet.cell(head, 3).alignment.horizontal == "right"
    assert sheet.cell(head, 4).alignment.horizontal == "left"
    widths = [sheet.column_dimensions[letter].width for letter in "ABCDEJ"]
    assert widths == [44, 19, 19, 22, 14, 14]
    # Печать: все столбцы на 1 странице, заголовок таблицы — на каждой.
    assert sheet.sheet_properties.pageSetUpPr.fitToPage is True
    assert (sheet.page_setup.fitToWidth, sheet.page_setup.fitToHeight) == (1, 0)
    assert sheet.page_setup.orientation == "landscape" and int(sheet.page_setup.paperSize) == 9
    assert sheet.print_title_rows == f"${head}:${head}"

    # У таблиц разные столбцы — повторяется шапка последней, одинаковые — первой. Узкий — стоя.
    short = {"key": "short", "columns": columns[:2], "rows": rows}
    sheet = load_workbook(io.BytesIO(export.build(
        {**panel, "tables": [short, short]}, labels))).active  # fmt: skip
    heads = [row for row in range(1, 20) if sheet.cell(row, 1).value == "product"]
    assert len(heads) == 2 and sheet.print_title_rows == f"${heads[0]}:${heads[0]}"
    assert sheet.page_setup.orientation == "portrait"
    orders = {"key": "orders", "columns": [column("client_name", "text"), column("order", "text"),
              column("number", "text")], "rows": [
                  {"client_name": "Кафе", "order": 16, "number": "00000000001"},
                  {"client_name": "Кафе", "order": "16, 17", "number": "3"}]}  # fmt: skip
    sheet = load_workbook(io.BytesIO(export.build({**panel, "tables": [short, orders]}, {}))).active
    head = next(row for row in range(1, 30) if sheet.cell(row, 1).value == "client_name")
    assert sheet.print_title_rows == f"${head}:${head}"
    # Номер заказа — число и сортируется как число. Номер документа 1С с нулями — текст.
    assert sheet.cell(head + 1, 2).value == 16 and sheet.cell(head + 2, 2).value == "16, 17"
    assert sheet.cell(head + 1, 3).value == "00000000001" and sheet.cell(head + 2, 3).value == "3"
    # «Оплаты из 1С»: заказы оплаты приходят строкой, 1 номер — тоже число.
    paid = {
        "key": "paid",
        "columns": [column("client_name", "text"), column("orders", "text")],
        "rows": [{"client_name": "Кафе", "orders": "325"}, {"client_name": "Кафе", "orders": ""}],
    }
    sheet = load_workbook(io.BytesIO(export.build({**panel, "tables": [paid]}, {}))).active
    head = next(row for row in range(1, 30) if sheet.cell(row, 1).value == "client_name")
    assert [sheet.cell(head + row, 2).value for row in (1, 2)] == [325, None]
    # Текст после числа отступает от него.
    assert [sheet.cell(head, side).alignment.indent for side in (1, 2)] == [0, 1]
    # Панель без таблиц: повторять нечего.
    sheet = load_workbook(io.BytesIO(export.build({**panel, "tables": []}, {}))).active
    assert not sheet.print_title_rows


def test_export_needs_the_right_and_clean_labels(client, staff):  # noqa: F811
    chat.login(client, staff["m1"])
    assert client.get(f"{URL}/setup").json()["export"] is False
    assert post_file(client, "mine", **PERIOD).json() == {"error": "forbidden"}
    chat.login(client, staff["head"])
    assert post_file(client, "sales", labels={"title": 5}).json() == {"error": "bad_labels"}
    assert post_file(client, "sales", labels={"x": "я" * 301}).json() == {"error": "bad_labels"}
    assert post_file(client, "sales", labels={"я" * 301: "x"}).json() == {"error": "bad_labels"}
    many = {str(n): "" for n in range(1001)}
    assert post_file(client, "sales", labels=many).json() == {"error": "bad_labels"}
    assert post_file(client, "debts").json() == {"error": "forbidden"}  # панель не его роли
    assert not AuditLog.objects.filter(action="reports.exported").exists()
    assert post_file(client, "sales", labels={"x": "я" * 300}).status_code == 200  # предел
