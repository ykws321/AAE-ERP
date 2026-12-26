"""Сводка в Telegram (S55, D-098): модуль есть, переключатель компании выключен."""

import io
import json
import urllib.error
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.accounts.models import SectionOff
from apps.audit.models import AuditLog
from apps.clients.models import Client
from apps.onec.models import SyncRun
from apps.orders.models import Order
from apps.summary.models import METRICS
from apps.telegram import bot, service
from apps.telegram.models import Link, Switch
from apps.vault import service as vault

from . import test_channels as chat
from .test_channels import gateway_settings, gw, staff  # noqa: F401
from .test_reports import at

ACCOUNT = "/api/v1/account/telegram"
CONSOLE = "/api/v1/telegram/state"


class FakeBot:
    def __init__(self):
        self.calls = []
        self.updates = []
        self.fail = {}

    def __call__(self, token, method, params=None):
        self.calls.append((method, params or {}))
        if method in self.fail:
            raise bot.BotError(self.fail[method])
        if method == "getMe":
            return {"username": "aae_probe_bot"}
        if method == "getUpdates":
            return self.updates
        return {"message_id": len(self.calls)}

    def sent(self):
        return [(params["chat_id"], params["text"]) for method, params in self.calls
                if method == "sendMessage"]  # fmt: skip


@pytest.fixture
def fake(monkeypatch):
    found = FakeBot()
    monkeypatch.setattr(bot, "call", found)
    return found


def post(client, path, body=None):
    return client.post(path, body or {}, content_type="application/json")


def turn_on(staff):  # noqa: F811
    vault.set_value(service.TOKEN, "123:probe", actor=staff["boss"])
    service.set_on(staff["boss"], True)


def update(number, text, chat_id=555, kind="private"):
    return {"update_id": number, "message": {"text": text, "chat": {"id": chat_id, "type": kind}}}


# --- Выключено по умолчанию -------------------------------------------------------------------


def test_off_by_default_does_nothing(client, staff, fake, monkeypatch):  # noqa: F811
    vault.set_value(service.TOKEN, "123:probe", actor=staff["boss"])
    Link.objects.create(user=staff["director"], chat_id="9")  # привязан, пока было включено
    chat.login(client, staff["head"])
    assert client.get(ACCOUNT).json() == {"on": False, "allowed": True, "linked": False,
                                          "morning": True}  # fmt: skip
    assert post(client, f"{ACCOUNT}/link").json() == {"error": "telegram_off"}
    monkeypatch.setattr(timezone, "now", lambda: at(date(2026, 12, 2), 9))
    service.poll({})
    service.morning({})
    assert fake.calls == []  # к Telegram система не обращалась


def test_owner_switches_it_on(client, staff, fake):  # noqa: F811
    chat.login(client, staff["boss"])
    assert client.get(CONSOLE).json() == {"on": False, "token_set": False, "bot_name": "",
                                          "links": []}  # fmt: skip
    assert post(client, CONSOLE, {"on": True}).json() == {"error": "telegram_no_token"}
    vault.set_value(service.TOKEN, "123:probe", actor=staff["boss"])
    assert post(client, CONSOLE, {"on": True}).json()["on"] is True
    assert AuditLog.objects.filter(action="telegram.switched").count() == 1
    assert post(client, CONSOLE, {"on": False}).json()["on"] is False
    chat.login(client, staff["head"])
    assert post(client, CONSOLE, {"on": True}).json() == {"error": "forbidden"}


# --- Привязка ---------------------------------------------------------------------------------


