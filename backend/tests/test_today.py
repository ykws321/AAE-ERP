"""Экран дня по роли (S46): блоки менеджера, руководителя группы и РОП, права."""

from datetime import date, datetime, time, timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.agent.models import Draft, Run
from apps.backups import service as backups
from apps.campaigns.models import Campaign
from apps.catalog.models import Product
from apps.channels.models import Dialog, Message
from apps.claims import service as claims
from apps.claims.models import Claim
from apps.clients.models import Client
from apps.deals.models import Deal, Rhythm, Task
from apps.jobs import service as jobs
from apps.jobs.models import Gap
from apps.onec.models import SyncRun
from apps.orders import service as orders
from apps.orders.models import Line, Order
from apps.summary import service as summary
from apps.website import service as website
from config import certificate

from .conftest import do_login
from .test_channels import make_channel

TODAY = "/api/v1/today"


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path / "media"


@pytest.fixture
def staff(make_user):
    return {
        "m1": make_user(email="m1@example.kz", role=Role.MANAGER, first_name="Тимур"),
        "m2": make_user(email="m2@example.kz", role=Role.MANAGER, first_name="Алия"),
        "lead": make_user(email="lead@example.kz", role=Role.TEAM_LEAD, first_name="Ерлан"),
        "head": make_user(email="head@example.kz", role=Role.SALES_HEAD),
        "boss": make_user(email="boss@example.kz", role=Role.PLATFORM_OWNER),
        "director": make_user(email="dir@example.kz", role=Role.DIRECTOR),
        "acc": make_user(email="acc@example.kz", role=Role.ACCOUNTANT),
        "store": make_user(email="store@example.kz", role=Role.STOREKEEPER),
        "tech": make_user(email="tech@example.kz", role=Role.TECHNOLOGIST),
        "mark": make_user(email="mark@example.kz", role=Role.MARKETER),
    }


def login(client, user):
    client.logout()
    do_login(client, email=user.email)


def dialog(channel, chat, *, name="", personal=False):
    client = Client.objects.create(name=name, name_key=name.lower()) if name else None
    return Dialog.objects.create(channel=channel, chat_id=chat, phone=chat, client=client,
                                 is_personal=personal)  # fmt: skip


def say(item, direction, minutes_ago, *, kind=Message.Kind.TEXT, **extra):
    origin = Message.Origin.CLIENT if direction == Message.Direction.IN else Message.Origin.PHONE
    return Message.objects.create(
        dialog=item, remote_id=f"{item.pk}-{direction}-{minutes_ago}-{kind}", direction=direction,
        origin=origin, kind=kind, text="Здравствуйте",
        sent_at=timezone.now() - timedelta(minutes=minutes_ago), **extra,
    )  # fmt: skip


IN, OUT = Message.Direction.IN, Message.Direction.OUT


def test_manager_sees_dialogs_that_wait_for_answer_and_drafts(client, staff):
    channel = make_channel(staff, owner="m1")
    late = dialog(channel, "77010000001", name="Пекарня Колос")
    say(late, OUT, 300)
    say(late, IN, 180)
    fresh = dialog(channel, "77010000002", name="Кафе Лютик")
    say(fresh, IN, 10)
    # Ответ, который не ушёл, не закрывает ожидание.
    say(fresh, OUT, 5, status=Message.Status.FAILED)
    answered = dialog(channel, "77010000003", name="Магазин Арай")
    say(answered, IN, 400)
    say(answered, OUT, 390)
    # Звонок клиента после ответа не открывает ожидание: у звонка свой итог.
    say(answered, IN, 380, kind=Message.Kind.CALL, call_state="missed")
    personal = dialog(channel, "77010000004", personal=True)
    say(personal, IN, 500)
    # История чатов до входа номера: клиент писал давно, это не ожидание ответа.
    say(dialog(channel, "77010000005", name="Кафе Нан"), IN, 90000, history=True)
    Draft.objects.create(dialog=fresh, message=fresh.messages.first(), status="ready", text="Да")
    Draft.objects.create(dialog=late, message=late.messages.last(), status="used", text="Да")

    login(client, staff["m1"])
    answer = client.get(TODAY)
    assert answer.status_code == 200, answer.content
    day = answer.json()
    assert (day["dialogs"]["count"], day["dialogs"]["late"], day["drafts"]) == (2, 1, 1)
    assert day["dialogs"]["norm_minutes"] == 120
    rows = [(row["dialog_id"], row["name"], row["late"]) for row in day["dialogs"]["items"]]
    assert rows == [(late.pk, "Пекарня Колос", True), (fresh.pk, "Кафе Лютик", False)]
    # Блоки руководителя, деньги и обмен с 1С менеджер не получает.
    assert (day["load"], day["approvals"], day["agent"], day["missing"]) == (None,) * 4
    assert (day["sales"], day["money"], day["exchange"], day["risk"]) == (True, None, None, None)
    assert (day["funnel"], day["waiting"]) == (None, None)

    # Чужой номер менеджер не видит: его диалоги и черновики не в счёт.
    login(client, staff["m2"])
    other = client.get(TODAY).json()
    assert (other["dialogs"]["count"], other["dialogs"]["items"], other["drafts"]) == (0, [], 0)


