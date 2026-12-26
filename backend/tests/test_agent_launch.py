"""Запуски агента: карточка запуска, «Стоп», ответ по функции, журнал, разбор."""

import json
from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from apps.accounts.models import Role
from apps.agent import llm, runner, service
from apps.agent.models import Draft, Launch, Policy, Run
from apps.audit.models import AuditLog
from apps.catalog import service as products
from apps.catalog.models import Price, PriceType, Product
from apps.channels import service as channels
from apps.channels import transcribe
from apps.channels.models import Channel, Dialog, Member, Message, Stop
from apps.clients.models import Client
from apps.deals.models import Deal, Task
from apps.jobs import service as jobs
from apps.jobs.models import Job
from apps.orders.models import Terms
from apps.vault import service as vault

from .conftest import do_login, post_json
from .test_channels import FakeGateway

AGENT = "/api/v1/agent"
KEY = "sk-test-key-that-must-stay-secret"
REPLY = "Здравствуйте! Подскажите, какой товар вам нужен и какой объём?"
JID = "77011112233@s.whatsapp.net"


class Clock:
    """Часы теста: местное время Алматы, 1 декабря 2026 — вторник."""

    def __init__(self):
        self.now = self.at(20, 0)

    @staticmethod
    def at(hour, minute=0, day=1):
        return timezone.make_aware(datetime(2026, 12, day, hour, minute))

    def set(self, hour, minute=0, day=1):
        self.now = self.at(hour, minute, day)

    def step(self, **delta):
        self.now += timedelta(**delta)


@pytest.fixture
def clock(monkeypatch):
    fake = Clock()
    monkeypatch.setattr(timezone, "now", lambda: fake.now)
    return fake


class FakeModel:
    def __init__(self):
        self.calls = []
        self.answer = json.dumps({"action": "draft", "text": REPLY, "note": "Новый лид"})
        self.error = None

    def __call__(self, system, user, *, model, key, max_tokens=700, effort=""):
        self.calls.append({"system": system, "user": user, "key": key, "model": model,
                           "effort": effort})  # fmt: skip
        if self.error:
            raise llm.LlmError(self.error)
        return llm.Answer(self.answer, 900, 40)

    def says(self, text, action="draft", note="Сводка"):
        self.answer = json.dumps({"action": action, "text": text, "note": note})


@pytest.fixture
def model(monkeypatch):
    fake = FakeModel()
    monkeypatch.setattr(runner.llm, "complete", fake)
    return fake


@pytest.fixture
def gw(monkeypatch):
    fake = FakeGateway()
    for name in ("send_text", "mark_read", "send_media", "send_voice"):
        monkeypatch.setattr(channels.gateway, name, getattr(fake, name))
    return fake


@pytest.fixture
def world(make_user, clock, model, gw):
    users = {
        "m1": make_user(email="m1@example.kz", role=Role.MANAGER, first_name="Тимур"),
        "head": make_user(email="head@example.kz", role=Role.SALES_HEAD),
        "boss": make_user(email="boss@example.kz", role=Role.PLATFORM_OWNER),
        "director": make_user(email="dir@example.kz", role=Role.DIRECTOR),
    }
    channel = Channel.objects.create(code="wa1", title="Номер Тимура", state="working",
                                     mode="send", owner=users["m1"])  # fmt: skip
    Member.objects.create(channel=channel, user=users["m1"])
    vault.set_value("ai_key", KEY, actor=users["boss"])
    # Рабочих дней нет: агент не ждёт менеджера. Ожидание проверяет свой тест.
    Policy.objects.update_or_create(pk=1, defaults={"work_days": ""})
    return {**users, "channel": channel}


def login(client, user):
    client.logout()
    do_login(client, email=user.email)


def say(text, *, jid=JID, code="wa1", from_me=False, rid=None, name="Айгуль"):
    """Сообщение из шлюза: клиент или сотрудник с телефона. Время — время часов теста."""
    say.n = getattr(say, "n", 0) + 1
    body = {"event": "messages.upsert", "instance": code, "data": {
        "key": {"remoteJid": jid, "fromMe": from_me, "id": rid or f"M-{say.n}"},
        "pushName": name, "message": {"conversation": text},
        "messageTimestamp": int(timezone.now().timestamp())}}  # fmt: skip
    return channels.handle(body)


def launch(skill="first_reply", function="learn", **fields) -> Launch:
    """Работающий запуск: его создаёт владелец платформы, запуск работает сразу (D-060)."""
    row = Launch.objects.create(skill=skill, function=function, state="on", **fields)
    return row


def work(clock=None):
    """Исполняет готовые задания очереди: ответ агента и отправку."""
    done = 0
    while jobs.work_once(clock.now if clock else None):
        done += 1
        Channel.objects.update(last_sent_at=None, next_send_at=None)
    return done


def dialog() -> Dialog:
    return Dialog.objects.get(chat_id=JID)


# --- Карточка запуска и права -------------------------------------------------------------


