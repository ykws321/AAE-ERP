"""Список клиентов показывает то, что CRM уже знает (T62): последнюю переписку и менеджера."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.accounts.models import Role, RoleGrant
from apps.channels.models import Channel, Dialog, Message
from apps.clients import dedup
from apps.clients.models import Client, ClientPair
from apps.deals.models import Deal
from apps.orders.models import Order

from .conftest import do_login, post_json

URL = "/api/v1/clients"
ALMATY = ZoneInfo("Asia/Almaty")


@pytest.fixture
def line(db):
    return Channel.objects.create(title="Продажи")


def talk(line, client, day: int, *, incoming=True, status="received", hour=12, **dialog):
    """Сообщение клиента или компании 1 числа декабря 2026 года."""
    chat, _ = Dialog.objects.get_or_create(
        channel=line, chat_id=f"{client.pk}{sorted(dialog)}@s.whatsapp.net",
        defaults={"client": client, **dialog},
    )  # fmt: skip
    moment = datetime(2026, 12, day, hour, 30, tzinfo=ALMATY)
    return Message.objects.create(
        dialog=chat, remote_id=f"{chat.pk}-{day}-{hour}-{status}", sent_at=moment, status=status,
        direction="in" if incoming else "out", origin="client" if incoming else "system",
    )  # fmt: skip


def rows(client, **params) -> dict:
    return {row["name"]: row for row in client.get(URL, params).json()["items"]}


def test_last_contact_is_the_last_talk_or_the_date_from_the_file(client, make_user, line):
    make_user(role=Role.SALES_HEAD)
    do_login(client)
    cafe = Client.objects.create(name="Кафе", last_contact_on=date(2026, 11, 1))
    shop = Client.objects.create(name="Магазин", last_contact_on=date(2026, 12, 20))
    Client.objects.create(name="Пекарня")
    # Вечер 9 декабря в Алматы — ещё 9 декабря, а не день по UTC.
    talk(line, cafe, 9, incoming=False, status="read", hour=1)
    talk(line, shop, 5)
    # Не ушло, личное и служебное — не контакт.
    talk(line, cafe, 14, incoming=False, status="failed")
    talk(line, cafe, 15, incoming=False, status="queued")
    talk(line, cafe, 16, is_personal=True)
    talk(line, cafe, 17, is_staff=True)
    found = rows(client)
    assert {name: row["last_contact_on"] for name, row in found.items()} == {
        "Кафе": "2026-12-09",
        "Магазин": "2026-12-20",
        "Пекарня": None,
    }
    assert client.get(f"{URL}/{cafe.pk}").json()["last_contact_on"] == "2026-12-09"
    # Дата из файла в базе не меняется.
    cafe.refresh_from_db()
    assert cafe.last_contact_on == date(2026, 11, 1)


def test_manager_comes_from_the_last_order_then_from_the_deal(client, make_user):
    head = make_user(role=Role.SALES_HEAD)
    dana = make_user(email="dana@example.test", role=Role.MANAGER, first_name="Дана")
    timur = make_user(email="timur@example.test", role=Role.MANAGER, first_name="Тимур")
    cafe, shop, plant, bakery = (
        Client.objects.create(name=name, manager_name=manager)
        for name, manager in (("Кафе", ""), ("Магазин", ""), ("Завод", "Зульфира"), ("Пекарня", ""))
    )
    for card in (cafe, shop, plant):
        Deal.objects.create(
            client=card, owner=timur, funnel="new_client", stage="new", stage_at=timezone.now()
        )
    Order.objects.create(client=cafe, owner=dana, stage_at=timezone.now())
    do_login(client, email=head.email)
    assert {
        name: (row["manager_name"], row["owner_name"]) for name, row in rows(client).items()
    } == {
        "Кафе": ("", "Дана"),
        "Магазин": ("", "Тимур"),
        "Завод": ("Зульфира", ""),
        "Пекарня": ("", ""),
    }
    # Менеджер видит себя, а не то, кто ведёт чужого клиента.
    client.logout()
    do_login(client, email=dana.email)
    assert {name: row["owner_name"] for name, row in rows(client).items()} == {
        "Кафе": "Дана",
        "Магазин": "",
        "Завод": "",
        "Пекарня": "",
    }
    assert client.get(f"{URL}/{shop.pk}").json()["owner_name"] == ""


def test_the_list_asks_the_base_once_per_page(client, make_user, line, django_assert_num_queries):

    make_user(role=Role.SALES_HEAD)
    do_login(client)
    owner = make_user(email="dana@example.test", role=Role.MANAGER, first_name="Дана")

    def add(count):
        for index in range(count):
            card = Client.objects.create(name=f"Клиент {Client.objects.count()}-{index}")
            Order.objects.create(client=card, owner=owner, stage_at=timezone.now())
            talk(line, card, 3)

    add(2)
    client.get(URL)
    with CaptureQueriesContext(
        connection,
    ) as small:
        assert len(rows(client)) == 2
    add(10)
    with django_assert_num_queries(len(small)):
        assert len(rows(client)) == 12


def test_a_manager_does_not_merge_a_client_of_another_manager(client, make_user):
    """Карточки созданы в CRM, поле «Менеджер» пустое: чужого клиента видно по сделке и заказу."""
    dana = make_user(email="dana@example.test", role=Role.MANAGER, first_name="Дана")
    timur = make_user(email="timur@example.test", role=Role.MANAGER, first_name="Тимур")
    now = timezone.now()

    def pair(low, high):
        cards = []
        for owner in (low, high):
            card = Client.objects.create(name=f"Кафе {Client.objects.count()}")
            if owner:
                Order.objects.create(client=card, owner=owner, stage_at=now)
            cards.append(card)
        return ClientPair.objects.create(low=cards[0], high=cards[1], score=0.9, reasons=["name"])

    alien, own, free = pair(dana, timur), pair(dana, dana), pair(dana, None)
    do_login(client, email=dana.email)
    found = {row["id"]: row["needs_head"] for row in client.get(f"{URL}/pairs").json()["items"]}
    assert found == {alien.pk: True, own.pk: False, free.pk: False}
    for body in ({"verdict": "same", "keep": alien.low_id}, {"verdict": "different"}):
        refused = post_json(client, f"{URL}/pairs/{alien.pk}", body)
        assert (refused.status_code, refused.json()) == (403, {"error": "needs_head"})
    # Запись в карточке запрет не снимает: менеджер правит её сам.
    Client.objects.filter(pk__in=[alien.low_id, alien.high_id]).update(manager_name="Дана")
    refused = post_json(client, f"{URL}/pairs/{alien.pk}", {"verdict": "different"})
    assert refused.json() == {"error": "needs_head"}
    # Новый заказ менеджера на чужого клиента — тоже.
    Order.objects.create(client=alien.high, owner=dana, stage_at=timezone.now())
    refused = post_json(client, f"{URL}/pairs/{alien.pk}", {"verdict": "different"})
    assert refused.json() == {"error": "needs_head"}
    for item in (own, free):
        body = {"verdict": "same", "keep": item.low_id}
        assert post_json(client, f"{URL}/pairs/{item.pk}", body).json() == {"ok": True}


def test_the_field_and_the_person_are_1_manager(make_user):
    """В файле «Тимур», в CRM «Тимур Ахметов»: 1 сотрудник по заказам — вопрос не к РОП."""
    timur = make_user(email="t@example.test", role=Role.MANAGER, first_name="Тимур", last_name="А")
    dana = make_user(email="d@example.test", role=Role.MANAGER, first_name="Дана")

    def card(name="", owner=None):
        made = Client.objects.create(name="Кафе", manager_name=name)
        if owner:
            Order.objects.create(client=made, owner=owner, stage_at=timezone.now())
        return made

    def asks(low, high):
        return dedup.needs_head(ClientPair(low=low, high=high))

    assert asks(card("Тимур", timur), card(owner=timur)) is False
    assert asks(card("Тимур", timur), card(owner=dana)) is True
    assert asks(card("Дана"), card(owner=dana)) is False
    assert asks(card("Тимур"), card(owner=dana)) is True
    assert asks(card("Тимур", dana), card("Зульфира", dana)) is True
    # Менеджер вписал в свою карточку имя чужого менеджера: сотрудник заказа важнее.
    assert asks(card("Зульфира"), card("Зульфира", timur)) is True
    # Менеджер завёл заказ на чужого клиента: запись «Зульфира» в карточке остаётся.
    assert asks(card("Зульфира", timur), card(owner=timur)) is True
    assert asks(card("Зульфира"), card()) is False
    # Имя то же, фамилия другая: это другой человек.
    assert asks(card("Тимур Иванов"), card(owner=timur)) is True
    # В поле имя короче, чем в CRM, а заказов нет: это тоже 1 человек.
    assert asks(card("Тимур"), card("Тимур А")) is False
    # 2 сотрудника с 1 именем: чья запись «Дана», система не знает.
    assert asks(card("Дана"), card("Дана", dana)) is False
    make_user(email="d2@example.test", role=Role.MANAGER, first_name="Дана", last_name="Иванова")
    assert asks(card("Дана"), card(owner=dana)) is True
    assert asks(card("Дана"), card("Дана")) is False
    # Заказов ещё нет, менеджера видно только по сделке.
    first, second = card(), card()
    for made, owner in ((first, dana), (second, timur)):
        Deal.objects.create(
            client=made, owner=owner, funnel="new_client", stage="new", stage_at=timezone.now()
        )
    assert asks(first, second) is True
    assert asks(card(), card(owner=dana)) is False


def lead_who_sets_managers(make_user):
    """РОП дал руководителю группы право менять менеджера, а слияние оставил себе (T63)."""
    RoleGrant.objects.create(
        role=Role.TEAM_LEAD, kind=RoleGrant.Kind.ACTION, code="clients.manager", allowed=True
    )
    return make_user(email="dana@example.test", role=Role.TEAM_LEAD, first_name="Дана")


def test_a_manager_does_not_erase_the_previous_manager(client, make_user):
    """Право менять менеджера дали руководителю группы: он вписал себя вместо коллеги, и пара
    остаётся у РОП. Правка РОП — его решение."""
    dana = lead_who_sets_managers(make_user)
    head = make_user(email="head@example.test", role=Role.SALES_HEAD, first_name="Рустам")
    own = Client.objects.create(name="Кафе")
    Order.objects.create(client=own, owner=dana, stage_at=timezone.now())

    def asks(actor, before, after):
        card = Client.objects.create(name="Завод", manager_name=before)
        do_login(client, email=actor.email)
        body = {"manager_name": after}
        assert post_json(client, f"{URL}/{card.pk}", body).status_code == 200
        card.refresh_from_db()
        assert card.manager_name == after
        return dedup.needs_head(ClientPair(low=own, high=card))

    assert asks(dana, "Зульфира", "Дана") is True
    assert asks(dana, "Зульфира", "") is True
    # Пустое поле менеджер заполняет сам: прежнего менеджера нет.
    assert asks(dana, "", "Дана") is False
    assert asks(head, "Зульфира", "Дана") is False


def test_a_merge_keeps_the_mark_of_a_replaced_manager(client, make_user):
    """Убрать менеджера, слить с пустой карточкой, слить со своей: 3 шага не обходят РОП."""
    dana = lead_who_sets_managers(make_user)
    alien = Client.objects.create(name="Завод", manager_name="Зульфира")
    names = ("Пусто", "Склад", "Кафе", "Кафе 2", "Кафе 3")
    blank, last, own, twin, third = (Client.objects.create(name=name) for name in names)
    Order.objects.create(client=own, owner=dana, stage_at=timezone.now())
    do_login(client, email=dana.email)
    assert post_json(client, f"{URL}/{alien.pk}", {"manager_name": ""}).status_code == 200

    def answer(keep, other):
        low, high = sorted([keep, other], key=lambda card: card.pk)
        pair = ClientPair.objects.create(low=low, high=high, score=0.8, reasons=["name"])
        body = {"verdict": "same", "keep": keep.pk}
        return post_json(client, f"{URL}/pairs/{pair.pk}", body)

    # Обычное слияние отметки не ставит: свои карточки менеджер сливает одну за другой.
    assert answer(own, twin).status_code == 200
    assert answer(own, third).status_code == 200
    assert answer(blank, alien).status_code == 200
    assert answer(last, blank).status_code == 200
    reply = answer(own, last)
    assert (reply.status_code, reply.json()) == (403, {"error": "needs_head"})
    assert Client.objects.filter(pk=last.pk).exists()


def test_the_answer_locks_both_cards(make_user, db):
    """Пока идёт ответ на пару, менеджера в её карточках никто не меняет."""
    head = make_user(email="head@example.test", role=Role.SALES_HEAD, first_name="Рустам")
    low, high = (Client.objects.create(name=name) for name in ("Кафе", "Кафе 2"))
    pair = ClientPair.objects.create(low=low, high=high, score=0.8, reasons=["name"])
    with CaptureQueriesContext(connection) as queries:
        dedup.decide(pair.pk, verdict="different", head=False, actor=head)
    locked = [row["sql"] for row in queries if "FOR UPDATE" in row["sql"]]
    assert any(f"IN ({low.pk}, {high.pk})" in sql for sql in locked)


def test_the_edit_and_its_audit_row_are_written_together(client, make_user, monkeypatch):
    """Журнал не записан — правки тоже нет: иначе след замены менеджера теряется."""
    from apps.clients import service

    dana = lead_who_sets_managers(make_user)
    card = Client.objects.create(name="Завод", manager_name="Зульфира")

    def broken(*args, **kwargs):
        raise RuntimeError("журнал не отвечает")

    monkeypatch.setattr(service, "record", broken)
    with pytest.raises(RuntimeError):
        service.update_client(card.pk, {"manager_name": "Дана"}, actor=dana)
    card.refresh_from_db()
    assert card.manager_name == "Зульфира"


def test_a_shared_email_does_not_merge_a_client_of_another_manager(client, make_user):
    """Менеджер вписал почту чужого клиента: система ставит вопрос, а не сливает сама."""
    dana = make_user(email="dana@example.test", role=Role.MANAGER, first_name="Дана")
    timur = make_user(email="timur@example.test", role=Role.MANAGER, first_name="Тимур")
    alien = Client.objects.create(name="Завод", email="a@example.test")
    own, second = (Client.objects.create(name=name) for name in ("Кафе", "Пекарня"))
    for card, owner in ((alien, timur), (own, dana), (second, dana)):
        Order.objects.create(client=card, owner=owner, stage_at=timezone.now())
    do_login(client, email=dana.email)
    assert post_json(client, f"{URL}/{own.pk}", {"email": "a@example.test"}).status_code == 200
    assert Client.objects.count() == 3
    row = client.get(f"{URL}/pairs").json()["items"][0]
    assert ({row["low"]["id"], row["high"]["id"]}, row["needs_head"]) == ({alien.pk, own.pk}, True)
    # Свои карточки с общей почтой система сливает сама, как раньше.
    assert post_json(client, f"{URL}/{own.pk}", {"email": "b@example.test"}).status_code == 200
    assert post_json(client, f"{URL}/{second.pk}", {"email": "b@example.test"}).status_code == 200
    assert set(Client.objects.values_list("pk", flat=True)) == {alien.pk, own.pk}
