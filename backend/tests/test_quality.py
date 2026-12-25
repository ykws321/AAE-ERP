"""Документ о качестве от технолога до клиента (T62, круг 92, D-310): заказ показывает, какие
документы есть и каких нет, менеджер шлёт их клиенту и просит недостающие, технолог отвечает."""

from datetime import timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.catalog import service as catalog
from apps.channels.models import Channel, Dialog, Member, Message
from apps.clients.models import Client
from apps.library import service as library
from apps.library.models import LibraryFile, Wanted
from apps.orders import service as orders
from apps.orders.models import Order
from config.errors import ApiProblem

from . import test_channels as chat
from .conftest import post_json
from .test_orders import (  # noqa: F401
    API,
    cafe,
    change,
    gateway_settings,
    gw,
    kinds,
    make_line,
    new_order,
    people,
    shop,
    terms,
)
from .test_reduce import less, placed, step, view  # noqa: F401

LIB = "/api/v1/library"
PDF = b"%PDF-1.4 "


@pytest.fixture(autouse=True)
def tech(make_user, people):  # noqa: F811
    people["tech"] = make_user(email="tech@example.kz", role=Role.TECHNOLOGIST, first_name="Асель")
    return people["tech"]


def paper(title, *products, data=None, kind="quality", days=None, actor=None):
    """Документ о качестве в базе файлов. days — сколько дней он ещё действует."""
    item = library.upload(name=f"{title}.pdf", data=data or PDF + title.encode(), title=title,
                          kind=kind, actor=actor)  # fmt: skip
    if days is not None:
        LibraryFile.objects.filter(pk=item.pk).update(
            valid_until=timezone.localdate() + timedelta(days=days)
        )
    return library.update(item.pk, {"product_ids": [row.pk for row in products]}, actor=actor)


def give(client, product, data=PDF + b"new", name="Декларация.pdf"):
    return client.post(f"{LIB}/wanted/{product.pk}/file", {"file": SimpleUploadedFile(name, data)})


def none_of(order):
    return {row["name"]: (row["state"], row["note"]) for row in order["quality"]["none"]}


def ask(client, order, *products):
    return step(client, order, "quality/ask", {"product_ids": [row.pk for row in products]})


def test_order_names_papers_and_what_is_missing(client, people, placed, shop):  # noqa: F811
    good = paper("Декларация на глазурь", shop["glaze"], shop["free"], days=40)
    old = paper("Протокол соли", shop["salt"], days=-1)
    paper("Фото соли", shop["salt"], kind="photo")
    gone = paper("Старая декларация", shop["salt"])
    library.set_archived(gone.pk, True, actor=None)
    seen = view(client, placed)["quality"]
    assert [(row["id"], row["expired"], row["products"], row["sent_at"])
            for row in seen["files"]] == [
        (good.pk, False, ["Проба глазурь (13кг)"], None), (old.pk, True, ["Проба соль"], None),
    ]  # fmt: skip
    # Документ с истёкшим сроком клиенту не дают: товар без документа.
    assert [(row["name"], row["state"]) for row in seen["none"]] == [("Проба соль", "")]
    # Пришёл новый протокол: прежний в заказе только мешает.
    fresh = paper("Новый протокол", shop["salt"], days=100)
    seen = view(client, placed)["quality"]
    assert ([row["id"] for row in seen["files"]], seen["none"]) == ([good.pk, fresh.pk], [])
    file = client.get(f"{API}/{placed['id']}/quality-file/{good.pk}")
    assert file.status_code == 200 and b"".join(file.streaming_content).startswith(b"%PDF")
    # Чужой документ по номеру из этого заказа не открыть.
    other = paper("Чужая декларация", shop["spice"])
    assert client.get(f"{API}/{placed['id']}/quality-file/{other.pk}").status_code == 404