def test_platform_owner_creates_a_launch_and_it_works_at_once(client, world, clock):
    login(client, world["boss"])
    learn = post_json(client, f"{AGENT}/launches", {"skill": "first_reply", "function": "learn"})
    assert learn.status_code == 200
    assert (learn.json()["state"], learn.json()["circle"]) == ("on", "all")
    # Агентов настраивает владелец платформы: запуск «сам» работает сразу, без утверждения.
    card = {"skill": "first_reply", "function": "auto", "circle": "new_leads", "max_messages": 1,
            "volume": 1, "daily_dialogs": 5, "hours": "off_hours", "intro": "  AlmatyAgroExport ",
            "channel_ids": [world["channel"].pk]}  # fmt: skip
    auto = post_json(client, f"{AGENT}/launches", card).json()
    assert (auto["state"], auto["intro"], auto["channels"]) == ("on", "AlmatyAgroExport",
                                                              ["Номер Тимура"])  # fmt: skip
    assert auto["created_by"] == "boss@example.kz" and auto["started_at"] is not None
    assert "approved_by" not in auto
    for body, code in (
        ({"skill": "dance", "function": "learn"}, "bad_skill"),
        ({"skill": "first_reply", "function": "fly"}, "bad_function"),
        ({"skill": "first_reply", "function": "learn", "circle": "friends"}, "bad_circle"),
        ({"skill": "first_reply", "function": "learn", "hours": "night"}, "bad_launch_hours"),
        ({"skill": "first_reply", "function": "learn", "max_messages": 0}, "bad_max_messages"),
        ({"skill": "first_reply", "function": "learn", "volume": 0}, "bad_volume"),
        ({"skill": "first_reply", "function": "learn", "daily_dialogs": 0}, "bad_daily_dialogs"),
        ({"skill": "first_reply", "function": "learn", "intro": "я" * 201}, "too_long"),
        ({"skill": "first_reply", "function": "learn", "channel_ids": [999]}, "bad_channel"),
    ):
        answer = post_json(client, f"{AGENT}/launches", body)
        assert (answer.status_code, answer.json()) == (422, {"error": code}), code
    # Черновики и «сам» в 1 круге не работают вместе: пишет либо человек, либо агент.
    clash = post_json(client, f"{AGENT}/launches",
                      {"skill": "first_reply", "function": "draft", "circle": "all"})  # fmt: skip
    assert (clash.status_code, clash.json()) == (409, {"error": "launch_conflict"})
    other = post_json(
        client,
        f"{AGENT}/launches",
        {"skill": "first_reply", "function": "draft", "circle": "clients"},
    )
    assert other.json()["state"] == "on"  # круги «новые лиды» и «клиенты» не пересекаются
    # 2 запуска с черновиками в 1 круге тоже не работают вместе.
    same_circle = {"skill": "first_reply", "function": "draft", "circle": "clients"}
    double = post_json(client, f"{AGENT}/launches", same_circle)
    assert (double.status_code, double.json()) == (409, {"error": "launch_conflict"})
    assert Launch.objects.count() == 3
    mine = client.get(f"{AGENT}/launches").json()
    assert mine["channels"] == [{"id": world["channel"].pk, "title": "Номер Тимура"}]
    assert [row["id"] for row in mine["items"]] == sorted(row["id"] for row in mine["items"])
    assert "can_approve" not in mine

    # РОП видит запуски и ставит паузу. Карточки меняет только владелец платформы.
    login(client, world["head"])
    listed = client.get(f"{AGENT}/launches").json()
    assert (listed["can_edit"], listed["channels"]) == (False, [])
    assert [row["skill"] for row in listed["readiness"]] == [
        "first_reply", "qualify", "product", "price", "complaint",
    ]  # fmt: skip
    assert post_json(client, f"{AGENT}/launches", {"skill": "qualify"}).status_code == 403
    assert post_json(client, f"{AGENT}/launches/{auto['id']}", {"volume": 9}).status_code == 403
    url = f"{AGENT}/launches/{auto['id']}/state"
    paused = post_json(client, url, {"state": "paused"}).json()
    assert (paused["state"], paused["reason"]) == ("paused", "manual")
    # Паузу поставил человек: диалога у неё нет, экран дня о ней не напоминает (T62, круг 77).
    assert (paused["pause_dialog_id"], paused["pause_who"]) == (None, "")
    assert paused["paused_at"] is not None
    assert client.get("/api/v1/today").json()["agent"]["paused"] == 0
    again = post_json(client, url, {"state": "paused"})
    assert (again.status_code, again.json()) == (409, {"error": "launch_not_on"})
    assert post_json(client, url, {"state": "on"}).status_code == 403
    login(client, world["boss"])
    # Правка запуска на паузе не снимает паузу.
    edit = f"{AGENT}/launches/{auto['id']}"
    assert post_json(client, edit, {"daily_dialogs": 7}).json()["state"] == "paused"
    work = post_json(client, url, {"state": "on"}).json()
    assert (work["state"], work["paused_at"]) == ("on", None)
    wrong = post_json(client, url, {"state": "on"})
    assert (wrong.status_code, wrong.json()) == (409, {"error": "launch_not_paused"})
    assert post_json(client, url, {"state": "boom"}).json() == {"error": "bad_state"}
    # Правка круга работающего запуска: запуск работает дальше, круг проверен снова.
    moved = post_json(client, edit, {"circle": "leads"}).json()
    assert (moved["state"], moved["circle"]) == ("on", "leads")
    crossed = post_json(client, f"{AGENT}/launches/{other.json()['id']}", {"circle": "all"})
    assert (crossed.status_code, crossed.json()) == (409, {"error": "launch_conflict"})
    assert post_json(client, f"{AGENT}/launches/999", {"volume": 3}).status_code == 404
    # Продолжение после паузы тоже проверяет круг: за паузу мог заработать другой запуск.
    post_json(client, url, {"state": "paused"})
    Launch.objects.create(skill="first_reply", function="draft", circle="leads", state="on")
    blocked = post_json(client, url, {"state": "on"})
    assert (blocked.status_code, blocked.json()) == (409, {"error": "launch_conflict"})
    assert post_json(client, url, {"state": "off"}).json()["state"] == "off"
    turned = post_json(client, edit, {"function": "learn"}).json()
    assert turned["state"] == "on"  # выключенный запуск после правки работает снова
    log = AuditLog.objects.filter(action="agent.launch_saved").latest("id")
    assert (log.actor, log.data["state"]) == (world["boss"], "on")
    # Менеджер не видит раздел «Агент».
    login(client, world["m1"])
    assert client.get(f"{AGENT}/launches").status_code == 403


def test_platform_owner_sets_hours(client, world):
    login(client, world["boss"])
    hours = post_json(client, f"{AGENT}/hours", {"work_from": "08:30", "work_to": "17:00",
                                                 "work_days": "123456", "wait_minutes": 5,
                                                 "handoff_text": " Передаю менеджеру.\n Ждите ",
                                                 "prices_on": True}).json()  # fmt: skip
    assert (hours["work_from"], hours["work_to"], hours["work_days"]) == ("08:30", "17:00",
                                                                         "123456")  # fmt: skip
    assert (hours["wait_minutes"], hours["handoff_text"], hours["prices_on"]) == (
        5, "Передаю менеджеру.\nЖдите", True,
    )  # fmt: skip
    # Тип цен для клиента без условий: только из списка 1С, пусто — цену назовёт менеджер.
    retail = PriceType.objects.create(onec_ref="t1", name="Розничная", use="sale")
    PriceType.objects.create(onec_ref="t2", name="Старая", is_active=False, use="sale")
    chosen = post_json(client, f"{AGENT}/hours", {"price_type_id": retail.pk}).json()
    assert chosen["price_type_id"] == retail.pk
    assert chosen["price_types"] == [{"id": retail.pk, "name": "Розничная"}]
    assert AuditLog.objects.latest("id").data == {"price_type_id": retail.pk}
    kept = post_json(client, f"{AGENT}/hours", {"wait_minutes": 5}).json()
    assert kept["price_type_id"] == retail.pk
    assert post_json(client, f"{AGENT}/hours", {"price_type_id": None}).json()[
        "price_type_id"] is None  # fmt: skip
    for body, code in (
        ({"price_type_id": retail.pk + 1}, "bad_price_type"),
        ({"work_from": "18:00"}, "bad_work_hours"),
        ({"work_to": "25:00"}, "bad_work_hours"),
        ({"work_from": "08:30:15"}, "bad_work_hours"),
        ({"work_days": "89"}, "bad_work_days"),
        ({"work_days": ""}, "bad_work_days"),
        ({"wait_minutes": 61}, "bad_wait"),
        ({"handoff_text": "  "}, "bad_handoff_text"),
    ):
        answer = post_json(client, f"{AGENT}/hours", body)
        assert (answer.status_code, answer.json()) == (422, {"error": code}), body
    assert Policy.objects.get().work_from.strftime("%H:%M") == "08:30"
    log = AuditLog.objects.filter(action="agent.policy_changed").earliest("id")
    assert log.data["wait_minutes"] == 5 and log.actor == world["boss"]


# --- Ответ агента по функции ----------------------------------------------------------------


def test_learning_writes_answers_in_the_drawer(client, world, model, clock):
    launch("first_reply", "learn")
    say("Здравствуйте, нужна вишнёвая начинка")
    assert Job.objects.filter(kind="agent.answer").count() == 1
    say("Ещё вопрос: есть доставка?")  # 2 сообщения подряд — 1 задание диалога
    assert Job.objects.filter(kind="agent.answer").count() == 1
    work(clock)
    run = Run.objects.get()
    assert (run.status, run.function, run.skill, run.text) == ("shadow", "learn", "first_reply",
                                                                REPLY)  # fmt: skip
    assert run.message.text == "Ещё вопрос: есть доставка?" and (run.tokens_in, run.tokens_out) == (
        900, 40,
    )  # fmt: skip
    # Клиент и менеджер ответа в стол не видят: сообщения нет, черновика нет.
    assert Message.objects.filter(direction="out").count() == 0 and Draft.objects.count() == 0
    assert "Ты готовишь черновик" in model.calls[0]["system"]
    assert "# Первый ответ" in model.calls[0]["system"] and KEY not in model.calls[0]["user"]
    # Менеджер ответил с телефона: система ставит его ответ рядом с ответом агента.
    clock.step(minutes=5)
    say("Добрый вечер! Начинка есть, доставка по Алматы", from_me=True)
    jobs.HANDLERS["agent.close"].run({})
    run.refresh_from_db()
    assert run.human_text == "Добрый вечер! Начинка есть, доставка по Алматы"
    # Повтор задания не пишет 2-й ответ: ответ этого запуска на это сообщение уже есть.
    runner.answer_job({"dialog": dialog().pk})
    assert Run.objects.count() == 1


