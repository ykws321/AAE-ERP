"""Слияние карточек не теряет строк других модулей (T62).

Раньше слияние видело только открытые связи. Строки рассылок, ожиданий и профиля удаляла база,
а прайсы, оплаты и контрагенты 1С оставались без клиента."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.agent.models import Fact, Profile
from apps.campaigns import service as campaigns
from apps.campaigns.models import AutoSent, Campaign, Chain, ChainRun, Recipient
from apps.catalog.models import Product
from apps.channels.models import Channel, Dialog
from apps.clients import dedup
from apps.clients.models import Client, MergeRecord
from apps.deals.models import Deal, Rhythm
from apps.demand.models import Lost, Waiting
from apps.ledger.models import Counterparty
from apps.orders.models import Order, Terms
from apps.payments.models import Check
from apps.pricelists.models import Sending
from apps.prospects.models import Criteria, Prospect
from apps.samples.models import SampleRequest
from apps.website.models import Lead
from config.errors import ApiProblem


@pytest.fixture
def pair(db):
    return Client.objects.create(name="Колос"), Client.objects.create(name="ИП Колос")


@pytest.fixture
def line(db):
    return Channel.objects.create(title="Продажи")


@pytest.fixture
def flour(db):
    return Product.objects.create(onec_ref="flour", code="00001", name="Мука", name_key="мука",
                                  synced_at=timezone.now())  # fmt: skip


def campaign(line, name="Акция"):
    return Campaign.objects.create(name=name, channel=line, text="Привет")


def sent(row, client, at=None, **fields):
    return Recipient.objects.create(campaign=row, client=client, dialog_id=1, sent_at=at,
                                    due_at=timezone.now(), **fields)  # fmt: skip


def rhythm(client, orders=3):
    today = timezone.localdate()
    return Rhythm.objects.create(client=client, orders=orders, last_order_on=today, days=0,
                                 threshold_days=30, expected_on=today, ratio=0,
                                 status="active")  # fmt: skip


def rows_of(client, line, flour) -> list:
    """По 1 строке в каждой таблице, где есть ссылка на клиента."""
    now = timezone.now()
    deal = Deal.objects.create(client=client, funnel="new_client", stage="new", stage_at=now)
    order = Order.objects.create(client=client, stage_at=now)
    amount = {"client": client, "product": flour, "quantity": Decimal(5), "docs": "with"}
    waiting = Waiting.objects.create(**amount)
    chain = Chain.objects.create(name="Цепочка", trigger="new_client")
    criteria = Criteria.objects.create(name="Кафе")
    return [
        deal, order, waiting,
        Terms.objects.create(client=client, deferral_days=7),
        Dialog.objects.create(channel=line, chat_id="1@s.whatsapp.net", client=client),
        Sending.objects.create(client=client, title="Прайс", rows=1, fmt="pdf", path="p", name="n",
                               size=1),
        sent(campaign(line), client, now, state="sent"),
        AutoSent.objects.create(kind="shipped", order=order, client=client, state="sent"),
        ChainRun.objects.create(chain=chain, deal=deal, client=client, started_at=now),
        SampleRequest.objects.create(client=client),
        Prospect.objects.create(criteria=criteria, name="Колос", name_key="колос", source="2gis",
                                source_ref="r1", client=client),
        Lost.objects.create(**amount, name="Мука", reason="price"),
        Counterparty.objects.create(onec_ref="c1", name="Колос", client=client),
        Check.objects.create(key="o:1", day=now.date(), client=client),
        Profile.objects.create(client=client),
        Lead.objects.create(key="lead-1", phone="+77010000001", client=client),
        rhythm(client),
    ]  # fmt: skip


def owners(rows) -> dict:
    found = {}
    for row in rows:
        model = type(row)
        now = model.objects.filter(pk=row.pk).values_list("client_id", flat=True).first()
        found[model._meta.label] = now
    return found


def test_merge_moves_every_linked_row_and_undo_returns_it(pair, line, flour, monkeypatch):
    # Ритм считают по отгрузкам, здесь их нет: проверяем только перенос строки.
    monkeypatch.setattr("apps.deals.service.refresh_rhythm", lambda client_id: None)
    kept, gone = pair
    rows = rows_of(gone, line, flour)
    # Новая таблица со ссылкой на клиента без строки в этом тесте — ошибка теста.
    assert {type(row) for row in rows} == {model for model, _ in dedup._relations()}
    dedup.merge(kept, gone)
    assert {label: owner for label, owner in owners(rows).items() if owner != kept.pk} == {}
    back = dedup.undo(MergeRecord.objects.get().pk)
    assert {label: owner for label, owner in owners(rows).items() if owner != back.pk} == {}


def test_a_client_after_the_merge_does_not_get_a_second_ad(pair, line):
    """Правило «1 рекламное сообщение в 7 дней» помнит обе карточки."""
    kept, gone = pair
    now = timezone.now()
    sent(campaign(line), gone, now - timedelta(days=1), state="sent")
    assert campaigns._had_ad(kept.pk, now) is False
    dedup.merge(kept, gone)
    assert campaigns._had_ad(kept.pk, now) is True


def test_both_cards_in_1_campaign_keep_the_sent_row(pair, line):
    kept, gone = pair
    now = timezone.now()
    first, second = campaign(line, "Первая"), campaign(line, "Вторая")
    # Первая: убранной карточке ушло, другая ждёт отправки. Вторая: наоборот.
    done = sent(first, gone, now, state="sent")
    sent(first, kept)
    sent(second, gone)
    own = sent(second, kept, now, state="sent")
    dedup.merge(kept, gone)
    rows = Recipient.objects.order_by("campaign_id").values_list("pk", "client_id", "state")
    assert list(rows) == [(done.pk, kept.pk, "sent"), (own.pk, kept.pk, "sent")]


def test_both_cards_wait_for_1_product(pair, flour):
    kept, gone = pair
    amount = {"product": flour, "docs": "with"}
    own = Waiting.objects.create(client=kept, quantity=Decimal(20), **amount)
    extra = Waiting.objects.create(client=gone, quantity=Decimal(50), **amount)
    other = Waiting.objects.create(client=gone, quantity=Decimal(3), product=flour, docs="without")
    dedup.merge(kept, gone)
    rows = {row.pk: (row.client_id, row.state, row.quantity) for row in Waiting.objects.all()}
    assert rows == {
        own.pk: (kept.pk, "waiting", 50),
        extra.pk: (kept.pk, "cancelled", 50),
        other.pk: (kept.pk, "waiting", 3),
    }


def test_both_cards_have_a_profile_and_a_rhythm(pair):
    """2 карточки с отгрузками раньше не сливались: у каждой был свой ритм."""
    kept, gone = pair
    rhythm(kept)
    rhythm(gone)
    own = Profile.objects.create(client=kept, stale=False)
    other = Profile.objects.create(client=gone, stale=False)
    Fact.objects.create(profile=own, field="needs", value="мука", state="confirmed")
    for state in ("new", "confirmed", "removed"):
        Fact.objects.create(profile=other, field="hours", value=state, state=state)
    dedup.merge(kept, gone)
    assert not Client.objects.filter(pk=gone.pk).exists()
    profile = Profile.objects.get()
    assert (profile.client_id, profile.stale) == (kept.pk, True)
    # Решения менеджера остаются, предложения ИИ он увидит в новой сборке.
    assert set(profile.facts.values_list("value", flat=True)) == {"мука", "confirmed", "removed"}


def test_terms_of_both_cards(pair):
    """Условия — деньги: одинаковые сливаются, разные решает человек."""
    kept, gone = pair
    Terms.objects.create(client=kept, deferral_days=7)
    other = Terms.objects.create(client=gone, deferral_days=14)
    with pytest.raises(ApiProblem) as refused:
        dedup.merge(kept, gone)
    assert (refused.value.status, refused.value.code) == (409, "merge_terms")
    assert Client.objects.count() == 2 and Terms.objects.count() == 2
    Terms.objects.filter(pk=other.pk).update(deferral_days=7)
    dedup.merge(kept, gone)
    assert Terms.objects.get().client_id == kept.pk


def test_rhythm_is_counted_again_after_the_merge_and_the_undo(pair, monkeypatch):
    kept, gone = pair
    counted = []
    monkeypatch.setattr("apps.deals.service.refresh_rhythm", counted.append)
    dedup.merge(kept, gone)
    assert counted == [kept.pk]
    back = dedup.undo(MergeRecord.objects.get().pk)
    assert counted == [kept.pk, kept.pk, back.pk]
