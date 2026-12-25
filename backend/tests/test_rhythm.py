"""Ритм заказов и воронка «Возврат клиента» (S24, D-073); настройка воронок без программиста."""

from datetime import date, datetime, time, timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.catalog.models import Product
from apps.clients.models import Client
from apps.deals import funnels, rhythm, service
from apps.deals.models import Deal, Rhythm, Setting, Task
from apps.jobs.models import Job
from apps.orders.models import Line, Order

from .conftest import do_login, post_json

DEALS = "/api/v1/deals"
CFG = dict(funnels.RHYTHM)
TODAY = date(2026, 12, 1)


@pytest.fixture
def staff(make_user):
    return {
        "manager": make_user(email="m1@example.kz", role=Role.MANAGER, first_name="Тимур"),
        "other": make_user(email="m2@example.kz", role=Role.MANAGER),
        "head": make_user(email="head@example.kz", role=Role.SALES_HEAD),
    }


def login(client, user):
    client.logout()
    do_login(client, email=user.email)


def buy(days, totals=None, groups=None):
    totals = totals or [100] * len(days)
    groups = groups or [()] * len(days)
    return [rhythm.Purchase(TODAY - timedelta(days=ago), Decimal(total), frozenset(group))
            for ago, total, group in zip(days, totals, groups, strict=True)]  # fmt: skip


# --- Ритм: чистые правила ----------------------------------------------------------------------


def test_rhythm_is_the_median_of_the_last_intervals_with_a_clamped_threshold():
    # Заказы каждые 10 дней, последний 5 дней назад: порог 15, клиент активный.
    data = rhythm.compute(buy([55, 45, 35, 25, 15, 5]), TODAY, CFG)
    assert (data["orders"], data["interval_days"], data["threshold_days"]) == (6, 10, 15)
    assert (data["days"], data["status"], data["ratio"]) == (5, "active", Decimal("0.33"))
    assert data["expected_on"] == TODAY + timedelta(days=5)
    # Окно — 6 последних заказов: старый интервал 100 дней ритм не трогает.
    old = rhythm.compute(buy([155, 55, 45, 35, 25, 15, 5]), TODAY, CFG)
    assert old["interval_days"] == 10 and old["orders"] == 7
    # Все интервалы дали бы медиану 50 дней. Последние 6 заказов дают 10.
    many = rhythm.compute(buy([500, 400, 300, 200, 100, 50, 40, 30, 20, 10]), TODAY, CFG)
    assert many["interval_days"] == 10
    # Ритм 2 дня даёт порог не меньше 7. Ритм 80 дней — не больше 90.
    assert rhythm.compute(buy([6, 4, 2]), TODAY, CFG)["threshold_days"] == 7
    assert rhythm.compute(buy([240, 160, 80]), TODAY, CFG)["threshold_days"] == 90
    # 2 покупки в 1 день — 1 заказ для ритма.
    same = rhythm.compute(buy([20, 20, 10]), TODAY, CFG)
    assert (same["orders"], same["threshold_days"]) == (2, 30)  # 1–2 заказа — порог 30
    assert rhythm.compute([], TODAY, CFG) is None


@pytest.mark.parametrize(
    ("ago", "status"),
    [(29, "active"), (30, "risk"), (44, "risk"), (45, "high"), (59, "high"), (60, "sleeping"),
     (179, "sleeping"), (180, "lost")],
)  # fmt: skip
def test_status_steps_for_a_client_with_threshold_30(ago, status):
    data = rhythm.compute(buy([ago + 20, ago]), TODAY, CFG)
    assert (data["threshold_days"], data["status"]) == (30, status)


