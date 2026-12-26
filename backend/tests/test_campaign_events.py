"""Кампании по событию 1С (S102, D-188): новинка и личный прайс готовят черновик кампании."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.campaigns import service
from apps.campaigns.models import AutoMessage, Campaign, Recipient
from apps.catalog import service as catalog
from apps.catalog.models import Price, PriceType, Product
from apps.ledger.models import Counterparty, Sale, SaleLine
from apps.orders import service as orders
from apps.orders.models import Line, Order, Terms
from apps.printing import service as printing
from config.errors import ApiProblem

from .test_auto_messages import line, people, sent_texts  # noqa: F401
from .test_campaigns import person

NOW = timezone.now


def product(name, *, seen=None, base="main", **fields):
    return Product.objects.create(onec_ref=f"ref-{name}-{base}"[:36], base=base, code=name[:5],
                                  name=name, name_key=name.lower(), synced_at=NOW(),
                                  first_seen_at=seen, **fields)  # fmt: skip


def bought(client, item, day, ref):
    """Реализация 1С клиенту: 1 строка товара."""
    party, _ = Counterparty.objects.get_or_create(
        onec_ref=f"party-{client.pk}", defaults={"name": client.name, "client": client}
    )
    sale = Sale.objects.create(onec_ref=ref, kind="sale", number=ref, day=day, counterparty=party,
                               total=1000, digest="x")  # fmt: skip
    SaleLine.objects.create(sale=sale, line=1, product_ref=item.onec_ref, product=item,
                            quantity=1, revenue=1000, vat=0, cost=500)  # fmt: skip


def enable(kind, at):
    service._auto_rows(create=True)
    AutoMessage.objects.filter(kind=kind).update(enabled=True, enabled_at=at)


def test_first_load_is_not_new_and_a_later_product_is(db):
    raw = {"Ref_Key": "p1", "Description": "Глазурь белая 5 кг", "Code": "001"}
    fresh = {"Ref_Key": "p2", "Description": "Глазурь розовая 5 кг", "Code": "002"}

    def load(*items):
        catalog.rebuild(lambda entity, base="main": list(items)
                        if (entity, base) == (catalog.PRODUCTS, "main") else [])  # fmt: skip

    load(raw)
    assert Product.objects.get(onec_ref="p1").first_seen_at is None  # первая загрузка базы
    load(raw, fresh)
    assert Product.objects.get(onec_ref="p2").first_seen_at is not None
    assert Product.objects.get(onec_ref="p1").first_seen_at is None


def test_new_products_skip_services_copies_and_old_names(db):
    since = NOW() - timedelta(hours=1)
    product("Какао 1 кг")  # был до поля: не новинка
    product("какао 1 кг", seen=NOW(), base="second")  # то же название из второй базы
    main = product("Сироп клён", seen=NOW())
    product("Сироп клён копия", seen=NOW(), duplicate_of=main)
    product("Доставка", seen=NOW(), is_service=True)
    product("Старый код", seen=NOW(), is_active=False)
    product("Вчерашний", seen=since - timedelta(minutes=1))
    assert [item["name"] for item in catalog.new_products(since, NOW())] == ["Сироп клён"]


def test_long_names_shorten_the_list_and_not_the_message(people, line, noon):  # noqa: F811
    """10 длинных названий не влезли в 1000 знаков: короче становится список, а не конец
    сообщения. Раньше конец срезался молча (D-352)."""
    enable("new_product", noon - timedelta(days=1))
    long = " ".join(["для слоёных изделий"] * 10)
    for index in range(12):
        product(f"Глазурь {index:02d} {long}", seen=noon - timedelta(hours=1))
    assert service.event_round(noon) == ["new_product"]
    text = Campaign.objects.get(origin="new_product").text
    assert len(text) <= 1000
    assert text.endswith("Хотите образец? Ответьте на это сообщение.")
    named = text.count("Глазурь ")
    assert 1 <= named < 10 and f"изделий и ещё {12 - named}." in text


def test_the_list_shortens_only_past_the_limit():
    fresh = [{"name": "Какао"}, {"name": "Сироп"}]
    for tail, listed in ((988, "Какао, Сироп"), (989, "Какао и ещё 1")):
        assert service._news("{товары}" + "а" * tail, fresh) == listed + "а" * tail


def test_draft_longer_than_the_limit_is_not_launched(client, people, line, noon):  # noqa: F811
    """Свой текст на 1000 знаков и 1 длинное название: черновик целый, запуск просит сократить."""
    enable("new_product", noon - timedelta(days=1))
    AutoMessage.objects.filter(kind="new_product").update(text="а" * 980 + " {товары} Конец")
    product("Глазурь " + "для слоёных изделий " * 5, seen=noon - timedelta(hours=1))
    service.event_round(noon)
    draft = Campaign.objects.get(origin="new_product")
    assert draft.text.endswith("Конец") and len(draft.text) > 1000
    with pytest.raises(ApiProblem) as refused:
        service.launch(people["marketer"], draft.pk)
    assert refused.value.code == "too_long"


def test_new_products_make_one_draft_a_day_after_ten(people, line, noon):  # noqa: F811
    enable("new_product", noon - timedelta(days=1))
    product("До включения", seen=noon - timedelta(days=2))
    product("Утренняя", seen=noon.replace(hour=8))  # к 9:30 новинка уже есть
    for index in range(12):
        product(f"Новинка {index:02d}", seen=noon - timedelta(hours=1))
    assert service.event_round(noon.replace(hour=9, minute=30)) == []  # до 10:00 черновик ждёт
    assert service.auto_round(noon) == []  # черновик по событию не автосообщение заказа
    assert service.event_round(noon) == ["new_product"]
    draft = Campaign.objects.get(origin="new_product")
    assert (draft.status, draft.segment, draft.channel_id, draft.created_by) == (
        "draft", "active", line.pk, None)  # fmt: skip
    assert draft.text.startswith("Новинки AlmatyAgroExport: Утренняя, Новинка 00, Новинка 01")
    assert "Новинка 08 и ещё 3. Хотите образец?" in draft.text and "До включения" not in draft.text
    assert AuditLog.objects.filter(action="campaigns.event_draft").count() == 1
    product("Новинка дня", seen=noon + timedelta(minutes=10))
    assert service.event_round(noon + timedelta(hours=1)) == []  # 1 черновик в день
    nxt = noon + timedelta(days=1)
    assert service.event_round(nxt) == ["new_product"]  # завтра — только товар после черновика
    assert Campaign.objects.filter(origin="new_product").latest("id").text.startswith(
        "Новинки AlmatyAgroExport: Новинка дня.")  # fmt: skip


def test_personal_price_draft_once_a_month_and_each_client_gets_own_prices(people, line,  # noqa: F811
                                                                           noon):  # fmt: skip
    enable("personal_price", noon - timedelta(days=1))
    assert service.event_round(noon) == ["personal_price"]
    assert service.event_round(noon + timedelta(days=1)) == []  # 1 в месяц
    draft = Campaign.objects.get(origin="personal_price")
    assert "{прайс}" in draft.text
    kind = PriceType.objects.create(use="sale", onec_ref="t1", name="Опт")
    glaze, cocoa, syrup = product("Глазурь 5 кг"), product("Какао 1 кг"), product("Сироп 1 л")
    for item, value in ((glaze, 12000), (cocoa, 5000), (syrup, 3000)):
        Price.objects.create(product=item, price_type=kind, value=value, period=date(2026, 12, 1))
    cafe, shop = person(line, "Кафе Прайс"), person(line, "Магазин без цен")
    Terms.objects.create(client=cafe, price_type=kind)
    today = timezone.localdate()
    bought(cafe, glaze, today - timedelta(days=5), "s1")
    bought(shop, cocoa, today - timedelta(days=6), "s2")
    bought(person(line, "Пекарня"), cocoa, today - timedelta(days=7), "s3")
    back = person(line, "Только возврат")
    bought(back, cocoa, today - timedelta(days=4), "r1")
    Sale.objects.filter(onec_ref="r1").update(kind="return")  # возврат — не покупка
    moment = NOW() - timedelta(days=3)
    order = Order.objects.create(client=cafe, stage="payment", stage_at=moment, total=3000,
                                 shipped_at=moment, docs="without")  # fmt: skip
    Line.objects.create(order=order, position=1, product=syrup, name=syrup.name, quantity=1)
    prices = orders.personal_prices(cafe.pk)
    assert [row["name"] for row in prices["mine"]] == ["Глазурь 5 кг", "Сироп 1 л"]  # 1С и CRM
    # Рекомендация — товар, который берут больше клиентов; сироп без покупок не предлагаем.
    assert [row["name"] for row in prices["recommended"]] == ["Какао 1 кг"]
    assert orders.personal_prices(shop.pk) is None  # нет типа цен — цены не называем
    # Сегмент «Активные» видит покупки 1С: до CRM вся история — в 1С.
    assert {cafe.pk, shop.pk} <= orders.buyers(60)
    assert back.pk not in orders.buyers(60)
    assert shop.pk in orders.product_buyers({cocoa.pk}, 30)
    service.launch(people["marketer"], draft.pk)
    moment = noon.replace(hour=11)
    for _ in range(6):
        service.send_next(Campaign.objects.get(pk=draft.pk), moment)
        moment += timedelta(hours=1)
    rows = {row.client_id: row for row in Recipient.objects.filter(campaign=draft)}
    assert (rows[shop.pk].state, rows[shop.pk].reason) == ("skipped", "no_price")
    assert rows[cafe.pk].state == "sent"
    money = printing.money
    assert sent_texts(cafe)[-1].startswith(
        f"Ваши цены на сегодня:\n• Глазурь 5 кг — {money(Decimal(12000), 'KZT')}\n"
        f"• Сироп 1 л — {money(Decimal(3000), 'KZT')}\n"
        f"Рекомендуем:\n• Какао 1 кг — {money(Decimal(5000), 'KZT')}\nЗаказать"
    )


def test_the_job_runs_order_messages_and_event_drafts(db, monkeypatch):
    calls = []
    monkeypatch.setattr(service, "auto_round", lambda: calls.append("auto"))
    monkeypatch.setattr(service, "event_round", lambda: calls.append("event"))
    monkeypatch.setattr(service, "chain_round", lambda: calls.append("chain"))
    service._auto_job({})
    assert calls == ["auto", "event", "chain"]
