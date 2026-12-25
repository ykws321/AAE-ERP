"""Подсказки спроса (S80): пары товаров по продажам 1С и вопросы о товаре из переписки."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.accounts.models import SectionOff
from apps.audit.models import AuditLog
from apps.catalog.models import Product, StockLine, Warehouse
from apps.channels.models import Channel, Dialog, Message
from apps.clients.models import Client
from apps.demand import hints
from apps.demand.models import Ask, Lost, Pair
from apps.ledger.models import Counterparty, Sale, SaleLine
from apps.onec.models import ConnectorToken, SyncRun

from . import test_channels as chat
from .conftest import post_json
from .test_orders import cafe, item, kinds, people, shop  # noqa: F401

API = "/api/v1/demand"


def party(number):
    return Counterparty.objects.create(onec_ref=f"party-{number}", name=f"Клиент {number}")


def sale(buyer, days_ago, *products):
    """Реализация 1С: контрагент, день, товары."""
    number = Sale.objects.count() + 1
    row = Sale.objects.create(onec_ref=f"s-{number}", kind="sale", number=str(number),
                              day=timezone.localdate() - timedelta(days=days_ago),
                              total=1, digest="d", counterparty=buyer)  # fmt: skip
    for line, product in enumerate(products, start=1):
        SaleLine.objects.create(sale=row, line=line, product_ref=product.onec_ref,
                                product=product, quantity=1, revenue=1, vat=0, cost=1)  # fmt: skip
    return row


@pytest.fixture
def goods(db):
    return {name: item(name, f"G-{n}") for n, name in enumerate(["Какао", "Кокос", "Сахар"])}


def run_pairs():
    hints._pairs_job({})
    return {(row.kind, row.product.name, row.other.name): row.clients
            for row in Pair.objects.filter(state="new")}  # fmt: skip


# ---------- Пары ----------


def test_two_clients_moved_to_another_product(goods):
    cocoa, coco = goods["Какао"], goods["Кокос"]
    for number in range(2):
        buyer = party(number)
        sale(buyer, 90, cocoa)
        sale(buyer, 60, cocoa)
        sale(buyer, 30, coco)
    assert run_pairs() == {("swap", "Какао", "Кокос"): 2}


@pytest.mark.parametrize("case", ["one_client", "one_purchase", "came_back", "other_group", "old"])
def test_weak_sign_gives_no_swap(goods, case):
    cocoa, coco = goods["Какао"], goods["Кокос"]
    if case == "other_group":
        Product.objects.filter(pk=coco.pk).update(group_name="Другая")
    shift = hints.PAIR_DAYS if case == "old" else 0
    for number in range(1 if case == "one_client" else 2):
        buyer = party(number)
        sale(buyer, 90 + shift, cocoa)
        if case != "one_purchase":
            sale(buyer, 60 + shift, cocoa)
        sale(buyer, 30, coco)
        if case == "came_back":
            sale(buyer, 10, cocoa)
    assert run_pairs() == {}


def test_products_taken_together_are_companions_not_swaps(goods):
    cocoa, sugar = goods["Какао"], goods["Сахар"]
    for number in range(3):
        sale(party(number), 20, cocoa, sugar)
    assert run_pairs() == {("together", "Какао", "Сахар"): 3, ("together", "Сахар", "Какао"): 3}


def test_rare_neighbour_is_not_a_companion(goods):
    """Сахар есть в каждом шестом документе с какао: меньше 1/5 — не пара. Наоборот — пара."""
    cocoa, sugar = goods["Какао"], goods["Сахар"]
    for number in range(3):
        buyer = party(number)
        sale(buyer, 20, cocoa, sugar)
        for day in range(5):
            sale(buyer, 10 - day, cocoa)
    assert run_pairs() == {("together", "Сахар", "Какао"): 3}


def test_copy_of_a_product_counts_as_the_main_one(goods):
    cocoa, coco = goods["Какао"], goods["Кокос"]
    copy = item("Какао копия", "G-9", duplicate_of=cocoa)
    for number in range(2):
        buyer = party(number)
        sale(buyer, 90, cocoa)
        sale(buyer, 60, copy)
        sale(buyer, 30, coco)
    assert run_pairs() == {("swap", "Какао", "Кокос"): 2}


def moved(goods, clients=2):
    for number in range(clients):
        buyer = party(f"m{number}")
        sale(buyer, 90, goods["Какао"])
        sale(buyer, 60, goods["Какао"])
        sale(buyer, 30, goods["Кокос"])
    run_pairs()
    return Pair.objects.get(kind="swap")


def test_accepted_swap_becomes_a_substitute(client, people, goods):  # noqa: F811
    goods["Какао"].substitutes.add(goods["Сахар"])
    pair = moved(goods)
    chat.login(client, people["head"])
    listed = client.get(f"{API}/pairs").json()
    assert listed["total"] == 1
    assert listed["items"][0]["other"]["name"] == "Кокос"
    assert post_json(client, f"{API}/pairs/{pair.pk}", {"accept": True}).json()["total"] == 0
    # Прежняя замена осталась.
    assert set(goods["Какао"].substitutes.values_list("name", flat=True)) == {"Кокос", "Сахар"}
    log = AuditLog.objects.get(action="demand.pair_decided")
    assert (log.actor_email, log.data["accept"]) == ("head@example.kz", True)
    again = post_json(client, f"{API}/pairs/{pair.pk}", {"accept": False})
    assert (again.status_code, again.json()) == (409, {"error": "pair_decided"})
    assert run_pairs() == {}  # принятую пару система снова не предлагает


def test_pair_answer_keeps_a_substitute_switched_off_in_onec(client, people, goods):  # noqa: F811
    """Принятая пара и «Вернуть» меняют 1 замену: отключённая в 1С остаётся (D-351)."""
    cocoa, sugar = goods["Какао"], goods["Сахар"]
    cocoa.substitutes.add(sugar)
    type(sugar).objects.filter(pk=sugar.pk).update(is_active=False)
    pair = moved(goods)
    chat.login(client, people["head"])
    names = lambda: set(cocoa.substitutes.values_list("name", flat=True))  # noqa: E731
    assert post_json(client, f"{API}/pairs/{pair.pk}", {"accept": True}).status_code == 200
    assert names() == {"Кокос", "Сахар"}
    assert post_json(client, f"{API}/pairs/{pair.pk}/reopen", {}).status_code == 200
    assert names() == {"Сахар"}


def test_rejected_pair_never_returns_and_stale_one_leaves(client, people, goods):  # noqa: F811
    pair = moved(goods)
    chat.login(client, people["head"])
    assert post_json(client, f"{API}/pairs/{pair.pk}", {"accept": False}).status_code == 200
    assert not goods["Какао"].substitutes.exists()
    assert run_pairs() == {}
    pair.refresh_from_db()
    assert pair.state == "rejected"
    # Пара без ответа, которой в продажах больше нет, уходит.
    Pair.objects.filter(pk=pair.pk).update(state="new")
    Sale.objects.all().delete()
    assert run_pairs() == {}
    assert not Pair.objects.exists()


def test_manager_does_not_decide_pairs(client, people, goods):  # noqa: F811
    pair = moved(goods)
    chat.login(client, people["manager"])
    assert client.get(f"{API}/pairs").status_code == 403
    assert post_json(client, f"{API}/pairs/{pair.pk}", {"accept": True}).status_code == 403
    assert not goods["Какао"].substitutes.exists()


def test_order_offers_only_accepted_companions(client, people, shop, goods):  # noqa: F811
    glaze, salt = shop["glaze"], shop["salt"]
    chat.login(client, people["manager"])
    url = f"{API}/companions?ids={glaze.pk}"
    pair = Pair.objects.create(kind="together", product=glaze, other=salt, clients=4)
    Pair.objects.create(kind="swap", product=glaze, other=goods["Сахар"], clients=9,
                        state="accepted")  # fmt: skip
    assert client.get(url).json() == []  # человек ещё не ответил
    Pair.objects.filter(pk=pair.pk).update(state="accepted")
    assert [row["name"] for row in client.get(url).json()] == ["Проба соль"]
    # Товар уже в заказе — не предлагаем.
    assert client.get(f"{url}&ids={salt.pk}").json() == []
    chat.login(client, people["storekeeper"])
    assert client.get(url).status_code == 403


# ---------- Вопросы ----------


@pytest.mark.parametrize(
    ("text", "phrase"),
    [
        ("Здравствуйте! Есть ли у вас кокосовая стружка?", "кокосовая стружка"),
        ("Нужна мука высшего сорта, 20 мешков. Есть в наличии?", "мука высшего сорта"),
        ("Добрый день, ищу миндальную муку", "миндальную муку"),
        ("Есть в наличии?", ""),
        ("Нужен счёт на оплату", ""),
        ("Спасибо, какао получили", ""),
        ("Что у вас есть?", ""),
        ("Нужно срочно запускаться, жду", ""),
        ("Ищу таргетолога с опытом залива внешнего трафика на Kaspi", ""),
    ],
)
def test_phrase_of_the_question(text, phrase):
    assert hints.asked_product(text) == phrase


@pytest.fixture
def talk(people, cafe, goods):  # noqa: F811
    """Диалог менеджера и срез 1С: какао 0 кг, сахара 30 кг."""
    Warehouse.objects.create(onec_ref="w1", name="Основной", docs="with")
    for name, value in (("Какао", "0"), ("Сахар", "30")):
        StockLine.objects.create(product=goods[name], warehouse_ref="w1", quantity=Decimal(value))
    token = ConnectorToken.objects.create(name="pc", token_hash="x" * 64)
    SyncRun.objects.create(run="r1", token=token, finished_at=timezone.now())
    channel = Channel.objects.create(kind="whatsapp", code="wa1", title="Тимур",
                                     owner=people["manager"])  # fmt: skip
    channel.members.create(user=people["manager"])
    return Dialog.objects.create(channel=channel, chat_id="7701@s", phone="+77011112233",
                                 client=cafe)  # fmt: skip


def say(dialog, text, **extra):
    values = {"direction": "in", "origin": "client", "kind": "text", "sent_at": timezone.now(),
              "remote_id": f"r{Message.objects.count()}", "text": text}  # fmt: skip
    return Message.objects.create(dialog=dialog, **{**values, **extra})


def asked():
    hints._asks_job({})
    return [
        (row.name, row.product.name if row.product else "") for row in Ask.objects.order_by("id")
    ]


def test_question_about_a_missing_product_becomes_a_hint(talk):
    say(talk, "Есть ли у вас какао?")
    say(talk, "Есть ли у вас сахар?")  # есть на складе
    say(talk, "Есть ли у вас агар-агар?")  # нет в каталоге
    assert asked() == [("какао", "Какао"), ("агар-агар", "")]
    assert asked() == [("какао", "Какао"), ("агар-агар", "")]  # второй проход не даёт копий


def test_similar_product_is_not_named_as_the_asked_one(talk):
    """«Какао натуральное тёртое» — не «Какао»: совпало 1 слово из 3, товар не называем."""
    say(talk, "Есть ли у вас какао натуральное тёртое?")
    say(talk, "Есть ли у вас сахар тростниковый?")  # похожий есть на складе — молчим
    assert asked() == [("какао натуральное тёртое", "")]


def test_same_question_twice_is_one_hint(talk):
    say(talk, "Есть ли у вас агар-агар?")
    say(talk, "Так есть ли у вас агар-агар?")
    assert asked() == [("агар-агар", "")]


@pytest.mark.parametrize(
    "extra",
    [{"direction": "out"}, {"history": True}, {"deleted": "all"},
     {"sent_at": timezone.now() - timedelta(days=4)}],
    ids=["our_words", "history", "deleted", "old"],
)  # fmt: skip
def test_message_that_is_not_a_fresh_question(talk, extra):
    say(talk, "Есть ли у вас агар-агар?", **extra)
    assert asked() == []


@pytest.mark.parametrize("flag", ["is_personal", "is_staff"])
def test_personal_and_staff_dialogs_stay_out(talk, flag):
    Dialog.objects.filter(pk=talk.pk).update(**{flag: True})
    say(talk, "Есть ли у вас агар-агар?")
    assert asked() == []


def test_voice_question_is_read_from_the_transcript(talk):
    say(talk, "", kind="voice", transcript="Есть ли у вас агар-агар?")
    assert asked() == [("агар-агар", "")]


def test_without_stock_data_a_known_product_gives_no_hint(talk):
    SyncRun.objects.all().delete()
    StockLine.objects.all().delete()
    say(talk, "Есть ли у вас какао?")
    assert asked() == []


def test_manager_logs_the_lost_demand(client, people, talk):  # noqa: F811
    say(talk, "Есть ли у вас какао?")
    say(talk, "Есть ли у вас агар-агар?")
    asked()
    chat.login(client, people["manager"])
    rows = client.get(f"{API}/asks").json()
    assert [row["name"] for row in rows] == ["агар-агар", "какао"]
    assert rows[1]["client"] == "Проба кондитерская"
    assert client.get("/api/v1/today").json()["asks"] == 2
    body = {"log": True, "quantity": "25", "docs": "without"}
    left = post_json(client, f"{API}/asks/{rows[1]['id']}", body).json()
    assert [row["name"] for row in left] == ["агар-агар"]
    lost = Lost.objects.get()
    assert (lost.product.name, lost.reason, lost.quantity) == ("Какао", "no_stock", Decimal("25"))
    assert Ask.objects.get(name="какао").lost_id == lost.pk
    # Товара нет в каталоге: причина — «нет в ассортименте», название словами клиента.
    assert post_json(client, f"{API}/asks/{rows[0]['id']}", body).json() == []
    assert Lost.objects.filter(name="агар-агар", reason="not_in_range", product=None).exists()


def test_not_a_demand_closes_the_hint(client, people, talk):  # noqa: F811
    say(talk, "Есть ли у вас агар-агар?")
    asked()
    row = Ask.objects.get()
    chat.login(client, people["manager"])
    assert post_json(client, f"{API}/asks/{row.pk}", {"log": False}).json() == []
    assert not Lost.objects.exists()
    assert AuditLog.objects.filter(action="demand.ask_dismissed").count() == 1
    assert post_json(client, f"{API}/asks/{row.pk}", {"log": True}).status_code == 404


def test_question_is_seen_only_by_people_of_the_number(client, people, talk):  # noqa: F811
    say(talk, "Есть ли у вас агар-агар?")
    asked()
    row = Ask.objects.get()
    chat.login(client, people["other"])
    assert client.get(f"{API}/asks").json() == []
    assert post_json(client, f"{API}/asks/{row.pk}", {"log": False}).status_code == 404
    row.refresh_from_db()
    assert row.state == "new"
    assert Client.objects.count() == 1


def test_question_is_hidden_without_the_chat_section(client, people, talk):  # noqa: F811
    """Раздел «Сообщения» убран (S97): текст клиента не виден и через «Заказы»."""
    say(talk, "Есть ли у вас агар-агар?")
    asked()
    row = Ask.objects.get()
    SectionOff.objects.create(user=people["manager"], code="chat")
    chat.login(client, people["manager"])
    assert client.get("/api/v1/orders/list").status_code == 200
    assert client.get(f"{API}/asks").json() == []
    assert post_json(client, f"{API}/asks/{row.pk}", {"log": True}).status_code == 404
    assert not Lost.objects.exists()