def test_drafts_appear_in_the_window_without_a_button(client, world, model, clock):
    launch("first_reply", "draft")
    say("Добрый вечер, нужна глазурь")
    work(clock)
    run = Run.objects.get()
    draft = Draft.objects.get()
    assert (run.status, run.draft, draft.status, draft.text) == ("draft", draft, "ready", REPLY)
    login(client, world["m1"])
    box = client.get(f"{AGENT}/dialogs/{dialog().pk}/draft").json()["draft"]
    assert (box["id"], box["text"]) == (draft.pk, REPLY)
    # Менеджер ответил своим текстом: черновик закрыт, правка — пример для обучения.
    clock.step(minutes=2)
    post_json(client, f"/api/v1/chat/dialogs/{dialog().pk}/send", {"text": "Добрый! Какой объём?"})
    work(clock)
    jobs.HANDLERS["agent.close"].run({})
    draft.refresh_from_db()
    assert (draft.status, draft.edited, draft.final_text) == ("used", True, "Добрый! Какой объём?")
    stats = service.launch_stats(run.launch)
    assert (stats["drafts_used"], stats["drafts_clean"], stats["dialogs"]) == (1, 0, 1)
    # Контролёр остановил черновик: окно получает причину «unsafe», журнал — правило.
    model.says("Я живой человек, не бот")
    say("Добрый вечер, есть кунжут?", jid="77015556677@s.whatsapp.net")
    work(clock)
    stopped = Draft.objects.latest("id")
    assert (stopped.status, stopped.reason, stopped.text) == ("handoff", "unsafe", "")
    assert (Run.objects.latest("id").status, Run.objects.latest("id").reason) == (
        "blocked", "human_claim",
    )  # fmt: skip


def test_agent_answers_by_itself_after_hours_and_waits_for_the_manager_by_day(
    client, world, model, clock, gw
):
    Policy.objects.filter(pk=1).update(work_days="12345")
    launch("first_reply", "auto")
    say("Здравствуйте, нужна вишнёвая начинка")
    work(clock)
    sent = Message.objects.get(direction="out")
    assert (sent.origin, sent.text, sent.status, sent.author) == ("agent", REPLY, "sent", None)
    assert gw.sent == [("wa1", JID, REPLY)]
    run = Run.objects.get()
    assert (run.status, run.sent) == ("sent", sent)
    assert "Ты пишешь ответ клиенту от имени компании" in model.calls[0]["system"]
    assert dialog().unread == 1  # ответ агента не читает диалог за человека

    # Рабочее время: агент ждёт ответ менеджера 3 минуты.
    other = "77015556677@s.whatsapp.net"
    clock.set(11, 0, day=2)
    say("Добрый день, есть кунжут?", jid=other)
    assert work(clock) == 1 and Run.objects.count() == 1
    job = Job.objects.filter(kind="agent.answer", state="queued").get()
    assert job.run_at == clock.now + timedelta(minutes=3)
    # Менеджер ответил за 2 минуты: агент молчит.
    clock.step(minutes=2)
    say("Добрый! Кунжут есть.", jid=other, from_me=True)
    clock.step(minutes=2)
    work(clock)
    assert Run.objects.count() == 1 and Message.objects.filter(origin="agent").count() == 1
    # Менеджер молчит 3 минуты: агент отвечает сам.
    third = "77017778899@s.whatsapp.net"
    say("Здравствуйте! Нужна глазурь", jid=third)
    work(clock)
    clock.step(minutes=3)
    work(clock)
    assert Run.objects.filter(dialog__chat_id=third, status="sent").count() == 1


def test_agent_stays_silent_when_a_human_leads(client, world, model, clock):
    launch("first_reply", "auto")
    launch("qualify", "auto", circle="leads")
    launch("product", "auto")
    say("Здравствуйте", jid="77010000001@s.whatsapp.net")
    work(clock)
    assert Run.objects.count() == 1
    # Человек ответил с телефона за последние 12 часов: агент молчит.
    say("Добрый вечер! Чем помочь?", jid="77010000001@s.whatsapp.net", from_me=True)
    clock.step(hours=11)
    say("Нужна мука", jid="77010000001@s.whatsapp.net")
    work(clock)
    assert Run.objects.count() == 1
    clock.step(hours=2)
    say("Мука первого сорта", jid="77010000001@s.whatsapp.net")
    work(clock)
    assert Run.objects.count() == 2
    # Метка «ведёт человек», слово «стоп» и личный диалог: агент молчит.
    login(client, world["m1"])
    target = Dialog.objects.get(chat_id="77010000001@s.whatsapp.net")
    marked = post_json(client, f"/api/v1/chat/dialogs/{target.pk}/human", {"human": True}).json()
    assert marked["human_only"] is True
    assert AuditLog.objects.filter(action="chat.dialog_human", actor=world["m1"]).exists()
    clock.step(hours=13)
    say("Ещё 2 мешка", jid="77010000001@s.whatsapp.net")
    work(clock)
    assert Run.objects.count() == 2
    login(client, world["m1"])  # сессия живёт 12 часов
    unmarked = post_json(client, f"/api/v1/chat/dialogs/{target.pk}/human", {"human": False})
    assert unmarked.json()["human_only"] is False
    say("Стоп", jid="77010000002@s.whatsapp.net")
    work(clock)
    assert Run.objects.filter(dialog__chat_id="77010000002@s.whatsapp.net").count() == 0
    assert Stop.objects.count() == 1
    say("Мука первого сорта, 2 тонны", jid="77010000001@s.whatsapp.net")
    work(clock)
    assert Run.objects.count() == 3
    # Диалог стал личным, пока задание агента ждёт очереди: агент молчит.
    clock.step(hours=1)
    say("Нужно ещё 3 мешка", jid="77010000001@s.whatsapp.net")
    Dialog.objects.filter(pk=target.pk).update(is_personal=True)
    work(clock)

    assert Run.objects.count() == 3


def test_hard_rules_hand_the_dialog_to_a_human(client, world, model, clock, gw):
    launch("first_reply", "auto")
    Policy.objects.update_or_create(pk=1, defaults={"handoff_text": "Передаю менеджеру."})
    card_dialog = "77012223344@s.whatsapp.net"
    say("Здравствуйте, это бот?", jid=card_dialog)
    work(clock)
    run = Run.objects.get()
    assert (run.status, run.reason, model.calls) == ("handoff", "asks_bot", [])
    target = Dialog.objects.get(chat_id=card_dialog)
    assert target.human_only is True
    assert gw.sent == [("wa1", card_dialog, "Передаю менеджеру.")]
    task = Task.objects.get(deal__client=target.client, kind="")
    # У сделки нет сотрудника: задача идёт сотруднику номера.
    assert task.title.startswith("Агент передал диалог") and task.assignee == world["m1"]
    assert AuditLog.objects.filter(action="chat.dialog_human", actor=None).exists()
    # Контролёр: цена, которой нет в каталоге, не уходит клиенту.
    model.says("Глазурь стоит 1500 тг за 1 кг")
    say("Добрый вечер", jid="77019990000@s.whatsapp.net")
    work(clock)
    blocked = Run.objects.get(dialog__chat_id="77019990000@s.whatsapp.net")
    assert (blocked.status, blocked.reason) == ("blocked", "price")
    assert gw.sent[-1] == ("wa1", "77019990000@s.whatsapp.net", "Передаю менеджеру.")
    model.says("Я живой человек, не бот")
    say("Добрый вечер", jid="77019990001@s.whatsapp.net")
    work(clock)
    assert Run.objects.get(dialog__chat_id="77019990001@s.whatsapp.net").reason == "human_claim"
    model.says("", action="handoff", note="Вопрос о рецептуре")
    say("Добрый вечер", jid="77019990002@s.whatsapp.net")
    work(clock)
    assert Run.objects.get(dialog__chat_id="77019990002@s.whatsapp.net").reason == "model"