def test_signals_drop_of_the_sum_and_a_group_the_client_stopped_buying():
    days = [60, 50, 40, 30, 20, 10]
    drop = rhythm.signals(buy(days, [100, 100, 100, 60, 70, 70]), CFG)
    assert drop == [{"code": "drop", "usual": "100.00", "now": "66.67"}]
    assert rhythm.signals(buy(days, [100, 100, 100, 71, 71, 71]), CFG) == []
    edge = rhythm.signals(buy(days, [100, 100, 100, 70, 70, 70]), CFG)  # ровно минус 30%
    assert [item["code"] for item in edge] == ["drop"]
    assert rhythm.signals(buy(days[1:], [100, 100, 60, 60, 60]), CFG) == []  # меньше 6 заказов
    glaze = [("Глазурь", "Соль")] * 3 + [("Соль",)] * 3
    assert rhythm.signals(buy(days, groups=glaze), CFG) == [
        {"code": "group", "groups": ["Глазурь"]}
    ]
    twice = [("Глазурь",), ("Глазурь",), ("Соль",), ("Соль",), ("Соль",), ("Соль",)]
    assert rhythm.signals(buy(days, groups=twice), CFG) == []  # 2 заказа — ещё не привычка


# --- Сигнал и сделка «Возврат клиента» ---------------------------------------------------------


@pytest.fixture
def shop(db):
    return Product.objects.create(onec_ref="r-1", code="P-1", name="Проба глазурь",
                                  name_key="проба глазурь", group_name="Глазури",
                                  synced_at=timezone.now())  # fmt: skip


def shipped(cafe, owner, ago, product, total="1000"):
    moment = timezone.make_aware(datetime.combine(timezone.localdate() - timedelta(days=ago),
                                                  time(12, 0)))  # fmt: skip
    order = Order.objects.create(client=cafe, owner=owner, stage="closed", stage_at=moment,
                                 total=Decimal(total), shipped_at=moment,
                                 paid_at=moment)  # fmt: skip
    Line.objects.create(order=order, position=1, product=product, name=product.name,
                        quantity=Decimal(1), amount=Decimal(total))  # fmt: skip
    return order


def test_broken_rhythm_opens_1_return_deal_for_the_last_manager(staff, shop):
    cafe = Client.objects.create(name="Проба кафе", name_key="проба кафе")
    for ago in (70, 60, 50):
        shipped(cafe, staff["other"], ago, shop)
    shipped(cafe, staff["manager"], 40, shop)  # последний заказ вёл Тимур
    row = service.refresh_rhythm(cafe.pk)
    assert (row.interval_days, row.threshold_days, row.days, row.status) == (10, 15, 40, "sleeping")
    assert row.owner == staff["manager"]
    deal = Deal.objects.get(funnel="return")
    assert (deal.stage, deal.owner, deal.client) == ("signal", staff["manager"], cafe)
    assert deal.facts["signals"] == [{"code": "rhythm", "status": "sleeping", "days": 40,
                                      "threshold": 15}]  # fmt: skip
    assert Task.objects.get(deal=deal).kind == "signal"
    service._rhythm_job({})  # повтор не создаёт вторую сделку
    assert Deal.objects.filter(funnel="return").count() == 1
    # Через 5 дней сигнал той же сделки показывает новые дни.
    service.refresh_rhythm(cafe.pk, today=timezone.localdate() + timedelta(days=5))
    deal.refresh_from_db()
    assert deal.facts["signals"][0]["days"] == 45

    # Клиент заказал: сделка «Возврат клиента» получает успех.
    assert service.order_placed(cafe.pk) == deal
    deal.refresh_from_db()
    assert deal.result == "won"
    # Сделка закрыта после последнего заказа: ритм ещё нарушен, но новой сделки нет.
    service.refresh_rhythm(cafe.pk)
    assert Deal.objects.filter(funnel="return").count() == 1
    # Новая отгрузка: ритм снова в норме, сигнала нет.
    shipped(cafe, staff["manager"], 0, shop)
    assert service.refresh_rhythm(cafe.pk).status == "active"
    assert Deal.objects.filter(funnel="return", result="open").count() == 0
    assert AuditLog.objects.filter(action="deals.created", data__funnel="return").count() == 1


def test_active_client_gets_no_deal_and_no_history_removes_the_rhythm(staff, shop):
    cafe = Client.objects.create(name="Проба", name_key="проба")
    order = shipped(cafe, staff["manager"], 3, shop)
    row = service.refresh_rhythm(cafe.pk)
    assert (row.status, row.threshold_days, row.expected_on) == (
        "active", 30, timezone.localdate() + timedelta(days=27)
    )  # fmt: skip
    assert not Deal.objects.filter(funnel="return").exists()
    order.stage = "cancelled"
    order.save()
    assert service.refresh_rhythm(cafe.pk) is None and not Rhythm.objects.exists()
    # Потерянный клиент (180 дней) уходит в кампании возврата, а не в сделку менеджеру.
    old = Client.objects.create(name="Проба старый", name_key="проба старый")
    for ago in (220, 210, 200):
        shipped(old, staff["manager"], ago, shop)
    assert service.refresh_rhythm(old.pk).status == "lost"
    assert not Deal.objects.filter(funnel="return").exists()


