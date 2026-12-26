"""Цепочки шагов раздела «Кампании» (S103, D-190): событие запуска, условие, сообщение или
задача, ожидание, ветка."""

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.campaigns import service
from apps.campaigns.models import Chain, ChainRun
from apps.channels import service as channels
from apps.channels.models import Dialog, Message, Stop
from apps.deals import service as deals
from apps.deals.models import Deal, Task
from apps.orders.models import Order

from .conftest import do_login, post_json
from .test_auto_messages import line, people, sent_texts  # noqa: F401
from .test_campaigns import person

URL = "/api/v1/campaigns/chains"


@pytest.fixture
def turn(monkeypatch):
    """Обход цепочек в заданную минуту: часы системы стоят на ней, пока обход идёт."""
    real = timezone.now

    def _turn(moment):
        monkeypatch.setattr(timezone, "now", lambda: moment)
        try:
            return service.chain_round()
        finally:
            monkeypatch.setattr(timezone, "now", real)

    return _turn


def chain(steps, *, trigger="return", enabled=True):
    return Chain.objects.create(name="Проба", trigger=trigger, steps=steps, enabled=enabled,
                                enabled_at=timezone.now() - timedelta(hours=1))  # fmt: skip


def deal(client, owner, funnel="return"):
    return Deal.objects.create(client=client, funnel=funnel, stage="signal", owner=owner,
                               stage_at=timezone.now())  # fmt: skip


def titles(row, assignee=None):
    tasks = Task.objects.filter(deal=row).order_by("id")
    if assignee is not None:
        tasks = tasks.filter(assignee=assignee)
    return list(tasks.values_list("title", flat=True))


def test_marketer_builds_a_chain_from_the_sample_and_bad_steps_are_refused(client, people, line):  # noqa: F811
    do_login(client, people["marketer"].email)
    listing = client.get(URL).json()
    assert listing["items"] == [] and listing["can_work"] is True
    sample = {**listing["sample"], "enabled": True}
    saved = post_json(client, URL, sample)
    assert saved.status_code == 200
    row = saved.json()["items"][0]
    assert (row["name"], row["trigger"], row["enabled"], len(row["steps"])) == (
        "Возврат клиента", "return", True, 5)  # fmt: skip
    assert row["runs"] == {"running": 0, "goal": 0, "done": 0, "stopped": 0}
    assert Chain.objects.get().enabled_at is not None
    assert AuditLog.objects.filter(action="campaigns.chain_saved").count() == 1
    # Номер цепочки не отправляет: список называет причину, у выключенной цепочки её нет (круг 60).
    line.state = "stopped"
    line.save()
    for channel, enabled, held in ((None, True, False), (line, True, True), (line, False, False)):
        Chain.objects.update(channel=channel, enabled=enabled)
        assert client.get(URL).json()["items"][0]["held"] is held
    line.state = "working"
    line.save()
    message = {"day": 0, "if": "always", "do": "message", "text": "Привет"}
    bad = [
        ({**sample, "name": " "}, "chain_name_required"),
        ({**sample, "trigger": "orders"}, "bad_trigger"),
        ({**sample, "steps": []}, "bad_steps"),
        ({**sample, "steps": [{**message, "day": 3}, message]}, "bad_steps"),  # дни назад
        ({**sample, "steps": [{**message, "day": 91}]}, "bad_steps"),
        ({**sample, "steps": [{**message, "if": "sometimes"}]}, "bad_steps"),
        ({**sample, "steps": [{**message, "text": " "}]}, "bad_steps"),
        ({**sample, "steps": [{**message, "text": "Заказ {номер}"}]}, "bad_placeholder"),
        ({**sample, "steps": [{**message, "do": "sms"}]}, "bad_steps"),
        ({**sample, "steps": [{**message, "else": message}]}, "bad_steps"),  # «всегда» без ветки
        ({**sample, "steps": [{**message, "do": "task", "to": "director"}]}, "bad_steps"),
        # Задача менеджеру вмещает 200 знаков: раньше редактор брал 1000, а конец пропадал (D-352).
        ({**sample, "steps": [{**message, "do": "task", "text": "я" * 201}]}, "too_long"),
        ({**sample, "steps": [{**message, "text": "я" * 1001}]}, "too_long"),
    ]
    for body, code in bad:
        answer = post_json(client, URL, body)
        assert (answer.status_code, answer.json()) == (422, {"error": code}), body
    assert post_json(client, f"{URL}/999", sample).status_code == 404
    do_login(client, people["manager"].email)
    assert post_json(client, URL, sample).status_code == 403