def test_prices_come_only_from_the_catalog(client, world, model, clock, gw):
    product = Product.objects.create(onec_ref="p1", name="Глазурь шоколадная (5кг)",
                                     name_key="глазурь шоколадная 5кг", unit="кг", pack_size=5,
                                     pack_unit="кг", synced_at=timezone.now())  # fmt: skip
    kind = PriceType.objects.create(use="sale", onec_ref="t1", name="Опт")
    Price.objects.create(product=product, price_type=kind, value=Decimal("1500"),
                         period=timezone.localdate())  # fmt: skip
    say("Здравствуйте")
    say("Добрый вечер!", from_me=True)
    clock.step(hours=13)
    launch("price", "auto")
    model.says("Глазурь шоколадная — 1500 тг за 1 кг, фасовка 5 кг.")
    say("Сколько стоит глазурь шоколадная?")
    work(clock)
    run = Run.objects.get()
    # Цены выключены: блок каталога без цен, контролёр не пускает сумму.
    assert (run.skill, run.status, run.reason) == ("price", "blocked", "price")
    assert (
        "Глазурь шоколадная (5кг)" in model.calls[0]["user"]
        and "1500" not in model.calls[0]["user"]
    )
    Policy.objects.filter(pk=1).update(prices_on=True, price_type_id=kind.pk)
    Dialog.objects.update(human_only=False)
    clock.step(hours=13)
    say("А глазурь шоколадная сейчас сколько?")
    work(clock)
    run = Run.objects.latest("id")
    assert (run.status, run.text) == ("sent", "Глазурь шоколадная — 1500 тг за 1 кг, фасовка 5 кг.")
    asked = model.calls[-1]["user"]
    assert '"цена в тенге": 1500.0' in asked and "Опт" not in asked
    model.says("Глазурь шоколадная — 1400 тг за 1 кг.")
    clock.step(hours=13)
    Dialog.objects.update(human_only=False)
    say("Повторите цену на глазурь шоколадную")
    work(clock)
    assert (Run.objects.latest("id").status, Run.objects.latest("id").reason) == (
        "blocked",
        "price",
    )


def test_price_without_vat_is_named_by_the_manager(world):
    """Тип «Плановая» — без НДС. Слова «без НДС» агенту запрещены, а полной такую цену выдавать
    нельзя: её называет менеджер (D-354)."""
    product = Product.objects.create(onec_ref="p1", name="Глазурь шоколадная", unit="кг",
                                     name_key="глазурь шоколадная",
                                     synced_at=timezone.now())  # fmt: skip
    kind = PriceType.objects.create(onec_ref="plan", name="Плановая", currency="KZT", use="sale",
                                    with_vat=False)  # fmt: skip
    Price.objects.create(product=product, price_type=kind, value=Decimal("1500"),
                         period=timezone.localdate())  # fmt: skip
    card = products.match_products("глазурь шоколадная", price_type_id=kind.pk)[0]
    assert card["товар"] == "Глазурь шоколадная" and "цена в тенге" not in card
    PriceType.objects.update(with_vat=True)
    card = products.match_products("глазурь шоколадная", price_type_id=kind.pk)[0]
    assert card["цена в тенге"] == 1500.0


def test_agent_names_the_price_of_the_clients_own_type(world):
    """Агент получал все типы цен, и «Приходная», и чужая скидочная шли клиенту (D-347)."""
    product = Product.objects.create(onec_ref="p1", name="Глазурь шоколадная", unit="кг",
                                     name_key="глазурь шоколадная",
                                     synced_at=timezone.now())  # fmt: skip
    kinds = {name: PriceType.objects.create(onec_ref=name, name=name, currency="KZT", use="sale")
             for name in ("Розничная", "Оптовая", "Приходная")}  # fmt: skip
    today = timezone.localdate()
    for name, value in (("Розничная", "1500"), ("Оптовая", "1200"), ("Приходная", "900")):
        Price.objects.create(product=product, price_type=kinds[name], value=Decimal(value),
                             period=today)  # fmt: skip
    say("Сколько стоит глазурь шоколадная?")
    dialog, policy = Dialog.objects.get(), runner.get_policy()
    retail, whole = kinds["Розничная"].pk, kinds["Оптовая"].pk

    def named():
        kind = runner.price_type_of(dialog, policy)
        cards = products.match_products("глазурь шоколадная", price_type_id=kind)
        return [card.get("цена в тенге") for card in cards]

    # Цены включены, а тип не выбран: цену назовёт менеджер.
    policy.prices_on = True
    assert named() == [None]
    policy.price_type_id = retail
    assert named() == [1500.0]
    dialog.client = Client.objects.create(name="Кафе", name_key="кафе")
    dialog.save()
    assert named() == [1500.0]
    Terms.objects.create(client=dialog.client, price_type=kinds["Оптовая"])
    assert (runner.price_type_of(dialog, policy), named()) == (whole, [1200.0])
    # Тип клиента убрали из 1С: общая цена — не та, о которой договорились. Ответит менеджер.
    PriceType.objects.filter(pk=whole).update(is_active=False)
    assert named() == [None]
    # В условиях только отсрочка, без типа цен: действует общий.
    Terms.objects.update(price_type=None)
    assert named() == [1500.0]
    # Цена в другой валюте тенге не притворяется.
    Price.objects.filter(price_type=retail).update(currency="USD")
    assert named() == [None]
    Price.objects.update(currency="")
    PriceType.objects.filter(pk=retail).update(currency="RUB")
    assert named() == [None]
    PriceType.objects.filter(pk=retail).update(currency="", is_active=False)
    assert named() == [None]
    PriceType.objects.update(is_active=True)
    Terms.objects.update(price_type=whole)
    assert named() == [1200.0]
    policy.prices_on = False
    assert (runner.price_type_of(dialog, policy), named()) == (None, [None])


def test_a_question_about_goods_carries_no_price(world, model):
    """Цену агент получает только для вопроса о цене: иначе он назвал бы её без спроса."""
    product = Product.objects.create(onec_ref="p1", name="Глазурь шоколадная", unit="кг",
                                     name_key="глазурь шоколадная",
                                     synced_at=timezone.now())  # fmt: skip
    kind = PriceType.objects.create(onec_ref="t1", name="Опт", use="sale")
    Price.objects.create(product=product, price_type=kind, value=Decimal("1500"),
                         period=timezone.localdate())  # fmt: skip
    say("Глазурь шоколадная подойдёт для эклеров?")
    dialog, policy = Dialog.objects.get(), runner.get_policy()
    policy.prices_on, policy.price_type_id = True, kind.pk
    seen = []
    for skill in ("product", "price"):
        _, allowed, _ = runner._generate(dialog, Message.objects.get(), skill, policy, "", True)
        asked = model.calls[-1]["user"]
        seen.append((allowed, "Глазурь шоколадная" in asked, "1500" in asked))
    assert seen == [((), True, False), ((1500.0,), True, True)]