def test_goods_without_official_papers_have_none(client, people, placed, shop):  # noqa: F811
    good = paper("Декларация", shop["glaze"])
    Order.objects.filter(pk=placed["id"]).update(docs="without")
    assert view(client, placed)["quality"] is None
    assert ask(client, placed, shop["salt"]).json() == {"error": "bad_stage"}
    assert client.get(f"{API}/{placed['id']}/quality-file/{good.pk}").status_code == 404
    answer = step(client, placed, "quality/send", {"file_ids": [good.pk]})
    assert answer.json() == {"error": "bad_stage"}


def test_store_and_strangers_do_not_touch_papers(client, people, placed, shop):  # noqa: F811
    good = paper("Декларация", shop["glaze"])
    chat.login(client, people["storekeeper"])
    assert view(client, placed)["quality"] is None
    assert client.get(f"{API}/{placed['id']}/quality-file/{good.pk}").status_code == 404
    # Бухгалтерия видит документы, но клиенту их не шлёт и у технолога не просит.
    chat.login(client, people["accountant"])
    assert view(client, placed)["quality"]["files"]
    for path, body in (("ask", {"product_ids": [shop["salt"].pk]}), ("drop", {}), ("seen", {}),
                       ("send", {"file_ids": [good.pk]})):  # fmt: skip
        assert step(client, placed, f"quality/{path}", body).status_code == 403
    chat.login(client, people["other"])
    for path, body in (("ask", {"product_ids": [shop["salt"].pk]}), ("drop", {}), ("seen", {}),
                       ("send", {"file_ids": [good.pk]})):  # fmt: skip
        assert step(client, placed, f"quality/{path}", body).status_code == 404
    assert client.get(f"{API}/{placed['id']}/quality-file/{good.pk}").status_code == 404
    for path in ("wanted", "due"):
        assert client.get(f"{LIB}/{path}").status_code == 403
    refused = post_json(client, f"{LIB}/wanted/{shop['salt'].pk}/refuse", {"note": "нет"})
    assert refused.status_code == 403 and give(client, shop["salt"]).status_code == 403


def test_manager_sends_the_papers_from_the_order(client, people, placed, shop, gw):  # noqa: F811
    make_line(people["manager"])
    first = paper("Декларация на глазурь", shop["glaze"], days=40)
    second = paper("Протокол соли", shop["salt"])
    old = paper("Старый протокол", shop["salt"], days=-1)
    foreign = paper("Чужая декларация", shop["spice"])
    url = "quality/send"
    assert step(client, placed, url, {"file_ids": []}).json() == {"error": "not_found"}
    for ids, code in (([foreign.pk], "not_found"), ([first.pk, old.pk], "file_expired")):
        assert step(client, placed, url, {"file_ids": ids}).json() == {"error": code}
    assert not Message.objects.exists()

    body = {"file_ids": [first.pk, second.pk, first.pk], "caption": "Документы на товар"}
    order = step(client, placed, url, body).json()
    assert order["stage"] == placed["stage"]  # документ о качестве — не счёт: этап тот же
    sent = Message.objects.order_by("id")
    assert [(row.library_file_id, row.text) for row in sent] == [
        (first.pk, "Документы на товар"), (second.pk, ""),
    ]  # fmt: skip
    marks = {row["id"]: bool(row["sent_at"]) for row in order["quality"]["files"]}
    assert marks == {first.pk: True, second.pk: True}
    assert set(LibraryFile.objects.filter(sent=1).values_list("pk", flat=True)) == {
        first.pk, second.pk,
    }  # fmt: skip
    log = AuditLog.objects.get(action="orders.quality_sent")
    assert log.data["count"] == 2 and log.object_id == str(placed["id"])
    # Не ушло — заказ не говорит «отправлен».
    Message.objects.filter(library_file_id=first.pk).update(status="failed")
    marks = {row["id"]: bool(row["sent_at"]) for row in view(client, placed)["quality"]["files"]}
    assert marks[first.pk] is False
    # Документ ушёл другому клиенту — этому его ещё не отправляли.
    Dialog.objects.update(client=Client.objects.create(name="Другое кафе", name_key="другое кафе"))
    marks = {row["id"]: bool(row["sent_at"]) for row in view(client, placed)["quality"]["files"]}
    assert marks == {first.pk: False, second.pk: False}