def test_list_of_dialogs_is_cut_to_five_oldest(client, staff):
    channel = make_channel(staff, owner="m1")
    for number in range(7):
        say(dialog(channel, f"7701000010{number}", name=f"Клиент {number}"), IN, 20 + number)
    login(client, staff["m1"])
    day = client.get(TODAY).json()["dialogs"]
    assert (day["count"], day["late"]) == (7, 0)
    assert [row["name"] for row in day["items"]] == [f"Клиент {n}" for n in (6, 5, 4, 3, 2)]


def deal_with_tasks(owner, name, *dues):
    item = Client.objects.create(name=name, name_key=name.lower())
    deal = Deal.objects.create(client=item, funnel="new_client", stage="new", owner=owner,
                               stage_at=timezone.now())  # fmt: skip
    for due in dues:
        Task.objects.create(deal=deal, assignee=owner, title="Позвонить", due_at=due)
    return deal


def test_team_lead_sees_load_of_managers(client, staff, at_noon):
    now = timezone.now()
    deal_with_tasks(
        staff["m1"], "Пекарня Колос", now - timedelta(hours=2), now + timedelta(hours=1)
    )
    deal_with_tasks(staff["m1"], "Кафе Лютик", now + timedelta(days=2))
    done = deal_with_tasks(staff["m2"], "Магазин Арай", now - timedelta(hours=1))
    done.tasks.update(state=Task.State.DONE)
    closed = deal_with_tasks(staff["m2"], "Пекарня Нан", now - timedelta(hours=1))
    Deal.objects.filter(pk=closed.pk).update(result=Deal.Result.LOST)

    login(client, staff["lead"])
    day = client.get(TODAY).json()
    load = {row["name"]: (row["open"], row["overdue"], row["today"]) for row in day["load"]}
    # Закрытая сделка и сделанная задача не в счёт. Руководитель группы — тоже в списке.
    assert load == {"Тимур": (2, 1, 1), "Алия": (1, 0, 0), "Ерлан": (0, 0, 0)}
    # Согласования, агент, закуп и риски — блоки РОП. Денег нет: панели «Долги» у роли нет.
    assert (day["approvals"], day["agent"], day["missing"], day["risk"]) == (None,) * 4
    assert day["money"] is None


@pytest.fixture
def goods(staff):
    cafe = Client.objects.create(name="Пекарня Колос", name_key="пекарня колос")
    shop = Client.objects.create(name="Магазин Лютик", name_key="магазин лютик")
    made = {}
    for code, name in (("Г-1", "Глазурь белая"), ("Д-1", "Дрожжи"), ("М-1", "Мука")):
        made[code] = Product.objects.create(
            onec_ref=f"ref-{code}", code=code, name=name, name_key=name.lower(),
            synced_at=timezone.now(),
        )  # fmt: skip
    return {"cafe": cafe, "shop": shop, **made}


def missing(order, product, days_ago, position):
    Line.objects.create(order=order, position=position, product=product, name=product.name,
                        quantity=Decimal(1), missing=True,
                        missing_at=timezone.now() - timedelta(days=days_ago))  # fmt: skip


