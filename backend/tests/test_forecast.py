"""Прогноз компании и закуп (S57): правила прогноза, ошибка на прошлых неделях, разбор ИИ."""

from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.accounts.models import Role, SectionOff
from apps.agent import llm
from apps.audit.models import AuditLog
from apps.catalog.models import Base, Product, StockLine, Warehouse
from apps.clients.models import Client
from apps.deals import service as deals
from apps.deals.models import Rhythm
from apps.orders.models import Line, Order
from apps.reports import forecast as fc
from apps.reports.models import Analysis
from apps.vault import service as vault

from . import test_channels as chat
from .test_channels import gateway_settings, gw, staff  # noqa: F401
from .test_reports import at

URL = "/api/v1/reports"
TODAY = date(2026, 12, 2)


def flat(days, end, value=Decimal(1000)):
    return {end - timedelta(days=step): value for step in range(days)}


# --- Правила прогноза --------------------------------------------------------------------------


def test_week_sums_go_back_from_the_end():
    end = date(2026, 12, 1)
    days = {
        end: Decimal(5),
        end - timedelta(days=6): Decimal(2),
        end - timedelta(days=7): Decimal(9),
    }
    assert fc.week_sums(days, end, 2) == [Decimal(9), Decimal(7)]


def test_revenue_of_a_steady_company_has_no_band():
    end = date(2026, 12, 1)
    rows = fc.revenue(flat(56, end), end, end - timedelta(days=55))
    assert [row["horizon"] for row in rows] == [7, 30, 90, 180, 365]
    assert rows[0] == {
        "horizon": 7,
        "forecast_sum": Decimal("7000.00"),
        "forecast_low": Decimal("7000.00"),
        "forecast_high": Decimal("7000.00"),
    }
    assert rows[-1]["forecast_sum"] == Decimal("365000.00")
    assert fc.error(flat(120, end), end) == Decimal("0.00")
    assert fc.error({}, end) is None  # нет недель с выручкой — нет числа


def test_band_widens_with_spread_and_error_follows_the_fact():
    end = date(2026, 12, 1)
    days = {}
    for week in range(16):  # недели по очереди 6 000 и 8 000: средняя 7 000
        for step in range(7):
            days[end - timedelta(days=7 * week + step)] = Decimal(6000 if week % 2 else 8000) / 7
    row = fc.revenue(days, end, end - timedelta(days=111))[0]
    assert row["forecast_sum"] == Decimal("7000.00")
    assert row["forecast_low"] < Decimal(7000) < row["forecast_high"]
    assert fc.error(days, end) == Decimal("14.3")  # промах 1 000 из 7 000 каждую неделю


def test_one_weak_week_does_not_blow_up_the_error():
    """Неделя праздников: выручка в 100 раз меньше обычной. Прогноз ошибся в ней на 6 930, а
    среднее из процентов показывало больше 1 000 %."""
    end = date(2026, 12, 1)

    def weeks(last):
        return {
            end - timedelta(days=7 * back): Decimal(last if back == 0 else 7000)
            for back in range(16)
        }

    assert fc.error(weeks(7000), end) == Decimal("0.0")
    assert fc.error(weeks(70), end) == Decimal("14.1")  # 6 930 ÷ 49 070
    assert fc.error(weeks(0), end) == Decimal("14.3")  # пустая неделя — тоже промах
    # Раньше компания продавала, а за 8 недель выручки нет: процента от нуля не бывает.
    assert fc.error({end - timedelta(days=70): Decimal(7000)}, end) is None


def by_month(rate, first, end) -> dict:
    """Выручка дня = rate(день) с first по end."""
    span = (end - first).days + 1
    return {(day := first + timedelta(days=step)): Decimal(rate(day)) for step in range(span)}


def test_season_needs_two_years_and_lifts_the_strong_months():
    end, first = date(2026, 11, 30), date(2024, 12, 1)
    # Декабрь в 2 раза сильнее остальных месяцев.
    days = by_month(lambda day: 2000 if day.month == 12 else 1000, first, end)
    index = fc.season(days, end, first)
    assert len(index) == 12 and index[12] > 1.8 and index[6] < 1
    december = fc.revenue(days, end, first)[1]  # 30 дней: весь декабрь
    assert december["forecast_sum"] > Decimal(55000)  # без сезона было бы 30 000
    # 24 полных месяца — от 1-го числа: дня не хватает — сезона нет.
    assert fc.season(days, end, first + timedelta(days=1)) == {}
    assert fc.season(days, end, None) == {}
    # Ноябрь ещё идёт: полных месяцев 23, а с ноября 2024 года — снова 24.
    middle = date(2026, 11, 15)
    assert fc.season(days, middle, first) == {}
    assert len(fc.season(days, middle, date(2024, 11, 1))) == 12


