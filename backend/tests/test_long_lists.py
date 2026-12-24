"""Длинные списки (T62, круг 51). Список отдаёт первые строки, а число рядом — полное.

Воронка показывала 50 сделок из 86 и молчала об остальных, «Мой день» писал 50 вместо 86,
в «Складе» и «Претензиях» старые записи было не открыть."""

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.campaigns.models import Campaign
from apps.channels.models import Channel, Dialog, Message
from apps.claims.models import Claim
from apps.clients.models import Client
from apps.deals.models import Deal, Rhythm, Task
from apps.demand.models import Ask
from apps.orders.models import Order
from apps.reports import export as report_file
from apps.reports import service as reports
from apps.samples.models import SampleRequest

from .conftest import do_login

MANY = 60
V1 = "/api/v1"


@pytest.fixture
def owner(make_user):
    return make_user(email="owner@example.kz", role=Role.PLATFORM_OWNER)


@pytest.fixture
def people(db):
    return Client.objects.bulk_create(
        Client(name=f"Проба {number:02}", name_key=f"проба {number:02}") for number in range(MANY)
    )


@pytest.fixture
def page(client, owner):
    do_login(client, email=owner.email)

    def read(path, **filters):
        answer = client.get(f"{V1}{path}", filters)
        assert answer.status_code == 200, answer.content
        return answer.json()

    def refuses(path, **filters):
        return client.get(f"{V1}{path}", filters).status_code == 422

    read.refuses = refuses
    return read


def deals(people, owner, **fields):
    now = timezone.now()
    base = {"funnel": "new_client", "stage": "new", "owner": owner, "stage_at": now, **fields}
    return Deal.objects.bulk_create(Deal(client=person, **base) for person in people)


def size(rows):
    return len(rows)


def test_funnel_column_gives_as_many_deals_as_asked(page, people, owner):
    deals(people, owner)

    def column(**filters):
        first = page("/deals/board", scope="all", **filters)["stages"][0]
        assert first["total"] == MANY
        return size(first["deals"])

    assert [column(), column(limit=100), column(limit=7)] == [50, MANY, 7]
    assert page.refuses("/deals/board", limit=0) and page.refuses("/deals/board", limit=501)


def test_day_lists_are_cut_but_their_numbers_are_whole(page, people, owner):
    now = timezone.now()
    made = deals(people, owner)
    # Лид без задачи стоит в 2 списках: «Новые лиды» и «Сделки без задачи».
    late = deals(people, owner, funnel="growth", stage="idea")
    Task.objects.bulk_create(
        Task(deal=deal, assignee=owner, title="Проба", due_at=now - timedelta(days=1))
        for deal in late
    )
    Rhythm.objects.bulk_create(
        Rhythm(client=person, owner=owner, status="risk", ratio=2, interval_days=5, orders=3,
               threshold_days=9, days=12, last_order_on=now.date(), expected_on=now.date())
        for person in people
    )  # fmt: skip
    # Срок заказа по ритму подошёл: ещё столько же клиентов.
    regular = Client.objects.bulk_create(
        Client(name=f"Ритм {number:02}", name_key=f"ритм {number:02}") for number in range(MANY)
    )
    Rhythm.objects.bulk_create(
        Rhythm(client=person, owner=owner, status="active", ratio=1, interval_days=5, orders=3,
               threshold_days=9, days=5, last_order_on=now.date(), expected_on=now.date())
        for person in regular
    )  # fmt: skip
    day = page("/deals/my-day")
    names = ("overdue", "today", "leads", "idle", "due", "risk")
    assert {name: size(day[name]) for name in names} == {
        "overdue": 50, "today": 0, "leads": 50, "idle": 50, "due": 50, "risk": 50,
    }  # fmt: skip
    assert day["totals"] == {
        "overdue": MANY, "today": 0, "leads": MANY, "terms": 0, "free": 0, "idle": MANY,
        "due": MANY, "risk": MANY,
    }  # fmt: skip
    whole = page("/deals/my-day", limit=100)
    assert {size(whole[name]) for name in names if name != "today"} == {MANY}
    assert whole["totals"] == day["totals"] and size(made) == MANY
    assert page.refuses("/deals/my-day", limit=501)


def orders(people, owner, **fields):
    now = timezone.now()
    return Order.objects.bulk_create(
        Order(client=person, owner=owner, stage_at=now, **fields) for person in people
    )