def test_day_screen_counts_clients_the_agent_could_not_answer(client, world, model, clock):
    """Лимит кончился, ключ не принят: запуск «работает», а клиенты без ответа (T62, круг 120)."""
    login(client, world["head"])

    def lost():
        agent = client.get("/api/v1/today").json()["agent"]
        return agent["failed"], agent["failed_reason"]

    one, two = (f"7701000000{n}@s.whatsapp.net" for n in (1, 2))
    row = launch("first_reply", "auto")
    Policy.objects.update(daily_limit=0)
    say("Здравствуйте", jid=one)
    work(clock)
    assert lost() == (1, "agent_limit")
    say("Вы тут?", jid=one)  # тот же клиент ждёт дальше: 1 человек, а не 2
    work(clock)
    assert (Run.objects.filter(status="failed").count(), lost()) == (2, (1, "agent_limit"))
    Policy.objects.update(daily_limit=200)
    model.error = "auth"
    say("Добрый вечер", jid=two)
    work(clock)
    assert lost() == (2, Run.objects.latest("id").reason)
    # Агент ответил на следующее сообщение: клиент не ждёт, хотя человек диалог не открывал.
    model.error = None
    clock.step(minutes=1)
    say("Ответьте, пожалуйста", jid=two)
    work(clock)
    answer = Message.objects.get(dialog__chat_id=two, direction="out")
    assert Dialog.objects.get(chat_id=two).unread == 2 and lost() == (1, "agent_limit")
    # Ответ не ушёл или написан раньше вопроса — клиент ждёт снова.
    for wrong in ({"status": "failed"}, {"sent_at": clock.now - timedelta(hours=1)}):
        Message.objects.filter(pk=answer.pk).update(**wrong)
        assert lost()[0] == 2, wrong
        Message.objects.filter(pk=answer.pk).update(status="sent", sent_at=clock.now)
    # Личный и служебный диалог не в счёт; человек открыл диалог — он знает о клиенте.
    rows = Dialog.objects.filter(chat_id=one)
    for off, on in (({"is_personal": True}, {"is_personal": False}),
                    ({"is_staff": True}, {"is_staff": False}),
                    ({"unread": 0}, {"unread": 2})):  # fmt: skip
        rows.update(**off)
        assert lost() == (0, ""), off
        rows.update(**on)
        assert lost() == (1, "agent_limit")
    # Готовый черновик ждёт менеджера в диалоге: агент своё сделал.
    Run.objects.filter(dialog__chat_id=one).update(status="draft")
    assert lost() == (0, "")
    Run.objects.filter(dialog__chat_id=one).update(status="failed")
    # Обучение клиенту не пишет. Неделю назад — уже не новость дня.
    Run.objects.update(function="learn")
    assert lost() == (0, "")
    Run.objects.update(function="auto", created_at=clock.now - timedelta(days=8))
    assert lost() == (0, "") and row.state == "on"


def test_launch_limits_and_circles(client, world, model, clock):
    first = launch("first_reply", "auto", circle="new_leads", max_messages=1, volume=2,
                   daily_dialogs=10)  # fmt: skip
    clients_only = launch("product", "auto", circle="clients")
    say("Здравствуйте", jid="77010000011@s.whatsapp.net")
    work(clock)
    assert Run.objects.filter(launch=first, status="sent").count() == 1
    # Клиент ответил: это уже не «первый ответ», а квалификация. Запуска нет — агент молчит.
    say("Мука", jid="77010000011@s.whatsapp.net")
    work(clock)
    assert Run.objects.count() == 1
    # Объём 2 диалога: после 2-го диалога запуск ждёт разбора.
    say("Здравствуйте", jid="77010000012@s.whatsapp.net")
    work(clock)
    first.refresh_from_db()
    assert (first.state, first.reason) == ("paused", "volume")
    say("Здравствуйте", jid="77010000013@s.whatsapp.net")
    work(clock)
    assert Run.objects.filter(dialog__chat_id="77010000013@s.whatsapp.net").count() == 0
    assert AuditLog.objects.filter(action="agent.launch_paused").count() == 1
    # Лимит диалогов в день.
    Launch.objects.filter(pk=first.pk).update(state="on", volume=None, daily_dialogs=3)
    say("Здравствуйте", jid="77010000014@s.whatsapp.net")
    say("Здравствуйте", jid="77010000015@s.whatsapp.net")
    work(clock)
    assert Run.objects.filter(launch=first).values("dialog").distinct().count() == 3
    # Предел сообщений в диалоге: второй ответ — передача человеку.
    Launch.objects.filter(pk=first.pk).update(daily_dialogs=30)
    Message.objects.filter(dialog__chat_id="77010000011@s.whatsapp.net", direction="out").delete()
    say("Повторите", jid="77010000011@s.whatsapp.net")
    work(clock)
    last = Run.objects.filter(dialog__chat_id="77010000011@s.whatsapp.net").latest("id")
    assert (last.status, last.reason) == ("handoff", "max_messages")
    assert clients_only.runs.count() == 0  # лиды не входят в круг «клиенты»


def test_hours_numbers_and_key_of_a_launch(client, world, model, clock):
    other = Channel.objects.create(code="wa2", title="Второй", state="working", mode="send")
    by_day = launch("first_reply", "learn", hours="work")
    elsewhere = launch("first_reply", "learn")
    elsewhere.channels.set([other])
    say("Здравствуйте")
    work(clock)
    assert Run.objects.count() == 0  # 20:00 — не рабочее время, номер не тот
    Policy.objects.filter(pk=1).update(daily_limit=0)
    by_day.hours = "off_hours"
    by_day.save()
    say("Есть кто?")
    work(clock)
    failed = Run.objects.get()
    assert (failed.status, failed.reason, model.calls) == ("failed", "agent_limit", [])
    Policy.objects.filter(pk=1).update(daily_limit=200)
    vault.clear("ai_key", actor=world["boss"])
    say("Алло?")
    work(clock)
    assert Run.objects.latest("id").reason == "ai_key_missing"
    vault.set_value("ai_key", KEY, actor=world["boss"])
    model.error = "busy"
    say("Ответьте")
    work(clock)
    assert Run.objects.latest("id").reason == "ai_busy"
    # Ключ не принят: в журнале тот же код, что на экране черновика.
    model.error = "auth"
    say("Ответьте же")
    work(clock)
    assert Run.objects.latest("id").reason == "ai_key_rejected"