def test_shipment_in_the_orders_module_refreshes_the_rhythm(client, staff, shop):
    cafe = Client.objects.create(name="Проба", name_key="проба")
    order = Order.objects.create(client=cafe, owner=staff["manager"], stage="shipment",
                                 stage_at=timezone.now(), paid_at=timezone.now(),
                                 total=Decimal("500"))  # fmt: skip
    from apps.orders import service as orders

    store = staff["manager"]
    store.role = Role.STOREKEEPER
    store.save()
    orders.mark_shipped(store, order.pk)
    assert Rhythm.objects.get(client=cafe).orders == 1


# --- Результат сигнала ----------------------------------------------------------------------


@pytest.fixture
def signal(staff, shop):
    cafe = Client.objects.create(name="Проба пекарня", name_key="проба пекарня")
    for ago in (80, 70, 60):
        shipped(cafe, staff["manager"], ago, shop)
    service.refresh_rhythm(cafe.pk)
    return Deal.objects.get(funnel="return")


def test_manager_closes_a_signal_with_1_of_3_results(client, staff, signal):
    login(client, staff["manager"])
    url = f"{DEALS}/{signal.pk}/outcome"
    soon = (timezone.localdate() + timedelta(days=5)).isoformat()
    for body, code in (
        ({"outcome": "maybe"}, "bad_outcome"),
        ({"outcome": "will_order"}, "bad_date"),
        ({"outcome": "will_order", "on": "2020-01-01"}, "bad_return_date"),
        ({"outcome": "postpone", "on": (timezone.localdate() + timedelta(days=181)).isoformat()},
         "bad_return_date"),
        ({"outcome": "left"}, "bad_reason"),
    ):  # fmt: skip
        assert post_json(client, url, body).json() == {"error": code}, body
    deal = post_json(client, url, {"outcome": "will_order", "on": soon}).json()
    assert (deal["stage"], deal["facts"]["outcome"], deal["facts"]["on"]) == (
        "waiting", "will_order", soon
    )  # fmt: skip
    task = Task.objects.get(deal=signal, state="open")
    assert (task.kind, timezone.localtime(task.due_at).date().isoformat()) == ("waiting", soon)
    later = (timezone.localdate() + timedelta(days=20)).isoformat()
    deal = post_json(client, url, {"outcome": "postpone", "on": later}).json()
    assert deal["stage"] == "signal"
    task = Task.objects.get(deal=signal, state="open")
    assert (task.kind, timezone.localtime(task.due_at).date().isoformat()) == ("signal", later)
    # Каждый записанный результат — сделанная работа менеджера (D-255).
    done = Task.objects.filter(deal=signal, state="done").order_by("done_at")
    assert [(task.kind, task.done_by) for task in done] == [
        ("signal", staff["manager"]), ("waiting", staff["manager"])
    ]  # fmt: skip
    # Этап сделки «Возврат клиента» не меняется кнопкой этапа; руками сделку не создать.
    assert post_json(client, f"{DEALS}/{signal.pk}/stage", {"stage": "waiting"}).json() == {
        "error": "bad_stage"
    }
    gone = post_json(client, url, {"outcome": "left", "reason": "stayed_with_supplier",
                                   "note": "Берёт у соседа"}).json()  # fmt: skip
    assert (gone["result"], gone["lost_reason"]) == ("lost", "stayed_with_supplier")
    assert AuditLog.objects.filter(action="deals.outcome").count() == 2
    made = post_json(client, DEALS, {"funnel": "return", "name": "Х", "phone": "87010000009"})
    assert made.json() == {"error": "bad_funnel"}