def test_growth_is_not_a_season():
    """Компания росла каждый месяц. Среднее по месяцам года называло это сезоном: слабый январь
    и сильный декабрь, и прогноз на январь падал. Рост сокращается."""
    end, first = date(2026, 12, 31), date(2025, 1, 1)
    grown = by_month(lambda day: 1000 + 50 * ((day.year - 2025) * 12 + day.month), first, end)
    index = fc.season(grown, end, first)
    assert len(index) == 12
    assert all(0.97 < value < 1.05 for value in index.values())


def test_one_year_of_history_does_not_make_a_season():
    """1С отдала продажи за 1 год: сезон по нему — это рост, спад или случай. Прогноз ровный."""
    end, first = date(2026, 12, 23), date(2025, 12, 1)
    days = by_month(lambda day: 100 if 6 <= day.month <= 11 else 1000, first, end)
    assert fc.season(days, end, first) == {}
    week, month = fc.revenue(days, end, first)[:2]
    assert abs(month["forecast_sum"] - week["forecast_sum"] / 7 * 30) <= 5


def test_history_is_long_enough_for_a_season_on_any_day():
    """Отчёт читает HISTORY_DAYS дней: 24 полных месяца в них есть при любом числе месяца."""
    for step in range(0, 1500):
        end = date(2026, 1, 1) + timedelta(days=step)
        assert fc.season({}, end, end - timedelta(days=fc.HISTORY_DAYS)), end


def test_money_forecast_has_no_tiyn():
    """Прогноз — оценка: «8 455 714,29 ₸» обещает точность, которой нет."""
    end = date(2026, 12, 1)
    days = {end - timedelta(days=step): Decimal(1000 + step * 37) / 3 for step in range(56)}
    row = fc.revenue(days, end, end - timedelta(days=55))[1]
    month = fc.month_forecast(days, date(2026, 12, 10))
    for value in (row["forecast_sum"], row["forecast_low"], row["forecast_high"], month):
        assert value > 0 and value == value.to_integral_value()


def test_month_forecast_adds_base_to_the_fact():
    today = date(2026, 12, 10)
    days = flat(80, today - timedelta(days=1))
    days[today] = Decimal(300)
    # Факт 1–10 декабря: 9 полных дней по 1000 и 300 сегодня; осталось 21 день по 1000.
    assert fc.month_forecast(days, today) == Decimal("30300.00")
    last = date(2026, 12, 31)
    assert fc.month_forecast({last: Decimal(5)}, last) == Decimal("5.00")
    assert fc.outlook_start(today) == date(2026, 10, 15)  # 8 недель раньше 1-го числа
    assert fc.outlook_start(date(2027, 3, 31)) == date(2027, 2, 3)


def line(day, product, qty, amount, group="Начинки"):
    return {
        "shipped_on": day,
        "product_id": product,
        "product": f"Проба товар {product}",
        "group": group,
        "quantity": Decimal(qty),
        "amount": Decimal(amount),
    }


def test_demand_signals_and_order_quantity():
    end = date(2026, 12, 1)
    rows = []
    for week in range(12):
        day = end - timedelta(days=7 * week)
        rows.append(line(day, 1, 10, 1000))  # ровно 10 в неделю
        rows.append(line(day, 2, 20 if week < 4 else 10, 500))  # рост
        if week >= 4:
            rows.append(line(day, 3, 10, 500))  # 4 недели без продаж
        if week < 4:
            rows.append(line(day, 4, 5, 100))  # новый
    rows.append(line(end - timedelta(days=84), 9, 99, 99))  # старше 12 недель — вне окна
    found = {row["product"]: row for row in fc.demand(rows, end)}
    assert {name[-1]: row["signal"] for name, row in found.items()} == {
        "1": "flat", "2": "up", "3": "stopped", "4": "new"}  # fmt: skip
    steady = found["Проба товар 1"]
    assert (steady["week_qty"], steady["qty_4w"], steady["qty_12w"]) == (
        Decimal("10.000"), Decimal("40.000"), Decimal("120.000"))  # fmt: skip
    # Срок поставки 9 дней и запас 28 дней: 10 × 37 ÷ 7 = 52,86 → 53.
    assert steady["order_qty"] == Decimal(53)
    assert steady["sum_4w"] == Decimal("4000.00") and steady["trend"] == Decimal("0.00")
    rising = found["Проба товар 2"]
    # Неделя = (20 сейчас + 13,33 за 12 недель) ÷ 2; закуп 16,667 × 37 ÷ 7 = 88,1 → 89 вверх.
    assert (rising["trend"], rising["week_qty"], rising["order_qty"]) == (
        Decimal("100.00"), Decimal("16.7"), Decimal(89))  # fmt: skip
    # Прогноз суммы — целые тенге: 3,333 в неделю × 4 × 20 ₸ = 266,67. Копейки — ложная точность.
    assert str(found["Проба товар 4"]["sum_4w"]) == "267"
    assert fc.signal(Decimal(7), Decimal(10)) == "down"
    assert fc.signal(Decimal(5), Decimal(4)) == "up"  # ровно +25 % — рост
    assert fc.signal(Decimal(3), Decimal(4)) == "down"  # ровно −25 % — падение
    assert fc.signal(Decimal(0), Decimal(0)) == "flat"
    groups = fc.group_trends(list(found.values()))
    assert groups[0]["products"] == 4 and groups[0]["products_up"] == 2
    assert groups[0]["products_down"] == 1