def test_papers_go_from_the_chosen_number(client, people, placed, shop, gw):  # noqa: F811
    make_line(people["manager"])
    extra = Channel.objects.create(code="wa9", title="Второй", state="working", mode="send",
                                   owner=people["manager"])  # fmt: skip
    Member.objects.create(channel=extra, user=people["manager"])
    Dialog.objects.all().delete()  # с клиентом ещё не писали
    body = {"file_ids": [paper("Декларация", shop["glaze"]).pk]}
    assert step(client, placed, "quality/send", body).json() == {"error": "choose_number"}
    answer = step(client, placed, "quality/send", {**body, "channel_id": extra.pk})
    assert answer.status_code == 200, answer.json()
    assert Message.objects.get().dialog.channel == extra


def test_a_lost_file_sends_nothing(client, people, placed, shop, gw, settings):  # noqa: F811
    make_line(people["manager"])
    first, second = paper("Первый", shop["glaze"]), paper("Второй", shop["salt"])
    library.file_path(second).unlink()
    body = {"file_ids": [first.pk, second.pk]}
    assert step(client, placed, "quality/send", body).json() == {"error": "no_file"}
    assert not Message.objects.exists()


def test_the_ask_reaches_the_technologist(client, people, placed, shop):  # noqa: F811, PLR0915
    assert ask(client, placed, shop["spice"]).json() == {"error": "not_found"}  # не из заказа
    assert ask(client, placed).json() == {"error": "not_found"}
    order = ask(client, placed, shop["glaze"], shop["salt"]).json()
    assert none_of(order) == {"Проба глазурь (13кг)": ("new", ""), "Проба соль": ("new", "")}
    assert order["quality"]["fresh"] is False  # просьба — ещё не ответ
    step(client, placed, "quality/seen")
    ask(client, placed, shop["salt"])  # второе нажатие второй просьбы не даёт
    assert Wanted.objects.count() == 2
    assert AuditLog.objects.filter(action="orders.quality_asked").count() == 1
    assert client.get("/api/v1/today").json()["papers"] == []

    chat.login(client, people["tech"])
    assert client.get(f"{LIB}/due").json() == {"count": 0, "asked": 2, "bare": 0}
    rows = client.get(f"{LIB}/wanted").json()
    assert [(row["product"]["name"], row["code"]) for row in rows] == [
        ("Проба глазурь (13кг)", "P-1"), ("Проба соль", "P-2"),
    ]  # fmt: skip
    assert rows[0]["asks"][0]["order_id"] == placed["id"]
    assert rows[0]["asks"][0]["asked_by"] == "Тимур"
    item = give(client, shop["glaze"]).json()
    assert (item["kind"], [row["id"] for row in item["products"]]) == (
        "quality", [shop["glaze"].pk],
    )  # fmt: skip
    assert client.get(f"{LIB}/due").json()["asked"] == 1
    # Тот же файл отвечает и на второй товар: копии в базе нет.
    again = give(client, shop["salt"]).json()
    assert again["id"] == item["id"] and len(again["products"]) == 2
    assert LibraryFile.objects.count() == 1
    assert client.get(f"{LIB}/due").json()["asked"] == 0 and not client.get(f"{LIB}/wanted").json()

    # Менеджер видит ответ на экране дня, пока не откроет заказ.
    chat.login(client, people["manager"])
    assert client.get("/api/v1/today").json()["papers"] == [
        {"order_id": placed["id"], "client": "Проба кондитерская", "ready": 2, "refused": 0}
    ]
    order = view(client, placed)
    assert order["quality"]["fresh"] is True and order["quality"]["none"] == []
    chat.login(client, people["lead"])  # чужой взгляд дело менеджера не закрывает
    assert client.get("/api/v1/today").json()["papers"] == []
    assert view(client, placed)["quality"]["fresh"] is False
    assert step(client, placed, "quality/seen").json() == {"seen": True}
    chat.login(client, people["manager"])
    assert len(client.get("/api/v1/today").json()["papers"]) == 1
    step(client, placed, "quality/seen")
    assert client.get("/api/v1/today").json()["papers"] == []
    assert view(client, placed)["quality"]["fresh"] is False


