"""Панель «Рынок» (S60, D-107): сегменты клиентов, закуп в месяц, потенциал роста."""

from decimal import Decimal

from apps.accounts.models import Role
from apps.clients.models import Client
from apps.pricelists import service as pricelists
from apps.pricelists.models import Industry
from apps.reports import metrics as m

from . import test_channels as chat
from .test_channels import gateway_settings, gw, staff  # noqa: F401
from .test_report_panels import order, product
from .test_reports import DAY

URL = "/api/v1/reports/market"
PERIOD = {"day_from": "2026-11-01", "day_to": "2026-11-30"}
D = Decimal


def test_quantile_between_neighbours():
    assert m.quantile([], 0.75) is None
    assert m.quantile([D(5)], 0.75) == D(5)
    assert m.quantile([D(1000), D(2000), D(4000)], 0.75) == D(3000)
    assert m.quantile([D(1000), D(2000), D(4000)], 0.5) == D(2000)


def test_segments_lift_sleeping_and_gaps():
    segment_of = {1: "Пекарни", 2: "Пекарни", 3: "Пекарни", 4: "Пекарни", 5: "Кондитерские",
                  6: ""}  # fmt: skip
    sums = {1: D(3000), 2: D(6000), 3: D(12000), 5: D(9000), 6: D(30000)}
    found = m.market(sums, segment_of, D(3))
    bakery, cakes, none = found["segments"]
    # Пекарни: в месяц 1000, 2000, 4000; верхняя четверть 3000, медиана 2000; 1 без закупа.
    assert (bakery["segment"], bakery["clients"], bakery["buyers"], bakery["shipped_sum"]) == (
        "Пекарни", 4, 3, D(21000))  # fmt: skip
    assert (bakery["month_avg"], bakery["month_q3"], bakery["lift"],
            bakery["sleeping_potential"]) == (D("2333.33"), D("3000.00"), D("3000.00"),
                                              D("2000.00"))  # fmt: skip
    assert (cakes["month_q3"], cakes["lift"], cakes["sleeping_potential"]) == (
        D("3000.00"), D("0.00"), D("0.00"))  # fmt: skip
    # Клиенты без сегмента — в конце, хотя их закуп самый большой.
    assert (none["segment"], none["shipped_sum"], none["month_q3"]) == ("", D(30000),
                                                                        D("10000.00"))  # fmt: skip
    assert [(row["client_id"], row["month_now"], row["gap"]) for row in found["gaps"]] == [
        (1, D("1000.00"), D("2000.00")), (2, D("2000.00"), D("1000.00"))]  # fmt: skip
    assert found["segmented_share"] == D("83.3")


def test_segment_of_a_client_from_activity_and_name(db):
    Industry.objects.all().delete()  # стартовые индустрии миграции: слова свои
    Industry.objects.create(name="Пекарни и кофейни", keywords="пекар, хлеб")
    Industry.objects.create(name="Кондитерское производство", keywords="кондитер, торт")
    # Индустрия в архиве не даёт сегмент, хотя по имени стоит первой.
    Industry.objects.create(name="Архив пекарен", keywords="пекар, хлеб",
                            archived_at="2026-01-01T00:00:00Z")  # fmt: skip
    rows = [{"id": 1, "name": "ТОО Колос", "activity": "Хлебозавод"},
            {"id": 2, "name": "Торты от Аси", "activity": ""},
            {"id": 3, "name": "ТОО Альфа", "activity": "автосервис"}]  # fmt: skip
    assert pricelists.client_segments(rows) == {1: "Пекарни и кофейни",
                                                2: "Кондитерское производство", 3: ""}  # fmt: skip


def card(name, activity, city="Алматы"):
    return Client.objects.create(name=name, name_key=name.lower(), activity=activity, city=city)


def test_market_panel_for_the_marketer(client, staff, make_user):  # noqa: F811
    Industry.objects.all().delete()  # стартовые индустрии миграции: слова свои
    Industry.objects.create(name="Пекарни и кофейни", keywords="пекар, хлеб")
    Industry.objects.create(name="Кондитерское производство", keywords="кондитер, торт")
    glaze, poppy = product("G", "Глазурь"), product("P", "Мак", "Мак")
    first, second = card("Проба пекарня 1", "Пекарня"), card("Проба Колос", "Хлебозавод")
    card("Проба пекарня 3", "пекарня")  # без отгрузок: спящий клиент сегмента
    cake = card("Проба цех", "Кондитерский цех")
    card("Проба прочее", "")
    m1 = staff["m1"]
    order(first, m1, shipped=DAY, items=[(glaze, "900", None, None)])
    order(second, m1, shipped=DAY, items=[(poppy, "300", None, None)])
    order(cake, m1, shipped=DAY, docs="without", items=[(glaze, "600", None, None)])

    chat.login(client, staff["m1"])
    assert client.get(URL, PERIOD).json() == {"error": "forbidden"}
    marketer = make_user(email="mark@example.kz", role=Role.MARKETER)
    chat.login(client, marketer)
    data = client.get(URL, PERIOD).json()
    tiles = {tile["key"]: tile["value"] for tile in data["tiles"]}
    assert tiles == {"clients_total": 5, "segmented_share": "80.0", "buyers": 3,
                     "shipped_sum": "1800.00", "lift": "450.00",
                     "sleeping_potential": "600.00"}  # fmt: skip
    tables = {table["key"]: table["rows"] for table in data["tables"]}
    bakery = tables["market_segments"][0]
    # Пекарни за 1 месяц: 300 и 900; верхняя четверть 750, медиана 600.
    assert (bakery["segment"], bakery["month_avg"], bakery["month_q3"]) == (
        "Пекарни и кофейни", "600.00", "750.00")  # fmt: skip
    assert [(row["segment"], row["group"], row["share"]) for row in tables["market_groups"]] == [
        ("Пекарни и кофейни", "Глазурь", "75.0"), ("Пекарни и кофейни", "Мак", "25.0"),
        ("Кондитерское производство", "Глазурь", "100.0")]  # fmt: skip
    assert [(row["client"], row["gap"]) for row in tables["market_gaps"]] == [
        ("Проба Колос", "450.00")]  # fmt: skip
    only = client.get(URL, {**PERIOD, "docs": "without"}).json()
    tiles = {tile["key"]: tile["value"] for tile in only["tiles"]}
    assert (tiles["buyers"], tiles["shipped_sum"]) == (1, "600.00")