def test_stock_is_taken_off_the_order_quantity():
    """Закуп вычитает остаток 1С (D-205): дробный остаток, минус в 1С и товар с запасом."""
    end = date(2026, 12, 1)
    rows = [line(end - timedelta(days=7 * week), product, 10, 1000)
            for week in range(12) for product in (1, 2, 3, 4)]  # fmt: skip
    # Нужно 10 × 37 ÷ 7 = 52,86. Товара 4 в остатке нет: это ноль, а не «не знаем».
    stock = {1: Decimal("10.5"), 2: Decimal(-8), 3: Decimal(200)}
    found = {row["product_id"]: row for row in fc.demand(rows, end, stock)}
    assert {key: row["order_qty"] for key, row in found.items()} == {
        1: Decimal(43), 2: Decimal(53), 3: Decimal(0), 4: Decimal(53)}  # fmt: skip
    assert {key: row["stock_qty"] for key, row in found.items()} == {
        1: Decimal("10.5"), 2: Decimal(-8), 3: Decimal(200), 4: Decimal(0)}  # fmt: skip
    assert found[1]["qty_4w"] == Decimal("40.0")  # спрос от остатка не зависит
    # Остаток не готов — закуп считается от спроса, а колонка пуста.
    blind = fc.demand(rows, end)[0]
    assert (blind["order_qty"], blind["stock_qty"]) == (Decimal(53), None)


def test_expected_sorts_by_day_and_adds_the_check():
    rows = [{"client_id": number, "client": f"Проба {number}", "city": "", "interval_days": 7,
             "expected_on": TODAY + timedelta(days=shift)}
            for number, shift in ((3, 6), (2, 0))]  # fmt: skip
    found = fc.expected(rows, {2: Decimal(10)})
    assert [(row["client"], row["avg_check"]) for row in found] == [("Проба 2", Decimal(10)),
                                                                   ("Проба 3", None)]  # fmt: skip


def test_checks_take_the_median_of_the_last_six():
    rows = [
        {"client_id": 1, "total": Decimal(value)} for value in (1, 100, 200, 300, 400, 500, 900)
    ]
    rows.append({"client_id": 2, "total": Decimal(50)})
    assert fc.checks(rows) == {1: Decimal("350.00"), 2: Decimal("50.00")}


# --- Панели и права ----------------------------------------------------------------------------


@pytest.fixture
def history(staff):  # noqa: F811
    """Кафе и пекарня берут товар каждую неделю 20 недель. Пекарне по ритму ждём заказ сегодня."""
    cafe = Client.objects.create(name="Проба кафе", name_key="проба кафе", city="Алматы")
    bakery = Client.objects.create(name="Проба пекарня", name_key="проба пекарня", city="Астана")
    product = Product.objects.create(onec_ref="probe-1", name="Проба начинка",
                                     group_name="Начинки", synced_at=timezone.now())  # fmt: skip
    for week in range(1, 21):
        day = TODAY - timedelta(days=7 * week)
        for client in (cafe, bakery):
            order = Order.objects.create(client=client, owner=staff["m1"], stage="closed",
                                         stage_at=at(day), shipped_at=at(day),
                                         paid_at=at(day), total=Decimal(7000))  # fmt: skip
            Line.objects.create(order=order, position=1, product=product, name=product.name,
                                quantity=Decimal(10), price=Decimal(700),
                                amount=Decimal(7000))  # fmt: skip
    deals.refresh_rhythm(bakery.pk, today=TODAY - timedelta(days=6))
    # Цех под риском: заказ ждали 3 дня назад. В списке «ждём заказ» его нет.
    shop = Client.objects.create(name="Проба цех", name_key="проба цех", city="Шымкент")
    late = TODAY - timedelta(days=3)
    Rhythm.objects.create(client=shop, orders=5, last_order_on=TODAY - timedelta(days=24),
                          interval_days=21, threshold_days=31, expected_on=late,
                          days=24, ratio=Decimal("1.14"), status="risk")  # fmt: skip
    return cafe, bakery