def test_link_by_code_and_stop(client, staff, fake):  # noqa: F811
    turn_on(staff)
    chat.login(client, staff["m1"])
    assert client.get(ACCOUNT).json()["allowed"] is False
    assert post(client, f"{ACCOUNT}/link").json() == {"error": "forbidden"}
    chat.login(client, staff["head"])
    url = post(client, f"{ACCOUNT}/link").json()["url"]
    assert url.startswith("https://t.me/aae_probe_bot?start=")
    code = url.split("=", 1)[1]
    post(client, f"{ACCOUNT}/link")  # новая ссылка: старый код больше не работает
    assert [method for method, _ in fake.calls] == ["getMe"]  # имя бота — 1 раз
    fresh = Link.objects.get(user=staff["head"])
    assert code not in fresh.code_hash  # код хранится хешем

    fake.updates = [update(10, "/start wrong"), update(11, f"/start {code}"),
                    update(12, "/start x", kind="group")]  # fmt: skip
    service.poll({})
    assert Switch.objects.get().offset == 13
    assert fake.sent() == [("555", service.TEXTS["unknown"]), ("555", service.TEXTS["unknown"])]
    assert client.get(ACCOUNT).json()["linked"] is False

    good = post(client, f"{ACCOUNT}/link").json()["url"].split("=", 1)[1]
    fake.calls.clear()
    fake.updates = [update(13, f"/start {good}")]
    service.poll({})
    assert fake.calls[0][1]["offset"] == 13
    assert client.get(ACCOUNT).json()["linked"] is True
    assert fake.sent() == [("555", service.TEXTS["linked"])]
    assert AuditLog.objects.filter(action="telegram.linked").count() == 1
    fake.calls.clear()
    fake.updates = [update(14, f"/start {good}", chat_id=999)]  # код работает 1 раз
    service.poll({})
    assert fake.sent() == [("999", service.TEXTS["unknown"])]
    assert Link.objects.get(user=staff["head"]).chat_id == "555"

    fake.calls.clear()
    fake.updates = [update(15, "/stop")]
    service.poll({})
    assert client.get(ACCOUNT).json()["linked"] is False
    assert fake.sent() == [("555", service.TEXTS["stopped"])]


def test_expired_code_and_unlink(client, staff, fake, monkeypatch):  # noqa: F811
    turn_on(staff)
    chat.login(client, staff["head"])
    code = post(client, f"{ACCOUNT}/link").json()["url"].split("=", 1)[1]
    later = timezone.now() + timedelta(minutes=16)
    monkeypatch.setattr(timezone, "now", lambda: later)
    fake.updates = [update(20, f"/start {code}")]
    service.poll({})
    assert Link.objects.get().chat_id == ""
    Link.objects.update(chat_id="777")
    assert post(client, f"{ACCOUNT}/unlink").json()["linked"] is False
    assert post(client, f"{ACCOUNT}/morning", {"on": False}).json()["morning"] is False


# --- Утренняя сводка --------------------------------------------------------------------------


def test_morning_summary_once_a_day(client, staff, fake, monkeypatch):  # noqa: F811
    turn_on(staff)
    cafe = Client.objects.create(name="Проба кафе", name_key="проба кафе")
    yesterday = date(2026, 12, 1)
    Order.objects.create(client=cafe, owner=staff["m1"], stage="payment", stage_at=at(yesterday),
                         total=Decimal("125000"), shipped_at=at(yesterday),
                         due_on=yesterday)  # fmt: skip
    for user, chat_id in (("head", "1"), ("director", "2"), ("m1", "3")):
        Link.objects.create(user=staff[user], chat_id=chat_id)
    Link.objects.create(user=staff["boss"], chat_id="4", morning=False)

    moment = {"now": at(date(2026, 12, 2), 7)}
    monkeypatch.setattr(timezone, "now", lambda: moment["now"])
    service.morning({})
    assert fake.sent() == []  # до 8:00 рано

    moment["now"] = timezone.make_aware(datetime(2026, 12, 2, 8, 5))
    service.morning({})
    sent = fake.sent()
    # Менеджер не руководитель, владелец выключил сводку себе.
    assert [chat_id for chat_id, _ in sent] == ["1", "2"]
    text = sent[0][1]
    assert text.startswith("Сводка за 01.12.2026, вторник")
    assert "Отгружено: 125\u00a0000\u00a0₸, заказов: 1" in text
    assert "Новые клиенты: 1" in text and "Просрочено долга на утро: 125 000 ₸" in text
    service.morning({})
    assert len(fake.sent()) == 2  # 1 сводка в день

    moment["now"] = timezone.make_aware(datetime(2026, 12, 3, 8, 5))
    fake.calls.clear()
    fake.fail["sendMessage"] = "blocked"
    service.morning({})
    assert set(Link.objects.filter(user__in=(staff["head"], staff["director"]))
               .values_list("chat_id", flat=True)) == {""}  # бот закрыт — чата нет  # fmt: skip


def test_no_summary_for_a_person_without_reports(client, staff, fake, monkeypatch):  # noqa: F811
    """Раздел «Отчёты» убран у человека (S97): сводка — те же числа, она тоже не приходит."""
    turn_on(staff)
    for user, chat_id in (("head", "1"), ("director", "2")):
        Link.objects.create(user=staff[user], chat_id=chat_id)
    SectionOff.objects.create(user=staff["director"], code="reports")
    moment = timezone.make_aware(datetime(2026, 12, 2, 8, 5))
    monkeypatch.setattr(timezone, "now", lambda: moment)
    service.morning({})
    assert [chat_id for chat_id, _ in fake.sent()] == ["1"]


