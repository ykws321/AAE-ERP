"""Воронка 3 «Развитие клиента» (S102, D-189): белое пятно даёт сделку на этапе «Идея»."""

from datetime import timedelta

from django.utils import timezone

from apps.clients.models import Client
from apps.deals import service
from apps.deals.models import Deal
from apps.orders import service as orders
from apps.orders.models import Line, Order
from apps.pricelists.models import Industry

from .test_campaign_events import bought, product


def buyer(name, activity="цех Альфатест"):
    return Client.objects.create(name=name, name_key=name.lower(), activity=activity)


def shipped_crm(client, item, days_ago):
    """Отгрузка CRM без реализации 1С: заказ «без документов»."""
    moment = timezone.now() - timedelta(days=days_ago)
    order = Order.objects.create(client=client, stage="payment", stage_at=moment, total=100,
                                 shipped_at=moment, docs="without")  # fmt: skip
    Line.objects.create(order=order, position=1, product=item, name=item.name, quantity=1)


def segment(db):
    """8 клиентов сегмента: 3 берут глазурь, какао и орехи (1 ещё изюм), 2 — глазурь и какао,
    1 — глазурь и орехи; «Сладкий дом» — только глазурь; «Старый цех» — только глазурь и давно.
    Медиана — 2 группы: у «Кондитер 5» нет какао, но групп у него не меньше медианы."""
    # Своё слово: индустрии из стартовых данных («кондитер») тест не задевают.
    Industry.objects.create(name="Альфатест", keywords="альфатест")
    glaze = product("Глазурь 5 кг", group_name="Глазури")
    cocoa = product("Какао 1 кг", group_name="Какао")
    nuts = product("Орех 1 кг", group_name="Орехи")
    today = timezone.localdate()
    found = {}
    raisin = product("Изюм 10 кг", group_name="Изюм")  # 1 из 8: редкая группа не пятно
    sets = [(glaze, cocoa, nuts, raisin)] + [(glaze, cocoa, nuts)] * 2 + [(glaze, cocoa)] * 2
    sets += [(glaze, nuts)]
    for index, items in enumerate(sets):
        client = buyer(f"Кондитер {index}")
        for number, item in enumerate(items):
            bought(client, item, today - timedelta(days=10), f"s{index}-{number}")
        found[index] = client
    found["spot"] = buyer("Сладкий дом")
    shipped_crm(found["spot"], glaze, 5)  # покупка из CRM тоже даёт группу
    found["old"] = buyer("Старый цех")
    bought(found["old"], glaze, today - timedelta(days=200), "s-old")
    # 5 клиентов без сегмента: друг с другом их не сравнивают, хотя 1 берёт меньше групп.
    for index, items in enumerate([(glaze, cocoa)] * 4 + [(glaze,)]):
        client = buyer(f"Без отрасли {index}", "")
        for number, item in enumerate(items):
            bought(client, item, today - timedelta(days=10), f"n{index}-{number}")
    return found


def test_white_spot_opens_one_growth_deal_and_a_closed_one_waits(db):
    people = segment(db)
    bakery = buyer("Пекарня", "бетатест")  # в сегменте 1 клиент: сравнить не с кем
    bought(bakery, product("Дрожжи", group_name="Дрожжи"), timezone.localdate(), "s-bakery")
    assert orders.client_groups(365)[people["spot"].pk] == {"Глазури"}
    made = service.growth_round()
    assert len(made) == 1  # «Старый цех» не брал товар 90 дней; у других групп не меньше медианы
    deal = Deal.objects.get(pk=made[0])
    assert (deal.client_id, deal.funnel, deal.stage, deal.title) == (
        people["spot"].pk, "growth", "idea", "Белое пятно: Какао")  # fmt: skip
    assert deal.facts == {"white_spot": "Какао", "segment": "Альфатест", "peers": 8,
                          "share": 5}  # fmt: skip
    assert deal.tasks.filter(kind="idea", state="open").exists()
    assert service.growth_round() == []  # 1 открытая сделка воронки
    Deal.objects.filter(pk=deal.pk).update(result="lost", closed_at=timezone.now())
    nuts = Deal.objects.get(pk=service.growth_round()[0])  # отказ по какао ждёт: следующее пятно
    assert (nuts.client_id, nuts.title) == (people["spot"].pk, "Белое пятно: Орехи")
    Deal.objects.filter(pk=nuts.pk).update(result="lost", closed_at=timezone.now())
    assert service.growth_round() == []  # оба отказа ждут полгода
    later = timezone.now() + timedelta(days=service.GROWTH_PAUSE_DAYS + 1)
    again = Deal.objects.get(pk=service.growth_round(later)[0])
    assert again.title == "Белое пятно: Какао"


def test_a_small_segment_and_the_daily_limit_give_no_deals(db, monkeypatch):
    segment(db)
    monkeypatch.setattr(service, "GROWTH_PER_OWNER", 0)
    assert service.growth_round() == []
    monkeypatch.setattr(service, "GROWTH_PER_OWNER", 3)
    monkeypatch.setattr(service, "GROWTH_PEERS", 9)  # в сегменте 8 клиентов
    assert service.growth_round() == []