def test_stock_shows_every_shipped_order(page, people, owner):
    orders(people, owner, stage="closed", shipped_at=timezone.now())
    first = page("/stock/orders", view="done")
    assert (size(first["items"]), first["counts"]["done"]) == (50, MANY)
    assert size(page("/stock/orders", view="done", limit=100)["items"]) == MANY
    assert page.refuses("/stock/orders", view="done", limit=501)


def test_stage_board_of_orders_can_ask_for_more(page, people, owner):
    orders(people, owner, stage="payment")
    first = page("/orders/list", stage="payment")
    assert (size(first["items"]), first["total"]) == (50, MANY)
    assert size(page("/orders/list", stage="payment", limit=100)["items"]) == MANY
    assert page.refuses("/orders/list", limit=501) and page.refuses("/orders/list", offset=-1)


def test_waiting_orders_are_counted_whole(page, people, owner):
    """«Ждут вас» считает длину списка: предел в 50 прятал и заказы, и их число."""
    orders(people, owner, stage="payment")
    assert size(page("/orders/attention")) == MANY
    assert page("/orders/counts")["attention"] == MANY


def test_samples_claims_and_campaigns_give_the_rest(page, people, owner):
    SampleRequest.objects.bulk_create(
        SampleRequest(client=deal.client, deal=deal, owner=owner)
        for deal in deals(people, owner, stage="samples")
    )
    wrong = deals(people, owner, funnel="claim", stage="accepted")
    Claim.objects.bulk_create(Claim(deal=deal, problem="Проба") for deal in wrong)
    channel = Channel.objects.create(title="Проба", code="long-lists")
    Campaign.objects.bulk_create(
        Campaign(name=f"Проба {number}", segment="all", channel=channel, text="Проба")
        for number in range(MANY)
    )
    lists = [
        ("/samples", {"view": "requested"}),
        ("/stock/samples", {"view": "requested"}),
        ("/claims", {"view": "accepted"}),
        ("/campaigns", {"status": "draft"}),
    ]
    for path, filters in lists:
        first = page(path, **filters)
        assert (path, size(first["items"])) == (path, 50)
        assert (path, *{first["counts"][key] for key in filters.values()}) == (path, MANY)
        assert size(page(path, **filters, limit=100)["items"]) == MANY
        assert page.refuses(path, **filters, limit=501)


def test_report_table_says_how_many_rows_are_hidden(monkeypatch, owner):
    """«Без отгрузок 90 дней» показывала 30 товаров из 104 без единого слова."""
    rows = [{"product": str(number)} for number in range(400)]
    tables = [
        {"key": "still", "columns": [], "rows": rows},
        {"key": "top", "columns": [], "rows": rows[:12], "limit": 10},
        {"key": "lost", "columns": [], "rows": rows[:3]},
    ]
    monkeypatch.setattr(
        reports, "_products", lambda *args: {"tiles": [], "bars": [], "tables": tables}
    )
    shown = reports.panel(owner, "products")["tables"]
    assert [(table["key"], size(table["rows"]), table["total"]) for table in shown] == [
        ("still", 300, 400),
        ("top", 10, 12),
        ("lost", 3, 3),
    ]
    assert all(set(table) == {"key", "columns", "rows", "total"} for table in shown)
    # В Excel уходят все строки: файл берут, чтобы видеть список целиком.
    built = {}
    monkeypatch.setattr(report_file, "build", lambda data, *args, **kw: built.update(data) or b"")
    reports.export(owner, "products")
    assert [size(table["rows"]) for table in built["tables"]] == [400, 12, 3]


def test_every_question_about_goods_is_counted(page, people):
    """«Спросили, а товара нет»: экран показывает 3 вопроса и число остальных. Предел был 20."""
    line = Channel.objects.create(title="Проба", code="long-asks")
    talks = Dialog.objects.bulk_create(
        Dialog(channel=line, chat_id=f"проба-{person.pk}", client=person) for person in people
    )
    words = Message.objects.bulk_create(
        Message(dialog=talk, direction="in", origin="client", text="Есть мука?",
                sent_at=timezone.now())
        for talk in talks
    )  # fmt: skip
    Ask.objects.bulk_create(Ask(message=word, name="мука") for word in words)
    assert size(page("/demand/asks")) == MANY
