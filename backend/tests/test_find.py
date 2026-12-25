"""Общий поиск (T62, круг 100): человек знает номер, имя или телефон и ищет во всех разделах.

Экран спрашивает обычные списки разделов. Здесь — чего им не хватало: номер накладной 1С у заказа
и сам поиск у претензий."""

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.catalog.models import Product
from apps.claims import service as claims
from apps.clients.models import Client, Contact
from apps.onec.models import WriteTask
from apps.orders import service as orders
from apps.orders.models import Order

from .conftest import do_login

LIST = "/api/v1/orders/list"
STOCK = "/api/v1/stock/orders"
CLAIMS = "/api/v1/claims"


@pytest.fixture
def staff(make_user):
    roles = {"manager": Role.MANAGER, "other": Role.MANAGER, "head": Role.SALES_HEAD,
             "store": Role.STOREKEEPER, "tech": Role.TECHNOLOGIST}  # fmt: skip
    return {key: make_user(email=f"{key}@example.kz", role=role) for key, role in roles.items()}


@pytest.fixture
def cafe(db):
    return Client.objects.create(name="Пекарня Колос", name_key="пекарня колос")


def login(client, user):
    client.logout()
    do_login(client, email=user.email)


def found(client, path, text, **more):
    answer = client.get(path, {"q": text, **more})
    assert answer.status_code == 200, answer.content
    return [row["id"] for row in answer.json()["items"]]


def paper(order, number, status=WriteTask.Status.DONE, base="main"):
    WriteTask.objects.create(order_id=order.pk, base=base, status=status, onec_number=number,
                             payload={"lines": []})  # fmt: skip


def test_an_order_is_found_by_its_1c_waybill_number(client, staff, cafe):
    first, _ = orders.create(staff["manager"], cafe.pk)
    second, _ = orders.create(staff["manager"], cafe.pk)
    third, _ = orders.create(staff["manager"], cafe.pk)
    paper(first, "00000984770")
    paper(second, "ААЕ-0984771", base="second")
    paper(third, "00000984772", WriteTask.Status.FAILED)  # такой накладной в 1С нет
    paper(third, "", base="second")  # 1С не назвала номер
    login(client, staff["manager"])
    for text, wanted in (
        ("00000984770", [first.pk]),
        ("984770", [first.pk]),
        ("№ 984770", [first.pk]),
        ("накладная № 984770", [first.pk]),
        # Подпись, скопированная с экрана: до «№» стоит «1С» (T62, круг 113).
        ("Накладная 1С №\u00a0984770", [first.pk]),
        ("накладную 984770", [first.pk]),
        ("Накладная 1С №\u00a0ААЕ-0984771", [second.pk]),
        (f"Заказ №\u00a0{third.pk} · Пекарня Колос", [third.pk]),
        (f"заказ {third.pk}", [third.pk]),
        ("аае-0984771", [second.pk]),
        ("984771", [second.pk]),
        ("84770", []),  # конец чужого номера — не номер
        ("9847", []),
        ("984772", []),
        ("№", []),
    ):
        assert found(client, LIST, text) == wanted, text
    # Строка называет накладную, по которой заказ нашли. Без поиска её там нет.
    rows = client.get(LIST, {"q": "984770"}).json()["items"]
    assert [row["waybill"] for row in rows] == ["00000984770"]
    assert {row["waybill"] for row in client.get(LIST).json()["items"]} == {""}
    # Чужой заказ номер накладной не открывает.
    login(client, staff["other"])
    assert found(client, LIST, "984770") == []


def test_the_warehouse_finds_an_order_by_the_waybill_in_hand(client, staff, cafe):
    order, _ = orders.create(staff["manager"], cafe.pk)
    Order.objects.filter(pk=order.pk).update(stage="shipment", paid_at=timezone.now())
    paper(order, "00000984770")
    login(client, staff["store"])
    everything = [
        row["id"]
        for view in ("pick", "packed", "ship")
        for row in client.get(STOCK, {"view": view, "q": "984770"}).json()["items"]
    ]
    assert everything == [order.pk]
    assert client.get(STOCK, {"view": "ship", "q": "984779"}).json()["items"] == []