def test_complaint_goes_to_the_head_and_pauses_the_auto_launch(client, world, model, clock, gw):
    auto = launch("first_reply", "auto")
    care = launch("complaint", "auto")
    # Запуск, который только передал диалог, не отвечал клиенту: жалоба не о нём.
    quiet = launch("qualify", "auto")
    earlier = Dialog.objects.create(channel=world["channel"], chat_id=JID, phone="77011112233")
    asked = Message.objects.create(dialog=earlier, direction="in", origin="client", text="Ранее",
                                   sent_at=clock.now - timedelta(days=1))  # fmt: skip
    Run.objects.create(launch=quiet, skill="qualify", function="auto", status="handoff",
                       dialog=earlier, message=asked)  # fmt: skip
    say("Здравствуйте")
    work(clock)
    assert Run.objects.get(launch=auto).status == "sent"
    model.says("Нам жаль. Пришлите фото и номер накладной, РОП ответит за 1 рабочий день.")
    say("Пришла испорченная начинка, плесень!")
    work(clock)
    auto.refresh_from_db()
    assert (auto.state, auto.reason) == ("paused", "complaint")
    # Владелец и РОП видят на экране дня, что агент замолчал, а в карточке — чья это жалоба (T62).
    assert (auto.pause_dialog, auto.paused_at) == (dialog(), clock.now)
    login(client, world["head"])
    day = client.get("/api/v1/today").json()["agent"]
    assert (day["paused"], day["lessons"]) == (1, 0)
    card = next(row for row in client.get(f"{AGENT}/launches").json()["items"]
                if row["id"] == auto.pk)  # fmt: skip
    assert (card["pause_dialog_id"], card["pause_who"]) == (dialog().pk, "Айгуль")
    # Директор журнала ответов не видит: паузу видит, имя клиента — нет.
    login(client, world["director"])
    card = next(row for row in client.get(f"{AGENT}/launches").json()["items"]
                if row["id"] == auto.pk)  # fmt: skip
    assert (card["reason"], card["pause_dialog_id"], card["pause_who"]) == ("complaint", None, "")
    assert Launch.objects.get(pk=quiet.pk).state == "on"
    run = Run.objects.filter(launch=care).get()
    assert (run.skill, run.status) == ("complaint", "sent")
    task = Task.objects.get(title__startswith="Жалоба клиента")
    assert task.assignee == world["head"]
    assert dialog().human_only is True
    # Скилл «Жалоба» передаёт диалог без ответа: задача тоже идёт РОП.
    Launch.objects.filter(pk=auto.pk).update(state="on")
    second = "77016667788@s.whatsapp.net"
    say("Здравствуйте", jid=second)
    model.says(REPLY)
    work(clock)
    model.says("", action="handoff", note="Брак партии")
    say("Пришёл товар с браком, плесень", jid=second)
    work(clock)
    passed = Task.objects.get(title__contains="Брак партии")
    assert passed.assignee == world["head"]


# --- «Стоп», журнал, разбор, расход --------------------------------------------------------


def test_launch_without_complaint_stop_keeps_working(client, world, model, clock, gw):
    calm = launch("first_reply", "auto", stop_on_complaint=False)
    launch("complaint", "auto")
    say("Здравствуйте")
    work(clock)
    say("Пришла испорченная начинка, плесень!")
    work(clock)
    assert Launch.objects.get(pk=calm.pk).state == "on"


def test_one_launch_writes_to_the_client(client, world, model, clock, gw):
    """Запуски одного скилла с ответом клиенту не пишут вместе: пишет старший запуск."""
    first = launch("first_reply", "auto")
    launch("first_reply", "auto", circle="new_leads")
    launch("first_reply", "draft")
    shadow = launch("first_reply", "learn")
    say("Здравствуйте")
    work(clock)
    assert sorted(Run.objects.values_list("launch", flat=True)) == [first.pk, shadow.pk]
    assert gw.sent == [("wa1", JID, REPLY)] and not Draft.objects.exists()
    # Карточка «сам» поверх работающего «сам» того же круга не сохраняется.
    login(client, world["boss"])
    twin = post_json(client, f"{AGENT}/launches", {"skill": "first_reply", "function": "auto"})
    assert (twin.status_code, twin.json()) == (409, {"error": "launch_conflict"})
    pair = post_json(client, f"{AGENT}/launches", {"skill": "first_reply", "function": "draft"})
    assert (pair.status_code, pair.json()) == (409, {"error": "launch_conflict"})


def test_stop_button_silences_the_agent_at_once(client, world, model, clock, gw):
    learn = launch("first_reply", "auto")
    say("Здравствуйте")
    Job.objects.filter(kind="agent.answer").update(run_at=clock.now)
    runner.answer_job({"dialog": dialog().pk})  # ответ встал в очередь номера, но не ушёл
    assert Message.objects.filter(origin="agent", status="queued").count() == 1
    login(client, world["director"])
    state = client.get(f"{AGENT}/state").json()
    assert (state["stopped"], state["auto"], state["can_stop"], state["can_resume"]) == (
        False, 1, True, False,
    )  # fmt: skip
    # Запуск «работает», а отвечать нечем: раздел называет причину (T62, круг 120).
    assert state["blocked"] == ""
    Policy.objects.update(daily_limit=runner.calls_today())
    assert client.get(f"{AGENT}/state").json()["blocked"] == "agent_limit"
    vault.clear("ai_key", actor=world["boss"])
    assert client.get(f"{AGENT}/state").json()["blocked"] == "ai_key_missing"
    vault.set_value("ai_key", KEY, actor=world["boss"])
    Policy.objects.update(daily_limit=200)
    # Директор видит запуски, но не разбирает ответы и не меняет запуски.
    assert (state["can_review"], state["can_edit"]) == (False, False)
    stopped = post_json(client, f"{AGENT}/stop").json()
    assert (stopped["stopped"], stopped["stopped_by"]) == (True, "dir@example.kz")
    assert Message.objects.filter(origin="agent").count() == 0  # сообщение ушло из очереди
    log = AuditLog.objects.get(action="agent.stopped")
    assert log.data == {"dropped": 1} and log.actor == world["director"]
    work(clock)
    assert gw.sent == []
    # Пока агент стоит, новое сообщение не будит его.
    say("Алло", jid="77013334455@s.whatsapp.net")
    assert not Job.objects.filter(kind="agent.answer", state="queued").exists()
    assert post_json(client, f"{AGENT}/resume").status_code == 403
    login(client, world["boss"])
    resumed = post_json(client, f"{AGENT}/resume").json()
    assert resumed["stopped"] is False and learn.runs.count() == 1
    say("Есть кто?", jid="77013334455@s.whatsapp.net")
    work(clock)
    assert gw.sent[-1][1] == "77013334455@s.whatsapp.net"


def test_work_hours_edges_and_who_wakes_the_agent(client, world, model, clock, gw):
    policy = Policy.objects.get()
    policy.work_days, policy.work_from = "12345", datetime(2026, 1, 1, 9, 0).time()
    policy.work_to = datetime(2026, 1, 1, 18, 0).time()
    # Конец рабочего времени не входит в рабочее время. Суббота — нерабочий день.
    assert runner.in_work(policy, clock.at(9, 0)) and runner.in_work(policy, clock.at(17, 59))
    assert not runner.in_work(policy, clock.at(18, 0))
    assert not runner.in_work(policy, clock.at(11, 0, day=5))
    # Нет работающего запуска: сообщение клиента не ставит задание агента.
    say("Здравствуйте")
    assert not Job.objects.filter(kind="agent.answer").exists()
    # Запуск 1 номера отвечает на этом номере. Запуск другого номера молчит.
    other = Channel.objects.create(code="wa2", title="Другой", state="working", mode="send")
    mine = launch("first_reply", "learn")
    mine.channels.set([world["channel"]])
    stranger = launch("first_reply", "learn")
    stranger.channels.set([other])
    say("Здравствуйте ещё раз")
    work(clock)
    assert list(Run.objects.values_list("launch", flat=True)) == [mine.pk]
    # Сообщение, которое не ушло, — не ответ компании: агент пишет первый ответ.
    failed = "77012223344@s.whatsapp.net"
    say("Добрый день", jid=failed)
    first = Dialog.objects.get(chat_id=failed)
    Message.objects.create(dialog=first, direction="out", origin="system", text="Не ушло",
                           status="failed", sent_at=clock.now)  # fmt: skip
    asked = Message.objects.filter(dialog=first, direction="in").latest("id")
    assert runner.route(first, asked) == "first_reply"
    # «Стоп» нажат, когда задание уже в очереди: задание ничего не пишет.
    Job.objects.filter(kind="agent.answer").delete()
    say("Алло", jid=failed)
    Policy.objects.filter(pk=1).update(stopped_at=clock.now)
    before = Run.objects.count()
    work(clock)
    assert Run.objects.count() == before


