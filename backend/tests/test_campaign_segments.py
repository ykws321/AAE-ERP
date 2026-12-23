"""Сегменты от ИИ (S77, D-138): модель видит только числа, предложение — обычный фильтр."""

import json
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.agent import service as agent
from apps.audit.models import AuditLog
from apps.campaigns import service
from apps.catalog.models import Product
from apps.orders.models import Line, Order

from .conftest import post_json
from .test_campaigns import URL, line, login, people, person  # noqa: F401


@pytest.fixture
def shop(people, line):  # noqa: F811
    """Глазурь и начинки. Кафе брало начинки 200 дней назад и перестало, пекарня берёт сейчас."""
    now = timezone.now()

    def product(name, group):
        return Product.objects.create(onec_ref=f"ref-{name}", code=name[:5], name=name,
                                      name_key=name.lower(), group_name=group,
                                      synced_at=now)  # fmt: skip

    glaze, filling = product("Проба глазурь", "Глазурь"), product("Проба начинка", "Начинки")
    names = {"кафе": "Кафе Ромашка", "пекарня": "Пекарня Колос", "старый": "Цех Старый"}
    clients = {key: person(line, name, city="Талдыкорган") for key, name in names.items()}
    for key, row in clients.items():
        row.email = f"{key}@probe.kz"
        row.save()

    def shipped(key, item, days):
        made = Order.objects.create(client=clients[key], owner=people["manager"], stage="closed",
                                    stage_at=now, total=Decimal(100),
                                    shipped_at=now - timedelta(days=days))  # fmt: skip
        Line.objects.create(order=made, position=1, product=item, name=item.name,
                            quantity=Decimal(1))  # fmt: skip

    shipped("кафе", filling, 200)  # перестало брать начинки
    # Кафе не оплатило заказ: сегмент «Должники» не пуст, но модель его не предлагает.
    Order.objects.filter(client=clients["кафе"]).update(due_on=now.date() - timedelta(days=30))
    shipped("пекарня", filling, 10)
    shipped("пекарня", glaze, 10)
    shipped("старый", filling, 400)  # больше года: не в счёт
    return clients


def test_stopped_segment_takes_buyers_of_the_year_without_the_last_90_days(shop):
    found = service.segment_clients(service._target({"segment": "stopped", "group": "Начинки"}))
    assert found == {shop["кафе"].pk}
    for group, code in ((None, "group_required"), ("Нет такой", "group_gone")):
        with pytest.raises(service.ApiProblem) as caught:
            service._target({"segment": "stopped", "group": group})
        assert caught.value.code == code


class FakeAsk:
    def __init__(self, answer):
        self.answer = answer
        self.calls = []

    def __call__(self, kind, system, user, *, max_tokens=1500):
        self.calls.append({"kind": kind, "system": system, "user": user})
        return self.answer


def test_model_sees_only_numbers_and_each_proposal_is_a_filter(client, people, shop, monkeypatch):  # noqa: F811
    proposals = [
        {"title": "Вернуть начинки", "why": "Брали начинки и перестали.", "segment": "stopped",
         "group": "Начинки"},
        {"title": "Повтор", "segment": "stopped", "group": "Начинки"},  # тот же фильтр
        {"title": "Глазурь к начинкам", "segment": "white_spot", "group": "Начинки",
         "group_without": "Глазурь"},
        {"title": "Чужая группа", "segment": "stopped", "group": "Орехи"},  # группы нет в базе
        {"title": "Должники", "segment": "debtors"},  # вид не из списка модели
        {"title": "Лист ожидания", "segment": "waitlist"},  # сегмент пуст
        "строка вместо объекта",
    ]  # fmt: skip
    fake = FakeAsk("Вот сегменты:\n" + json.dumps({"segments": proposals}, ensure_ascii=False))
    monkeypatch.setattr(agent, "ask_text", fake)
    login(client, people["manager"])
    assert post_json(client, f"{URL}/segments/suggest", {}).status_code == 403
    login(client, people["marketer"])
    answer = post_json(client, f"{URL}/segments/suggest", {})
    assert answer.status_code == 200, answer.content
    rows = answer.json()
    assert [(row["title"], row["target"]["segment"]) for row in rows] == [
        ("Вернуть начинки", "stopped"),
        ("Глазурь к начинкам", "white_spot"),
    ]
    first = rows[0]
    assert (first["size"], first["consent"]) == (1, 1)
    assert first["target"] == {"segment": "stopped", "city": "", "product_id": None,
                               "group": "Начинки", "group_without": ""}  # fmt: skip
    # Предложение — обычный фильтр: превью кампании с ним считает тех же клиентов.
    preview = post_json(client, f"{URL}/preview", {**first["target"], "channel_id": shop["кафе"]
                        .dialogs.get().channel_id}).json()  # fmt: skip
    assert (preview["segment"], preview["recipients"]) == (1, 1)
    # В запрос к модели идут числа и названия групп. Людей, телефонов, почты и городов нет.
    asked = fake.calls[0]
    assert asked["kind"] == "segments" and "Начинки: 1; 2; 1" in asked["user"]
    for row in shop.values():
        for secret in (row.name, row.email, row.city, row.dialogs.get().phone):
            assert secret not in asked["user"] and secret not in asked["system"]
    assert AuditLog.objects.get(action="campaigns.segments_suggested").data == {"count": 2}


def test_no_key_says_so_and_bad_answer_gives_no_segments(client, people, shop, monkeypatch):  # noqa: F811
    login(client, people["marketer"])
    answer = post_json(client, f"{URL}/segments/suggest", {})
    assert (answer.status_code, answer.json()) == (409, {"error": "ai_key_missing"})
    monkeypatch.setattr(agent, "ask_text", FakeAsk("не JSON"))
    assert post_json(client, f"{URL}/segments/suggest", {}).json() == []
