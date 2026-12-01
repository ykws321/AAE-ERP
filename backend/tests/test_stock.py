"""Раздел «Склад»: сборка, «товара нет», отгрузка (вкладка «Роли и экраны»: «Сборка и отгрузка»)."""

from apps.audit.models import AuditLog
from apps.orders.models import Order

from . import test_channels as chat
from .conftest import post_json
from .test_orders import API, cafe, confirmed, kinds, people, shop  # noqa: F401

STOCK = "/api/v1/stock"


def ids(client, view):
    answer = client.get(f"{STOCK}/orders", {"view": view})
    assert answer.status_code == 200, answer.json()
    return [row["id"] for row in answer.json()["items"]]


# Заготовки берутся из test_orders: имена аргументов совпадают с импортом.
def test_storekeeper_packs_marks_missing_and_ships(client, people, kinds, shop, cafe):  # noqa: F811
    order = confirmed(client, people, kinds, shop, cafe)
    number = order["id"]
    line = order["lines_items"][0]["id"]
    assert client.get(f"{STOCK}/orders", {"view": "pick"}).status_code == 403  # менеджер без склада
    assert post_json(client, f"{API}/{number}/packed").status_code == 403

    chat.login(client, people["storekeeper"])
    page = client.get(f"{STOCK}/orders", {"view": "pick"}).json()
    assert [row["id"] for row in page["items"]] == [number]
    assert page["items"][0]["total"] is None  # склад не видит цены
    assert page["counts"] == {"pick": 1, "packed": 0, "ship": 0, "done": 0}
    rows = client.get(f"{API}/attention").json()
    assert [(row["id"], row["reason"]) for row in rows] == [(number, "pack")]
    seen = client.get(f"{API}/{number}").json()
    assert seen["actions"] == ["pack", "missing", "picking"]

    # Товара нет: строка отмечена, собрать заказ нельзя, менеджер видит повод.
    body = {"line_id": line, "missing": True, "note": "  Нет  на полке "}
    missing = post_json(client, f"{API}/{number}/missing", body).json()
    item = missing["lines_items"][0]
    assert (item["missing"], item["missing_note"]) == (True, "Нет на полке")
    assert missing["actions"] == ["missing", "picking"]
    assert post_json(client, f"{API}/{number}/packed").json() == {"error": "missing_lines"}
    assert ids(client, "pick") == [number]
    other = post_json(client, f"{API}/{number}/missing", {"line_id": 999999, "missing": True})
    assert other.json() == {"error": "not_found"}
    chat.login(client, people["manager"])
    rows = client.get(f"{API}/attention").json()
    assert [(row["id"], row["reason"], row["missing"]) for row in rows] == [(number, "missing", 1)]

    chat.login(client, people["storekeeper"])
    found = post_json(client, f"{API}/{number}/missing", {"line_id": line, "missing": False}).json()
    assert found["lines_items"][0]["missing"] is False
    packed = post_json(client, f"{API}/{number}/packed").json()
    assert packed["packed_by"] == "store@example.kz" and packed["actions"][0] == "unpack"
    assert post_json(client, f"{API}/{number}/packed").json() == {"error": "already_packed"}
    assert (ids(client, "pick"), ids(client, "packed")) == ([], [number])
    assert client.get(f"{API}/attention").json() == []  # собран: до отгрузки ничего не ждёт
    # Ошибся: «не собран» возвращает заказ в сборку.
    back = post_json(client, f"{API}/{number}/packed", {"packed": False}).json()
    assert back["packed_at"] is None and ids(client, "pick") == [number]
    actions = list(AuditLog.objects.filter(action__startswith="orders.line_").values_list(
        "action", flat=True).order_by("id"))  # fmt: skip
    assert actions == ["orders.line_missing", "orders.line_found"]
    assert AuditLog.objects.filter(action="orders.packed").count() == 1
    assert AuditLog.objects.filter(action="orders.unpacked").count() == 1
    # Пропажа нашлась после сборки: «товара нет» снимает отметку «собран».
    post_json(client, f"{API}/{number}/packed")
    again = post_json(client, f"{API}/{number}/missing", {"line_id": line, "missing": True}).json()
    assert again["packed_at"] is None and ids(client, "packed") == []
    post_json(client, f"{API}/{number}/missing", {"line_id": line, "missing": False})

    # Отгрузка: строка без товара её не пускает. Отгрузка ставит отметку сборки.
    Order.objects.filter(pk=number).update(stage="shipment")
    assert ids(client, "ship") == [number]
    post_json(client, f"{API}/{number}/missing", {"line_id": line, "missing": True})
    assert post_json(client, f"{API}/{number}/shipped").json() == {"error": "missing_lines"}
    post_json(client, f"{API}/{number}/missing", {"line_id": line, "missing": False})
    shipped = post_json(client, f"{API}/{number}/shipped").json()
    assert shipped["packed_by"] == "store@example.kz" and shipped["shipped_at"]
    assert ids(client, "done") == [number] and ids(client, "ship") == []
    row = client.get(f"{STOCK}/orders", {"view": "done"}).json()["items"][0]
    assert (row["packed"], row["shipped"]) == (True, True)
    assert client.get(f"{STOCK}/orders", {"view": "x"}).json() == {"error": "bad_view"}
    # Поиск по номеру: цифры полной ширины находят заказ; «²» и 20 цифр не дают ошибку 500.
    wide = "".join(chr(0xFF10 + int(sign)) for sign in str(number))
    done = client.get(f"{STOCK}/orders", {"view": "done", "q": wide}).json()
    assert [row["id"] for row in done["items"]] == [number]
    for text in ("²", "9" * 20):
        assert client.get(f"{STOCK}/orders", {"view": "done", "q": text}).status_code == 200