def tiles(data):
    return {tile["key"]: tile["value"] for tile in data["tiles"]}


def test_forecast_panel_for_the_head(client, staff, history, monkeypatch):  # noqa: F811
    monkeypatch.setattr(timezone, "now", lambda: at(TODAY, 9))
    chat.login(client, staff["m1"])
    assert client.get(f"{URL}/forecast").status_code == 403
    chat.login(client, staff["head"])
    data = client.get(f"{URL}/forecast").json()
    values = tiles(data)
    assert values["forecast_error"] == "0.0" and values["risk_clients"] == 1
    # Декабрь: 2 дня факта (0) + 2 000 в день × 29 оставшихся дней.
    assert values["forecast"] == "58000"
    tables = {table["key"]: table["rows"] for table in data["tables"]}
    # 14 000 в неделю: 2 000 в день.
    assert tables["horizons"][0]["forecast_sum"] == "14000"
    assert tables["groups_ahead"][0]["group"] == "Начинки"
    assert [row["client"] for row in tables["expected"]] == ["Проба пекарня"]
    assert tables["expected"][0]["avg_check"] == "7000.00"
    assert values["expected_orders"] == 1 and values["expected_sum"] == "7000.00"


def test_purchase_panel_lists_what_to_order(client, staff, history, monkeypatch):  # noqa: F811
    monkeypatch.setattr(timezone, "now", lambda: at(TODAY, 9))
    chat.login(client, staff["head"])
    data = client.get(f"{URL}/purchase").json()
    assert tiles(data)["products"] == 1
    row = {table["key"]: table["rows"] for table in data["tables"]}["purchase"][0]
    assert (row["product"], row["signal"]) == ("Проба начинка", "flat")
    assert (row["week_qty"], row["order_qty"]) == ("20.0", "106")  # 20 × 37 ÷ 7 = 105,7
    assert row["stock_qty"] is None  # среза остатков нет
    Product.objects.update(unit="кг")
    row = client.get(f"{URL}/purchase").json()["tables"][0]["rows"][0]
    assert row["unit"] == "кг"  # «Закупить 106» — чего


def test_purchaser_sees_what_to_order_on_the_day_screen(client, staff, history, make_user,  # noqa: F811
                                                        monkeypatch):  # fmt: skip
    """Экран дня закупщика стоял пустым: товары к закупу были только в «Отчётах» (T62, круг 74)."""
    monkeypatch.setattr(timezone, "now", lambda: at(TODAY, 9))
    buyer = make_user(email="buyer@example.kz", role=Role.PURCHASER)
    chat.login(client, buyer)
    day = client.get("/api/v1/today").json()["to_buy"]
    panel = client.get(f"{URL}/purchase").json()["tables"][0]["rows"][0]
    assert day["count"] == 1
    assert day["rows"] == [{key: panel[key] for key in day["rows"][0]}]
    assert (day["rows"][0]["product"], day["rows"][0]["order_qty"]) == ("Проба начинка", "106")
    # Товара хватает — закупать нечего. Отчёты закрыты — блока нет. РОП видит свой экран.
    Line.objects.update(quantity=0)
    assert client.get("/api/v1/today").json()["to_buy"] == {"count": 0, "rows": []}
    SectionOff.objects.create(user=buyer, code="reports")
    assert client.get("/api/v1/today").json()["to_buy"] is None
    chat.login(client, staff["head"])
    assert client.get("/api/v1/today").json()["to_buy"] is None


def bought(client):
    data = client.get(f"{URL}/purchase").json()
    rows = {table["key"]: table["rows"] for table in data["tables"]}["purchase"]
    return [(row["product"], row["order_qty"], row["stock_qty"]) for row in rows]