def test_the_technologist_refuses_with_a_reason(client, people, placed, shop):  # noqa: F811
    ask(client, placed, shop["salt"])
    chat.login(client, people["tech"])
    url = f"{LIB}/wanted/{shop['salt'].pk}/refuse"
    assert post_json(client, url, {"note": "  "}).json() == {"error": "note_required"}
    assert post_json(client, url, {"note": "я" * 301}).json() == {"error": "too_long"}
    reason = "Поставщик пришлёт в январе"
    assert post_json(client, url, {"note": reason}).json() == {"count": 0, "asked": 0, "bare": 0}
    assert post_json(client, url, {"note": reason}).json() == {"error": "already_answered"}
    log = AuditLog.objects.get(action="library.refused")
    assert (log.data, log.object_id) == ({"reason": reason, "count": 1}, str(shop["salt"].pk))

    chat.login(client, people["manager"])
    [news] = client.get("/api/v1/today").json()["papers"]
    assert (news["ready"], news["refused"]) == (0, 1)
    order = view(client, placed)
    assert none_of(order)["Проба соль"] == ("refused", reason)
    # Январь настал: спросить можно ещё раз.
    order = ask(client, placed, shop["salt"]).json()
    assert none_of(order)["Проба соль"] == ("new", "")
    assert client.get("/api/v1/today").json()["papers"] == []


def test_the_ask_leaves_with_its_reason(client, people, placed, shop):  # noqa: F811
    def asked():
        return set(Wanted.objects.values_list("product__code", flat=True))

    ask(client, placed, shop["glaze"], shop["salt"])
    less(client, placed, 1, "0")  # товар убрали из заказа
    assert asked() == {"P-1"}
    step(client, placed, "quality/drop")  # клиенту больше не нужен
    assert asked() == set()
    assert AuditLog.objects.filter(action="orders.quality_dropped").count() == 1
    step(client, placed, "quality/drop")
    assert AuditLog.objects.filter(action="orders.quality_dropped").count() == 1

    ask(client, placed, shop["glaze"])
    step(client, placed, "draft")
    change(client, placed["id"], {"lines": [{"product_id": shop["salt"].pk, "quantity": "1"}]})
    assert asked() == set()
    ask(client, placed, shop["salt"])
    change(client, placed["id"], {"docs": "without"})  # у такого товара документов нет
    assert asked() == set()
    change(client, placed["id"], {"docs": "with"})
    ask(client, placed, shop["salt"])
    step(client, placed, "cancel", {"reason": "client_refused"})
    assert asked() == set() and view(client, placed)["quality"] is None


def test_one_paper_for_2_orders_is_one_job(client, people, placed, shop):  # noqa: F811
    ask(client, placed, shop["salt"])
    other = Order.objects.create(client_id=placed["client_id"], owner=people["other"],
                                 docs="with", stage="draft", stage_at=timezone.now())  # fmt: skip
    library.ask(other.pk, [shop["salt"].pk], actor=people["other"])
    assert (Wanted.objects.count(), library.wanted_count()) == (2, 1)
    [row] = library.wanted()
    assert {item.order_id for item in row["asks"]} == {placed["id"], other.pk}


def test_a_paper_that_left_can_be_asked_again(client, placed, shop):  # noqa: F811
    ask(client, placed, shop["salt"])
    item = paper("Протокол", shop["salt"])
    assert "Проба соль" not in none_of(view(client, placed))
    library.set_archived(item.pk, True, actor=None)
    assert none_of(view(client, placed))["Проба соль"] == ("", "")


