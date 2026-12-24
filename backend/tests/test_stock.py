"""Раздел «Склад»: сборка, «товара нет», отгрузка (вкладка «Роли и экраны»: «Сборка и отгрузка»)."""

from datetime import timedelta

from django.utils import timezone

from apps.audit.models import AuditLog
from apps.orders.models import Order

from . import test_channels as chat
from .conftest import post_json
from .test_orders import API, cafe, change, confirmed, kinds, new_order, people, shop  # noqa: F401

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
    assert page["counts"] == {"pick": 1, "packed": 0, "ship": 0, "apart": 0, "done": 0}
    rows = client.get(f"{API}/attention").json()
    assert [(row["id"], row["reasons"]) for row in rows] == [(number, ["pack"])]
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
    assert [(row["id"], row["reasons"], row["missing"]) for row in rows] == [
        (number, ["missing"], 1)
    ]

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
    # Заказ стоит в 1 очереди: в «Отгрузить», с меткой «Соберите заказ», пока он не собран.
    page = client.get(f"{STOCK}/orders", {"view": "ship"}).json()
    assert [(row["id"], row["reasons"]) for row in page["items"]] == [(number, ["pack"])]
    assert page["counts"] == {"pick": 0, "packed": 0, "ship": 1, "apart": 0, "done": 0}
    assert (ids(client, "pick"), ids(client, "packed")) == ([], [])
    post_json(client, f"{API}/{number}/packed")
    page = client.get(f"{STOCK}/orders", {"view": "ship"}).json()
    assert [(row["packed"], row["reasons"]) for row in page["items"]] == [(True, [])]
    assert page["counts"] == {"pick": 0, "packed": 0, "ship": 1, "apart": 0, "done": 0}
    post_json(client, f"{API}/{number}/packed", {"packed": False})
    ready = client.get(f"{API}/{number}").json()["actions"]
    assert ready == ["pack", "missing", "ship", "picking"]
    # «Ждут вас» зовёт к тем же делам, что и очередь склада: собрать и отгрузить.
    waits = client.get(f"{API}/attention").json()
    assert [row["reasons"] for row in waits] == [["pack", "ship"]]
    body = {"line_id": line, "missing": True}
    short = post_json(client, f"{API}/{number}/missing", body).json()
    assert short["actions"] == ["missing", "picking"]  # кнопки, которая даст отказ, нет
    page = client.get(f"{STOCK}/orders", {"view": "ship"}).json()  # собрать нельзя: метки нет
    assert [(row["missing"], row["reasons"]) for row in page["items"]] == [(1, [])]
    assert client.get(f"{API}/attention").json() == []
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