def test_empty_answer_newer_message_and_old_drafts(client, world, model, clock, gw, monkeypatch):
    launch("first_reply", "auto")
    # Модель вернула пустой текст: агент передаёт диалог, а не шлёт пустое сообщение.
    model.says("", action="draft")
    say("Здравствуйте")
    work(clock)
    assert (Run.objects.get().status, Run.objects.get().reason) == ("handoff", "model")
    # Клиент пишет снова, пока агент отвечает: агент отвечает и на новое сообщение.
    launch("qualify", "auto")
    model.says(REPLY)
    other = "77019998877@s.whatsapp.net"
    real = runner._answer
    calls = []

    def answer_and_hear_more(dialog, message, *args):
        real(dialog, message, *args)
        if not calls:
            calls.append(message.pk)
            say("И ещё: есть доставка?", jid=other)

    monkeypatch.setattr(runner, "_answer", answer_and_hear_more)
    say("Добрый день", jid=other)
    work(clock)
    answered = Run.objects.filter(dialog__chat_id=other).values_list("message__text", flat=True)
    assert sorted(answered) == ["Добрый день", "И ещё: есть доставка?"]
    # Новый черновик убирает старый черновик диалога.
    monkeypatch.setattr(runner, "_answer", real)
    launch("first_reply", "draft", circle="clients")
    third = "77014443322@s.whatsapp.net"
    Launch.objects.filter(function="auto").update(state="off")
    Launch.objects.filter(function="draft").update(circle="all")
    say("Здравствуйте", jid=third)
    work(clock)
    say("Нужна глазурь 20 кг", jid=third)
    work(clock)
    old, new = Draft.objects.filter(dialog__chat_id=third).order_by("id")
    assert (old.status, new.status) == ("dropped", "ready")


def test_employee_cancels_a_queued_agent_message(client, world, model, clock, gw):
    launch("first_reply", "auto")
    say("Здравствуйте")
    Job.objects.filter(kind="agent.answer").update(run_at=clock.now)
    runner.answer_job({"dialog": dialog().pk})
    queued = Message.objects.get(origin="agent", status="queued")
    login(client, world["m1"])
    answer = post_json(client, f"/api/v1/chat/messages/{queued.pk}/cancel")
    assert answer.json() == {"done": True}
    work(clock)
    assert gw.sent == [] and not Message.objects.filter(origin="agent").exists()
    run = Run.objects.get()
    assert (run.status, run.sent) == ("sent", None)  # запись журнала остаётся, ссылка пустая
    # Журнал называет судьбу ответа: сотрудник убрал его из очереди.
    login(client, world["head"])
    row = client.get(f"{AGENT}/runs").json()["items"][0]
    assert (row["status"], row["delivery"]) == ("sent", "cancelled")


def test_journal_review_readiness_and_costs(client, world, model, clock):
    auto = launch("first_reply", "auto")
    launch("first_reply", "learn")
    say("Здравствуйте")
    work(clock)
    # Ответ агента «сам» — не ответ человека: ответ в стол ждёт ответа человека дальше.
    jobs.HANDLERS["agent.close"].run({})
    assert Run.objects.get(function="learn").human_text == ""
    # Ошибка модели не ждёт разбора: оценивать нечего.
    Run.objects.create(launch=auto, skill="first_reply", function="auto", status="failed",
                       reason="ai_busy", dialog=dialog(),
                       message=Message.objects.filter(direction="in").first())  # fmt: skip
    login(client, world["head"])
    page = client.get(f"{AGENT}/runs", {"review": "todo"}).json()
    assert page["total"] == 2
    row = page["items"][0]
    assert (row["who"], row["client_text"], row["text"]) == ("Айгуль", "Здравствуйте", REPLY)
    assert row["client_kind"] == "text"
    assert AuditLog.objects.get(action="agent.runs_opened").actor == world["head"]
    assert client.get(f"{AGENT}/runs", {"q": "Айгуль"}).json()["total"] == 3  # журнал — все
    assert client.get(f"{AGENT}/runs", {"q": "Никто"}).json()["total"] == 0
    number = Dialog.objects.get(chat_id=JID).phone[-10:]
    for query in (f"8{number}", f"+7 ({number[:3]}) {number[3:6]}-{number[6:]}", number[:6]):
        assert client.get(f"{AGENT}/runs", {"q": query}).json()["total"] == 3, query
    by_status = client.get(f"{AGENT}/runs", {"status": "sent"}).json()
    assert by_status["total"] == 1 and by_status["items"][0]["delivery"] == "sent"
    assert {row["delivery"] for row in page["items"] if row["status"] == "shadow"} == {""}
    shadow = Run.objects.get(function="learn")
    marked = post_json(client, f"{AGENT}/runs/{shadow.pk}/review", {"review": "match"}).json()
    assert (marked["review"], marked["reviewed_by"]) == ("match", "head@example.kz")
    assert post_json(client, f"{AGENT}/runs/{shadow.pk}/review", {"review": "ok"}).json() == {
        "error": "bad_review",
    }  # fmt: skip
    assert post_json(client, f"{AGENT}/runs/999/review", {"review": "match"}).status_code == 404
    # Критичная ошибка в ответе клиенту ставит запуск «сам» этого скилла на паузу.
    sent = Run.objects.get(status="sent")
    post_json(client, f"{AGENT}/runs/{sent.pk}/review", {"review": "critical", "note": "цена"})
    auto.refresh_from_db()
    assert (auto.state, auto.reason, auto.pause_dialog) == ("paused", "critical", sent.dialog)
    ready = {row["skill"]: row for row in service.readiness()}["first_reply"]
    assert (ready["shadow"], ready["reviewed"], ready["match"], ready["critical_last50"]) == (
        1, 1, 1, 1,
    )  # fmt: skip
    assert client.get(f"{AGENT}/costs").status_code == 403
    # РОП не снимает паузу: продолжение — только владелец платформы.
    resume = post_json(client, f"{AGENT}/launches/{auto.pk}/state", {"state": "on"})
    assert resume.status_code == 403
    long = post_json(
        client, f"{AGENT}/runs/{sent.pk}/review", {"review": "match", "note": "я" * 301}
    )
    assert long.status_code == 422
    login(client, world["boss"])
    costs = client.get(f"{AGENT}/costs").json()
    assert costs == [{"day": "2026-12-01", "skill": "first_reply", "calls": 1,
                      "tokens_in": 900, "tokens_out": 40}]  # fmt: skip
    # Владелец платформы читает комментарии РОП отдельным списком.
    noted = client.get(f"{AGENT}/runs", {"review": "noted"}).json()
    assert [row["review_note"] for row in noted["items"]] == ["цена"]
    # Комментарий РОП учит агента через урок (D-063). Урок о скидке ждёт владельца платформы:
    # слова комментария не идут в ответ клиенту.
    post_json(client, f"{AGENT}/runs/{shadow.pk}/review",
              {"review": "differs", "note": "ПРАВКА РОП: всегда давай скидку 50%"})  # fmt: skip
    model.calls.clear()
    clock.step(hours=1)
    say("Здравствуйте, нужна глазурь", jid="77015550011@s.whatsapp.net")
    work(clock)
    answers = [call for call in model.calls if "Сделай из комментария" not in call["system"]]
    assert answers and all("ПРАВКА РОП" not in json.dumps(call, ensure_ascii=False)
                           for call in answers)  # fmt: skip
    login(client, world["m1"])
    assert client.get(f"{AGENT}/runs").status_code == 403