def test_purchase_panel_counts_the_stock_of_the_whole_warehouse(
    client,
    staff,  # noqa: F811
    history,
    monkeypatch,
):
    """Панель «Что закупить» вычитает остаток 1С (D-205). 1 база: все её склады. 2 базы: только
    вторая, иначе товар с документами посчитали бы дважды. Чего хватает, стоит в конце."""
    monkeypatch.setattr(timezone, "now", lambda: at(TODAY, 9))
    product = Product.objects.get()
    twin = Product.objects.create(onec_ref="probe-1b", name="Проба копия", duplicate_of=product,
                                  synced_at=timezone.now())  # fmt: skip
    small = Product.objects.create(onec_ref="probe-2", name="Проба мелочь", group_name="Начинки",
                                   synced_at=timezone.now())  # fmt: skip
    order = Order.objects.filter(shipped_at__date=TODAY - timedelta(days=7)).first()
    Line.objects.create(order=order, position=2, product=small, name=small.name,
                        quantity=Decimal(12), price=Decimal(1), amount=Decimal(12))  # fmt: skip
    chat.login(client, staff["head"])
    # 12 за последнюю неделю: (12 ÷ 4 + 12 ÷ 12) ÷ 2 = 2 в неделю, на 37 дней — 10,6.
    assert bought(client) == [("Проба начинка", "106", None), ("Проба мелочь", "11", None)]
    for ref, item, quantity in (("w1", product, 60), ("w2", twin, 40), ("w1", small, 1)):
        StockLine.objects.create(product=item, warehouse_ref=ref, quantity=Decimal(quantity))
    Warehouse.objects.create(onec_ref="w1", name="Основной")
    # Складам не задан режим документов: остаток не готов, вычитать его рано.
    assert bought(client)[0] == ("Проба начинка", "106", None)
    Warehouse.objects.update(docs="with")
    assert bought(client) == [("Проба начинка", "6", "100.000"), ("Проба мелочь", "10", "1.000")]
    StockLine.objects.filter(product=twin).update(quantity=Decimal(50))
    assert bought(client) == [("Проба мелочь", "10", "1.000"), ("Проба начинка", "0", "110.000")]
    # Вторая база: на складе 30, те же 110 с документами — часть того же товара.
    Warehouse.objects.create(base=Base.SECOND, onec_ref="s1", name="Склад", docs="without")
    StockLine.objects.create(base=Base.SECOND, product=product, warehouse_ref="s1",
                             quantity=Decimal(30))  # fmt: skip
    assert bought(client) == [("Проба начинка", "76", "30.000"), ("Проба мелочь", "11", "0")]
    # Нет ни «Заказов», ни «Склада»: остаток закрыт в «Товарах», закрыт и здесь.
    SectionOff.objects.create(user=staff["head"], code="orders")
    assert bought(client) == [("Проба начинка", "106", None), ("Проба мелочь", "11", None)]


# --- Разбор ИИ ---------------------------------------------------------------------------------


def test_ai_analysis_by_button(client, staff, history, monkeypatch):  # noqa: F811
    monkeypatch.setattr(timezone, "now", lambda: at(TODAY, 9))
    asked = []

    def answer(system, user, *, model, key, max_tokens, effort=""):
        asked.append(user)
        return llm.Answer(text=" Дела идут ровно. ", tokens_in=900, tokens_out=120)

    monkeypatch.setattr(llm, "complete", answer)
    chat.login(client, staff["head"])
    path = f"{URL}/forecast/analysis"
    assert client.get(path).json()["text"] == ""
    assert client.post(path).json() == {"error": "ai_key_missing"}
    vault.set_value("ai_key", "probe-key", actor=staff["boss"])
    made = client.post(path).json()
    assert (made["text"], made["day"], made["made_by"]) == ("Дела идут ровно.", "2026-12-02",
                                                              "head@example.kz")  # fmt: skip
    assert client.get(path).json()["text"] == "Дела идут ровно."
    assert "Проба начинка" in asked[0]
    assert "Проба кафе" not in asked[0] and "Проба пекарня" not in asked[0]  # клиентов нет
    assert AuditLog.objects.filter(action="reports.analysis").count() == 1
    client.post(path)
    assert Analysis.objects.count() == 1  # 1 разбор на день
    chat.login(client, staff["m1"])
    assert client.get(path).json() == {"error": "forbidden"}


def test_ai_analysis_respects_the_daily_limit(client, staff, history, monkeypatch):  # noqa: F811
    from apps.agent import runner

    monkeypatch.setattr(timezone, "now", lambda: timezone.make_aware(datetime(2026, 12, 2, 9)))
    vault.set_value("ai_key", "probe-key", actor=staff["boss"])
    policy = runner.get_policy()
    policy.daily_limit = 0
    policy.save()
    chat.login(client, staff["head"])
    assert client.post(f"{URL}/forecast/analysis").json() == {"error": "agent_limit"}

    def down(*args, **kwargs):
        raise llm.LlmError("down")

    policy.daily_limit = 10
    policy.save()
    monkeypatch.setattr(llm, "complete", down)
    assert client.post(f"{URL}/forecast/analysis").json() == {"error": "ai_down"}