def test_missing_mark_gives_purchasing_a_task(client, people, kinds, shop, cafe):  # noqa: F811
    from apps.ledger.models import Purchase, PurchaseLine
    from apps.today import service as today

    order = confirmed(client, people, kinds, shop, cafe)
    number = order["id"]
    line = order["lines_items"][0]["id"]
    product = order["lines_items"][0]["product_id"]
    buyer = people["purchaser"]
    assert client.get(f"{API}/purchases").status_code == 403  # менеджер закуп не ведёт
    chat.login(client, people["storekeeper"])
    post_json(client, f"{API}/{number}/missing", {"line_id": line, "missing": True, "note": "Нет"})
    ordered = f"{API}/{number}/purchase-ordered"
    assert post_json(client, ordered, {"line_id": line}).status_code == 403
    # Бухгалтер закуп не ведёт: он оприходует товар в 1С (D-147).
    chat.login(client, people["accountant"])
    assert client.get(f"{API}/purchases").status_code == 403
    assert "purchases" not in today.day(people["accountant"])

    # Отметка «Товара нет» — задача закупа: товар, количество, заказ, клиент.
    chat.login(client, buyer)
    tasks = client.get(f"{API}/purchases").json()
    assert [(row["order_id"], row["line_id"], row["missing_note"]) for row in tasks] == [
        (number, line, "Нет")
    ]
    assert (tasks[0]["client"], tasks[0]["ordered_at"]) == (cafe.name, None)
    assert today.day(buyer)["purchases"] == today.day(people["head"])["purchases"] == 1
    body = {"line_id": line, "note": "  Заказали  у поставщика "}
    done = post_json(client, ordered, body).json()["lines_items"][0]
    assert done["purchase_ordered_at"] and done["purchase_note"] == "Заказали у поставщика"
    assert done["purchase_received"] is None
    assert post_json(client, ordered, body).json() == {"error": "purchase_closed"}
    # Заказан, но в 1С ещё не пришёл: задача видна со статусом «заказан».
    tasks = client.get(f"{API}/purchases").json()
    assert tasks[0]["ordered_by"] and tasks[0]["note"] == "Заказали у поставщика"
    assert AuditLog.objects.filter(action="orders.purchase_ordered").count() == 1

    # Поступление 1С раньше отметки «Заказали» задачу не закрывает.
    yesterday = timezone.localdate() - timedelta(days=1)
    old = Purchase.objects.create(onec_ref="p-0", number="0099", day=yesterday, digest="x")
    PurchaseLine.objects.create(purchase=old, line=1, product_ref="r", product_id=product,
                                quantity=1, price=1, amount=1)  # fmt: skip
    assert len(client.get(f"{API}/purchases").json()) == 1
    # Бухгалтер оприходовал товар в 1С: поступление закрывает задачу само.
    fresh = Purchase.objects.create(onec_ref="p-1", number="0100", day=timezone.localdate(),
                                    digest="x")  # fmt: skip
    PurchaseLine.objects.create(purchase=fresh, line=1, product_ref="r", product_id=product,
                                quantity=5, price=1, amount=5)  # fmt: skip
    assert client.get(f"{API}/purchases").json() == []
    assert today.day(buyer)["purchases"] == 0

    # Менеджер видит в строке заказа: заказан и пришёл в 1С.
    chat.login(client, people["manager"])
    seen = client.get(f"{API}/{number}").json()["lines_items"][0]
    assert seen["purchase_ordered_by"] and seen["purchase_note"] == "Заказали у поставщика"
    assert seen["purchase_received"] == {"day": str(timezone.localdate()), "number": "0100"}

    # Товар нашёлся: задачи нет. Новая отметка — новая задача без старого «Заказали».
    chat.login(client, people["storekeeper"])
    post_json(client, f"{API}/{number}/missing", {"line_id": line, "missing": False})
    chat.login(client, buyer)
    assert post_json(client, ordered, body).json() == {"error": "not_found"}
    chat.login(client, people["storekeeper"])
    again = post_json(client, f"{API}/{number}/missing", {"line_id": line, "missing": True}).json()
    assert again["lines_items"][0]["purchase_ordered_at"] is None
    chat.login(client, buyer)
    assert [row["line_id"] for row in client.get(f"{API}/purchases").json()] == [line]


def test_purchaser_changes_the_date_or_takes_the_mark_back(client, people, kinds, shop, cafe):  # noqa: F811
    """Поставщик перенёс срок, а заметку «придёт 28.12» было не исправить (T62, круг 74)."""
    order = confirmed(client, people, kinds, shop, cafe)
    number, line = order["id"], order["lines_items"][0]["id"]
    change_url = f"{API}/{number}/purchase-change"
    chat.login(client, people["storekeeper"])
    post_json(client, f"{API}/{number}/missing", {"line_id": line})
    chat.login(client, people["purchaser"])
    early = post_json(client, change_url, {"line_id": line, "note": "5 января"})
    assert (early.status_code, early.json()) == (404, {"error": "not_found"})  # ещё не заказан
    post_json(client, f"{API}/{number}/purchase-ordered", {"line_id": line, "note": "28 декабря"})
    ordered_at = client.get(f"{API}/purchases").json()[0]["ordered_at"]
    for _ in range(2):  # повтор без изменения журнал не пишет
        done = post_json(client, change_url, {"line_id": line, "note": " 5  января "}).json()
        assert done["lines_items"][0]["purchase_note"] == "5 января"
    assert done["lines_items"][0]["purchase_ordered_at"] == ordered_at
    assert AuditLog.objects.filter(action="orders.purchase_note").count() == 1
    # Ошибся строкой: отметка снята, задача снова ждёт заказа.
    back = {"line_id": line, "note": "не важно", "ordered": False}
    row = post_json(client, change_url, back).json()["lines_items"][0]
    assert (row["purchase_ordered_at"], row["purchase_ordered_by"], row["purchase_note"]) == (
        None, "", "",
    )  # fmt: skip
    assert client.get(f"{API}/purchases").json()[0]["ordered_at"] is None
    assert AuditLog.objects.get(action="orders.purchase_undone").actor == people["purchaser"]
    # Отметка без заметки снимается так же.
    post_json(client, f"{API}/{number}/purchase-ordered", {"line_id": line, "note": ""})
    row = post_json(client, change_url, {"line_id": line, "ordered": False}).json()
    assert row["lines_items"][0]["purchase_ordered_at"] is None
    chat.login(client, people["manager"])
    assert post_json(client, change_url, {"line_id": line}).status_code == 403


