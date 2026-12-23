"""Очистка демо-данных перед запуском (T70): демо уходит целиком, настоящее остаётся."""

from datetime import date
from decimal import Decimal

import pytest
from django.core.management import CommandError, call_command
from django.utils import timezone

from apps.accounts.models import User
from apps.channels.models import Channel, Dialog, Message
from apps.claims.models import Claim
from apps.clients.management.commands import remove_demo
from apps.clients.models import Client, Contact
from apps.deals.models import Deal, Task
from apps.orders.models import Line, Order
from apps.plans.models import Line as Goal
from apps.plans.models import Plan
from apps.samples.models import SampleRequest

from .test_orders import cafe, kinds, people, shop  # noqa: F401

MODELS = (Client, Contact, Order, Line, Deal, Task, SampleRequest, Claim, Channel, Dialog,
          Message, Goal, Plan)  # fmt: skip


def life(client, owner, product, code, month):
    """Всё, что у клиента бывает: заказ и его повтор, сделка, образцы, претензия, переписка."""
    now = timezone.now()
    order = {"client": client, "owner": owner, "created_by": owner, "stage_at": now}
    first = Order.objects.create(**order)
    for number, row in enumerate((first, Order.objects.create(**order, repeat_of=first))):
        Line.objects.create(order=row, position=number, product=product, name=product.name,
                            unit="кг", quantity=Decimal(1))  # fmt: skip
    deal, claim = (
        Deal.objects.create(client=client, funnel=funnel, stage=stage, owner=owner, stage_at=now)
        for funnel, stage in (("new_client", "new"), ("claim", "accepted"))
    )
    Task.objects.create(deal=deal, assignee=owner, title="Позвонить", due_at=now)
    SampleRequest.objects.create(client=client, deal=deal, owner=owner)
    Claim.objects.create(deal=claim, order=first)
    channel = Channel.objects.create(code=code, title=code, owner=owner)
    dialog = Dialog.objects.create(channel=channel, chat_id=f"{code}@c.us", client=client)
    Message.objects.create(dialog=dialog, remote_id=f"{code}-1", direction="in", origin="client",
                           text="Здравствуйте", sent_at=now)  # fmt: skip
    plan, _ = Plan.objects.get_or_create(month=month)
    Goal.objects.create(plan=plan, owner=owner, metric="shipped_sum", target=Decimal(1000))


def counts():
    return {model.__name__ + model._meta.app_label: model.objects.count() for model in MODELS}


@pytest.fixture
def shown(people, shop, cafe):  # noqa: F811
    """Настоящий клиент со своей жизнью, затем демо рядом с ним."""
    life(cafe, people["manager"], shop["glaze"], "wa1", date(2026, 11, 1))
    real = counts()
    seller = User.objects.create_user(email="demo-1@demo.local", password=None)
    demo = Client.objects.create(name="Демо: Кафе", name_key="демо: кафе")
    Contact.objects.create(client=demo, phone="+77270000001", kind="office")
    life(demo, seller, shop["glaze"], "demo", date(2026, 12, 1))
    return real


def test_count_alone_changes_nothing(shown, capsys):
    before = counts()
    call_command("remove_demo")
    assert counts() == before != shown
    said = capsys.readouterr().out
    assert "клиенты: 1 из 2" in said and "Ничего не изменено" in said


def test_demo_goes_and_the_real_client_keeps_everything(shown, capsys):
    call_command("remove_demo", "--apply")
    assert counts() == shown  # и месяц плана, где были только демо-цели, ушёл
    # Демо-сотрудник отключён, а не удалён: журнал действий помнит его шаги.
    assert not User.objects.get(email="demo-1@demo.local").is_active
    assert User.objects.filter(is_active=True).count() == User.objects.count() - 1
    assert "Клиентов осталось: 1" in capsys.readouterr().out
    call_command("remove_demo", "--apply")  # второй раз — нечего убирать
    assert counts() == shown


def test_plan_with_real_goals_stays(shown, people):  # noqa: F811
    plan = Plan.objects.get(month=date(2026, 12, 1))
    Goal.objects.create(plan=plan, owner=people["manager"], metric="new_clients", target=3)
    call_command("remove_demo", "--apply")
    assert list(plan.lines.values_list("owner__email", flat=True)) == [people["manager"].email]


@pytest.mark.parametrize("model", [Client, User])
def test_a_real_record_among_the_demo_stops_the_removal(shown, monkeypatch, model):
    honest = remove_demo.dependants
    real = model.objects.exclude(name__startswith="Демо: ").first() if model is Client \
        else model.objects.first()  # fmt: skip

    def spoiled(roots):
        found = honest(roots)
        found[model] = found.get(model, set()) | {real.pk}
        return found

    monkeypatch.setattr(remove_demo, "dependants", spoiled)
    before = counts()
    with pytest.raises(CommandError, match="настоящие записи"):
        call_command("remove_demo", "--apply")
    assert counts() == before


def test_a_failure_in_the_middle_removes_nothing(shown, monkeypatch):
    """Удаление — 1 транзакция: заказы не уходят без клиента."""
    monkeypatch.setattr(remove_demo, "HOLDS", (remove_demo.models.CASCADE,))
    before = counts()
    with pytest.raises(CommandError, match="Не удаляется: клиенты"):
        call_command("remove_demo", "--apply")
    assert counts() == before