def test_summary_waits_for_1c_and_keeps_silent_at_night(staff, fake, monkeypatch):  # noqa: F811
    """Время и строка об обмене — те же, что у сводки в WhatsApp (T62)."""
    turn_on(staff)
    Link.objects.create(user=staff["director"], chat_id="1")
    SyncRun.objects.create(run="r1")
    SyncRun.objects.update(finished_at=timezone.make_aware(datetime(2026, 12, 1, 17, 30)))
    moment = {"now": timezone.make_aware(datetime(2026, 12, 2, 9, 59))}
    monkeypatch.setattr(timezone, "now", lambda: moment["now"])
    service.morning({})
    moment["now"] = timezone.make_aware(datetime(2026, 12, 2, 20, 0))
    service.morning({})
    assert fake.sent() == []
    moment["now"] = timezone.make_aware(datetime(2026, 12, 2, 10, 0))
    service.morning({})
    [(_, text)] = fake.sent()
    assert "Обмен с 1С стоит с 01.12.2026 17:30" in text


def test_owner_picks_numbers_per_chat(client, staff, fake, monkeypatch):  # noqa: F811
    turn_on(staff)
    head = Link.objects.create(user=staff["head"], chat_id="1")
    Link.objects.create(user=staff["director"], chat_id="")  # не привязан: в консоли его нет
    chat.login(client, staff["boss"])
    links = client.get(CONSOLE).json()["links"]
    assert links == [{"id": head.pk, "name": "head@example.kz", "morning": True,
                      "metrics": list(METRICS)}]  # fmt: skip
    path = f"/api/v1/telegram/links/{head.pk}/metrics"
    assert post(client, path, {"metrics": ["salary"]}).json() == {"error": "bad_metrics"}
    assert post(client, path, {"metrics": ["leads", "overdue"]}).json()["links"][0]["metrics"] == [
        "leads", "overdue"]  # fmt: skip
    other = Link.objects.get(user=staff["director"])
    assert post(client, f"/api/v1/telegram/links/{other.pk}/metrics",
                {"metrics": ["leads"]}).json() == {"error": "not_found"}  # fmt: skip
    assert AuditLog.objects.filter(action="telegram.metrics").count() == 1
    chat.login(client, staff["head"])
    assert post(client, path, {"metrics": ["leads"]}).json() == {"error": "forbidden"}

    monkeypatch.setattr(timezone, "now", lambda: timezone.make_aware(datetime(2026, 12, 2, 8, 5)))
    service.morning({})
    assert fake.sent()[0][1].splitlines()[1:] == [
        "Новые лиды: 0",
        "Просрочено долга на утро: 0\u00a0₸",
        "Подробно — «Отчёты» в CRM.",
    ]


def test_down_telegram_retries_later(staff, fake, monkeypatch):  # noqa: F811
    from apps.jobs import service as jobs

    turn_on(staff)
    Link.objects.create(user=staff["head"], chat_id="1")
    monkeypatch.setattr(timezone, "now", lambda: timezone.make_aware(datetime(2026, 12, 2, 9)))
    fake.fail = {"sendMessage": "down", "getUpdates": "down"}
    with pytest.raises(jobs.Retry):
        service.morning({})
    with pytest.raises(jobs.Retry):
        service.poll({})
    assert Link.objects.get().sent_on is None and Link.objects.get().chat_id == "1"


# --- HTTP -------------------------------------------------------------------------------------


def test_bot_call_maps_errors(monkeypatch, settings):
    settings.TELEGRAM_URL = "https://telegram.example"
    seen = {}

    def answer(body=None, code=None):
        def opener(request, timeout):
            seen["url"] = request.full_url
            if code:
                raise urllib.error.HTTPError(request.full_url, code, "x", {}, io.BytesIO(b""))
            return io.BytesIO(json.dumps(body).encode())

        return opener

    monkeypatch.setattr("urllib.request.urlopen", answer({"ok": True, "result": {"id": 1}}))
    assert bot.call("123:probe", "getMe") == {"id": 1}
    assert seen["url"] == "https://telegram.example/bot123:probe/getMe"
    for code, kind in ((401, "auth"), (403, "blocked"), (400, "blocked"), (502, "down")):
        monkeypatch.setattr("urllib.request.urlopen", answer(code=code))
        with pytest.raises(bot.BotError) as problem:
            bot.call("123:probe", "sendMessage")
        assert problem.value.kind == kind and "123" not in str(problem.value)
    monkeypatch.setattr("urllib.request.urlopen", answer({"ok": False}))
    with pytest.raises(bot.BotError) as problem:
        bot.call("123:probe", "getMe")
    assert problem.value.kind == "bad"