def test_signal_is_closed_by_a_result_not_by_done(client, staff, signal):
    """«Готово» прятало клиента: почему он не заказывает, не узнавал никто (T62, круг 75)."""
    login(client, staff["manager"])
    task = Task.objects.get(deal=signal, state="open")
    done = f"{DEALS}/tasks/{task.pk}/done"
    answer = post_json(client, done)
    assert (answer.status_code, answer.json()) == (422, {"error": "outcome_required"})
    soon = (timezone.localdate() + timedelta(days=5)).isoformat()
    post_json(client, f"{DEALS}/{signal.pk}/outcome", {"outcome": "will_order", "on": soon})
    task = Task.objects.get(deal=signal, state="open")
    assert post_json(client, f"{DEALS}/tasks/{task.pk}/done").status_code == 422
    # Свою задачу в той же сделке человек закрывает сам.
    post_json(
        client, f"{DEALS}/{signal.pk}/tasks", {"title": "Позвонить", "due_at": f"{soon}T10:00"}
    )
    own = Task.objects.get(deal=signal, title="Позвонить")
    assert post_json(client, f"{DEALS}/tasks/{own.pk}/done").status_code == 200


def test_client_with_an_agreement_leaves_the_top_of_the_risk_list(client, staff, shop, signal):
    """РОП и менеджер видят, с кем уже договорились, и сначала — кому ещё не звонили."""
    quiet = Client.objects.create(name="Проба тихий", name_key="проба тихий")
    for ago in (54, 44, 34):
        shipped(quiet, staff["manager"], ago, shop)
    service.refresh_rhythm(quiet.pk)
    login(client, staff["manager"])

    def risk():
        rows = client.get(f"{DEALS}/my-day").json()["risk"]
        return [(row["client"], row["agreed"] and row["agreed"]["outcome"]) for row in rows]

    first = signal.client.name
    assert risk() == [(first, None), ("Проба тихий", None)]
    today = timezone.localdate()
    url = f"{DEALS}/{signal.pk}/outcome"
    post_json(client, url, {"outcome": "postpone", "on": today.isoformat()})
    assert risk() == [("Проба тихий", None), (first, "postpone")]
    listed = client.get("/api/v1/clients", {"kind": "risk"}).json()["items"]
    assert [row["name"] for row in listed] == ["Проба тихий", first]
    found = client.get("/api/v1/clients", {"kind": "risk", "q": "проба"}).json()["items"]
    assert [row["name"] for row in found] == ["Проба тихий", first]
    assert {row["name"]: row["rhythm"]["agreed"] for row in listed} == {
        first: {"outcome": "postpone", "on": today.isoformat()}, "Проба тихий": None,
    }  # fmt: skip
    # День прошёл: клиента пора спросить снова.
    signal.refresh_from_db()
    signal.facts["on"] = (today - timedelta(days=1)).isoformat()
    signal.save()
    assert risk() == [(first, None), ("Проба тихий", None)]


def test_order_not_shipped_yet_gives_no_signal(client, staff, shop):
    """Заказ в резерве, а CRM просила выяснить, почему клиент не покупает (T62, круг 75)."""
    cafe = Client.objects.create(name="Проба ждёт", name_key="проба ждёт")
    for ago in (70, 60, 50):
        shipped(cafe, staff["manager"], ago, shop)
    order = Order.objects.create(client=cafe, owner=staff["manager"], stage="reserve",
                                 stage_at=timezone.now())  # fmt: skip
    assert service.refresh_rhythm(cafe.pk).status == "sleeping"
    assert not Deal.objects.filter(funnel="return").exists()
    login(client, staff["manager"])
    risk = client.get(f"{DEALS}/my-day").json()["risk"]
    assert [row["agreed"] for row in risk] == [{"outcome": "ordered", "on": None}]
    # Товар уже у клиента, осталась оплата: заказ прошлый, сигнал нужен.
    long_ago = timezone.now() - timedelta(days=50)
    Order.objects.filter(pk=order.pk).update(stage="payment", shipped_at=long_ago)
    service.refresh_rhythm(cafe.pk)
    assert Deal.objects.filter(funnel="return").count() == 1
    Deal.objects.all().delete()
    Order.objects.filter(pk=order.pk).update(shipped_at=None)
    # Заказ не подтвердили: клиент остался без товара, сигнал нужен.
    for stage in ("draft", "check", "cancelled"):
        Order.objects.filter(pk=order.pk).update(stage=stage)
        service.refresh_rhythm(cafe.pk)
        assert Deal.objects.filter(funnel="return").count() == 1, stage
        Deal.objects.all().delete()