def test_the_service_itself_guards_the_order(people, placed, shop):  # noqa: F811
    with pytest.raises(ApiProblem) as refused:
        orders.ask_quality(people["accountant"], placed["id"], [shop["salt"].pk])
    assert refused.value.code == "forbidden"


def test_dropping_an_ask_keeps_the_answers(client, placed, shop):  # noqa: F811
    ask(client, placed, shop["glaze"], shop["salt"])
    library.refuse(shop["salt"].pk, "Нет у поставщика", actor=None)
    step(client, placed, "quality/drop")
    states = {row["name"]: row["state"] for row in view(client, placed)["quality"]["none"]}
    assert sorted(states.values()) == ["", "refused"]


@pytest.mark.parametrize("way", ["update", "replace", "restore", "kind", "job"])
def test_any_paper_that_appears_closes_the_ask(client, placed, shop, way):  # noqa: F811
    salt = shop["salt"]
    kind = "other" if way == "kind" else "quality"
    item = paper("Протокол", salt, kind=kind, days=-1 if way == "replace" else None)
    if way in ("update", "job"):
        library.update(item.pk, {"product_ids": []}, actor=None)
    if way == "restore":
        library.set_archived(item.pk, True, actor=None)
    assert ask(client, placed, salt).status_code == 200
    assert library.wanted_count() == 1
    if way == "update":
        library.update(item.pk, {"product_ids": [salt.pk]}, actor=None)
    elif way == "replace":
        library.replace(item.pk, name="Новый.pdf", data=PDF + b"fresh", actor=None)
    elif way == "restore":
        library.set_archived(item.pk, False, actor=None)
    elif way == "kind":
        library.update(item.pk, {"kind": "quality"}, actor=None)
    else:  # товар получил документ в обход экрана: 2 кода товара стали 1
        item.products.add(salt)
        library._text_job({})
    assert library.wanted_count() == 0


def test_a_file_that_does_not_help_is_refused(client, people, placed, shop):  # noqa: F811
    ask(client, placed, shop["salt"])
    paper("Фото", shop["glaze"], kind="photo", data=PDF + b"photo")
    paper("Старый протокол", shop["glaze"], data=PDF + b"old", days=-1)
    chat.login(client, people["tech"])
    assert give(client, shop["salt"], PDF + b"photo").json() == {"error": "file_exists"}
    assert give(client, shop["salt"], PDF + b"old").json() == {"error": "file_expired"}
    assert client.post(f"{LIB}/wanted/999999/file",
                       {"file": SimpleUploadedFile("a.pdf", PDF)}).status_code == 404  # fmt: skip
    assert library.wanted_count() == 1


def test_products_without_a_paper_are_counted_and_found(client, people, shop):  # noqa: F811
    paper("Короткий", shop["glaze"], days=5)
    long = paper("Самый долгий", shop["glaze"], days=50)
    paper("Истёк", shop["salt"], days=-2)
    chat.login(client, people["manager"])
    page = client.get("/api/v1/products").json()
    found = {row["code"]: row["quality"] for row in page["items"]}
    assert found["P-1"]["id"] == long.pk and found["P-1"]["expired"] is False
    assert found["P-2"]["expired"] is True and found["P-3"] is None
    lacking = client.get("/api/v1/products", {"lack": "no_quality"}).json()
    codes = {row["code"] for row in lacking["items"]}
    assert "P-1" not in codes and {"P-2", "P-3"} <= codes
    assert catalog.quality()["no_quality"] == lacking["total"]
    # У закупщика раздела «Документы» нет: ссылка вела бы в отказ.
    chat.login(client, people["purchaser"])
    rows = client.get("/api/v1/products").json()["items"]
    assert all(row["quality"] is None for row in rows)