def test_sales_head_sees_approvals_agent_and_missing_demand(client, staff, goods):
    channel = make_channel(staff, owner="m1")
    for status in ("approval", "approval", "draft"):
        Campaign.objects.create(name="Глазурь", segment="all", channel=channel, text="Текст",
                                status=status)  # fmt: skip
    # Претензии на решении РОП: 1 в сроке, 2 вышли за 3 рабочих дня. Проверка — не в счёт.
    for name, days, stage in (
        ("Кафе Арай", 0, "decision"),
        ("Кафе Нан", 10, "decision"),
        ("Кафе Береке", 12, "decision"),
        ("Кафе Самал", 12, "check"),
    ):
        buyer = Client.objects.create(name=name, name_key=name.lower())
        claim = claims.create(staff["m1"], {"client_id": buyer.pk, "problem": "Комки",
                                            "product_id": goods["Г-1"].pk})  # fmt: skip
        Deal.objects.filter(pk=claim.deal_id).update(stage=stage)
        Claim.objects.filter(pk=claim.pk).update(created_at=timezone.now() - timedelta(days=days))
    # Агент сегодня: 2 ответа, 1 передача, 1 остановка контролёра, 1 черновик.
    # Вчерашний ответ и ответы запуска «обучение» не в счёт.
    talk = dialog(channel, "77010000001", name="Пекарня Жарык")
    asked = say(talk, IN, 30)
    for function, status in (("auto", "sent"), ("auto", "sent"), ("auto", "handoff"),
                             ("auto", "blocked"), ("draft", "draft"), ("learn", "shadow"),
                             ("learn", "blocked")):  # fmt: skip
        Run.objects.create(skill="first_reply", function=function, status=status, dialog=talk,
                           message=asked)  # fmt: skip
    old = Run.objects.create(skill="first_reply", function="auto", status="sent", dialog=talk,
                             message=asked)  # fmt: skip
    Run.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=1, hours=1))
    # Закуп: глазурь не нашли у 2 клиентов, дрожжи — 3 раза у 1, мука — 40 дней назад.
    # Число клиентов важнее числа строк: глазурь выше дрожжей.
    first, _ = orders.create(staff["m1"], goods["cafe"].pk)
    second, _ = orders.create(staff["m1"], goods["shop"].pk)
    missing(first, goods["Г-1"], 1, 1)
    missing(second, goods["Г-1"], 2, 1)
    missing(first, goods["Д-1"], 3, 2)
    missing(first, goods["Д-1"], 4, 3)
    missing(first, goods["Д-1"], 5, 4)
    # Мука — у третьего клиента 40 дней назад: в лист ожидания за 30 дней он не входит.
    old_buyer = Client.objects.create(name="Кафе Старое", name_key="кафе старое")
    third, _ = orders.create(staff["m1"], old_buyer.pk)
    missing(third, goods["М-1"], 40, 1)

    # Воронка «Новый клиент»: 2 сделки на 1-м этапе (1 просрочена), 1 на квалификации,
    # успех 5 дней назад в счёт, отказ 40 дней назад — нет.
    now = timezone.now()
    for name, stage, due, result, closed in (
        ("Лид 1", "new", now - timedelta(hours=1), "open", None),
        ("Лид 2", "new", now + timedelta(hours=1), "open", None),
        ("Лид 3", "qualify", None, "open", None),
        ("Лид 4", "first_order", None, "won", now - timedelta(days=5)),
        ("Лид 5", "new", None, "lost", now - timedelta(days=40)),
    ):
        buyer = Client.objects.create(name=name, name_key=name.lower())
        Deal.objects.create(client=buyer, funnel="new_client", stage=stage, owner=staff["m1"],
                            stage_at=now, due_at=due, result=result, closed_at=closed)  # fmt: skip
    # Сделка другой воронки на этапе с тем же кодом не в счёт.
    for name, funnel, result in (("Рост 1", "growth", "open"), ("Рост 2", "growth", "won")):
        buyer = Client.objects.create(name=name, name_key=name.lower())
        Deal.objects.create(client=buyer, funnel=funnel, stage="offer", owner=staff["m1"],
                            result=result, closed_at=now if result == "won" else None,
                            stage_at=now)  # fmt: skip

    login(client, staff["head"])
    day = client.get(TODAY).json()
    stages = {row["code"]: (row["total"], row["late"]) for row in day["funnel"]["stages"]}
    assert (stages["new"], stages["qualify"], stages["offer"]) == ((2, 1), (1, 0), (0, 0))
    assert (day["funnel"]["funnel"], day["funnel"]["won"], day["funnel"]["lost"]) == (
        "new_client", 1, 0)  # fmt: skip
    # Лист ожидания: 2 клиента ждут товар за 30 дней.
    assert day["waiting"] == 2
    # Сайт публикует директор: РОП о черновике не спрашивают.
    assert day["approvals"] == {
        "campaigns": 2, "claims": {"count": 3, "late": 2}, "site": None, "plan": None,
        "grids": None,
    }  # fmt: skip
    assert day["agent"] == {"sent": 2, "handoffs": 2, "drafts": 1, "paused": 0, "lessons": 0,
                            "failed": 0, "failed_reason": ""}  # fmt: skip
    top = [(row["name"], row["clients"], row["lines"]) for row in day["missing"]]
    assert top == [("Глазурь белая", 2, 2), ("Дрожжи", 1, 3)]
    assert day["missing_days"] == 30
    assert day["load"] is not None and day["dialogs"] is not None