def test_outcome_is_only_for_the_return_funnel(client, staff, signal):
    login(client, staff["manager"])
    lead = post_json(client, DEALS, {"name": "Лид", "phone": "87010000001"}).json()
    soon = (timezone.localdate() + timedelta(days=1)).isoformat()
    answer = post_json(client, f"{DEALS}/{lead['id']}/outcome", {"outcome": "postpone", "on": soon})
    assert answer.json() == {"error": "bad_funnel"}
    login(client, staff["other"])  # чужая сделка не видна
    assert post_json(client, f"{DEALS}/{signal.pk}/outcome",
                     {"outcome": "postpone", "on": soon}).status_code == 404  # fmt: skip


def test_my_day_lists_clients_due_today_and_clients_at_risk(client, staff, shop, signal):
    cafe = Client.objects.create(name="Проба ритм", name_key="проба ритм")
    for ago in (30, 20, 10):
        shipped(cafe, staff["manager"], ago, shop)
    service.refresh_rhythm(cafe.pk)  # ритм 10 дней, ожидаемый заказ сегодня
    late = Client.objects.create(name="Проба опоздал", name_key="проба опоздал")
    for ago in (32, 22, 12):
        shipped(late, staff["manager"], ago, shop)
    service.refresh_rhythm(late.pk)  # заказ ждали 2 дня назад, порог 15 ещё не пройден
    login(client, staff["manager"])
    day = client.get(f"{DEALS}/my-day").json()
    assert [row["client"] for row in day["due"]] == ["Проба опоздал", "Проба ритм"]
    assert [(row["client"], row["status"]) for row in day["risk"]] == [
        ("Проба пекарня", "sleeping")
    ]
    login(client, staff["other"])
    assert client.get(f"{DEALS}/my-day").json()["risk"] == []
    login(client, staff["head"])
    assert len(client.get(f"{DEALS}/my-day?scope=all").json()["risk"]) == 1


# --- Настройки воронок ----------------------------------------------------------------------