def test_return_chain_walks_the_steps_by_days(people, line, noon, turn):  # noqa: F811
    steps = [{**step, "text": step["text"].replace("{прайс}", "глазурь — 12 000 ₸")}
             for step in service.CHAIN_SAMPLE["steps"]]  # fmt: skip
    chain(steps)
    cafe = person(line, "Кафе цепочка")
    row = deal(cafe, people["manager"])
    assert turn(noon) == ["task", "message"]  # день 0: задача менеджеру и сообщение клиенту
    assert titles(row, people["manager"]) == ["Клиент нарушил ритм заказов: свяжитесь с ним"]
    text = sent_texts(cafe)[-1]
    assert text.startswith("Добрый день!") and text.endswith(service.STOP_LINE)
    assert turn(noon + timedelta(days=1)) == []  # день 3 ещё не пришёл
    # Клиент писал месяц назад, после запуска — нет: «не ответил» считает только новое.
    assert channels.client_wrote_since(cafe.pk, noon) is False
    dialog = Dialog.objects.get(client=cafe)
    Message.objects.create(dialog=dialog, remote_id="in-reply", direction="in", origin="client",
                           text="Посмотрим", sent_at=noon + timedelta(days=2))  # fmt: skip
    assert turn(noon + timedelta(days=3)) == ["skip"]  # клиент ответил: звонить не нужно
    assert turn(noon + timedelta(days=7)) == ["task"]
    assert titles(row, people["head"]) == ["Клиент не заказал: утвердите специальное предложение"]
    assert turn(noon + timedelta(days=14)) == ["task"]
    run = ChainRun.objects.get()
    assert (run.state, run.step, [item["did"] for item in run.log]) == (
        "done", 5, ["task", "message", "skip", "task", "task"])  # fmt: skip


def test_a_long_message_in_a_task_shows_that_it_goes_on(people, line, noon, turn):  # noqa: F811
    """Сообщение не ушло и стало задачей. Оно длиннее задачи: срез виден многоточием (D-352)."""
    chain([{"day": 0, "if": "always", "do": "message", "text": "Глазурь в наличии. " * 40}])
    row = deal(person(line, "Магазин молчит", wrote=False), people["manager"])
    turn(noon)
    title = titles(row, people["manager"])[0]
    assert len(title) <= 200 and title.endswith("…") and not title.endswith(" …"), title
    words = title.removesuffix("…").split()
    assert words[-1] in ("Глазурь", "в", "наличии."), words[-1]  # слово не порвано


def test_a_message_the_system_may_not_send_becomes_a_task(people, line, noon, turn):  # noqa: F811
    chain([{"day": 0, "if": "always", "do": "message", "text": "Ваши цены:\n{прайс}"}])
    silent = person(line, "Магазин молчит", wrote=False)  # компания писала, клиент — нет
    no_consent = person(line, "Цех без согласия", consent=False)
    no_price = person(line, "Пекарня без типа цен")
    stopped = person(line, "Кафе «Стоп»")
    dialog = Dialog.objects.get(client=stopped)
    Stop.objects.create(contact=dialog.phone, dialog=dialog)
    rows = [deal(item, people["manager"]) for item in (silent, no_consent, no_price, stopped)]
    assert turn(noon) == ["task"] * 4
    reasons = [run.log[0]["reason"] for run in ChainRun.objects.order_by("deal_id")]
    # второго касания нет (D-129)
    assert reasons == ["no_dialog", "no_consent", "no_price", "client_stopped"]
    assert sent_texts(silent) == [] and sent_texts(no_price) == []
    # Причина стоит словами: раньше менеджер читал «(no_dialog)» (T62).
    for row, why in zip(rows, ("он ещё не писал", "согласия", "цен в 1С нет", "просил не писать"),
                        strict=True):  # fmt: skip
        title = titles(row)[0]
        assert why in title and title.endswith("Ваши цены: прайс") and "_" not in title
    assert titles(rows[3])[0].startswith("Позвоните клиенту")  # просил не писать — не пишем


def test_chain_message_that_did_not_go_becomes_a_task(people, line, noon, turn):  # noqa: F811
    """Номер принял сообщение, а отправить не смог: шаг стоял сделанным, клиент молчал (T62)."""
    chain([{"day": 0, "if": "always", "do": "message", "text": "Предложение"}])
    cafe, bar = person(line, "Кафе"), person(line, "Бар")
    rows = [deal(item, people["manager"]) for item in (cafe, bar)]
    assert turn(noon) == ["message", "message"]
    Message.objects.filter(dialog__client=cafe, origin="system").update(status="failed")
    Message.objects.filter(dialog__client=bar, origin="system").update(status="unsure")
    for minutes in (5, 10):  # задача 1, хотя обход идёт каждые 5 минут
        turn(noon + timedelta(minutes=minutes))
    assert [title.count("не ушло") for title in titles(rows[0])] == [1]
    assert titles(rows[0])[0].startswith("Напишите клиенту сами.")
    assert titles(rows[1]) == []  # не подтверждено: могло и дойти
    # «Стоп» пришёл, пока сообщение стояло в очереди: писать такому клиенту задача не зовёт.
    dialog = Dialog.objects.get(client=bar)
    Stop.objects.create(contact=dialog.phone, dialog=dialog)
    Message.objects.filter(dialog=dialog, origin="system").update(status="failed")
    turn(noon + timedelta(minutes=15))
    assert [title.split(":")[0] for title in titles(rows[1])] == ["Позвоните клиенту"]
    reasons = [run.log[0]["reason"] for run in ChainRun.objects.order_by("deal_id")]
    assert reasons == ["not_sent", "client_stopped"]