def test_day_needs_section_my_day(client, staff):
    for name in ("store", "tech", "mark"):
        login(client, staff[name])
        answer = client.get(TODAY)
        assert (answer.status_code, answer.json()) == (403, {"error": "forbidden"}), name
    login(client, staff["boss"])
    assert client.get(TODAY).status_code == 200
    client.logout()
    assert client.get(TODAY).status_code == 401


def test_owner_learns_about_server_troubles_without_the_console(client, staff, monkeypatch):
    """D-246: беды сервера видит тот, у кого есть консоль; в здоровый день список пуст."""
    login(client, staff["boss"])
    # Служба заданий в пробах не запущена: это и есть настоящая беда.
    silent = {"kind": "jobs", "free": None, "at": None, "until": None, "jobs": None}
    assert client.get(TODAY).json()["troubles"] == [silent]
    jobs.beat()
    assert client.get(TODAY).json()["troubles"] == []
    # CRM стояла 3 дня и поднялась (T102): строка несёт оба времени.
    now = timezone.now()
    Gap.objects.create(since=now - timedelta(days=3), until=now)
    row = client.get(TODAY).json()["troubles"][0]
    assert row["kind"] == "stood" and row["at"] < row["until"]
    places = {"disk": backups, "jobs": jobs, "certificate": certificate}
    for kind, module in places.items():
        rows = [{"kind": kind, "free": None, "at": None}]
        monkeypatch.setattr(module, "troubles", lambda rows=rows: rows)
    assert [row["kind"] for row in client.get(TODAY).json()["troubles"]] == list(places)
    login(client, staff["head"])
    assert client.get(TODAY).json()["troubles"] is None


@pytest.fixture
def march(monkeypatch):
    """Часы теста: 10 марта 2026, 12:00 по времени сервера."""
    moment = timezone.make_aware(datetime(2026, 3, 10, 12, 0))
    monkeypatch.setattr(timezone, "now", lambda: moment)
    return moment


def shipped(buyer, owner, total, day, *, paid=False, due=None, stage="payment"):
    at = timezone.make_aware(datetime.combine(day, time(11, 0)))
    return Order.objects.create(client=buyer, owner=owner, stage=stage, stage_at=at,
                                total=Decimal(total), shipped_at=at, due_on=due,
                                paid_at=at if paid else None)  # fmt: skip


def money(day):
    return {tile["key"]: tile["value"] for tile in day["money"]}