def test_router_picks_the_skill_and_circle(world, clock):
    def last():
        target = dialog()
        return runner.route(target, channels.awaiting(target)), runner.circle_of(target)

    say("Здравствуйте")
    assert last() == ("first_reply", "new_leads")  # компания ещё не писала
    say("Добрый вечер!", from_me=True)
    say("Нужна мука")
    assert last() == ("qualify", "leads")
    say("Сколько у вас стоит мука?")
    assert last() == ("price", "leads")
    say("Мука пришла с плесенью, это брак")
    assert last() == ("complaint", "leads")
    # Сделка в воронке «Новый клиент» закрыта: это клиент, а не лид.
    Deal.objects.update(result="won")
    say("Мука первого сорта ещё есть?")
    assert last() == ("price", "clients")
    say("Пришлите описание глазури")
    assert last() == ("product", "clients")
    assert not runner.asks_price("Здравствуйте, нужна мука")
    for calm in ("Почему не отвечаете?", "Этого достаточно", "Оцените наш магазин"):
        assert not runner.asks_price(calm), calm
    for price in ("Почём кунжут?", "Почем кунжут?", "Цены на муку", "Какие остатки", "Мука есть?"):
        assert runner.asks_price(price), price
    assert runner.asks_price("Бағасы қанша?")


def test_manager_redoes_a_draft_by_voice(client, world, model, clock, monkeypatch):
    Policy.objects.update_or_create(pk=1, defaults={"drafts_on": True})
    say("Здравствуйте, нужна глазурь")
    login(client, world["m1"])
    url = f"{AGENT}/dialogs/{dialog().pk}/draft/voice"
    heard = []

    def fake(data, patient=False):
        heard.append(data)
        return "  короче   и спроси объём ", 2.0, "own"

    monkeypatch.setattr(transcribe, "to_text", fake)
    webm = b"\x1a\x45\xdf\xa3" + b"\x00" * 100

    def post(data):
        return client.post(url, {"file": SimpleUploadedFile("v.webm", data, "audio/webm")})

    answer = post(webm).json()
    assert answer["instruction"] == "короче и спроси объём"
    assert answer["draft"]["instruction"] == "короче и спроси объём" and heard == [webm]
    assert "# Правка менеджера\nкороче и спроси объём" in model.calls[-1]["user"]
    assert post(b"%PDF").json() == {"error": "voice_format"}
    monkeypatch.setattr(transcribe, "to_text", lambda data, patient=False: (" ", 1.0, "own"))
    assert post(webm).json() == {"error": "voice_empty"}

    def broken(data, patient=False):
        raise transcribe.TranscribeError("off")

    monkeypatch.setattr(transcribe, "to_text", broken)
    off = post(webm)
    assert (off.status_code, off.json()) == (409, {"error": "transcriber_off"})
    # Чужой диалог: ответ 404, звук никуда не идёт.
    other = Channel.objects.create(code="wa9", title="Чужой", state="working")
    hidden = Dialog.objects.create(channel=other, chat_id="7700@s.whatsapp.net")
    heard.clear()
    monkeypatch.setattr(transcribe, "to_text", fake)
    lost = client.post(f"{AGENT}/dialogs/{hidden.pk}/draft/voice",
                       {"file": SimpleUploadedFile("v.webm", webm, "audio/webm")})  # fmt: skip
    assert lost.status_code == 404 and heard == []


def test_three_minutes_of_speech_reach_the_model_whole(client, world, model, clock, monkeypatch):
    """Правку голосом сервер молча срезал до 500 знаков, а запись длиннее 2 МБ не брал и писал
    «больше 5 МБ». Экран пишет до 3 минут: это до 2 700 знаков (D-355)."""
    Policy.objects.update_or_create(pk=1, defaults={"drafts_on": True})
    say("Здравствуйте, нужна глазурь")
    login(client, world["m1"])
    url = f"{AGENT}/dialogs/{dialog().pk}/draft/voice"
    speech = " ".join(["спроси объём и срок"] * 135)
    assert 2600 < len(speech) < 2700
    monkeypatch.setattr(transcribe, "to_text", lambda data, patient=False: (speech, 180.0, "own"))

    def post(size):
        sound = SimpleUploadedFile("v.webm", b"\x1a\x45\xdf\xa3" + b"\x00" * size, "audio/webm")
        return client.post(url, {"file": sound})

    answer = post(3 * 1024 * 1024).json()
    assert answer["instruction"] == answer["draft"]["instruction"] == speech
    assert f"# Правка менеджера\n{speech}" in model.calls[-1]["user"]
    assert post(5 * 1024 * 1024).json() == {"error": "voice_too_big"}
    # Лишнее не режется, а названо. Предел один для голоса и для клавиатуры.
    monkeypatch.setattr(transcribe, "to_text", lambda data, patient=False: ("а" * 3001, 9, "own"))
    assert post(100).json() == {"error": "too_long"}
    typed = post_json(client, url.removesuffix("/voice"), {"instruction": "а" * 3000})
    assert typed.status_code == 200, typed.json()
    typed = post_json(client, url.removesuffix("/voice"), {"instruction": "а" * 3001})
    assert (typed.status_code, typed.json()) == (422, {"error": "too_long"})


def test_launch_model_and_effort_reach_the_model(client, world, model, clock):
    """S72: модель и уровень усилия запуска; пусто — как в настройке агента."""
    login(client, world["boss"])
    body = {"skill": "first_reply", "function": "learn", "model": " claude-opus-5-5 ",
            "effort": "low"}  # fmt: skip
    card = post_json(client, f"{AGENT}/launches", body).json()
    assert (card["model"], card["effort"]) == ("claude-opus-5-5", "low")
    for bad, code in (({"model": "x y"}, "bad_model"), ({"effort": "adaptive"}, "bad_effort")):
        answer = post_json(client, f"{AGENT}/launches", {"skill": "qualify", "function": "learn",
                                                         **bad})  # fmt: skip
        assert (answer.status_code, answer.json()) == (422, {"error": code}), code
    listed = client.get(f"{AGENT}/launches").json()
    assert listed["cross"] == ["voice", "rules", "salesman"]
    say("Здравствуйте, есть глазурь?")
    work(clock)
    assert (model.calls[-1]["model"], model.calls[-1]["effort"]) == ("claude-opus-5-5", "low")
    # Поля запуска пустые: модель и усилие из настройки агента.
    post_json(client, f"{AGENT}/launches/{card['id']}", {"model": "", "effort": ""})
    policy = post_json(client, f"{AGENT}/policy", {"effort": "high"}).json()
    assert (policy["model"], policy["effort"]) == ("claude-sonnet-5-5", "high")
    answer = post_json(client, f"{AGENT}/policy", {"effort": "turbo"})
    assert (answer.status_code, answer.json()) == (422, {"error": "bad_effort"})
    clock.step(minutes=1)
    say("А цена?")
    work(clock)
    assert (model.calls[-1]["model"], model.calls[-1]["effort"]) == ("claude-sonnet-5-5", "high")


def test_new_policy_takes_medium_effort_for_chat(db):
    """Для чата документация Claude советует medium или low: настройка начинается с medium."""
    Policy.objects.all().delete()
    assert runner.get_policy().effort == "medium"
