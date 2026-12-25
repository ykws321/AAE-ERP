"""Слияние карточек не теряет строк других модулей (T62).

Раньше слияние видело только открытые связи. Строки рассылок, ожиданий и профиля удаляла база,
а прайсы, оплаты и контрагенты 1С оставались без клиента."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.agent.models import Fact, Profile
from apps.campaigns import service as campaigns
from apps.campaigns.models import AutoSent, Campaign, Chain, ChainRun, Recipient
from apps.catalog.models import Product
from apps.channels.models import Channel, Dialog, Stop
from apps.clients import dedup
from apps.clients import service as clients
from apps.clients.models import Client, ClientPair, Contact, MergeRecord
from apps.deals.models import Deal, Rhythm, Task
from apps.demand import service as demand
from apps.demand.models import Lost, Waiting
from apps.ledger.models import Counterparty
from apps.onec import service as onec
from apps.onec.models import ActTask
from apps.orders.models import Order, Terms
from apps.payments.models import Check
from apps.pricelists.models import Sending
from apps.prospects.models import Criteria, Prospect
from apps.samples.models import SampleRequest
from apps.website.models import Lead
from config.errors import ApiProblem

from .conftest import do_login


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
        act(client),
        MergeRecord.objects.create(kept=client, absorbed_id=10**6, snapshot={}),
    ]  # fmt: skip


def act(client, status="done", **fields):
    day = timezone.localdate()
    return ActTask.objects.create(client_id=client.pk, client_ref="r", start=day, end=day,
                                  status=status, **fields)  # fmt: skip


def owners(rows) -> dict:
    found = {}
    for row in rows:
        model = type(row)
        name = "kept_id" if model is MergeRecord else "client_id"
        now = model.objects.filter(pk=row.pk).values_list(name, flat=True).first()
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
    back = dedup.undo(MergeRecord.objects.first().pk)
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


def test_a_number_without_a_foreign_key_is_not_forgotten():
    """Таблица, которая хранит номер клиента просто числом, обязана стоять в списке слияния."""
    from django.apps import apps

    plain = {
        model
        for model in apps.get_models()
        for field in model._meta.concrete_fields
        if field.attname == "client_id" and not field.is_relation
    }
    assert plain == {ActTask}
    assert plain <= {model for model, _ in dedup._relations()}


def test_acts_of_both_cards(pair, make_user):
    """Готовый акт виден в общей карточке, второй акт в работе закрыт с причиной."""
    kept, gone = pair
    user = make_user()
    ready = act(gone, created_by=user, done_at=timezone.now())
    own = act(kept, "taken", created_by=user)
    extra = act(gone, "queued", created_by=user)
    dedup.merge(kept, gone)
    rows = {row.pk: (row.client_id, row.status, row.error) for row in ActTask.objects.all()}
    assert rows == {
        ready.pk: (kept.pk, "done", ""),
        own.pk: (kept.pk, "taken", ""),
        extra.pk: (kept.pk, "failed", "cards_merged"),
    }
    # Оба ответа стоят на экране дня того, кто просил.
    assert [row.pk for row in onec.act_news(user)] == [ready.pk, extra.pk]


def test_1_act_in_work_moves_as_it_is(pair):
    kept, gone = pair
    row = act(gone, "queued")
    dedup.merge(kept, gone)
    row.refresh_from_db()
    assert (row.client_id, row.status) == (kept.pk, "queued")


def three(make):
    """Карточки «Б» и «В» слиты по очереди в «Б» и в «А»: 2 слияния у 1 карточки."""
    first, second, third = (make(name) for name in ("А", "Б", "В"))
    dedup.merge(second, third)
    dedup.merge(first, second)
    return first, second, third


def card(name, **extra):
    row = Client.objects.create(name=name, name_key=name.lower(), **extra)
    Contact.objects.create(client=row, phone=f"+7701000000{ord(name) % 10}", is_primary=True)
    return row


def test_an_earlier_merge_survives_the_next_one(db):
    """Запись о прежнем слиянии база удаляла вместе с карточкой: отменить его было нельзя."""
    first, second, third = three(card)
    later, earlier = dedup.list_merges(first.pk)
    assert (later.absorbed_id, earlier.absorbed_id) == (second.pk, third.pk)
    # Прежняя карточка пришла с «Б»: сначала отменяют слияние «Б».
    assert (later.first, earlier.first) == (None, later)
    with pytest.raises(ApiProblem) as refused:
        dedup.undo(earlier.pk)
    assert (refused.value.status, refused.value.code) == (409, "merge_order")
    dedup.undo(later.pk)
    assert [row.absorbed_id for row in dedup.list_merges(first.pk)] == [second.pk]
    (own,) = dedup.list_merges(second.pk)
    assert (own.pk, own.first) == (earlier.pk, None)
    dedup.undo(own.pk)
    names = {row.name: [c.phone for c in row.contacts.all()] for row in Client.objects.all()}
    assert names == {"А": ["+77010000000"], "Б": ["+77010000001"], "В": ["+77010000002"]}


def test_the_old_number_leads_to_the_common_card(client, make_user):
    make_user(role=Role.SALES_HEAD)
    do_login(client)
    first, second, third = three(card)
    seen = client.get(f"/api/v1/clients/{third.pk}")
    assert (seen.status_code, seen.json()["id"], seen.json()["name"]) == (200, first.pk, "А")
    assert client.get(f"/api/v1/clients/{10**6}").status_code == 404
    listed = client.get(f"/api/v1/clients/{first.pk}/merges").json()
    assert [(row["name"], row["first"]) for row in listed] == [("Б", ""), ("В", "Б")]
    assert [clients.joined_to(pk) for pk in (first.pk, second.pk, third.pk, 10**6)] == [
        first.pk, first.pk, first.pk, 10**6,
    ]  # fmt: skip
    for code, call in (
        ("client_merged", lambda: clients.get_client(third.pk)),
        ("client_merged", lambda: clients.update_client(second.pk, {"city": "Астана"}, actor=None)),
        ("client_merged", lambda: clients.set_consent(second.pk, True, actor=None)),
        ("not_found", lambda: clients.get_client(10**6)),
    ):
        with pytest.raises(ApiProblem) as refused:
            call()
        assert refused.value.code == code


def test_an_undone_merge_does_not_lead_anywhere(db):
    """Карточку вернули, потом слили с другой: прежняя общая карточка ни при чём."""
    first, second, other = card("А"), card("Б"), card("Д")
    dedup.merge(first, second)
    dedup.undo(MergeRecord.objects.get().pk)
    dedup.merge(other, second)
    assert clients.joined_to(second.pk) == other.pk
    dedup.undo(MergeRecord.objects.get(undone_at=None).pk)
    Client.objects.filter(pk=second.pk).delete()
    assert clients.joined_to(second.pk) == second.pk


def different(one, other, at=None):
    low, high = sorted([one.pk, other.pk])
    return ClientPair.objects.create(low_id=low, high_id=high, score=1, status="different",
                                     decided_at=at or timezone.now())  # fmt: skip


def answers():
    rows = ClientPair.objects.filter(status="different")
    return {frozenset((row.low.name, row.high.name)) for row in rows}


def test_the_answer_different_holds_for_the_common_card(db):
    """Человек сказал «Б» и «Д» — разные. После слияния «Б» с «А» CRM сама сливала «А» и «Д»."""
    first, second, other, late = card("А"), card("Б"), card("Д"), card("Е")
    different(second, other, timezone.now() - timedelta(days=3))
    dedup.merge(first, second)
    assert answers() == {frozenset("АД")}
    other.contacts.update(phone="+77010000000")  # общий телефон: сильный признак
    assert dedup.scan()["merged"] == 0
    # Ответ об общей карточке верен и для той, что вернулась.
    different(first, late)
    dedup.undo(MergeRecord.objects.get().pk)
    assert answers() == {frozenset(pair) for pair in ("АД", "БД", "АЕ", "БЕ", "АБ")}


def test_an_old_answer_about_the_kept_card_stays_its_own(db):
    first, second, other = card("А"), card("Б"), card("Д")
    different(first, other, timezone.now() - timedelta(days=3))
    dedup.merge(first, second)
    dedup.undo(MergeRecord.objects.get().pk)
    assert answers() == {frozenset("АД"), frozenset("АБ")}


def test_undo_returns_terms_waiting_and_facts(pair, flour):
    kept, gone = pair
    for row in pair:
        Terms.objects.create(client=row, deferral_days=14, credit_limit=Decimal("500000"))
    amount = {"product": flour, "docs": "with"}
    Waiting.objects.create(client=kept, quantity=20, **amount)
    extra = Waiting.objects.create(client=gone, quantity=10, **amount)
    own, other = (Profile.objects.create(client=row, stale=False) for row in pair)
    fact = Fact.objects.create(profile=other, field="hours", value="до 12", state="confirmed")
    dedup.merge(kept, gone)
    assert Fact.objects.get().profile_id == own.pk
    back = dedup.undo(MergeRecord.objects.get().pk)
    terms = Terms.objects.get(client=back)
    assert (terms.deferral_days, terms.credit_limit) == (14, 500000)
    extra.refresh_from_db()
    assert (extra.client_id, extra.state, extra.closed_at) == (back.pk, "waiting", None)
    fact.refresh_from_db()
    assert fact.profile.client_id == back.pk and fact.profile_id != own.pk
    own.refresh_from_db()
    assert own.stale is True


def test_undo_does_not_ask_again_about_a_product_the_client_knows_of(pair, flour):
    kept, gone = pair
    amount = {"product": flour, "docs": "with", "quantity": 5}
    own = Waiting.objects.create(client=kept, **amount)
    extra = Waiting.objects.create(client=gone, **amount)
    dedup.merge(kept, gone)
    Waiting.objects.filter(pk=own.pk).update(state="done")
    dedup.undo(MergeRecord.objects.get().pk)
    extra.refresh_from_db()
    assert extra.state == "cancelled"


def task_of(client):
    deal = Deal.objects.create(client=client, funnel="new_client", stage="new",
                               stage_at=timezone.now())  # fmt: skip
    return Task.objects.create(deal=deal, title="Товар пришёл", due_at=timezone.now())


def test_a_merged_client_is_called_once_about_the_product(pair, flour):
    """Товар пришёл для обеих карточек: остаётся 1 запись и 1 задача «Товар пришёл» (круг 99)."""
    kept, gone = pair
    now = timezone.now()
    amount = {"product": flour, "docs": "with", "state": "arrived", "arrived_at": now}
    own = Waiting.objects.create(client=kept, quantity=5, task=task_of(kept), **amount)
    done = Deal.objects.get(client=kept)
    done.result, done.closed_at = "won", now  # открытая сделка в 1 воронке — только у 1 карточки
    done.save()
    extra = Waiting.objects.create(client=gone, quantity=8, task=task_of(gone), **amount)
    dedup.merge(kept, gone)
    states = dict(Task.objects.values_list("pk", "state"))
    assert states == {own.task_id: "open", extra.task_id: "cancelled"}
    dedup.undo(MergeRecord.objects.get().pk)
    states = dict(Task.objects.values_list("pk", "state"))
    assert states == {own.task_id: "open", extra.task_id: "open"}
    rows = dict(Waiting.objects.values_list("pk", "quantity"))
    assert rows == {own.pk: 5, extra.pk: 8}  # и число у каждой карточки своё


def test_an_arrival_of_the_other_card_is_not_lost(pair, flour):
    """Товар пришёл только для второй карточки. Её запись снята, а сказать клиенту надо."""
    kept, gone = pair
    amount = {"product": flour, "docs": "with", "quantity": 5}
    own = Waiting.objects.create(client=kept, **amount)
    came = timezone.now() - timedelta(hours=2)
    extra = Waiting.objects.create(client=gone, state="arrived", arrived_at=came,
                                   task=task_of(gone), **amount)  # fmt: skip
    dedup.merge(kept, gone)
    own.refresh_from_db()
    assert (own.state, own.arrived_at, own.task_id) == ("arrived", came, extra.task_id)
    assert Task.objects.get().state == "open"
    Waiting.objects.filter(pk=own.pk).update(quantity=12)  # клиент попросил больше
    dedup.undo(MergeRecord.objects.get().pk)
    own.refresh_from_db()
    assert own.quantity == 12
    extra.refresh_from_db()
    assert (own.state, own.arrived_at, own.task_id) == ("waiting", None, None)
    assert (extra.state, extra.task_id) == ("arrived", Task.objects.get().pk)


def test_a_merge_made_before_keeps_its_short_record(pair, flour):
    """Слияние прошлой версии хранит только 2 номера записей: отмена работает и с ним."""
    kept, gone = pair
    amount = {"product": flour, "docs": "with"}
    own = Waiting.objects.create(client=kept, quantity=5, **amount)
    extra = Waiting.objects.create(client=gone, quantity=9, state="cancelled", **amount)
    demand.split_clients(gone.pk, [[extra.pk, own.pk]])
    assert dict(Waiting.objects.values_list("pk", "state")) == {
        own.pk: "waiting", extra.pk: "waiting"}  # fmt: skip


def agreed(row, days, user=None):
    row.mailing_consent, row.mailing_consent_by = True, user
    row.mailing_consent_at = timezone.now() - timedelta(days=days)
    row.save()


def stop(line, client, days):
    dialog = Dialog.objects.create(channel=line, client=client, phone=f"+7702000000{days}",
                                   chat_id=f"{days}@s.whatsapp.net")  # fmt: skip
    row = Stop.objects.create(contact=dialog.phone, dialog=dialog)
    Stop.objects.filter(pk=row.pk).update(created_at=timezone.now() - timedelta(days=days))


def consent(row):
    row.refresh_from_db()
    return row.mailing_consent, bool(row.mailing_consent_at), row.mailing_consent_by_id


def test_a_card_with_a_consent_merges_and_comes_back(pair, make_user):
    """Слияние карточки с согласием падало: дату согласия нельзя было записать в снимок."""
    kept, gone = pair
    user = make_user()
    agreed(gone, 2, user)
    dedup.merge(kept, gone)
    assert consent(kept) == (True, True, user.pk)
    back = dedup.undo(MergeRecord.objects.get().pk)
    assert consent(back) == (True, True, user.pk)
    assert consent(kept) == (False, False, None)


@pytest.mark.parametrize(("stopped", "left"), [(1, False), (9, True)])
def test_the_last_word_of_the_client_decides_the_consent(pair, line, stopped, left):
    """«Стоп» на номере убранной карточки останавливал только этот номер."""
    kept, gone = pair
    agreed(kept, 5)
    stop(line, gone, stopped)
    dedup.merge(kept, gone)
    assert consent(kept)[0] is left
    dedup.undo(MergeRecord.objects.get().pk)
    assert consent(kept)[:2] == (True, True)


def test_a_stop_in_a_personal_chat_is_not_about_ads(pair, line):
    """Личный диалог сотрудника CRM не читает: слово «стоп» в нём — не отказ от рассылок."""
    kept, gone = pair
    agreed(kept, 5)
    stop(line, gone, 1)
    for mark in ("is_personal", "is_staff"):
        Dialog.objects.update(**{"is_personal": False, "is_staff": False, mark: True})
        dedup.merge(kept, gone)
        assert consent(kept)[0] is True
        gone = dedup.undo(MergeRecord.objects.get(undone_at=None).pk)


def test_a_consent_changed_after_the_merge_stays(pair):
    kept, gone = pair
    agreed(gone, 2)
    dedup.merge(kept, gone)
    clients.set_consent(kept.pk, False, actor=None)
    clients.set_consent(kept.pk, True, actor=None)
    dedup.undo(MergeRecord.objects.get().pk)
    assert consent(kept)[0] is True


def test_a_refusal_written_by_an_employee_is_the_last_word_too(pair):
    """Сотрудник снял согласие вчера, на второй карточке оно с прошлой недели."""
    kept, gone = pair
    agreed(gone, 5)
    clients.set_consent(kept.pk, True, actor=None)
    clients.set_consent(kept.pk, False, actor=None)
    dedup.merge(kept, gone)
    assert consent(kept)[0] is False
    dedup.undo(MergeRecord.objects.get().pk)
    assert consent(kept)[0] is False
    assert Client.objects.get(name="ИП Колос").mailing_consent is True


def test_a_refusal_given_before_the_merge_belongs_to_its_own_card(pair):
    kept, gone = pair
    agreed(kept, 5)
    clients.set_consent(gone.pk, True, actor=None)
    clients.set_consent(gone.pk, False, actor=None)
    dedup.merge(kept, gone)
    assert consent(kept)[0] is False
    back = dedup.undo(MergeRecord.objects.get().pk)
    assert (consent(kept)[0], back.mailing_consent) == (True, False)


def test_a_refusal_of_the_common_card_holds_for_both(pair, line):
    kept, gone = pair
    agreed(kept, 5)
    agreed(gone, 4)
    dedup.merge(kept, gone)
    clients.set_consent(kept.pk, False, actor=None)
    back = dedup.undo(MergeRecord.objects.get().pk)
    assert (consent(kept)[0], back.mailing_consent) == (False, False)


@pytest.fixture
def chain(db, line):
    """«Б» слили в «А», потом «А» — в «Д». Ответ: функция, которая отменяет оба слияния."""

    def make(*, stopped=False):
        first, second, last = card("А"), card("Б"), card("Д")
        agreed(first, 5)
        agreed(second, 4)
        if stopped:
            stop(line, second, 1)
        dedup.merge(first, second)
        early = MergeRecord.objects.get()
        dedup.merge(last, first)
        late = MergeRecord.objects.exclude(pk=early.pk).get()
        return first, last, lambda: dedup.undo(late.pk), lambda: dedup.undo(early.pk)

    return make


def agree_now():
    return sorted(Client.objects.filter(mailing_consent=True).values_list("name", flat=True))


@pytest.mark.parametrize("stopped", [False, True])
def test_a_refusal_survives_both_undos(chain, stopped):
    """Клиент отказался в «Д». Журнал «А» и «Б» об этом не знал, и согласие «Б» возвращалось."""
    _first, last, undo_late, undo_early = chain(stopped=stopped)
    clients.set_consent(last.pk, True, actor=None)
    clients.set_consent(last.pk, False, actor=None)
    undo_late()
    undo_early()
    assert agree_now() == []


def test_a_new_consent_after_the_refusal_is_only_for_its_card(chain):
    first, last, undo_late, undo_early = chain()
    clients.set_consent(last.pk, False, actor=None)
    undo_late()
    clients.set_consent(first.pk, True, actor=None)
    undo_early()
    assert agree_now() == ["А"]


def test_a_consent_lost_in_another_merge_does_not_come_back(db, line):
    """Согласие общей карточки снял «стоп» третьей: в журнале отказа нет, вернуть его некому."""
    first, second, other = card("А"), card("Б"), card("Д")
    agreed(first, 5)
    agreed(second, 4)
    stop(line, other, 1)
    dedup.merge(first, second)
    early = MergeRecord.objects.get()
    dedup.merge(first, other)
    assert agree_now() == []
    dedup.undo(early.pk)
    assert agree_now() == []


def test_a_consent_given_again_to_the_common_card_is_not_given_to_the_other(pair):
    """Отказ и новое согласие в общей карточке: старое согласие второй отказа не переживает."""
    kept, gone = pair
    agreed(kept, 5)
    agreed(gone, 4)
    dedup.merge(kept, gone)
    clients.set_consent(kept.pk, False, actor=None)
    clients.set_consent(kept.pk, True, actor=None)
    back = dedup.undo(MergeRecord.objects.get().pk)
    assert (consent(kept)[0], back.mailing_consent) == (True, False)


def test_a_refusal_of_a_card_merged_earlier_is_remembered(pair):
    kept, gone = pair
    third = Client.objects.create(name="Третья")
    clients.set_consent(third.pk, True, actor=None)
    clients.set_consent(third.pk, False, actor=None)
    dedup.merge(gone, third)
    agreed(kept, 5)
    dedup.merge(kept, gone)
    assert consent(kept)[0] is False


def test_a_stop_said_while_the_consent_was_off_holds_after_the_undo(pair, line):
    kept, gone = pair
    agreed(kept, 5)
    agreed(gone, 4)
    stop(line, gone, 3)
    dedup.merge(kept, gone)
    assert consent(kept)[0] is False
    stop(line, kept, 1)
    MergeRecord.objects.update(created_at=timezone.now() - timedelta(days=2))
    back = dedup.undo(MergeRecord.objects.get().pk)
    assert (consent(kept)[0], back.mailing_consent) == (False, False)


@pytest.mark.parametrize(("role", "spread"), [(Role.MANAGER, False), (Role.SALES_HEAD, True)])
def test_an_answer_of_a_manager_does_not_close_the_question_of_the_head(db, make_user, role,
                                                                        spread):  # fmt: skip
    """У общей карточки и у «Д» 2 разных менеджера: такой вопрос решает руководитель (D-204)."""
    first, second = card("А", manager_name="Тимур"), card("Б")
    other = card("Д", manager_name="Айгуль")
    row = different(second, other)
    ClientPair.objects.filter(pk=row.pk).update(decided_by=make_user(role=role))
    dedup.merge(first, second)
    assert (frozenset("АД") in answers()) is spread
    # Своей карточке ответ возвращается в любом случае.
    dedup.undo(MergeRecord.objects.get().pk)
    assert frozenset("БД") in answers()


def test_an_answer_returns_to_a_new_pair_by_the_same_rule(db, make_user):
    """Пока карточка была общей, «Д» слили с «Е» другого менеджера: ответ о «Д» — не о «Е»."""
    first, second, other = card("А"), card("Б", manager_name="Тимур"), card("Д")
    row = different(second, other)
    ClientPair.objects.filter(pk=row.pk).update(decided_by=make_user())
    dedup.merge(first, second)
    entry = MergeRecord.objects.get()
    dedup.merge(card("Е", manager_name="Айгуль"), other)
    dedup.undo(entry.pk)
    assert frozenset("БЕ") not in answers()


def test_two_consents_keep_the_later_one(pair):
    kept, gone = pair
    agreed(kept, 5)
    agreed(gone, 1)
    dedup.merge(kept, gone)
    kept.refresh_from_db()
    assert timezone.now() - kept.mailing_consent_at < timedelta(days=2)