def test_director_home_shows_money_forecast_risk_and_approvals(client, staff, march):
    cafe = Client.objects.create(name="Пекарня Колос", name_key="пекарня колос")
    owner = staff["m1"]
    shipped(cafe, owner, "1000", date(2026, 3, 2), paid=True)
    shipped(cafe, owner, "500", date(2026, 3, 9), due=date(2026, 3, 5))
    shipped(cafe, owner, "999", date(2026, 3, 3), stage="cancelled")
    # Прошлый месяц: в счёт идут 1–10 февраля, как прошедшие дни марта.
    shipped(cafe, owner, "700", date(2026, 2, 10), paid=True)
    shipped(cafe, owner, "900", date(2026, 2, 11), due=date(2026, 3, 20))
    for number, status in enumerate(("risk", "high", "sleeping", "active")):
        buyer = Client.objects.create(name=f"Кафе {number}", name_key=f"кафе {number}")
        Rhythm.objects.create(client=buyer, orders=3, last_order_on=date(2026, 1, 5),
                              threshold_days=30, expected_on=date(2026, 2, 5), days=60,
                              ratio=Decimal("2"), status=status)  # fmt: skip

    login(client, staff["director"])
    day = client.get(TODAY).json()
    # Прогноз: факт 1500 + 3100 за 8 недель по 9 марта / 56 дней × 21 оставшийся день.
    assert money(day) == {"shipped_sum": "1500.00", "month_before": "700.00",
                          "forecast": "2663", "debt": "1400.00", "overdue": "500.00",
                          "debt_orders": 2}  # fmt: skip
    assert (day["sales"], day["risk"]) == (False, 3)
    assert day["approvals"] == {
        "campaigns": None, "claims": {"count": 0, "late": 0}, "site": 0, "plan": None,
        "grids": 0,
    }  # fmt: skip
    # Блоки отдела продаж и обмен с 1С директор не получает.
    assert (day["dialogs"], day["drafts"], day["load"], day["exchange"]) == (None,) * 4


def test_forecast_from_first_day_without_today_in_base(client, staff, monkeypatch):
    cafe = Client.objects.create(name="Пекарня Колос", name_key="пекарня колос")
    shipped(cafe, staff["m1"], "600", date(2026, 3, 1), paid=True)
    shipped(cafe, staff["m1"], "280", date(2026, 3, 6), paid=True)
    login(client, staff["director"])
    # 1 марта: прогноз уже есть, база пустая — только факт. 6 марта: факт 880, а база по вчера
    # без неполного сегодня — 600 / 56 дней × 25 оставшихся дней.
    for day, forecast in ((1, "600"), (6, "1148")):
        moment = timezone.make_aware(datetime(2026, 3, day, 12, 0))
        monkeypatch.setattr(timezone, "now", lambda moment=moment: moment)
        assert money(client.get(TODAY).json())["forecast"] == forecast, day


def test_month_before_stops_at_last_day_of_short_month(client, staff, monkeypatch):
    moment = timezone.make_aware(datetime(2026, 3, 31, 12, 0))
    monkeypatch.setattr(timezone, "now", lambda: moment)
    cafe = Client.objects.create(name="Пекарня Колос", name_key="пекарня колос")
    shipped(cafe, staff["m1"], "400", date(2026, 2, 28), paid=True)
    shipped(cafe, staff["m1"], "300", date(2026, 3, 1), paid=True)
    login(client, staff["director"])
    tiles = money(client.get(TODAY).json())
    assert (tiles["month_before"], tiles["shipped_sum"], tiles["forecast"]) == (
        "400.00", "300.00", "300.00")  # fmt: skip


def test_accountant_home_shows_debts_and_exchange_with_1c(client, staff, march):
    cafe = Client.objects.create(name="Пекарня Колос", name_key="пекарня колос")
    shipped(cafe, staff["m1"], "500", date(2026, 3, 9), due=date(2026, 3, 5))
    login(client, staff["acc"])
    day = client.get(TODAY).json()
    # Продаж и прогноза у бухгалтера нет: панели «Продажи» у роли нет.
    assert money(day) == {"debt": "500.00", "overdue": "500.00", "debt_orders": 1}
    assert day["exchange"] == {"state": "never", "at": None, "base": None}
    assert (day["sales"], day["approvals"], day["risk"], day["missing"]) == (
        False,
        None,
        None,
        None,
    )
    SyncRun.objects.create(run="r1")
    SyncRun.objects.filter(run="r1").update(started_at=march - timedelta(minutes=6),
                                            finished_at=march - timedelta(minutes=5))  # fmt: skip
    assert client.get(TODAY).json()["exchange"]["state"] == "ok"
    # Задание идёт каждые 5 минут: 20 минут без обмена — «стоит» (D-187).
    SyncRun.objects.filter(run="r1").update(finished_at=march - timedelta(minutes=20))
    assert client.get(TODAY).json()["exchange"]["state"] == "late"


DIALOGS = "/api/v1/chat/dialogs"