@pytest.fixture
def world(staff, cafe):
    shop = Client.objects.create(name="Магазин Лютик", name_key="магазин лютик")
    Contact.objects.create(client=cafe, phone="+77000004455", is_primary=True)
    made = {}
    for key, buyer, name in (("cafe", cafe, "Глазурь белая"), ("shop", shop, "Кунжут чёрный")):
        product = Product.objects.create(onec_ref=f"ref-{key}", code=key, name=name,
                                         name_key=name.lower().replace("ё", "е"),
                                         synced_at=timezone.now())  # fmt: skip
        order, _ = orders.create(staff["manager"], buyer.pk)
        made[key] = claims.create(
            staff["manager"],
            {"client_id": buyer.pk, "order_id": order.pk, "product_id": product.pk,
             "batch": "", "problem": "Комки"},
        )  # fmt: skip
    return made


def test_a_claim_is_found_by_number_client_and_product(client, staff, world):
    cafe, shop = world["cafe"].pk, world["shop"].pk
    login(client, staff["head"])
    for text, wanted in (
        (str(cafe), [cafe]),
        (f"Претензия № {shop}", [shop]),
        ("колос пекарня", [cafe]),
        ("чёрный кунжут", [shop]),
        ("8 700 000 44 55", [cafe]),
        ("8 700 000 44 56", []),
        ("нет такого", []),
        ("", [shop, cafe]),
    ):
        assert found(client, CLAIMS, text, view="all") == wanted, text
    answer = client.get(CLAIMS, {"q": "колос", "view": "all", "limit": 1}).json()
    assert (answer["total"], len(answer["items"])) == (1, 1)


def test_search_opens_no_foreign_claim_and_no_phone(client, staff, world):
    login(client, staff["other"])
    assert found(client, CLAIMS, "колос", view="all") == []
    # Технолог телефонов не видит: поиск не подтверждает ему, чей это номер.
    login(client, staff["tech"])
    assert found(client, CLAIMS, "колос", view="all") == [world["cafe"].pk]
    assert found(client, CLAIMS, "8 700 000 44 55", view="all") == []


def test_an_order_is_found_by_the_sum_that_came(client, staff, cafe):
    """«Пришло 423 550»: бухгалтер и продажи находят заказ по сумме и по остатку долга."""
    first, _ = orders.create(staff["manager"], cafe.pk)
    second, _ = orders.create(staff["manager"], cafe.pk)
    Order.objects.filter(pk=first.pk).update(total="423550.00", stage="payment")
    Order.objects.filter(pk=second.pk).update(total="900000", left_sum="1250.50", stage="payment")
    orders.create(staff["manager"], cafe.pk)  # новый заказ без товаров: сумма 0
    login(client, staff["head"])
    for text, wanted in (
        ("423550", [first.pk]),
        ("423 550", [first.pk]),
        ("423\u00a0550\u00a0₸", [first.pk]),
        ("423550,00", [first.pk]),
        ("1 250,5", [second.pk]),
        ("1250.50", [second.pk]),
        ("423551", []),
        ("0", []),
        ("1.250.50", []),
    ):
        assert found(client, LIST, text) == wanted, text
    # Склад сумм не видит: поиск их не подтверждает.
    login(client, staff["store"])
    assert found(client, LIST, "423550") == []


def test_an_order_is_found_by_its_address(client, staff, cafe):
    order, _ = orders.create(staff["manager"], cafe.pk)
    Order.objects.filter(pk=order.pk).update(ship_to="Алматы, ул. Абая 5", ship_way="delivery")
    login(client, staff["manager"])
    assert found(client, LIST, "абая 5") == [order.pk]
    assert found(client, LIST, "абая 6") == []


def test_a_person_of_the_card_is_found_by_name(client, staff, cafe):
    """«Это Айна, директор»: подпись стоит у телефона карточки."""
    Contact.objects.create(client=cafe, phone="+77000004455", name="Айна, директор")
    Contact.objects.create(client=cafe, phone="+77000004456", name="Марат, склад")
    Client.objects.filter(pk=cafe.pk).update(email="zakup@example.test")
    login(client, staff["manager"])
    path = "/api/v1/clients"
    for text, wanted in (
        ("директор айна", [cafe.pk]),
        ("айна", [cafe.pk]),
        ("марат директор", []),  # это 2 разных человека
        ("zakup@example", [cafe.pk]),
        ("zakup", []),
    ):
        assert found(client, path, text) == wanted, text
