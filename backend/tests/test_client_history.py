"""Продажи 1С клиента за всё время в карточке (S06): итоги по годам, страницы, возвраты."""

from datetime import date
from decimal import Decimal

from apps.ledger.models import Counterparty, Sale, SaleLine
from apps.ledger.service import HISTORY_PAGE

from . import test_channels as chat
from .test_orders import cafe, kinds, people, shop  # noqa: F401

URL = "/api/v1/orders/clients/{}/sales"


def sale(party, n, day, total, kind="sale", product=None):
    row = Sale.objects.create(onec_ref=f"00000000-0000-0000-0000-{n:012d}", kind=kind,
                              number=f"{n:05d}", day=day, counterparty=party, total=total,
                              digest="0")  # fmt: skip
    if product is not None:
        SaleLine.objects.create(sale=row, line=1, product_ref="x", product=product,
                                quantity=Decimal("2.000"), revenue=total, vat=0,
                                cost=Decimal("1"))  # fmt: skip
    return row


def test_manager_sees_1c_sales_of_the_client_since_2021_by_year(client, people, cafe, shop):  # noqa: F811
    party = Counterparty.objects.create(onec_ref="p1", name="Проба", client=cafe)
    other = Counterparty.objects.create(onec_ref="p2", name="Чужой")
    sale(party, 1, date(2021, 3, 1), Decimal("1000"), product=shop["glaze"])
    sale(party, 2, date(2026, 5, 2), Decimal("700"))
    sale(party, 3, date(2026, 5, 9), Decimal("200"), kind="return")
    sale(other, 4, date(2026, 5, 9), Decimal("999"))
    chat.login(client, people["manager"])
    answer = client.get(URL.format(cafe.pk))
    assert answer.status_code == 200, answer.content
    data = answer.json()
    assert data["years"] == [{"year": 2026, "sales": 1, "returns": 1, "sum": "500.00"},
                             {"year": 2021, "sales": 1, "returns": 0,
                              "sum": "1000.00"}]  # fmt: skip
    assert [(row["number"], row["total"]) for row in data["rows"]] == [
        ("00003", "-200.00"), ("00002", "700.00"), ("00001", "1000.00")]  # fmt: skip
    assert data["rows"][2]["lines"] == [{"product": shop["glaze"].name, "quantity": "2.000",
                                         "unit": shop["glaze"].unit}]  # fmt: skip
    assert "cost" not in str(data) and data["more"] is False  # маржи на экране менеджера нет


def test_history_comes_in_pages_and_needs_the_orders_section(client, people, cafe):  # noqa: F811
    party = Counterparty.objects.create(onec_ref="p1", name="Проба", client=cafe)
    for n in range(HISTORY_PAGE + 3):
        sale(party, n + 1, date(2025, 1, 1 + n % 28), Decimal("10"))
    chat.login(client, people["marketer"])  # нет раздела «Заказы»
    assert client.get(URL.format(cafe.pk)).status_code == 403
    chat.login(client, people["manager"])
    first = client.get(URL.format(cafe.pk)).json()
    assert (len(first["rows"]), first["count"], first["more"]) == (HISTORY_PAGE, HISTORY_PAGE + 3,
                                                                    True)  # fmt: skip
    rest = client.get(URL.format(cafe.pk), {"offset": HISTORY_PAGE}).json()
    assert (len(rest["rows"]), rest["more"]) == (3, False)
    assert client.get(URL.format(999999)).status_code == 404


def test_storekeeper_does_not_read_sums_of_the_client(client, people, cafe):  # noqa: F811
    """Раздел «Заказы» у склада есть, карточки клиента нет: суммы закрыты и по прямой ссылке."""
    summary = f"/api/v1/orders/clients/{cafe.pk}"
    for role, code in (("storekeeper", 403), ("accountant", 200), ("manager", 200)):
        chat.login(client, people[role])
        answers = [client.get(url) for url in (summary, URL.format(cafe.pk))]
        assert [answer.status_code for answer in answers] == [code, code], role
    chat.login(client, people["storekeeper"])
    assert client.get(summary).json() == {"error": "forbidden"}


def test_history_tells_no_sales_from_no_link_to_1c(client, people, cafe):  # noqa: F811
    """«Продаж нет» и «карточка не связана с покупателем 1С» — разные ответы (T62, круг 76)."""
    chat.login(client, people["manager"])
    empty = client.get(URL.format(cafe.pk)).json()
    assert (empty["count"], empty["linked"]) == (0, False)
    party = Counterparty.objects.create(onec_ref="p1", name="Проба", client=cafe)
    assert client.get(URL.format(cafe.pk)).json()["linked"] is True
    party.delete()
    # Покупателя создала сама CRM: обмен его ещё не принёс, а ссылка в карточке уже есть.
    cafe.onec_ref = "p2"
    cafe.save()
    assert client.get(URL.format(cafe.pk)).json()["linked"] is True
    # Покупателя пометили на удаление, а продажи остались: связь видна по ним.
    cafe.onec_ref = ""
    cafe.save()
    old = Counterparty.objects.create(onec_ref="p3", name="Старый", client=cafe, is_active=False)
    assert client.get(URL.format(cafe.pk)).json()["linked"] is False
    sale(old, 1, date(2026, 5, 2), Decimal("700"))
    assert client.get(URL.format(cafe.pk)).json()["linked"] is True