def test_message_that_did_not_go_waits_on_the_day_screen(client, staff):
    """Причина отказа приходит через минуты: диалог закрыт, и о ней не знал никто (T62)."""
    channel = make_channel(staff, owner="m1", members=("m2",))
    now = timezone.now()
    number = iter(range(1, 1000))

    def write(row, status, *, author="m1", origin="system", ago=60, notice=False):
        who = staff[author] if author else None
        code = f"out-{next(number)}"
        return Message.objects.create(dialog=row, remote_id=code, direction="out", origin=origin,
                                      author=who, status=status, text="Цена на муку",
                                      notice=notice,
                                      sent_at=now - timedelta(minutes=ago))  # fmt: skip

    names = ("Мой отказ", "Коллега", "Агент", "Рассылка", "Уже ушло", "Старое", "Личный", "Ушло",
             "Очередь", "Заказ")  # fmt: skip
    rows = {name: dialog(channel, f"7701555{i:04d}", name=name) for i, name in enumerate(names)}
    write(rows["Мой отказ"], "read", ago=90)  # ушло раньше отказа: о нём оно не говорит
    write(rows["Мой отказ"], "unsure", ago=50)
    write(rows["Мой отказ"], "failed")
    write(rows["Мой отказ"], "unsure", ago=40)
    # Следующее ещё в очереди: до клиента не дошло ничего.
    write(rows["Мой отказ"], "queued", ago=1)
    write(rows["Коллега"], "unsure", author="m2")
    write(rows["Агент"], "failed", author=None, origin="agent")
    # О рекламе говорит кампания, а сообщение о заказе клиент ждёт.
    write(rows["Рассылка"], "failed", author=None)
    write(rows["Заказ"], "failed", author=None, notice=True)
    write(rows["Очередь"], "queued")
    # Человек написал ещё раз, и сообщение ушло: отказ он видел.
    write(rows["Уже ушло"], "failed")
    write(rows["Уже ушло"], "delivered", ago=5)
    write(rows["Старое"], "failed", ago=31 * 24 * 60)
    write(rows["Личный"], "failed")
    Dialog.objects.filter(pk=rows["Личный"].pk).update(is_personal=True)
    write(rows["Ушло"], "read")

    def stuck(who):
        login(client, staff[who])
        count = client.get(TODAY).json()["stuck"]
        page = client.get(DIALOGS, {"kind": "stuck"}).json()
        assert page["total"] == count == len(page["items"])
        return {row["client"]: row["stuck"] for row in page["items"]}

    # Свои сообщения и агент на своём номере. Чужое — у того, кто писал, и у руководителей.
    mine = {"Мой отказ": "failed", "Агент": "failed", "Заказ": "failed"}
    assert stuck("m1") == mine
    assert stuck("m2") == {"Коллега": "unsure"}
    everyone = {**mine, "Коллега": "unsure"}
    assert stuck("head") == everyone
    # Метка стоит и в общем списке, у остальных диалогов её нет.
    marks = {row["client"]: row["stuck"]
             for row in client.get(DIALOGS).json()["items"]}  # fmt: skip
    assert {name for name, mark in marks.items() if mark} == set(everyone)
    # С телефона ответили сами: клиент сообщение получил.
    write(rows["Мой отказ"], "sent", author=None, origin="phone", ago=0)
    mine.pop("Мой отказ")
    assert stuck("m1") == mine
    # Рассылка ушла после отказа: ответ человека клиент так и не получил.
    write(rows["Агент"], "sent", author=None, ago=0)
    assert stuck("m1") == mine
    login(client, staff["acc"])
    assert client.get(TODAY).json()["stuck"] is None


def test_silent_site_and_summary_stand_on_the_day_screen(client, staff, monkeypatch):
    """Заявки с сайта видит и директор, сводку — только владелец платформы (T62)."""
    jobs.beat()
    monkeypatch.setattr(backups, "troubles", lambda: [])
    monkeypatch.setattr(certificate, "troubles", lambda: [])
    places = {"summary": summary, "site_leads": website}
    for kind, module in places.items():
        rows = [{"kind": kind, "free": None, "at": None}]
        monkeypatch.setattr(module, "troubles", lambda rows=rows: rows)

    def kinds(who):
        login(client, staff[who])
        rows = client.get(TODAY).json()["troubles"]
        return rows and [row["kind"] for row in rows]

    assert kinds("boss") == ["summary", "site_leads"]
    assert kinds("director") == ["site_leads"]
    assert kinds("m1") is None