def test_sales_head_changes_a_stage_deadline_and_the_rhythm(client, staff, at_noon):
    login(client, staff["manager"])
    view = client.get(f"{DEALS}/settings").json()
    assert view["can_edit"] is False
    assert view["limits"]["min_days"] == [1, 60] and view["limits"]["factor"] == [1.0, 3.0]
    assert set(view["limits"]) == set(view["rhythm"])
    first = next(
        row for row in view["stages"] if (row["funnel"], row["stage"]) == ("new_client", "new")
    )
    assert first == {"funnel": "new_client", "stage": "new", "default": 15, "minutes": 15}
    assert post_json(client, f"{DEALS}/settings", {"stages": []}).status_code == 403

    login(client, staff["head"])
    for body in (
        {"stages": [{"funnel": "new_client", "stage": "nope", "minutes": 5}]},
        {"stages": [{"funnel": "new_client", "stage": "new", "minutes": 0}]},
        {"stages": [{"funnel": "new_client", "stage": "new", "minutes": 90 * 1440 + 1}]},
        {"rhythm": {"factor": "0.9"}},
        {"rhythm": {"factor": "1.55"}},
        {"rhythm": {"factor": "много"}},
        {"rhythm": {"min_days": 0}},
        {"rhythm": {"min_days": 50, "max_days": 40}},
        # «Потерян» не раньше порога: иначе сигнала «под риском» не будет (T62, круг 121).
        {"rhythm": {"lost_days": 90}},
        {"rhythm": {"max_days": 180}},
        {"rhythm": {"new_days": 100, "lost_days": 100}},
        {"rhythm": {"window": 2}},
        {"rhythm": {"color": 1}},
    ):
        assert post_json(client, f"{DEALS}/settings", body).json() == {"error": "bad_setting"}, body
    # Срок этапа ритма не касается: пересчитывать клиентов незачем.
    queued = Job.objects.filter(kind=service.RHYTHM_JOB, state="queued")
    queued.delete()
    post_json(client, f"{DEALS}/settings",
              {"stages": [{"funnel": "new_client", "stage": "new", "minutes": 20}]})  # fmt: skip
    assert not queued.exists()
    body = {"stages": [{"funnel": "new_client", "stage": "new", "minutes": 30},
                       {"funnel": "new_client", "stage": "terms", "minutes": None}],
            "rhythm": {"factor": "2.0", "new_days": 45, "lost_days": 91}}  # fmt: skip
    view = post_json(client, f"{DEALS}/settings", body).json()
    first = next(
        row for row in view["stages"] if (row["funnel"], row["stage"]) == ("new_client", "new")
    )
    assert first["minutes"] == 30 and view["rhythm"]["factor"] == "2.0"
    assert view["rhythm"]["new_days"] == 45
    log = AuditLog.objects.filter(action="deals.settings_changed").latest("id")
    assert log.data["stage:new_client:new"] == {"before": 20, "after": 30}
    # Новый порог действует сразу, а не через 6 часов (T62). 2 правки подряд — 1 пересчёт.
    assert queued.count() == 1
    post_json(client, f"{DEALS}/settings", {"rhythm": {"new_days": 46}})
    post_json(client, f"{DEALS}/settings", {"rhythm": {"new_days": 45}})
    assert queued.count() == 1
    assert service.stage_minutes("new_client", "terms") is None  # этап без срока
    meta = client.get(f"{DEALS}/meta").json()
    stage = meta["funnels"][0]["stages"][0]
    assert (stage["code"], stage["minutes"]) == ("new", 30) and meta["system_funnels"] == [
        "return",
        "complaint",
    ]  # сделки «Возврат клиента» ведёт ритм, «Рекламация» — раздел «Претензии»
    # Новый лид получает срок из настройки.
    lead = post_json(client, DEALS, {"name": "Лид", "phone": "87010000002"}).json()
    task = Task.objects.get(deal_id=lead["id"])
    assert timedelta(minutes=29) < task.due_at - timezone.now() <= timedelta(minutes=30)
    assert rhythm.compute(buy([60, 40, 20]), TODAY, service.rhythm_config())["threshold_days"] == 40
    # Стартовое значение — строка настройки уходит.
    body = {"stages": [{"funnel": "new_client", "stage": "new", "minutes": 15}],
            "rhythm": {"factor": "1.5"}}  # fmt: skip
    post_json(client, f"{DEALS}/settings", body)
    assert set(Setting.objects.values_list("key", flat=True)) == {
        "stage:new_client:terms", "rhythm:new_days", "rhythm:lost_days"
    }  # fmt: skip


# --- Ритм по продажам 1С (A-045) ---------------------------------------------------------------


def sold_in_1c(cafe, ago, total="1000", product=None, ref=None):
    """Проведённая реализация 1С клиента: контрагент связан с клиентом по БИН."""
    from apps.ledger.models import Counterparty, Sale, SaleLine

    party, _ = Counterparty.objects.get_or_create(
        onec_ref=f"party-{cafe.pk}", defaults={"name": cafe.name, "client": cafe}
    )
    sale = Sale.objects.create(onec_ref=ref or f"sale-{cafe.pk}-{ago}", kind=Sale.Kind.SALE,
                               day=timezone.localdate() - timedelta(days=ago), counterparty=party,
                               total=Decimal(total), digest="x")  # fmt: skip
    if product is not None:
        SaleLine.objects.create(
            sale=sale, line=1, product_ref=product.onec_ref, product=product,
            quantity=Decimal(1), revenue=Decimal(total), vat=0, cost=0,
        )  # fmt: skip
    return sale