def test_order_says_what_happens_with_the_missing_goods(client, people, kinds, shop, cafe):  # noqa: F811
    """Товар пришёл в 1С, а заказ писал «Товара нет на складе» (T62, круг 74)."""
    from apps.ledger.models import Purchase, PurchaseLine
    from apps.orders.models import Line

    order = confirmed(client, people, kinds, shop, cafe)
    number, line = order["id"], Line.objects.get(order_id=order["id"])

    def supply():
        """Состояние во всех списках: ждут вас, все заказы, карточка клиента, склад, окно."""
        chat.login(client, people["manager"])
        rows = [row for row in client.get(f"{API}/attention").json() if row["id"] == number]
        rows += client.get(f"{API}/list").json()["items"]
        rows += client.get(f"{API}/clients/{cafe.pk}").json()["orders"]
        chat.login(client, people["storekeeper"])
        rows += client.get(f"{STOCK}/orders", {"view": "pick"}).json()["items"]
        states = {row["supply"] for row in rows if row["id"] == number}
        assert len(states) == 1 and len(rows) >= 3
        return states.pop()

    assert supply() == ""
    Line.objects.filter(pk=line.pk).update(missing=True, missing_at=timezone.now())
    assert supply() == "wait"
    Line.objects.filter(pk=line.pk).update(purchase_ordered_at=timezone.now())
    assert supply() == "ordered"
    fresh = Purchase.objects.create(onec_ref="p-9", number="0900", day=timezone.localdate(),
                                    digest="x")  # fmt: skip
    PurchaseLine.objects.create(purchase=fresh, line=1, product_ref="r", product=line.product,
                                quantity=5, price=1, amount=5)  # fmt: skip
    assert supply() == "came"
    # Вторая строка есть на складе: ждать нечего.
    line.pk, line.position, line.product = None, 2, shop["salt"]
    line.missing, line.purchase_ordered_at = False, None
    line.save()
    assert supply() == "came"
    # Её тоже не хватило, и её ещё не заказали: заказ собирать рано.
    line.missing, line.missing_at = True, timezone.now()
    line.save()
    assert supply() == "wait"


def test_each_missing_line_waits_for_its_own_receipt(client, people, kinds, shop, cafe):  # noqa: F811
    """2 строки 1 товара, «Заказали» в разные дни: поступление между днями закрывает 1 строку."""
    from apps.ledger.models import Purchase, PurchaseLine
    from apps.orders import service as orders
    from apps.orders.models import Line

    first = confirmed(client, people, kinds, shop, cafe)
    second = new_order(client, cafe)
    change(client, second["id"], {"lines": [{"product_id": shop["glaze"].pk, "packs": "1"}]})
    assert post_json(client, f"{API}/{second['id']}/submit").json()["stage"] == "reserve"
    today = timezone.localdate()
    now = timezone.now()
    Line.objects.update(missing=True, missing_at=now)
    early = Line.objects.get(order_id=first["id"])
    late = Line.objects.get(order_id=second["id"])
    Line.objects.filter(pk=early.pk).update(purchase_ordered_at=now - timedelta(days=3))
    Line.objects.filter(pk=late.pk).update(purchase_ordered_at=now)
    between = Purchase.objects.create(onec_ref="p-2", number="0200", day=today - timedelta(days=2),
                                      digest="x")  # fmt: skip
    PurchaseLine.objects.create(purchase=between, line=1, product_ref="r", product=shop["glaze"],
                                quantity=5, price=1, amount=5)  # fmt: skip
    assert [line.pk for line in orders._purchase_lines()] == [late.pk]
    after = Purchase.objects.create(onec_ref="p-3", number="0201", day=today, digest="x")
    PurchaseLine.objects.create(purchase=after, line=1, product_ref="r", product=shop["glaze"],
                                quantity=5, price=1, amount=5)  # fmt: skip
    assert orders._purchase_lines() == []
    found = orders._receipts(Line.objects.filter(pk__in=[early.pk, late.pk]))
    assert (found[early.pk]["number"], found[late.pk]["number"]) == ("0200", "0201")