def test_branch_goal_stop_and_the_weekly_limit(people, line, noon, turn):  # noqa: F811
    step = {"day": 1, "if": "no_order", "do": "task", "to": "owner", "text": "Заказа нет",
            "else": {"do": "task", "to": "head", "text": "Заказ есть: поблагодарите"}}  # fmt: skip
    chain([step])
    bought, quiet, won, lost = (
        person(line, name) for name in ("Купил", "Молчит", "Успех", "Отказ")
    )
    pairs = (("bought", bought), ("quiet", quiet), ("won", won), ("lost", lost))
    rows = {name: deal(item, people["manager"]) for name, item in pairs}
    assert turn(noon) == []  # проходы запущены, шагу ещё рано
    assert ChainRun.objects.count() == 4
    made = Order.objects.create(client=bought, owner=people["manager"], stage="reserve",
                                stage_at=noon, total=1000)  # fmt: skip
    Order.objects.filter(pk=made.pk).update(created_at=noon + timedelta(hours=5))
    Deal.objects.filter(pk=rows["won"].pk).update(result="won", closed_at=noon)
    Deal.objects.filter(pk=rows["lost"].pk).update(result="lost", closed_at=noon)
    assert sorted(turn(noon + timedelta(days=1))) == ["goal", "stopped", "task", "task"]
    assert titles(rows["bought"], people["head"]) == ["Заказ есть: поблагодарите"]  # ветка «иначе»
    assert titles(rows["quiet"], people["manager"]) == ["Заказа нет"]
    states = dict(ChainRun.objects.values_list("deal_id", "state"))
    assert (states[rows["won"].pk], states[rows["lost"].pk]) == ("goal", "stopped")
    # 2 цепочки пишут 1 клиенту: второе рекламное сообщение ждёт неделю.
    message = {"day": 0, "if": "always", "do": "message", "text": "Предложение"}
    chain([message], trigger="growth")
    chain([message], trigger="growth")
    deal(quiet, people["manager"], funnel="growth")
    assert turn(noon + timedelta(days=2)) == ["message"]
    waiting = ChainRun.objects.filter(chain__trigger="growth", state="running").get()
    assert waiting.step == 0 and len(sent_texts(quiet)) == 1


def test_two_messages_of_one_round_keep_the_weekly_limit(people, line, noon, turn):  # noqa: F811
    message = {"day": 0, "if": "always", "do": "message", "text": "Первое"}
    chain([message, {**message, "text": "Второе"}])
    cafe = person(line, "Кафе два сообщения")
    deal(cafe, people["manager"])
    assert turn(noon) == ["message"]  # второе сообщение того же обхода ждёт неделю
    assert len(sent_texts(cafe)) == 1 and ChainRun.objects.get().step == 1


def test_a_disabled_chain_starts_nothing_and_waits(people, line, noon, turn):  # noqa: F811
    old = deal(person(line, "Старая сделка"), people["manager"])
    Deal.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=1))
    call = {"day": 0, "if": "always", "do": "task", "to": "owner", "text": "Звонок"}
    paused = chain([call, {**call, "day": 1, "text": "Второй"}])
    row = deal(person(line, "Клиент"), people["manager"])
    Chain.objects.filter(pk=paused.pk).update(enabled=False)
    assert turn(noon) == [] and not ChainRun.objects.exists()
    Chain.objects.filter(pk=paused.pk).update(enabled=True)
    assert turn(noon) == ["task"] and titles(row) == ["Звонок"]
    # Сделка, открытая до включения, цепочку не запускает.
    assert not ChainRun.objects.filter(deal=old).exists()
    Chain.objects.filter(pk=paused.pk).update(enabled=False)
    assert turn(noon + timedelta(days=1)) == []  # выключенная цепочка: проход ждёт
    Chain.objects.filter(pk=paused.pk).update(enabled=True)
    assert turn(noon + timedelta(days=1)) == ["task"]


def test_a_chain_task_goes_only_to_an_open_deal(people, line):  # noqa: F811
    row = deal(person(line, "Закрытая"), people["manager"])
    Deal.objects.filter(pk=row.pk).update(result="lost")
    assert deals.chain_task(row.pk, "Звонок") is None and not Task.objects.filter(deal=row).exists()