def test_client_with_only_1c_sales_gets_a_rhythm_and_a_return_deal(staff, shop):
    cafe = Client.objects.create(name="Проба 1С", name_key="проба 1с")
    for ago in (70, 60, 50, 40):
        sold_in_1c(cafe, ago, product=shop)
    from apps.ledger.models import Sale

    party = Sale.objects.first().counterparty
    Sale.objects.create(onec_ref="ret-1", kind=Sale.Kind.RETURN, day=timezone.localdate(),
                        counterparty=party, total=-500, digest="r")  # fmt: skip
    from apps.orders import service as orders

    assert cafe.pk in orders.purchase_clients()
    row = service.refresh_rhythm(cafe.pk)
    # Возврат сегодня — не покупка: клиент спит 40 дней при ритме 10.
    assert (row.orders, row.interval_days, row.days, row.status) == (4, 10, 40, "sleeping")
    assert Deal.objects.get(funnel="return").client == cafe
    history = orders.purchases(cafe.pk)
    assert history[-1]["groups"] == frozenset({"Глазури"})


@pytest.mark.parametrize("since", [True, False])
def test_sale_in_1c_closes_the_return_deal(staff, shop, since):
    """Клиент купил через 1С без заказа CRM, а CRM просила менеджера выяснять, почему он не
    покупает (T62, круг 75)."""
    cafe = Client.objects.create(name="Проба 1С", name_key="проба 1с")
    for ago in (70, 60, 50, 40):
        sold_in_1c(cafe, ago, product=shop)
    service.refresh_rhythm(cafe.pk)
    deal = Deal.objects.get(funnel="return")
    assert deal.facts["since"] == (timezone.localdate() - timedelta(days=40)).isoformat()
    if not since:  # сделка до D-262
        deal.facts.pop("since")
        deal.save()
    service.refresh_rhythm(cafe.pk)
    deal.refresh_from_db()
    assert deal.result == "open"
    # Продажу 1С провели вчерашним днём: день сделки позже дня покупки.
    sold_in_1c(cafe, 1, product=shop)
    service.refresh_rhythm(cafe.pk)
    deal.refresh_from_db()
    assert (deal.result, deal.tasks.filter(state="open").count()) == ("won", 0)
    assert AuditLog.objects.get(action="deals.won").data == {"funnel": "return", "by": "sale"}
    assert Deal.objects.filter(funnel="return").count() == 1


@pytest.mark.parametrize("since", [True, False])
def test_purchase_closes_the_old_signal_even_when_a_new_one_is_found(staff, shop, since):
    """Покупка была, но сумма упала вдвое: прошлый сигнал закрыт, новый ждёт следующей проверки."""
    cafe = Client.objects.create(name="Проба 1С", name_key="проба 1с")
    for ago in (80, 70, 60, 50, 40):
        sold_in_1c(cafe, ago, product=shop)
    service.refresh_rhythm(cafe.pk)
    deal = Deal.objects.get(funnel="return")
    facts = {"since": deal.facts["since"]} if since else {}
    # Со днём прошлой покупки день самой сделки не важен.
    created = timezone.now() - timedelta(days=0 if since else 9)
    Deal.objects.update(facts=facts, created_at=created)
    sold_in_1c(cafe, 8, total="10", product=shop)
    row = service.refresh_rhythm(cafe.pk)
    assert row.status == "active" and row.signals
    deal.refresh_from_db()
    assert deal.result == "won" and Deal.objects.count() == 1
    assert deal.facts == facts  # закрытая сделка новых сигналов не получает


def test_order_already_in_1c_is_counted_once(staff, shop):
    from apps.orders import service as orders

    cafe = Client.objects.create(name="Проба", name_key="проба")
    # Заказы «с документами» на 30 и 20 дней есть в 1С реализациями: считаются 1 раз.
    shipped(cafe, staff["other"], 30, shop)
    shipped(cafe, staff["other"], 20, shop)  # день последней реализации 1С
    sold_in_1c(cafe, 30)
    sold_in_1c(cafe, 20)
    plain = shipped(cafe, staff["other"], 25, shop)
    Order.objects.filter(pk=plain.pk).update(docs=Order.Docs.WITHOUT)  # не идёт в 1С
    shipped(cafe, staff["manager"], 5, shop)  # 1С ещё не прочитана после отгрузки
    history = orders.purchases(cafe.pk)
    assert [(timezone.localdate() - item["day"]).days for item in history] == [30, 25, 20, 5]
    # У реализации 1С ответственный — менеджер последнего заказа CRM.
    mine, other = staff["manager"].pk, staff["other"].pk
    assert [item["owner_id"] for item in history] == [mine, other, mine, mine]


# --- Передача работы: клиент остаётся у нового сотрудника (T62, круг 61) -----------------------


@pytest.mark.parametrize("in_1c", [False, True])
def test_handed_client_stays_with_the_new_manager_until_a_new_order(staff, shop, in_1c):
    from apps.orders import service as orders

    m1, m2, third = staff["other"], staff["manager"], staff["head"]
    cafe = Client.objects.create(name="Проба", name_key="проба")
    for ago in (30, 20, 10):
        shipped(cafe, m1, ago, shop)
    assert service.refresh_rhythm(cafe.pk).owner == m1
    before = timezone.now()
    service.transfer_work(third, m1.pk, m2.pk)
    owner, at = service.handed_clients([cafe.pk])[cafe.pk]
    assert owner == m2.pk and before <= at <= timezone.now()
    if in_1c:
        sold_in_1c(cafe, 5)  # продажа мимо CRM: менеджера у неё нет, клиент остаётся у нового
    # Пересчёт раз в 6 часов раньше возвращал клиента прежнему менеджеру.
    assert service.refresh_rhythm(cafe.pk).owner == m2
    assert orders.client_owners([cafe.pk]) == {cafe.pk: m2.pk}
    # Бонус за прошлые продажи считается по заказу: передача его не меняет.
    assert orders.client_owners([cafe.pk], by_order=True) == {cafe.pk: m1.pk}
    # Новый заказ снова решает, чей это клиент.
    shipped(cafe, third, 0, shop)
    assert orders.client_owners([cafe.pk]) == {cafe.pk: third.pk}  # до пересчёта ритма
    assert service.refresh_rhythm(cafe.pk).owner == third


def test_system_task_goes_to_a_person_who_works(staff):
    cafe = Client.objects.create(name="Проба", name_key="проба")
    row = Deal.objects.create(client=cafe, funnel="return", stage="signal", owner=staff["other"],
                              stage_at=timezone.now())  # fmt: skip

    def given(**extra):
        return service.agent_task(cafe.pk, "Ответьте клиенту", **extra).assignee

    def chained(**extra):
        return Task.objects.get(pk=service.chain_task(row.pk, "Позвоните", **extra)).assignee

    assert (given(fallback=staff["manager"]), chained()) == (staff["other"], staff["other"])
    assert given(to_head=True) == chained(to_head=True) == staff["head"]
    # Сотрудника отключили: задачу берёт сотрудник номера, а без него — РОП.
    staff["other"].is_active = False
    staff["other"].save()
    assert (given(fallback=staff["manager"]), given(), chained()) == (
        staff["manager"], staff["head"], staff["head"])  # fmt: skip
    # Роль сменили: сотрудник работает, но сделок больше не ведёт.
    staff["manager"].role = Role.STOREKEEPER
    staff["manager"].save()
    assert given(fallback=staff["manager"]) == staff["head"]
    # РОП нет: задача остаётся у прежнего, её видно в «Нагрузке отдела».
    staff["head"].is_active = False
    staff["head"].save()
    assert given() == chained() == staff["other"]


def test_days_without_a_purchase_stop_with_the_exchange(staff, shop):
    """Обмен с 1С стоит 35 дней: клиент мог купить, а CRM звала выяснять, почему он ушёл (T62)."""
    from apps.onec.models import SyncRun

    cafe = Client.objects.create(name="Проба 1С", name_key="проба 1с")
    for ago in (70, 60, 50, 40):
        sold_in_1c(cafe, ago, product=shop)
    run = SyncRun.objects.create(run="r1")
    SyncRun.objects.filter(pk=run.pk).update(finished_at=timezone.now() - timedelta(days=35))
    service._rhythm_job({})
    assert service.refresh_rhythm(cafe.pk).days == 5
    row = Rhythm.objects.get(client=cafe)
    assert (row.days, row.status) == (5, "active") and not Deal.objects.exists()
    # Обмен пошёл, продаж за это время нет: клиент и правда молчит 40 дней.
    SyncRun.objects.filter(pk=run.pk).update(finished_at=timezone.now())
    service._rhythm_job({})
    row = Rhythm.objects.get(client=cafe)
    assert (row.days, row.status) == (40, "sleeping") and Deal.objects.count() == 1
