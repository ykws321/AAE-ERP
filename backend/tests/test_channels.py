"""Каналы: номера и их сотрудники, вход по QR-коду, события шлюза, лид из сообщения, права."""

import base64
import importlib
import io
import json
import re
import urllib.error
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from django.apps import apps
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.channels import gateway, service
from apps.channels.models import Channel, Dialog, Member, Message, Stop
from apps.clients.models import Client, Contact
from apps.deals import service as deals
from apps.deals.models import Deal, Setting, Task
from apps.jobs import service as jobs
from apps.jobs.models import Job
from config.errors import ApiProblem

from .conftest import do_login, post_json

CHAT = "/api/v1/chat"
POLICY = "Content-Security-Policy"
KEY = "hook-key-for-tests"
JID = "77011112233@s.whatsapp.net"
PNG = b"\x89PNG\r\n\x1a\n"


@pytest.fixture(autouse=True)
def gateway_settings(settings, tmp_path):
    settings.GATEWAY_URL = "http://gateway.test"
    settings.GATEWAY_KEY = "api-key-for-tests"
    settings.GATEWAY_HOOK_KEY = KEY
    settings.MEDIA_ROOT = tmp_path / "media"


@pytest.fixture
def staff(make_user):
    return {
        "m1": make_user(email="m1@example.kz", role=Role.MANAGER, first_name="Тимур"),
        "m2": make_user(email="m2@example.kz", role=Role.MANAGER, first_name="Алия"),
        "lead": make_user(email="lead@example.kz", role=Role.TEAM_LEAD),
        "head": make_user(email="head@example.kz", role=Role.SALES_HEAD),
        "boss": make_user(email="boss@example.kz", role=Role.PLATFORM_OWNER),
        "director": make_user(email="dir@example.kz", role=Role.DIRECTOR),
        "tech": make_user(email="tech@example.kz", role=Role.TECHNOLOGIST),
    }


class FakeGateway:
    """Шлюз для тестов: помнит вызовы и отдаёт заданные ответы."""

    def __init__(self):
        self.state_now = "qr"
        self.sent = []
        self.typing = []  # «печатает…» перед каждым сообщением, миллисекунды
        self.read = []  # отметки «прочитано»: номер, собеседник, номера сообщений
        self.starts = 0  # сколько раз система запускала сессию номера
        self.states = {}  # состояние по коду номера; иначе state_now
        self.asked = []  # номера, состояние которых система читала
        self.hooks = []  # номера, которым система задала вебхук
        self.calls = []  # порядок запросов к шлюзу: «read» и «send»
        self.downloads = []
        self.fail = set()
        self.media = (b"file-bytes", "image/jpeg", "")
        self.next_id = "OUT-1"
        self.quotes = []  # цитата каждого отправленного сообщения или None
        self.actions = []  # реакции, правки и удаления у всех

    def _check(self, name, status=0):
        if name in self.fail:
            raise gateway.GatewayError(name, status)

    def _check_send(self):
        """Отказы отправки: шлюз отклонил запрос, шлюз не работает, шлюз не ответил."""
        self._check("send", 400)
        self._check("send_down")
        if "send_463" in self.fail:  # WhatsApp запретил номеру новые чаты
            raise gateway.GatewayError("gateway answered 500", 500, reachout=True)
        if "send_unsure" in self.fail:
            raise gateway.GatewayError("timeout", unsure=True)

    def start(self, code):
        self._check("start")
        self.starts += 1
        return self.state_now

    def state(self, code):
        self.asked.append(code)
        self._check("state")
        self._check(f"state:{code}", 404)
        return self.states.get(code, self.state_now)

    def set_hook(self, code):
        self._check(f"hook:{code}", 500)
        self.hooks.append(code)

    def qr_text(self, code):
        self._check("qr", 409)
        self._check("qr_down")
        return "2@qr-text-of-the-gateway"

    def me(self, code):
        return "+77010000001"

    def logout(self, code):
        self._check("logout")

    def send_voice(self, code, chat_id, data, *, recording_ms=0, quoted=None):
        self._check_send()
        self.calls.append("voice")
        self.sent.append((code, chat_id, "voice", data))
        self.typing.append(recording_ms)
        self.quotes.append(quoted)
        return self.next_id

    def send_contact(self, code, chat_id, name, phone, company=""):
        self._check_send()
        self.calls.append("contact")
        self.sent.append((code, chat_id, "contact", name, phone, company))
        self.typing.append(0)
        self.quotes.append(None)
        return self.next_id

    def send_reaction(self, code, chat_id, remote_id, from_me, emoji):
        self._check("action", 400)
        self._check("action_down")
        self.actions.append(("react", code, chat_id, remote_id, from_me, emoji))

    def edit_text(self, code, chat_id, remote_id, text):
        self._check("action", 400)
        self._check("action_down")
        self.actions.append(("edit", code, chat_id, remote_id, text))

    def delete_for_all(self, code, chat_id, remote_id):
        self._check("action", 400)
        self._check("action_down")
        self.actions.append(("delete", code, chat_id, remote_id))

    def mark_read(self, code, chat_id, remote_ids):
        self._check("read", 500)
        self.read.append((code, chat_id, remote_ids))
        self.calls.append("read")

    def send_text(self, code, chat_id, text, *, typing_ms=0, quoted=None):
        self._check_send()
        self.calls.append("send")
        self.sent.append((code, chat_id, text))
        self.typing.append(typing_ms)
        self.quotes.append(quoted)
        return self.next_id

    def send_media(self, code, chat_id, *, kind, mime, name, data, caption="", typing_ms=0,
                   quoted=None):  # fmt: skip
        self._check_send()
        self.sent.append((code, chat_id, kind, mime, name, data, caption))
        self.typing.append(typing_ms)
        self.quotes.append(quoted)
        return self.next_id

    def download(self, code, raw, *, voice=False):
        self.downloads.append((code, raw, voice))
        self._check("download")
        return self.media


@pytest.fixture
def gw(monkeypatch):
    fake = FakeGateway()
    names = ("start", "state", "qr_text", "me", "logout", "send_text", "send_media", "download",
             "mark_read", "set_hook", "send_voice", "send_reaction", "edit_text",
             "delete_for_all", "send_contact")  # fmt: skip
    for name in names:
        monkeypatch.setattr(service.gateway, name, getattr(fake, name))
    return fake


def login(client, user):
    client.logout()
    do_login(client, email=user.email)


def make_channel(staff, *, owner="m1", members=(), rule=None, title="Номер Тимура"):
    data = {
        "title": title,
        "owner_id": staff[owner].pk if owner else None,
        "member_ids": [staff[name].pk for name in members],
        "lead_rule": rule,
    }
    return service.create_channel(data, actor=staff["head"])


def hook(client, body, key=KEY):
    extra = {"HTTP_AUTHORIZATION": f"Bearer {key}"} if key is not None else {}
    return post_json(client, f"{CHAT}/hook", body, **extra)


def upsert(
    code, remote_id, jid=JID, *, from_me=False, name="Айгуль", message=None, stamp=1764500000
):
    return {
        "event": "messages.upsert",
        "instance": code,
        "data": {
            "key": {"remoteJid": jid, "fromMe": from_me, "id": remote_id},
            "pushName": name,
            "message": message if message is not None else {"conversation": "Здравствуйте"},
            "messageType": "conversation",
            "messageTimestamp": stamp,
        },
        "apikey": "token-of-the-instance",
    }


def test_message_with_signs_postgres_refuses_is_kept(client, staff, gw):
    """Обрезанный эмодзи и нулевой байт роняли запись: сообщение клиента пропадало (T62)."""
    channel = make_channel(staff)
    text = {"conversation": "Нужен какао \ud83d\0"}
    assert (
        hook(client, upsert(channel.code, "A1", name="Айгуль\0", message=text)).status_code == 200
    )
    message = Message.objects.get()
    assert (message.text, message.dialog.title) == ("Нужен какао ?", "Айгуль")
    # Реакция и звонок идут мимо записи сообщения: чистится всё событие шлюза.
    smile = {"reactionMessage": {"key": {"id": "A1\0", "remoteJid": JID}, "text": "👍"}}
    assert hook(client, upsert(channel.code, "A2", message=smile)).status_code == 200
    message.refresh_from_db()
    assert "👍" in str(message.reactions)


# --- Номера и сотрудники -----------------------------------------------------------


def test_head_creates_a_number_with_members(client, staff, gw):
    body = {"title": " Общий  номер ", "owner_id": staff["m1"].pk, "member_ids": [staff["m2"].pk]}
    login(client, staff["m1"])
    assert post_json(client, f"{CHAT}/channels", body).status_code == 403
    login(client, staff["tech"])
    assert client.get(f"{CHAT}/channels").status_code == 403

    login(client, staff["head"])
    response = post_json(client, f"{CHAT}/channels", body)
    assert response.status_code == 200
    data = response.json()
    assert data["title"] == "Общий номер"
    assert data["state"] == "new" and data["mode"] == "mirror"
    assert data["lead_rule"] == "owner" and data["owner_id"] == staff["m1"].pk
    assert sorted(person["id"] for person in data["members"]) == sorted(
        [staff["m1"].pk, staff["m2"].pk]
    )
    channel = Channel.objects.get()
    assert channel.code == f"wa{channel.pk}" and channel.created_by == staff["head"]
    log = AuditLog.objects.get(action="chat.channel_created")
    assert log.data["members"] == [staff["m2"].pk, staff["m1"].pk]

    # Номер без ответственного ждёт руководителя.
    free = post_json(client, f"{CHAT}/channels", {"title": "Офис"}).json()
    assert free["lead_rule"] == "manual" and free["owner_id"] is None and free["members"] == []
    assert Channel.objects.get(pk=free["id"]).code != channel.code


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({"title": "  "}, "channel_title_required"),
        ({"title": "х" * 81}, "too_long"),
        ({"title": "Номер", "lead_rule": "owner"}, "owner_required"),
        ({"title": "Номер", "lead_rule": "turn"}, "members_required"),
        ({"title": "Номер", "lead_rule": "turn", "member_ids": ["boss"]}, "members_required"),
        ({"title": "Номер", "lead_rule": "owner", "owner_id": "boss"}, "owner_required"),
        ({"title": "Номер", "lead_rule": "any"}, "bad_rule"),
        ({"title": "Номер", "owner_id": "director"}, "bad_owner"),
        ({"title": "Номер", "member_ids": ["tech"]}, "bad_owner"),
    ],
)
def test_a_number_needs_good_fields(client, staff, body, code):
    body = dict(body)
    if "owner_id" in body:
        body["owner_id"] = staff[body["owner_id"]].pk
    if "member_ids" in body:
        body["member_ids"] = [staff[name].pk for name in body["member_ids"]]
    login(client, staff["head"])
    response = post_json(client, f"{CHAT}/channels", body)
    assert response.status_code == 422
    assert response.json() == {"error": code}
    assert not Channel.objects.exists()


def test_employee_sees_only_his_numbers(client, staff, gw):
    own = make_channel(staff, owner="m1", title="Номер Тимура")
    other = make_channel(staff, owner="m2", title="Номер Алии")
    shared = make_channel(staff, owner=None, members=("m1", "m2"), title="Общий")
    for channel in (own, other, shared):
        assert hook(client, upsert(channel.code, f"IN-{channel.pk}")).status_code == 200

    def titles(user):
        login(client, user)
        data = client.get(f"{CHAT}/channels").json()
        return sorted(item["title"] for item in data["items"]), data["people"]

    assert titles(staff["m1"]) == (["Номер Тимура", "Общий"], [])
    assert titles(staff["m2"]) == (["Номер Алии", "Общий"], [])
    seen, people = titles(staff["lead"])
    assert seen == ["Номер Алии", "Номер Тимура", "Общий"] and people == []
    seen, people = titles(staff["head"])
    assert len(seen) == 3
    assert {person["id"] for person in people} == {
        staff[name].pk for name in ("m1", "m2", "lead", "head", "boss")
    }

    login(client, staff["m1"])
    rows = client.get(f"{CHAT}/dialogs").json()
    assert sorted(row["channel"] for row in rows["items"]) == ["Номер Тимура", "Общий"]
    assert rows["total"] == 2
    hidden = Dialog.objects.get(channel=other)
    assert client.get(f"{CHAT}/dialogs/{hidden.pk}/messages").status_code == 404
    assert post_json(client, f"{CHAT}/dialogs/{hidden.pk}/read").status_code == 404
    only = client.get(f"{CHAT}/dialogs", {"channel_id": shared.pk}).json()
    assert [row["channel"] for row in only["items"]] == ["Общий"]
    # Число диалогов с непрочитанными: все видимые номера, фильтр списка не влияет.
    Dialog.objects.filter(channel=own).update(unread=0)
    Dialog.objects.filter(channel__in=(shared, other)).update(unread=3)
    assert client.get(f"{CHAT}/dialogs", {"channel_id": own.pk}).json()["waiting"] == 1
    # Меню показывает то же число (T66): чужой номер в него не входит.
    assert client.get(f"{CHAT}/unread").json() == {"dialogs": 1}


def test_number_label_follows_the_number_not_its_place(client, staff, gw):
    """S68: метка cat-1…4 — у 4 первых номеров компании. Менеджер видит не все номера, но цвет
    номера у него тот же, что у РОП. 5-й номер — «Другие», метка 0."""
    titles = ("Номер Тимура", "Номер Алии", "Общий", "Склад", "Пятый")
    owners = ("m1", "m2", None, "m2", "m1")
    for title, owner in zip(titles, owners, strict=True):
        make_channel(staff, owner=owner, members=("m1",) if owner is None else (), title=title)

    def labels(user):
        login(client, user)
        rows = client.get(f"{CHAT}/channels").json()["items"]
        return {row["title"]: row["label"] for row in rows}

    assert labels(staff["head"]) == dict(zip(titles, (1, 2, 3, 4, 0), strict=True))
    # Менеджер видит 3 номера из 5: «Общий» у него 2-й по месту, но метка 3, как у РОП.
    assert labels(staff["m1"]) == {"Номер Тимура": 1, "Общий": 3, "Пятый": 0}


def test_head_changes_members_rule_and_owner(client, staff, gw):
    channel = make_channel(staff, owner="m1")
    hook(client, upsert(channel.code, "IN-1"))
    url = f"{CHAT}/channels/{channel.pk}"
    login(client, staff["m1"])
    assert post_json(client, url, {"title": "Моё"}).status_code == 403

    login(client, staff["head"])
    data = post_json(client, url, {"member_ids": [staff["m2"].pk], "lead_rule": "turn"}).json()
    # Ответственный остаётся сотрудником номера, даже если его нет в списке.
    assert sorted(p["id"] for p in data["members"]) == sorted([staff["m1"].pk, staff["m2"].pk])
    assert data["lead_rule"] == "turn" and data["title"] == "Номер Тимура"
    log = AuditLog.objects.filter(action="chat.channel_changed").latest("id")
    assert set(log.data) == {"members", "lead_rule"}

    # Номер переходит к другому сотруднику: прежний больше не видит его диалоги.
    data = post_json(
        client, url, {"owner_id": staff["m2"].pk, "member_ids": [], "lead_rule": "owner"}
    ).json()
    assert [p["id"] for p in data["members"]] == [staff["m2"].pk]
    login(client, staff["m1"])
    assert client.get(f"{CHAT}/dialogs").json()["total"] == 0
    login(client, staff["m2"])
    assert client.get(f"{CHAT}/dialogs").json()["total"] == 1

    login(client, staff["head"])
    bad = post_json(client, url, {"owner_id": None})
    assert bad.status_code == 422 and bad.json() == {"error": "owner_required"}
    assert Channel.objects.get().owner == staff["m2"]
    assert post_json(client, url, {"lead_rule": "x"}).json() == {"error": "bad_rule"}
    before = AuditLog.objects.filter(action="chat.channel_changed").count()
    assert post_json(client, url, {"title": "Номер Тимура"}).status_code == 200
    assert AuditLog.objects.filter(action="chat.channel_changed").count() == before
    assert post_json(client, f"{CHAT}/channels/999999", {"title": "Нет"}).status_code == 404


@pytest.mark.parametrize("how", ["off", "role"])
def test_number_stays_editable_after_its_employee_is_gone(client, staff, gw, how):
    """Отключённого в списке сотрудников нет, а номер его помнил: сервер отказывал в любой
    правке, и убрать человека было нечем (T62, круг 59)."""
    channel = make_channel(staff, owner="m1", members=["m2"])
    if how == "off":
        staff["m1"].is_active = False
    else:
        staff["m1"].role = Role.STOREKEEPER
    staff["m1"].save()
    login(client, staff["head"])
    shown = client.get(f"{CHAT}/channels").json()
    works = {person["id"]: person["works"] for person in shown["items"][0]["members"]}
    assert works == {staff["m1"].pk: False, staff["m2"].pk: True}
    assert staff["m1"].pk not in {person["id"] for person in shown["people"]}
    assert all(person["works"] for person in shown["people"])

    url = f"{CHAT}/channels/{channel.pk}"
    body = {"title": "Общий", "owner_id": None, "member_ids": [staff["m2"].pk]}
    # Лиды шли отключённому: система просит назвать другого.
    assert post_json(client, url, body).json() == {"error": "owner_required"}
    answer = post_json(client, url, {**body, "lead_rule": "turn"})
    assert answer.status_code == 200, answer.content
    assert [person["id"] for person in answer.json()["members"]] == [staff["m2"].pk]


def test_only_platform_owner_switches_sending_on(client, staff, gw):
    channel = make_channel(staff)
    url = f"{CHAT}/channels/{channel.pk}"
    login(client, staff["head"])
    assert post_json(client, url, {"mode": "send"}).status_code == 403
    assert Channel.objects.get().mode == "mirror"
    login(client, staff["boss"])
    assert post_json(client, url, {"mode": "wrong"}).json() == {"error": "bad_mode"}
    assert post_json(client, url, {"mode": "send"}).json()["mode"] == "send"
    assert AuditLog.objects.filter(action="chat.channel_changed").latest("id").data == {
        "mode": "send"
    }


def test_head_connects_a_number_by_qr(client, staff, gw):
    channel = make_channel(staff)
    url = f"{CHAT}/channels/{channel.pk}"
    login(client, staff["m1"])
    for path in ("/connect", "/refresh", "/logout"):
        assert post_json(client, url + path).status_code == 403
    assert client.get(url + "/qr").status_code == 403

    login(client, staff["head"])
    assert post_json(client, url + "/connect").json()["state"] == "qr"
    assert AuditLog.objects.get(action="chat.channel_started").data == {"state": "qr"}
    picture = client.get(url + "/qr")
    assert picture.status_code == 200 and picture["Content-Type"] == "image/png"
    assert picture.content.startswith(PNG) and picture["Cache-Control"] == "no-store"

    gw.fail = {"qr"}
    wait = client.get(url + "/qr")
    assert wait.status_code == 409 and wait.json() == {"error": "qr_not_ready"}
    gw.fail = {"qr_down"}
    down = client.get(url + "/qr")
    assert down.status_code == 502 and down.json() == {"error": "gateway_down"}

    gw.fail, gw.state_now = set(), "working"
    data = post_json(client, url + "/refresh").json()
    assert data["state"] == "working" and data["phone"] == "+77010000001"
    assert post_json(client, url + "/logout").json()["state"] == "stopped"
    assert AuditLog.objects.filter(action="chat.channel_stopped").count() == 1

    gw.fail = {"start", "state", "logout"}
    for path in ("/connect", "/refresh", "/logout"):
        answer = post_json(client, url + path)
        assert answer.status_code == 502 and answer.json() == {"error": "gateway_down"}
    assert Channel.objects.get().state == "stopped"


# --- События шлюза -----------------------------------------------------------------


def test_hook_needs_the_key(client, staff, gw, settings):
    channel = make_channel(staff)
    body = upsert(channel.code, "IN-1")
    assert hook(client, body, key=None).status_code == 401
    assert hook(client, body, key="wrong").status_code == 401
    assert post_json(client, f"{CHAT}/hook", body, HTTP_AUTHORIZATION=KEY).status_code == 401
    settings.GATEWAY_HOOK_KEY = ""
    assert hook(client, body, key="").status_code == 401
    assert not Message.objects.exists()
    settings.GATEWAY_HOOK_KEY = KEY
    login(client, staff["head"])  # сессия человека не заменяет ключ шлюза
    assert post_json(client, f"{CHAT}/hook", body).status_code == 401
    answer = hook(client, body)
    assert answer.status_code == 200 and answer.json() == {"done": ["stored"]}
    assert hook(client, upsert("nobody", "IN-2")).json() == {"done": ["unknown_channel"]}
    assert Message.objects.count() == 1
    for raw in ("[1]", "not json"):
        bad = client.post(f"{CHAT}/hook", data=raw, content_type="application/json",
                          HTTP_AUTHORIZATION=f"Bearer {KEY}")  # fmt: skip
        assert bad.status_code == 422 and bad.json() == {"error": "bad_request"}


def test_first_message_makes_dialog_card_lead_and_task(client, staff, gw):
    channel = make_channel(staff, owner="m1")
    assert hook(client, upsert(channel.code, "IN-1")).json() == {"done": ["stored"]}

    dialog = Dialog.objects.get()
    assert (dialog.chat_id, dialog.phone, dialog.title) == (JID, "+77011112233", "Айгуль")
    assert dialog.unread == 1 and dialog.last_text == "Здравствуйте"
    message = Message.objects.get()
    assert (message.direction, message.origin, message.kind) == ("in", "client", "text")
    assert message.status == "received" and message.text == "Здравствуйте"
    assert message.sent_at.timestamp() == 1764500000

    card = Client.objects.get()
    assert card.name == "Айгуль" and dialog.client == card
    assert Contact.objects.get(client=card).phone == "+77011112233"
    deal = Deal.objects.get()
    assert (deal.client, deal.funnel, deal.stage) == (card, "new_client", "new")
    assert deal.owner == staff["m1"] and deal.source == "whatsapp"
    task = Task.objects.get()
    assert task.assignee == staff["m1"] and task.kind == "new" and task.state == "open"

    # Повтор события шлюза не создаёт копию.
    assert hook(client, upsert(channel.code, "IN-1")).json() == {"done": ["duplicate"]}
    assert hook(client, upsert(channel.code, "IN-2", stamp=1764500060)).json() == {
        "done": ["stored"]
    }
    dialog.refresh_from_db()
    assert Message.objects.count() == 2 and dialog.unread == 2
    assert Client.objects.count() == 1 and Deal.objects.count() == 1


def test_dialogs_split_leads_and_clients(client, staff, gw):
    """S70: лид — диалог без карточки или клиент с открытой сделкой лида, как у агента."""
    channel = make_channel(staff, owner="m1")
    for number in range(3):
        jid = f"7701111000{number}@s.whatsapp.net"
        hook(client, upsert(channel.code, f"IN-{number}", jid=jid, name=f"Проба {number}"))
    lead, buyer, personal = Dialog.objects.order_by("id")
    Deal.objects.filter(client=buyer.client).update(result=Deal.Result.WON)
    Dialog.objects.filter(pk=personal.pk).update(is_personal=True)
    stranger = Dialog.objects.create(channel=channel, chat_id="77011110009@s.whatsapp.net")
    login(client, staff["m1"])

    def ids(kind):
        rows = client.get(f"{CHAT}/dialogs", {"kind": kind}).json()["items"]
        return {row["id"]: row["lead"] for row in rows}

    assert ids("leads") == {lead.pk: True, stranger.pk: True}
    assert ids("clients") == {buyer.pk: False}
    assert ids("") == {lead.pk: True, stranger.pk: True, buyer.pk: False, personal.pk: False}
    assert client.get(f"{CHAT}/dialogs", {"kind": "all"}).status_code == 422
    # Метку «Лид» видит и 1 диалог, без списка: ответ после «прочитано».
    answer = post_json(client, f"{CHAT}/dialogs/{lead.pk}/read")
    assert answer.status_code == 200 and answer.json()["lead"] is True


def test_waiting_dialogs_are_the_ones_of_the_day_screen(client, staff, gw):
    """T62, круг 50: «Ждут ответа» в «Сообщениях» и на экране дня — 1 список и 1 порядок."""
    channel = make_channel(staff, owner="m1")
    stamp = 1764500000
    for number in range(4):
        jid = f"7701111000{number}@s.whatsapp.net"
        hook(client, upsert(channel.code, f"IN-{number}", jid=jid, stamp=stamp + number * 60))
    first, answered, personal, last = Dialog.objects.order_by("id")
    Message.objects.create(dialog=answered, direction="out", kind="text", text="Да, есть",
                           status="sent", sent_at=timezone.now())  # fmt: skip
    Dialog.objects.filter(pk=personal.pk).update(is_personal=True)
    # Ответ не ушёл: клиент его не видел и ждёт дальше.
    Message.objects.create(dialog=first, direction="out", kind="text", text="Да, есть",
                           status="failed", sent_at=timezone.now())  # fmt: skip
    login(client, staff["m1"])
    page = client.get(f"{CHAT}/dialogs", {"kind": "waiting"}).json()
    # Дольше всех ждёт первый: в общем списке порядок обратный.
    assert ([row["id"] for row in page["items"]], page["total"]) == ([first.pk, last.pk], 2)
    day = service.unanswered(staff["m1"])
    assert [row["dialog_id"] for row in day["items"]] == [first.pk, last.pk]
    assert (day["count"], day["no_number"]) == (page["total"], False)
    # Новичка ещё не добавили на номер: 0 у него — не «всем ответили».
    newcomer = service.unanswered(staff["m2"])
    assert (newcomer["count"], newcomer["no_number"]) == (0, True)
    found = client.get(f"{CHAT}/dialogs", {"kind": "waiting", "q": last.phone}).json()
    assert [row["id"] for row in found["items"]] == [last.pk]


def test_dialog_list_gives_as_many_rows_as_asked(client, staff, gw):
    """T62, круг 50: список показывал 50 последних диалогов и молчал об остальных."""
    channel = make_channel(staff, owner="m1")
    moment = timezone.now()
    Dialog.objects.bulk_create(
        Dialog(channel=channel, chat_id=f"770111{number:05}@s.whatsapp.net",
               last_at=moment - timedelta(minutes=number))
        for number in range(60)
    )  # fmt: skip
    login(client, staff["m1"])
    order = list(Dialog.objects.order_by("-last_at").values_list("pk", flat=True))

    def rows(**filters):
        page = client.get(f"{CHAT}/dialogs", filters).json()
        assert page["total"] == 60
        return [row["id"] for row in page["items"]]

    assert rows() == order[:50]
    assert rows(limit=100) == order
    assert rows(limit=20, offset=50) == order[50:]
    for limit in (0, 501):
        assert client.get(f"{CHAT}/dialogs", {"limit": limit}).status_code == 422


def test_known_client_and_strange_names(client, staff, gw):
    channel = make_channel(staff)
    known = Client.objects.create(name="Пекарня Колос", name_key="пекарня колос")
    Contact.objects.create(client=known, phone="+77011112233", kind="mobile", is_primary=True)
    hook(client, upsert(channel.code, "IN-1"))
    assert Dialog.objects.get().client == known
    assert Client.objects.count() == 1 and not Deal.objects.exists()

    # Имя без букв: карточка получает телефон вместо имени.
    hook(client, upsert(channel.code, "IN-2", "77015556677@s.whatsapp.net", name="🌸🌸"))
    fresh = Client.objects.exclude(pk=known.pk).get()
    assert fresh.name == "+77015556677" and Deal.objects.get().client == fresh
    # Адрес без телефона: диалог есть, карточки нет.
    hook(client, upsert(channel.code, "IN-3", "123456789012345@lid", name="Гость"))
    hidden = Dialog.objects.get(chat_id="123456789012345@lid")
    assert hidden.client is None and hidden.phone == "" and Client.objects.count() == 2


def lead_state():
    """Этап лида, его задачи по порядку и кто их сделал."""
    deal = Deal.objects.get()
    tasks = Task.objects.filter(deal=deal).order_by("id").values_list("kind", "state", "done_by")
    return deal.stage, list(tasks)


def test_reply_from_the_phone_moves_the_lead(client, staff, gw):
    """Менеджер ответил с телефона, а CRM писала «Ответить клиенту: просрочено» (D-259)."""
    channel = make_channel(staff, owner="m1")
    hook(client, upsert(channel.code, "IN-1"))
    m1 = staff["m1"].pk
    assert lead_state() == ("new", [("new", "open", None)])
    hook(client, upsert(channel.code, "OUT-1", from_me=True, stamp=1764500100))
    assert lead_state() == ("qualify", [("new", "done", m1), ("qualify", "open", None)])
    task, deal = Task.objects.get(kind="qualify"), Deal.objects.get()
    assert task.assignee == staff["m1"]
    assert task.due_at == deal.due_at and deal.due_at > timezone.now() + timedelta(hours=23)
    log = AuditLog.objects.get(action="deals.stage_changed")
    assert (log.actor, log.data) == (staff["m1"], {"from": "new", "to": "qualify"})
    # Дальше сделку ведёт менеджер: второй ответ этап не меняет.
    hook(client, upsert(channel.code, "OUT-2", from_me=True, stamp=1764500200))
    assert lead_state()[0] == "qualify" and Task.objects.count() == 2


def test_phone_reply_without_a_person_goes_to_the_deal_owner(client, staff, gw):
    """У общего номера нет ответственного: работа — менеджера сделки. Нет и его — имени нет."""
    channel = make_channel(staff, owner=None, members=("m1", "m2"))
    hook(client, upsert(channel.code, "IN-1"))
    hook(client, upsert(channel.code, "OUT-1", from_me=True, stamp=1764500100))
    assert lead_state() == ("qualify", [("new", "done", None), ("qualify", "open", None)])
    jid = "77012223344@s.whatsapp.net"
    hook(client, upsert(channel.code, "IN-2", jid))
    deal = Deal.objects.latest("id")
    Deal.objects.filter(pk=deal.pk).update(owner=staff["m2"])
    hook(client, upsert(channel.code, "OUT-2", jid, from_me=True, stamp=1764500100))
    assert Task.objects.get(deal=deal, kind="new").done_by == staff["m2"]
    # Ответственный за номер есть: с телефона отвечал он, чья бы ни была сделка.
    Channel.objects.update(owner=staff["m1"])
    jid = "77013334455@s.whatsapp.net"
    hook(client, upsert(channel.code, "IN-3", jid))
    deal = Deal.objects.latest("id")
    Deal.objects.filter(pk=deal.pk).update(owner=staff["m2"])
    hook(client, upsert(channel.code, "OUT-3", jid, from_me=True, stamp=1764500100))
    assert Task.objects.get(deal=deal, kind="new").done_by == staff["m1"]


def test_reply_from_the_system_moves_the_lead_when_it_is_sent(client, staff, gw, monkeypatch):
    channel, _, url = open_dialog(client, staff)
    Channel.objects.update(owner=staff["m2"])
    post_json(client, url, {"text": "Добрый день"})
    assert lead_state()[0] == "new"  # сообщение в очереди: клиент его ещё не видит

    def early_echo(code, chat_id, text, *, typing_ms=0, quoted=None):
        hook(client, upsert(channel.code, "OUT-1", from_me=True))
        return "OUT-1"

    # Копия из шлюза пришла раньше ответа: отвечал тот, кто писал, а не ответственный за номер.
    monkeypatch.setattr(gateway, "send_text", early_echo)
    assert jobs.work_once() is True
    assert lead_state() == (
        "qualify", [("new", "done", staff["m1"].pk), ("qualify", "open", None)],
    )  # fmt: skip


def test_failed_reply_and_personal_dialog_do_not_move_the_lead(client, staff, gw, monkeypatch):
    channel, dialog, url = open_dialog(client, staff)

    def refuse(*args, **kwargs):
        raise gateway.GatewayError("нет", status=400)

    monkeypatch.setattr(gateway, "send_text", refuse)
    post_json(client, url, {"text": "Добрый день"})
    jobs.work_once()
    assert Message.objects.get(direction="out").status == "failed" and lead_state()[0] == "new"
    # Служебный диалог (сводка сотруднику) — не разговор с клиентом.
    Dialog.objects.filter(pk=dialog.pk).update(is_staff=True)
    hook(client, upsert(channel.code, "OUT-5", from_me=True, stamp=1764500100))
    assert lead_state()[0] == "new"
    # И входящее в нём задачу «Ответить клиенту» не ставит.
    Task.objects.update(state="done")
    hook(client, upsert(channel.code, "IN-5", stamp=1764500200))
    assert not Task.objects.filter(state="open").exists()


def test_first_message_of_the_company_waits_for_the_client(client, staff, gw):
    """Компания пишет первой: задача «Ответить клиенту» сделана, но контакта ещё нет."""
    channel = make_channel(staff, owner="m1")
    hook(client, upsert(channel.code, "PH-1", from_me=True))
    assert lead_state() == ("new", [("new", "done", staff["m1"].pk)])
    assert AuditLog.objects.get(action="deals.task_done").actor == staff["m1"]
    hook(client, upsert(channel.code, "PH-2", from_me=True, stamp=1764500010))
    assert AuditLog.objects.filter(action="deals.task_done").count() == 1

    def shown():
        """Где сделка стоит у менеджера и что говорит её карточка в воронке."""
        login(client, staff["m1"])
        day = client.get("/api/v1/deals/my-day").json()
        board = client.get("/api/v1/deals/board", {"funnel": "new_client"}).json()
        card = board["stages"][0]["deals"][0]
        full = client.get(f"/api/v1/deals/{card['id']}").json()
        lists = [name for name in ("leads", "idle", "overdue", "today") if day[name]]
        return lists, card["waits"], card["overdue"], full["waits"]

    # Дело за клиентом: 3 дня сделка не горит и не стоит в делах менеджера.
    days = Deal.objects.get().due_at - timezone.now()
    assert timedelta(days=2, hours=23) < days < timedelta(days=3)
    assert shown() == ([], True, False, True)
    # Менеджер поставил себе дело: сделка ждёт его, а не клиента.
    call = Task.objects.create(deal=Deal.objects.get(), assignee=staff["m1"], title="Позвонить",
                               due_at=timezone.now() + timedelta(days=9))  # fmt: skip
    assert shown() == (["leads"], False, False, False)
    call.delete()
    # Клиент молчит дольше: решает менеджер.
    Deal.objects.update(due_at=timezone.now() - timedelta(minutes=1))
    assert shown() == (["leads", "idle"], False, True, False)
    # Клиент ответил: CRM снова ставит «Ответить клиенту» со сроком этапа. 2-е сообщение — нет.
    for number in (1, 2):
        hook(client, upsert(channel.code, f"IN-{number}", stamp=1764500100 + number))
        assert lead_state() == ("new", [("new", "done", staff["m1"].pk), ("new", "open", None)])
    assert Deal.objects.get().due_at - timezone.now() < timedelta(minutes=16)
    lists, *marks = shown()
    assert "leads" in lists and "idle" not in lists and marks == [False, False, False]
    # «Готово» нажал человек, а этап прежний: это не ожидание клиента, сделка стоит без задачи.
    answer = Task.objects.get(kind="new", state="open")
    post_json(client, f"/api/v1/deals/tasks/{answer.pk}/done")
    lists, *marks = shown()
    assert "idle" in lists and marks == [False, False, False]
    post_json(client, f"/api/v1/deals/tasks/{answer.pk}/reopen")
    hook(client, upsert(channel.code, "PH-3", from_me=True, stamp=1764500200))
    assert lead_state()[0] == "qualify"
    # Дальше сделку ведёт менеджер: новое сообщение клиента задач не добавляет.
    hook(client, upsert(channel.code, "IN-3", stamp=1764500300))
    assert Task.objects.count() == 3


def test_free_leads_without_an_answer_stand_above_the_waiting_ones(client, staff, gw):
    channel = make_channel(staff, owner=None, members=("m1",))
    hook(client, upsert(channel.code, "IN-1", "77010000001@s.whatsapp.net"))
    hook(client, upsert(channel.code, "PH-1", "77010000002@s.whatsapp.net", from_me=True))
    hook(client, upsert(channel.code, "IN-2", "77010000003@s.whatsapp.net"))
    hook(client, upsert(channel.code, "IN-3", "77010000004@s.whatsapp.net"))
    silent, waiting, fresh, lost = Deal.objects.order_by("id")
    Deal.objects.filter(pk=lost.pk).update(result="lost")
    login(client, staff["head"])
    free = client.get("/api/v1/deals/my-day").json()["free"]
    # Новые выше старых, ждущие клиента — после них. Закрытую сделку отдавать некому.
    assert [(row["id"], row["waits"]) for row in free] == [
        (fresh.id, False), (silent.id, False), (waiting.id, True),
    ]  # fmt: skip


def test_agent_reply_is_a_contact_and_a_mailing_is_not(client, staff, gw):
    channel, dialog, _ = open_dialog(client, staff)
    letter = Message(dialog=dialog, direction="out", origin="system", status="sent")
    service._answered(letter)  # рассылка и уведомление: автора нет
    assert lead_state()[0] == "new"
    letter.origin = "agent"
    service._answered(letter)
    # Отвечал агент: в работу менеджера ответ не идёт.
    assert lead_state() == ("qualify", [("new", "done", None), ("qualify", "open", None)])
    assert AuditLog.objects.get(action="deals.stage_changed").actor is None


def test_history_does_not_answer_a_lead(client, staff, gw):
    channel = make_channel(staff, owner="m1")
    hook(client, upsert(channel.code, "IN-1"))
    event = {
        "chat_id": JID, "phone": "+77011112233", "from_me": True, "name": "", "text": "Давно",
        "remote_id": "H-1", "sent_at": 1764400000, "kind": "text", "media": None, "history": True,
    }  # fmt: skip
    assert service._store(channel, event) == "stored"
    assert lead_state()[0] == "new"


def test_leads_answered_before_leave_the_first_stage(client, staff, gw):
    """63 из 89 лидов рабочей CRM стояли «без ответа», хотя им ответили с телефона (D-259)."""
    channel = make_channel(staff, owner="m1")
    move = importlib.import_module("apps.channels.migrations.0019_answered_leads").move
    names = ("answered", "silent", "early", "mailing", "opener", "personal", "agent", "asked",
             "lost")  # fmt: skip
    made, now = {}, timezone.now()
    for number, name in enumerate(names):
        hook(client, upsert(channel.code, f"IN-{name}", f"7701000000{number}@s.whatsapp.net"))
        made[name] = Deal.objects.latest("id")
        fields = {"origin": "phone", "sent_at": now, "opener": name in ("opener", "asked")}
        if name == "early":
            fields["sent_at"] = now - timedelta(days=3)
        if name == "mailing":
            fields["origin"] = "system"
        if name == "agent":
            fields["origin"] = "agent"
        dialog = Dialog.objects.get(client=made[name].client)
        if name != "silent":
            Message.objects.create(dialog=dialog, remote_id=f"O-{name}", direction="out",
                                   status="read", text="Да", **fields)  # fmt: skip
        if name == "asked":
            Message.objects.create(dialog=dialog, remote_id="I-asked", direction="in",
                                   text="Цена?", sent_at=now + timedelta(minutes=1))  # fmt: skip
        Dialog.objects.filter(pk=dialog.pk).update(is_personal=name == "personal")
    Deal.objects.update(stage_at=now - timedelta(days=1))
    Deal.objects.filter(pk=made["lost"].pk).update(result="lost")
    # Срок «Квалификации» компания задала сама.
    Setting.objects.create(key="stage:new_client:qualify", value=3 * 24 * 60)
    move(apps, None)
    moved = {name for name, deal in made.items() if Deal.objects.get(pk=deal.pk).stage != "new"}
    assert moved == {"answered", "agent"}
    deal = Deal.objects.get(pk=made["answered"].pk)
    assert (deal.stage, deal.stage_at) == ("qualify", now)
    tasks = deal.tasks.order_by("id").values_list("kind", "state", "done_by", "assignee")
    m1 = staff["m1"].pk
    assert list(tasks) == [("new", "done", m1, m1), ("qualify", "open", None, m1)]
    assert deal.due_at == deal.tasks.get(kind="qualify").due_at > now + timedelta(hours=71)
    assert made["agent"].tasks.get(kind="new").done_by is None
    # Компания написала первой: задача сделана, но контакта ещё нет.
    assert [task.state for task in made["opener"].tasks.all()] == ["done"]
    patience = Deal.objects.get(pk=made["opener"].pk).due_at - timezone.now()
    assert timedelta(days=2, hours=23) < patience < timedelta(days=3)
    # Клиент ответил на первое сообщение и ждёт: задача стоит.
    assert [task.state for task in made["asked"].tasks.all()] == ["open"]
    assert [task.state for task in made["silent"].tasks.all()] == ["open"]
    # Повтор ничего не меняет.
    count = Task.objects.count()
    move(apps, None)
    assert Task.objects.count() == count


def test_turn_rule_gives_leads_in_turn(client, staff, gw):
    channel = make_channel(staff, owner=None, members=("boss", "m2", "m1"), rule="turn")
    owners = []
    for index in range(4):
        hook(client, upsert(channel.code, f"IN-{index}", f"7701000000{index}@s.whatsapp.net"))
        owners.append(Deal.objects.latest("id").owner)
    # Владелец платформы не ведёт сделки: очередь идёт между менеджерами.
    assert owners == [staff["m2"], staff["m1"], staff["m2"], staff["m1"]]
    assert Member.objects.get(channel=channel, user=staff["boss"]).lead_at is None


def test_manual_rule_leaves_the_lead_to_the_head(client, staff, gw):
    channel = make_channel(staff, owner=None, members=("m1",))
    hook(client, upsert(channel.code, "IN-1"))
    deal = Deal.objects.get()
    assert deal.owner is None and Task.objects.get().assignee is None
    login(client, staff["m1"])
    assert client.get(f"{CHAT}/dialogs").json()["total"] == 1


def test_lead_from_a_channel_does_not_repeat_an_open_deal(staff):
    card = Client.objects.create(name="Пекарня Колос", name_key="пекарня колос")
    first = deals.open_lead(card, owner=staff["m1"], source="whatsapp")
    again = deals.open_lead(card, owner=staff["m2"], source="whatsapp")
    assert again == first and Deal.objects.count() == 1 and first.owner == staff["m1"]
    assert Task.objects.filter(deal=first, state="open").count() == 1
    assert AuditLog.objects.filter(action="deals.created").count() == 1
    odd = deals.open_lead(Client.objects.create(name="Лютик", name_key="лютик"), source="fax")
    assert odd.source == "" and odd.owner is None


def test_phone_reply_and_delivery_statuses(client, staff, gw):
    channel = make_channel(staff)
    hook(client, upsert(channel.code, "IN-1"))
    hook(client, upsert(channel.code, "OUT-9", from_me=True, name="Тимур", stamp=1764500100))
    reply = Message.objects.get(remote_id="OUT-9")
    assert (reply.direction, reply.origin, reply.status) == ("out", "phone", "sent")
    dialog = Dialog.objects.get()
    assert dialog.unread == 0 and dialog.title == "Айгуль"

    def ack(remote_id, status):
        body = {
            "event": "messages.update",
            "instance": channel.code,
            "data": {"keyId": remote_id, "remoteJid": JID, "fromMe": True, "status": status},
        }
        return hook(client, body).json()

    assert ack("OUT-9", "DELIVERY_ACK") == {"done": ["ack"]}
    reply.refresh_from_db()
    assert reply.status == "delivered"
    ack("OUT-9", "READ")
    reply.refresh_from_db()
    assert reply.status == "read"
    assert ack("OUT-9", "SOMETHING") == {"done": []}
    ack("IN-1", "READ")  # статус относится только к исходящим
    assert Message.objects.get(remote_id="IN-1").status == "received"

    # Старое сообщение не меняет строку «последнее сообщение».
    hook(client, upsert(channel.code, "IN-0", stamp=1764400000, message={"conversation": "Старое"}))
    dialog.refresh_from_db()
    assert dialog.last_text == "Здравствуйте" and dialog.unread == 1


# --- История чатов при входе номера (D-061) -------------------------------------------


def history(code, rows, *, progress=40, latest=False):
    """Часть истории чатов от шлюза: несколько сообщений, ход загрузки и признак конца."""
    data = []
    for remote_id, jid, text, stamp, from_me, extra in rows:
        data.append({"key": {"remoteJid": jid, "fromMe": from_me, "id": remote_id},
                     "pushName": "" if from_me else "Айгуль", "messageTimestamp": stamp,
                     "message": extra or {"conversation": text}})  # fmt: skip
    return {"event": "messages.set", "instance": code, "data": data, "progress": progress,
            "isLatest": latest}  # fmt: skip


def test_parse_reads_a_part_of_the_history():
    body = history("wa1", [("H-1", JID, "Добрый день", 1764000000, False, None),
                           ("H-2", "120363000000000000@g.us", "в группе", 1764000001, False, None)],
                   progress=130, latest=True)  # fmt: skip
    code, events = gateway.parse(body)
    assert code == "wa1" and [row["type"] for row in events] == ["message", "history"]
    assert events[0]["history"] is True and events[0]["text"] == "Добрый день"
    assert events[1] == {"type": "history", "progress": 100, "latest": True}
    # Конец загрузки — только настоящий признак isLatest, а не текст «false».
    assert gateway.parse({**body, "isLatest": "false"})[1][-1]["latest"] is False
    # Живое сообщение историей не считается.
    _, live = gateway.parse(upsert("wa1", "L-1"))
    assert "history" not in live[0]
    assert "MESSAGES_SET" in gateway.HOOK_EVENTS and gateway.SETTINGS["syncFullHistory"]


def test_history_fills_dialogs_without_leads_and_without_the_agent(client, staff, gw):
    channel = make_channel(staff, owner="m1")
    known = Client.objects.create(name="Пекарня Колос", name_key="пекарня колос")
    Contact.objects.create(client=known, phone="+77011112233", kind="mobile", is_primary=True)
    stranger = "77015556677@s.whatsapp.net"
    woke = []
    service.message_received.connect(lambda sender, message, **kw: woke.append(message.pk),
                                      dispatch_uid="test.history", weak=False)  # fmt: skip
    loaded = []
    service.history_loaded.connect(lambda sender, channel, **kw: loaded.append(channel.pk),
                                   dispatch_uid="test.history_loaded", weak=False)  # fmt: skip
    try:
        photo = {"imageMessage": {"mimetype": "image/jpeg", "caption": "Прайс", "fileLength": 10}}
        first = history(channel.code, [
            ("H-1", JID, "Добрый день, нужна мука", 1764000000, False, None),
            ("H-2", JID, "Здравствуйте! Мука есть", 1764000060, True, None),
            ("H-3", stranger, "Стоп", 1764000100, False, None),
            ("H-4", stranger, "", 1764000200, True, photo),
            ("H-6", "77017778899@s.whatsapp.net", "Добрый день! Новый прайс", 1764000250, True,
             None),
        ], progress=40)  # fmt: skip
        answer = hook(client, first).json()
        assert answer == {"done": ["stored"] * 5 + ["history"]}
        # Повтор части не копирует сообщения: ход и число не растут назад и не удваиваются.
        again = hook(client, {**first, "progress": 20}).json()
        assert again["done"][:5] == ["duplicate"] * 5
    finally:
        service.message_received.disconnect(dispatch_uid="test.history")
        service.history_loaded.disconnect(dispatch_uid="test.history_loaded")
    channel.refresh_from_db()
    assert (channel.history_progress, channel.history_count, channel.history_done_at) == (
        40,
        5,
        None,
    )
    mine = Dialog.objects.get(chat_id=JID)
    # Известный клиент получает диалог. Незнакомец из истории не становится лидом.
    assert mine.client == known and Dialog.objects.get(chat_id=stranger).client is None
    assert Client.objects.count() == 1 and not Deal.objects.exists() and not Task.objects.exists()
    assert (mine.unread, mine.last_text) == (0, "Здравствуйте! Мука есть")
    incoming = Message.objects.get(remote_id="H-1")
    assert (incoming.status, incoming.history, incoming.opener) == ("read", True, False)
    reply = Message.objects.get(remote_id="H-2")
    assert (reply.status, reply.origin, reply.opener) == ("sent", "phone", False)
    # Компания написала первой в истории: метку «первым» история не ставит.
    assert Message.objects.get(remote_id="H-6").opener is False
    # Файл истории система не забирает. Слово «стоп» из истории — запрет писать первым.
    picture = Message.objects.get(remote_id="H-4")
    assert (picture.kind, picture.text, picture.media_path) == ("image", "Прайс", "")
    assert gw.downloads == [] and Stop.objects.count() == 1
    assert woke == [] and loaded == [] and not Job.objects.exists()

    # Последняя часть: загрузка закончена, событие для агента, запись в журнал.
    service.history_loaded.connect(lambda sender, channel, **kw: loaded.append(channel.pk),
                                   dispatch_uid="test.history_loaded", weak=False)  # fmt: skip
    try:
        hook(client, history(channel.code, [("H-5", JID, "Спасибо", 1764000300, False, None)],
                             progress=90, latest=True))  # fmt: skip
        hook(client, history(channel.code, [], progress=100, latest=True))
    finally:
        service.history_loaded.disconnect(dispatch_uid="test.history_loaded")
    channel.refresh_from_db()
    assert (channel.history_progress, channel.history_count) == (100, 6)
    assert Dialog.objects.get(chat_id=JID).unread == 0  # «Спасибо» из истории не непрочитанное
    assert channel.history_done_at is not None and loaded == [channel.pk]
    log = AuditLog.objects.get(action="chat.history_loaded")
    assert log.data == {"messages": 6} and log.actor is None
    # Живое сообщение после истории: обычный путь, лид и задача.
    hook(client, upsert(channel.code, "LIVE-1", stranger, name="Ерлан", stamp=1764500000))
    assert Dialog.objects.get(chat_id=stranger).unread == 1
    login(client, staff["head"])
    row = next(item for item in client.get(f"{CHAT}/channels").json()["items"]
               if item["id"] == channel.pk)  # fmt: skip
    assert (row["history_progress"], row["history_count"]) == (100, 6)


@pytest.mark.parametrize(
    ("jid", "message"),
    [
        ("120363000000000000@g.us", None),
        ("status@broadcast", None),
        ("120363000000000000@newsletter", None),
        (JID, {"reactionMessage": {"text": "👍"}}),
        (JID, {"protocolMessage": {"type": 0}}),
        (JID, {}),
    ],
)
def test_groups_and_service_messages_stay_out(client, staff, gw, jid, message):
    channel = make_channel(staff)
    assert hook(client, upsert(channel.code, "IN-1", jid, message=message)).json() == {"done": []}
    assert not Dialog.objects.exists() and not Client.objects.exists()


def test_channel_state_comes_from_the_gateway(client, staff, gw):
    channel = make_channel(staff)

    def state(value, **extra):
        body = {"event": "connection.update", "instance": channel.code,
                "data": {"instance": channel.code, "state": value, **extra}}  # fmt: skip
        return hook(client, body).json()

    assert state("open", wuid="77010000009@s.whatsapp.net") == {"done": ["state"]}
    channel.refresh_from_db()
    assert channel.state == "working" and channel.phone == "+77010000009"
    assert channel.state_at is not None
    state("open")
    assert AuditLog.objects.filter(action="chat.channel_state").count() == 1
    # Переподключение за 2–3 секунды — не отключение: номер работает, журнал молчит (T62).
    assert state("connecting") == {"done": ["state"]}
    channel.refresh_from_db()
    assert channel.state == "working"
    state("open")
    assert AuditLog.objects.filter(action="chat.channel_state").count() == 1
    state("close")
    channel.refresh_from_db()
    assert channel.state == "stopped" and channel.phone == "+77010000009"
    # Закрытый номер снова ждёт QR-код: это настоящая смена состояния.
    state("connecting")
    channel.refresh_from_db()
    assert channel.state == "qr"
    assert AuditLog.objects.filter(action="chat.channel_state").count() == 3
    assert state("unknown") == {"done": []}
    state("open")
    assert state("refused") == {"done": ["state"]}  # шлюз остановил вход: QR-код не сканировали
    channel.refresh_from_db()
    assert channel.state == "stopped"


# --- Вложения ----------------------------------------------------------------------


def media_message(kind="imageMessage", **fields):
    body = {"mimetype": "image/jpeg", "fileLength": "2048", "caption": "Образец", **fields}
    return {kind: body}


def test_attachment_is_saved_and_served_to_members_only(client, staff, gw, settings):
    channel = make_channel(staff, owner="m1")
    hook(client, upsert(channel.code, "IN-1", message=media_message()))
    message = Message.objects.get()
    assert (message.kind, message.text, message.media_error) == ("image", "Образец", False)
    assert message.media_mime == "image/jpeg" and message.media_size == len(b"file-bytes")
    saved = Path(settings.MEDIA_ROOT) / message.media_path
    assert saved.read_bytes() == b"file-bytes" and saved.suffix == ".jpg"
    code, raw, voice = gw.downloads[0]
    assert code == channel.code and voice is False
    # Повтор события: система не забирает файл второй раз.
    assert hook(client, upsert(channel.code, "IN-1", message=media_message())).json() == {
        "done": ["duplicate"]
    }
    assert len(gw.downloads) == 1 and saved.exists()
    assert raw["key"]["id"] == "IN-1" and "imageMessage" in raw["message"]

    login(client, staff["m1"])
    feed = client.get(f"{CHAT}/dialogs/{message.dialog_id}/messages").json()
    assert feed["items"][0]["media"]["url"] == f"{CHAT}/media/{message.pk}"
    answer = client.get(f"{CHAT}/media/{message.pk}")
    assert answer.status_code == 200 and b"".join(answer.streaming_content) == b"file-bytes"
    assert answer["Content-Type"] == "image/jpeg" and "inline" in answer["Content-Disposition"]
    assert answer["X-Content-Type-Options"] == "nosniff"
    login(client, staff["m2"])
    assert client.get(f"{CHAT}/media/{message.pk}").status_code == 404
    login(client, staff["tech"])
    assert client.get(f"{CHAT}/media/{message.pk}").status_code == 403

    # Файла нет на диске или путь ведёт за папку вложений: ответ 404, а не чужой файл.
    login(client, staff["m1"])
    outside = Path(settings.MEDIA_ROOT).parent / "secret.txt"
    outside.write_text("secret", encoding="utf-8")
    Message.objects.filter(pk=message.pk).update(media_path="../secret.txt")
    assert client.get(f"{CHAT}/media/{message.pk}").status_code == 404
    Message.objects.filter(pk=message.pk).update(media_path="channels/none/aa/none.jpg")
    assert client.get(f"{CHAT}/media/{message.pk}").status_code == 404


def test_voice_document_and_broken_attachments(client, staff, gw, settings):
    channel = make_channel(staff, owner="m1")
    gw.media = (b"voice", "audio/mp4", "")
    voice = media_message("audioMessage", mimetype="audio/ogg; codecs=opus", ptt=True, caption="")
    hook(client, upsert(channel.code, "IN-1", message=voice))
    first = Message.objects.get(remote_id="IN-1")
    assert first.kind == "voice" and first.media_mime == "audio/mp4" and gw.downloads[0][2] is True
    hook(client, upsert(channel.code, "IN-2", message=media_message("audioMessage", caption="")))
    assert Message.objects.get(remote_id="IN-2").kind == "audio" and gw.downloads[1][2] is False

    # Файл с опасным типом браузер только скачивает.
    gw.media = (b"<script>alert(1)</script>", "text/html", "")
    page = media_message("documentMessage", mimetype="text/html", fileName="Прайс.html")
    hook(client, upsert(channel.code, "IN-3", message=page))
    third = Message.objects.get(remote_id="IN-3")
    assert third.kind == "file" and third.media_name == "Прайс.html"
    login(client, staff["m1"])
    answer = client.get(f"{CHAT}/media/{third.pk}")
    assert answer["Content-Type"] == "application/octet-stream"
    assert "attachment" in answer["Content-Disposition"]
    answer = client.get(f"{CHAT}/media/{third.pk}?view=1")
    assert "attachment" in answer["Content-Disposition"] and "sandbox" in answer[POLICY]

    # Чек от клиента: «Сохранить как» скачивает, нажатие на файл открывает его во вкладке (D-322).
    gw.media = (b"%PDF-1.4", "application/pdf", "")
    page = media_message("documentMessage", mimetype="application/pdf", fileName="Чек.pdf")
    hook(client, upsert(channel.code, "IN-31", message=page))
    paid = Message.objects.get(remote_id="IN-31")
    answer = client.get(f"{CHAT}/media/{paid.pk}")
    assert "attachment" in answer["Content-Disposition"] and "sandbox" in answer[POLICY]
    answer = client.get(f"{CHAT}/media/{paid.pk}?view=1")
    assert answer["Content-Type"] == "application/pdf" and POLICY not in answer
    assert "inline" in answer["Content-Disposition"] and answer.getvalue() == b"%PDF-1.4"
    assert answer["X-Content-Type-Options"] == "nosniff"
    login(client, staff["m2"])
    assert client.get(f"{CHAT}/media/{paid.pk}?view=1").status_code == 404
    login(client, staff["m1"])

    # Файл больше лимита система не забирает. Сообщение остаётся в ленте.
    before = len(gw.downloads)
    big = media_message(
        "videoMessage", mimetype="video/mp4", fileLength=gateway.MAX_MEDIA_BYTES + 1
    )
    hook(client, upsert(channel.code, "IN-4", message=big))
    fourth = Message.objects.get(remote_id="IN-4")
    assert (fourth.kind, fourth.media_error, fourth.media_path) == ("video", True, "")
    assert len(gw.downloads) == before
    gw.fail = {"download"}
    hook(client, upsert(channel.code, "IN-5", message=media_message()))
    fifth = Message.objects.get(remote_id="IN-5")
    assert fifth.media_error and fifth.media_path == "" and fifth.text == "Образец"
    assert client.get(f"{CHAT}/media/{fifth.pk}").status_code == 404

    # Сообщение «посмотреть 1 раз»: система не хранит его вложение.
    gw.fail = set()
    once = {"viewOnceMessageV2": {"message": media_message()}}
    hook(client, upsert(channel.code, "IN-6", message=once))
    sixth = Message.objects.get(remote_id="IN-6")
    assert sixth.kind == "image" and sixth.media_path == "" and not sixth.media_error
    assert len(gw.downloads) == before + 1


# --- Личный диалог и ответ из системы ---------------------------------------------------


def test_personal_dialog_keeps_no_text(client, staff, gw, settings):
    channel = make_channel(staff, owner="m1")
    hook(client, upsert(channel.code, "IN-1", message=media_message()))
    dialog = Dialog.objects.get()
    saved = Path(settings.MEDIA_ROOT) / Message.objects.get().media_path
    url = f"{CHAT}/dialogs/{dialog.pk}/personal"
    login(client, staff["m2"])
    assert post_json(client, url, {"personal": True}).status_code == 404

    login(client, staff["m1"])
    data = post_json(client, url, {"personal": True}).json()
    assert data["is_personal"] and data["last_text"] == "" and data["client_id"] is None
    assert not Message.objects.exists() and not saved.exists()
    assert AuditLog.objects.get(action="chat.dialog_personal").data == {"personal": True}
    assert AuditLog.objects.get(action="chat.dialog_personal").actor == staff["m1"]

    before = len(gw.downloads)
    again = upsert(channel.code, "IN-2", message=media_message())
    assert hook(client, again).json() == {"done": ["personal"]}
    assert not Message.objects.exists() and len(gw.downloads) == before
    assert post_json(client, url, {"personal": True}).status_code == 200
    assert AuditLog.objects.filter(action="chat.dialog_personal").count() == 1

    assert not post_json(client, url, {"personal": False}).json()["is_personal"]
    assert hook(client, upsert(channel.code, "IN-3")).json() == {"done": ["stored"]}
    assert Message.objects.count() == 1 and Dialog.objects.get().client is not None


def test_dialog_turns_personal_while_the_file_loads(client, staff, gw, settings, monkeypatch):
    channel = make_channel(staff, owner="m1")
    hook(client, upsert(channel.code, "IN-1"))

    def slow_download(code, raw, *, voice=False):
        Dialog.objects.update(is_personal=True)  # сотрудник поставил отметку в эту секунду
        return b"late-file", "image/jpeg", ""

    monkeypatch.setattr(service.gateway, "download", slow_download)
    late = upsert(channel.code, "IN-2", message=media_message())
    assert hook(client, late).json() == {"done": ["personal"]}
    assert Message.objects.count() == 1
    assert not list(Path(settings.MEDIA_ROOT).rglob("*.jpg"))


def test_file_shared_by_two_dialogs_survives(client, staff, gw, settings):
    channel = make_channel(staff, owner="m1")
    hook(client, upsert(channel.code, "IN-1", message=media_message()))
    hook(
        client, upsert(channel.code, "IN-2", "77015556677@s.whatsapp.net", message=media_message())
    )
    first, second = Message.objects.order_by("id")
    assert first.media_path == second.media_path
    login(client, staff["m1"])
    post_json(client, f"{CHAT}/dialogs/{first.dialog_id}/personal", {"personal": True})
    assert (Path(settings.MEDIA_ROOT) / second.media_path).exists()


def later(seconds=3600):
    """Время, к которому очередь номера точно свободна. Номер «отдохнул» от прошлой отправки."""
    Channel.objects.exclude(last_sent_at=None).update(
        last_sent_at=timezone.now() - timedelta(hours=1)
    )
    return timezone.now() + timedelta(seconds=seconds)


def test_reply_from_the_system_needs_send_mode(client, staff, gw, monkeypatch):
    channel = make_channel(staff, owner="m1")
    hook(client, upsert(channel.code, "IN-1"))
    dialog = Dialog.objects.get()
    url = f"{CHAT}/dialogs/{dialog.pk}/send"
    login(client, staff["m1"])

    def refused(code, status=409, text="Добрый день"):
        answer = post_json(client, url, {"text": text})
        assert (answer.status_code, answer.json()) == (status, {"error": code})

    def can_send():
        return client.get(f"{CHAT}/dialogs/{dialog.pk}/messages").json()["can_send"]

    Channel.objects.update(state="working")
    refused("mirror_mode")
    assert can_send() is False  # номер подключён, но режим «только чтение»
    Channel.objects.update(mode="send", state="stopped")
    refused("channel_offline")
    assert can_send() is False
    Channel.objects.update(state="working")
    refused("text_required", 422, "   ")
    refused("too_long", 422, "х" * 4001)
    assert Message.objects.count() == 1 and Job.objects.count() == 0

    assert can_send() is True
    data = post_json(client, url, {"text": "  Добрый день  "}).json()
    # Сообщение стоит в очереди номера: шлюз его ещё не получил.
    assert gw.sent == [] and data["status"] == "queued" and data["due_at"] is not None
    assert (data["direction"], data["origin"], data["fail"]) == ("out", "system", "")
    assert data["author"] == "Тимур" and data["text"] == "Добрый день"
    dialog.refresh_from_db()
    assert dialog.last_text == "Добрый день" and dialog.unread == 0
    log = AuditLog.objects.get(action="chat.message_sent")
    assert log.data == {"message": data["id"]} and log.actor == staff["m1"]
    job = Job.objects.get()
    assert (job.kind, job.lane, job.key) == ("channels.send", channel.code, f"send:{data['id']}")
    assert job.payload == {"message": data["id"]}  # текст сообщения в задание не идёт

    assert jobs.work_once() is True
    assert gw.sent == [(channel.code, JID, "Добрый день")]
    first = Message.objects.get(pk=data["id"])
    assert (first.status, first.remote_id, first.fail_code) == ("sent", "OUT-1", "")
    item = client.get(f"{CHAT}/dialogs/{dialog.pk}/messages").json()["items"][-1]
    assert (item["id"], item["status"], item["due_at"]) == (first.pk, "sent", None)
    assert Channel.objects.get().last_sent_at == first.sent_at
    assert gw.typing == [2200]  # «Добрый день»: 11 знаков, 5 знаков в секунду

    # Шлюз присылает событие об этом же сообщении: копии нет.
    echo = upsert(channel.code, "OUT-1", from_me=True)
    echo["event"] = "send.message"
    assert hook(client, echo).json() == {"done": ["duplicate"]}
    # Событие шлюза пришло раньше ответа шлюза: сообщение остаётся сообщением из системы.
    gw.next_id = "OUT-2"
    second = post_json(client, url, {"text": "Прайс отправлю"}).json()

    def early_echo(code, chat_id, text, *, typing_ms=0, quoted=None):
        hook(client, upsert(channel.code, "OUT-2", from_me=True))
        seen = {"keyId": "OUT-2", "remoteJid": JID, "fromMe": True, "status": "READ"}
        hook(client, {"event": "messages.update", "instance": channel.code, "data": seen})
        return "OUT-2"

    monkeypatch.setattr(gateway, "send_text", early_echo)
    assert jobs.work_once(later()) is True
    row = Message.objects.get(remote_id="OUT-2")
    assert (row.pk, row.origin, row.author, row.status) == (
        second["id"],
        "system",
        staff["m1"],
        "read",
    )
    assert Message.objects.filter(direction="out").count() == 2

    login(client, staff["m2"])
    assert post_json(client, url, {"text": "Чужой"}).status_code == 404
    login(client, staff["m1"])
    post_json(client, f"{CHAT}/dialogs/{dialog.pk}/personal", {"personal": True})
    refused("personal_dialog")


def open_dialog(client, staff, **tempo):
    """Номер в режиме отправки и диалог с собеседником."""
    channel = make_channel(staff, owner="m1")
    hook(client, upsert(channel.code, "IN-1"))
    Channel.objects.update(mode="send", state="working", **tempo)
    dialog = Dialog.objects.get()
    login(client, staff["m1"])
    return channel, dialog, f"{CHAT}/dialogs/{dialog.pk}/send"


def test_queue_keeps_the_gap_and_shows_typing(client, staff, gw):
    channel, dialog, url = open_dialog(client, staff)
    before = timezone.now()
    first = post_json(client, url, {"text": "Добрый день"}).json()  # 11 знаков: набор 2,2 с
    second = post_json(client, url, {"text": "х" * 200}).json()  # набор не дольше 25 с
    third = post_json(client, url, {"text": "Спасибо"}).json()  # 7 знаков: набор 1,4 с
    due = [Job.objects.get(key=f"send:{row['id']}").run_at for row in (first, second, third)]
    assert before <= due[0] <= timezone.now()  # очередь пуста: сообщение идёт сразу
    # Следующее сообщение ждёт набор прошлого и интервал очереди: 15 секунд.
    assert due[1] - due[0] == timedelta(seconds=2.2 + 15)
    assert due[2] - due[1] == timedelta(seconds=25 + 15)
    assert Channel.objects.get().next_send_at == due[2] + timedelta(seconds=1.4 + 15)
    items = client.get(f"{CHAT}/dialogs/{dialog.pk}/messages").json()["items"]
    assert [(row["status"], row["due_at"] is not None) for row in items[1:]] == [
        ("queued", True)
    ] * 3

    # Сообщение уже отправляется: времени «не раньше» у него нет.
    Message.objects.filter(pk=first["id"]).update(status="pending")
    items = client.get(f"{CHAT}/dialogs/{dialog.pk}/messages").json()["items"]
    assert [row["id"] for row in items if row["due_at"]] == [second["id"], third["id"]]
    # Ответ API называет время с точностью до миллисекунды.
    assert abs(parse_datetime(items[-1]["due_at"]) - due[2]) < timedelta(milliseconds=1)
    Message.objects.filter(pk=first["id"]).update(status="queued")
    assert jobs.work_once() is True and gw.sent == [(channel.code, JID, "Добрый день")]
    assert jobs.work_once() is False  # время 2-го сообщения не пришло
    # Служба заданий стояла: все задания готовы сразу. Интервал от прошлой отправки держим.
    assert jobs.work_once(later()) is True
    Channel.objects.update(last_sent_at=timezone.now())
    assert jobs.work_once(timezone.now() + timedelta(hours=1)) is True
    job = Job.objects.get(key=f"send:{third['id']}")
    wait = (job.run_at - timezone.now()).total_seconds()
    assert (job.state, job.attempts, job.waits) == ("queued", 0, 1) and 13 < wait <= 15
    assert len(gw.sent) == 2 and Message.objects.get(pk=third["id"]).status == "queued"
    assert jobs.work_once(later()) is True
    assert [row[2] for row in gw.sent] == ["Добрый день", "х" * 200, "Спасибо"]  # порядок строгий
    assert gw.typing == [2200, 25000, 1400]

    # Настройки номера: «печатает…» выключено; своя скорость набора; файл без подписи.
    Channel.objects.update(typing_on=False, next_send_at=None)
    post_json(client, url, {"text": "Без набора"})
    jobs.work_once(later())
    Channel.objects.update(typing_on=True, typing_cps=10, typing_max=3, next_send_at=None)
    post_json(client, url, {"text": "х" * 20})  # 20 знаков по 10 в секунду
    jobs.work_once(later())
    post_json(client, url, {"text": "х" * 100})  # граница 3 секунды
    jobs.work_once(later())
    upload = SimpleUploadedFile("Прайс.pdf", b"%PDF", content_type="application/pdf")
    client.post(f"{CHAT}/dialogs/{dialog.pk}/send-file", {"file": upload})
    jobs.work_once(later())
    assert gw.typing[3:] == [0, 2000, 3000, 0]


def test_send_job_outcomes(client, staff, gw, settings):
    channel, dialog, url = open_dialog(client, staff)

    def queued(text="Добрый день"):
        later()
        Channel.objects.update(next_send_at=None)
        return post_json(client, url, {"text": text}).json()["id"]

    def state(pk):
        row = Message.objects.get(pk=pk)
        job = Job.objects.filter(key=f"send:{pk}").order_by("-pk").first()
        return row.status, row.fail_code, job.state, job.attempts

    # Шлюз отклонил запрос (нет WhatsApp у номера): повтор не поможет.
    gw.fail = {"send"}
    pk = queued()
    jobs.work_once()
    assert state(pk) == ("failed", "gateway_refused", "failed", 1)

    # Шлюз не работает: сообщение ждёт в очереди, задание повторяется с паузой, потом ошибка.
    gw.fail = {"send_down"}
    pk = queued()
    jobs.work_once()
    assert state(pk) == ("queued", "", "queued", 1)
    for _ in range(2):
        jobs.work_once(timezone.now() + timedelta(hours=1))
    assert state(pk) == ("failed", "gateway_down", "failed", 3)

    # Шлюз не ответил: сообщение могло уйти. Система не шлёт его второй раз.
    gw.fail = {"send_unsure"}
    pk = queued()
    jobs.work_once()
    assert state(pk) == ("unsure", "send_unsure", "done", 1)
    assert jobs.work_once(timezone.now() + timedelta(hours=1)) is False
    gw.fail = set()

    # Номер отключился: сообщение ждёт. Через 10 минут — ошибка.
    pk = queued()
    Channel.objects.update(state="stopped")
    before = timezone.now()
    jobs.work_once()
    job = Job.objects.get(key=f"send:{pk}")
    pause = (job.run_at - before).total_seconds()
    assert state(pk) == ("queued", "", "queued", 0) and 30 <= pause <= 32
    # Счёт идёт от времени отправки по плану, а не от времени записи сообщения.
    Message.objects.filter(pk=pk).update(
        sent_at=timezone.now() - timedelta(days=1),
        due_at=timezone.now() - timedelta(minutes=9, seconds=57),
    )
    jobs.work_once(timezone.now() + timedelta(hours=1))
    assert state(pk) == ("queued", "", "queued", 0)  # 10 минут ещё не прошли
    Message.objects.filter(pk=pk).update(due_at=timezone.now() - timedelta(minutes=10, seconds=1))
    jobs.work_once(timezone.now() + timedelta(hours=1))
    assert state(pk) == ("failed", "channel_offline", "failed", 1)
    items = client.get(f"{CHAT}/dialogs/{dialog.pk}/messages").json()["items"]
    shown = {row["id"]: (row["status"], row["fail"]) for row in items}
    assert shown[pk] == ("failed", "channel_offline")  # лента называет причину
    Channel.objects.update(state="working")

    # Номер перевели в режим «только чтение», пока сообщение стояло в очереди.
    pk = queued()
    Channel.objects.update(mode="mirror")
    jobs.work_once()
    assert state(pk) == ("failed", "mirror_mode", "failed", 1)
    Channel.objects.update(mode="send")

    # Файл сообщения пропал с диска.
    upload = SimpleUploadedFile("Прайс.pdf", b"%PDF", content_type="application/pdf")
    later()
    Channel.objects.update(next_send_at=None)
    pk = client.post(f"{CHAT}/dialogs/{dialog.pk}/send-file", {"file": upload}).json()["id"]
    (Path(settings.MEDIA_ROOT) / Message.objects.get(pk=pk).media_path).unlink()
    jobs.work_once()
    assert state(pk) == ("failed", "no_file", "failed", 1)

    # Служба заданий упала посреди отправки: сообщение могло уйти.
    sent = len(gw.sent)
    pk = queued()
    Message.objects.filter(pk=pk).update(status="pending")
    jobs.work_once()
    assert state(pk) == ("unsure", "send_unsure", "done", 1) and len(gw.sent) == sent
    pk = queued()
    job = Job.objects.get(key=f"send:{pk}")
    Message.objects.filter(pk=pk).update(status="pending")
    Job.objects.filter(pk=job.pk).update(
        state="running", attempts=3, started_at=timezone.now() - timedelta(minutes=11)
    )
    assert jobs.recover() == 1
    assert state(pk) == ("unsure", "stale", "failed", 3)
    # Задание закрыто с ошибкой до отправки: сообщение точно не ушло.
    pk = queued()
    job = Job.objects.get(key=f"send:{pk}")
    Job.objects.filter(pk=job.pk).update(
        state="running", attempts=3, started_at=timezone.now() - timedelta(minutes=11)
    )
    jobs.recover()
    assert state(pk) == ("failed", "stale", "failed", 3) and len(gw.sent) == sent

    # Отправка прошла, служба упала до отметки задания: сообщение остаётся отправленным.
    pk = queued()
    job = Job.objects.get(key=f"send:{pk}")
    Message.objects.filter(pk=pk).update(status="sent")
    Job.objects.filter(pk=job.pk).update(
        state="running", attempts=3, started_at=timezone.now() - timedelta(minutes=11)
    )
    jobs.recover()
    assert state(pk) == ("sent", "", "failed", 3)

    # Задание пришло к сообщению, которое уже ушло: работы нет, ошибки в очереди нет.
    pk = queued()
    Message.objects.filter(pk=pk).update(status="sent")
    Channel.objects.update(mode="mirror")
    jobs.work_once()
    assert state(pk) == ("sent", "", "done", 1) and len(gw.sent) == sent
    Channel.objects.update(mode="send")

    # Отмена пришла до запуска задания: шлюз ничего не получил.
    pk = queued()
    Message.objects.filter(pk=pk).delete()
    assert jobs.work_once() is True and len(gw.sent) == sent
    # Отмена пришла в ту секунду, когда задание читало файл: шлюз ничего не получил.
    upload = SimpleUploadedFile("Фото.jpg", b"\xff\xd8\xffjpeg", content_type="image/jpeg")
    later()
    Channel.objects.update(next_send_at=None)
    pk = client.post(f"{CHAT}/dialogs/{dialog.pk}/send-file", {"file": upload}).json()["id"]
    real = Path.read_bytes

    def cancelled_meanwhile(path):
        Message.objects.filter(pk=pk).update(status="failed")  # сотрудник убрал сообщение
        return real(path)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Path, "read_bytes", cancelled_meanwhile)
        assert jobs.work_once() is True
    assert len(gw.sent) == sent and Message.objects.get(pk=pk).status == "failed"


def test_employee_cancels_and_repeats_a_message(client, staff, gw, settings):
    channel, dialog, url = open_dialog(client, staff)

    def act(pk, what):
        return post_json(client, f"{CHAT}/messages/{pk}/{what}")

    first = post_json(client, url, {"text": "Добрый день"}).json()["id"]
    upload = SimpleUploadedFile("Прайс.pdf", b"%PDF-1", content_type="application/pdf")
    second = client.post(f"{CHAT}/dialogs/{dialog.pk}/send-file", {"file": upload}).json()["id"]
    path = Path(settings.MEDIA_ROOT) / Message.objects.get(pk=second).media_path
    login(client, staff["m2"])
    assert act(first, "cancel").status_code == 404  # чужой номер
    login(client, staff["m1"])
    incoming = Message.objects.get(remote_id="IN-1")
    assert act(incoming.pk, "cancel").status_code == 404  # сообщение собеседника
    assert act(first, "retry").json() == {"error": "message_not_waiting"}  # оно в очереди

    assert act(second, "cancel").json() == {"done": True}
    assert not Message.objects.filter(pk=second).exists() and not path.exists()
    assert Job.objects.get(key=f"send:{second}").state == "cancelled"
    log = AuditLog.objects.get(action="chat.message_cancelled")
    assert log.data == {"message": second, "status": "queued"} and log.actor == staff["m1"]
    assert act(second, "cancel").status_code == 404

    jobs.work_once()
    assert gw.sent == [(channel.code, JID, "Добрый день")]
    answer = act(first, "cancel")  # сообщение ушло: убрать его нельзя
    assert (answer.status_code, answer.json()) == (409, {"error": "message_not_waiting"})
    assert act(first, "retry").status_code == 409
    assert jobs.work_once(later()) is False  # отменённое сообщение шлюз не получил

    # Сообщение с ошибкой: повтор ставит его в очередь снова.
    gw.fail = {"send"}
    failed = post_json(client, url, {"text": "Прайс"}).json()["id"]
    jobs.work_once(later())
    assert Message.objects.get(pk=failed).status == "failed"
    Channel.objects.update(mode="mirror")
    assert act(failed, "retry").json() == {"error": "mirror_mode"}
    Channel.objects.update(mode="send", next_send_at=None)
    gw.fail = set()
    gw.next_id = "OUT-9"
    again = act(failed, "retry")
    assert again.status_code == 200 and again.json()["status"] == "queued"
    assert (again.json()["fail"], again.json()["due_at"] is not None) == ("", True)
    log = AuditLog.objects.get(action="chat.message_retried")
    assert log.data == {"message": failed, "status": "failed"}
    jobs.work_once(later())
    row = Message.objects.get(pk=failed)
    assert (row.status, row.remote_id, gw.sent[-1][2]) == ("sent", "OUT-9", "Прайс")

    # Сообщение без подтверждения: сотрудник убирает его или повторяет.
    gw.fail = {"send_unsure"}
    unsure = post_json(client, url, {"text": "Жду ответ"}).json()["id"]
    jobs.work_once(later())
    assert Message.objects.get(pk=unsure).status == "unsure"
    assert act(unsure, "cancel").json() == {"done": True}
    assert AuditLog.objects.filter(action="chat.message_cancelled").first().data == {
        "message": unsure, "status": "unsure",
    }  # fmt: skip


def test_head_sets_the_tempo_of_a_number(client, staff, gw):
    channel = make_channel(staff, owner="m1")
    url = f"{CHAT}/channels/{channel.pk}"
    login(client, staff["head"])
    row = client.get(f"{CHAT}/channels").json()["items"][0]
    tempo = {name: row[name] for name in ("gap_seconds", "typing_on", "typing_cps", "typing_max")}
    assert tempo == {"gap_seconds": 15, "typing_on": True, "typing_cps": 5, "typing_max": 25}
    wanted = {"gap_seconds": 30, "typing_on": False, "typing_cps": 8, "typing_max": 10}
    answer = post_json(client, url, wanted)
    assert answer.status_code == 200 and {name: answer.json()[name] for name in wanted} == wanted
    assert AuditLog.objects.get(action="chat.channel_changed").data == wanted
    post_json(client, url, wanted)  # повтор ничего не меняет
    assert AuditLog.objects.filter(action="chat.channel_changed").count() == 1
    bounds = (
        ("gap_seconds", 4), ("gap_seconds", 601), ("typing_cps", 1), ("typing_cps", 21),
        ("typing_max", -1), ("typing_max", 26),
    )  # fmt: skip
    for name, value in bounds:
        answer = post_json(client, url, {name: value})
        assert (answer.status_code, answer.json()) == (422, {"error": "bad_tempo"}), (name, value)
    for name, value in (("gap_seconds", 5), ("gap_seconds", 600), ("typing_max", 0)):
        assert post_json(client, url, {name: value}).status_code == 200, (name, value)
    assert (
        post_json(client, url, {"gap_seconds": None}).status_code == 200
    )  # пустое поле: без правки
    assert Channel.objects.get().gap_seconds == 600
    login(client, staff["m1"])
    assert post_json(client, url, {"gap_seconds": 20}).status_code == 403


def test_employee_sends_a_file_from_the_system(client, staff, gw, settings, monkeypatch):
    channel = make_channel(staff, owner="m1")
    hook(client, upsert(channel.code, "IN-1"))
    dialog = Dialog.objects.get()
    url = f"{CHAT}/dialogs/{dialog.pk}/send-file"
    body = b"%PDF-1.4 price list"

    def post(name, data=body, caption="", kind="application/pdf"):
        upload = SimpleUploadedFile(name, data, content_type=kind)
        return client.post(url, {"file": upload, "caption": caption})

    login(client, staff["m1"])
    closed = post("Прайс.pdf")
    assert (closed.status_code, closed.json()) == (409, {"error": "mirror_mode"})
    Channel.objects.update(mode="send")
    assert post("Прайс.pdf").json() == {"error": "channel_offline"}
    Channel.objects.update(state="working")
    assert gw.sent == [] and Job.objects.count() == 0

    answer = post("Прайс 2026.pdf", caption="  Прайс на декабрь ")
    assert answer.status_code == 200
    data = answer.json()
    assert (data["kind"], data["text"], data["origin"]) == ("file", "Прайс на декабрь", "system")
    assert data["author"] == "Тимур" and data["media"]["name"] == "Прайс 2026.pdf"
    assert data["status"] == "queued" and gw.sent == []
    file = client.get(data["media"]["url"])  # файл виден в ленте до отправки
    assert b"".join(file.streaming_content) == body and "attachment" in file["Content-Disposition"]
    assert jobs.work_once() is True
    assert gw.sent == [
        (channel.code, JID, "file", "application/pdf", "Прайс 2026.pdf", body, "Прайс на декабрь")
    ]
    assert Message.objects.get(pk=data["id"]).status == "sent"
    dialog.refresh_from_db()
    assert dialog.last_text == "Прайс на декабрь" and dialog.unread == 0
    assert dialog.last_kind == "file"  # строка списка называет вид, когда подписи нет
    log = AuditLog.objects.get(action="chat.file_sent")
    assert log.data == {"message": data["id"], "kind": "file", "size": len(body)}

    # Вид файла система берёт по расширению. Тип из браузера она не слушает.
    gw.next_id = "OUT-2"
    photo = post("Фото.JPG", b"\xff\xd8\xffjpeg-bytes", kind="text/html").json()
    assert photo["kind"] == "image" and photo["media"]["mime"] == "image/jpeg"
    jobs.work_once(later())
    assert gw.sent[-1][2:4] == ("image", "image/jpeg")
    gw.next_id = "OUT-3"
    assert post("Запись.m4a", b"audio", kind="audio/mp4").json()["kind"] == "audio"

    def refused(response, code, status=422):
        assert (response.status_code, response.json()) == (status, {"error": code})

    count = Message.objects.count()
    refused(post("run.exe", b"MZ"), "attachment_type")
    refused(post("без расширения", b"x"), "attachment_type")
    refused(post("Пусто.pdf", b""), "file_required")
    refused(post("Не фото.jpg", b"text"), "photo_bad")
    refused(post("IMG_1.heif", b"x"), "photo_heic")
    refused(post("Прайс.pdf", caption="х" * 4001), "too_long")
    limit = service.MAX_UPLOAD
    monkeypatch.setattr(service, "MAX_UPLOAD", 10)
    refused(post("Большой.pdf", b"x" * 11), "file_too_big")
    monkeypatch.setattr(service, "MAX_UPLOAD", limit)
    assert Message.objects.count() == count
    # Имя файла с папками: система берёт только имя.
    odd = service.send_file(staff["m1"], dialog.pk, name="../../etc/Прайс.pdf", data=body)
    assert odd.media_name == "Прайс.pdf"
    monkeypatch.setattr(service, "MAX_UPLOAD", 10)
    with pytest.raises(ApiProblem) as problem:
        service.send_file(staff["m1"], dialog.pk, name="Большой.pdf", data=b"x" * 11)
    assert problem.value.code == "file_too_big"
    monkeypatch.setattr(service, "MAX_UPLOAD", limit)
    Dialog.objects.update(is_personal=True)
    refused(post("Прайс.pdf"), "personal_dialog", 409)
    login(client, staff["m2"])
    assert post("Прайс.pdf").status_code == 404


def test_voice_message_gets_a_transcript(client, staff, gw, settings, monkeypatch):
    """Кнопка «Расшифровать» (T30) ставит задание и сразу отвечает: процесс сервера службу
    расшифровки не ждёт. Текст пишет служба заданий; отказ службы — причина в сообщении."""
    channel = make_channel(staff, owner="m1")
    gw.media = (b"voice-bytes", "audio/mp4", "")
    voice = media_message("audioMessage", mimetype="audio/ogg", ptt=True, caption="")
    hook(client, upsert(channel.code, "IN-1", message=voice))
    hook(client, upsert(channel.code, "IN-2", message=media_message()))
    hook(client, upsert(channel.code, "IN-3"))
    first = Message.objects.get(remote_id="IN-1")
    url = f"{CHAT}/messages/{first.pk}/transcribe"
    calls = []

    def slow(data, patient=False):
        # Служба долго думает: запрос экрана её не ждёт, ждёт только служба заданий.
        assert patient is True
        calls.append(data)
        return "Здравствуйте, нужна глазурь", 7.5, "own"

    login(client, staff["m1"])
    feed = client.get(f"{CHAT}/dialogs/{first.dialog_id}/messages").json()
    assert feed["can_transcribe"] is False
    off = post_json(client, url)  # служба выключена: адреса и ключа нет
    assert (off.status_code, off.json()) == (409, {"error": "transcriber_off"})

    settings.TRANSCRIBER_URL, settings.TRANSCRIBER_KEY = "http://transcriber.test", "key"
    monkeypatch.setattr(service.transcribe, "to_text", slow)
    down = post_json(client, url)  # служба заданий не отмечалась: задание никто не возьмёт
    assert (down.status_code, down.json()) == (503, {"error": "jobs_down"})
    assert not Job.objects.exists()
    jobs.beat()
    login(client, staff["m2"])
    assert post_json(client, url).status_code == 404 and not Job.objects.exists()
    login(client, staff["m1"])
    asked = post_json(client, url)
    assert asked.status_code == 200 and calls == []  # ответ без службы расшифровки
    assert (asked.json()["transcript"], asked.json()["transcribing"]) == ("", True)
    job = Job.objects.get(key=f"transcribe:{first.pk}")
    assert job.payload == {"message": first.pk, "actor": staff["m1"].pk}
    post_json(client, url)  # второе нажатие: то же задание
    assert Job.objects.count() == 1
    assert jobs.work_once() is True and calls == [b"voice-bytes"]
    view = client.get(f"{CHAT}/dialogs/{first.dialog_id}/messages").json()["items"]
    row = next(item for item in view if item["id"] == first.pk)
    assert (row["transcript"], row["transcribing"]) == ("Здравствуйте, нужна глазурь", False)
    log = AuditLog.objects.get(action="chat.voice_transcribed")
    assert log.data == {"message": first.pk, "seconds": 7.5, "auto": False, "provider": "own"}
    assert log.actor_id == staff["m1"].pk
    assert AuditLog.objects.filter(action="chat.voice_asked", actor=staff["m1"]).count() == 2
    post_json(client, url)  # текст уже есть: задания нет
    assert Job.objects.count() == 1

    # Отказ службы: причина в сообщении; новое нажатие её стирает и ставит задание снова.
    Message.objects.filter(pk=first.pk).update(transcript="")
    Job.objects.all().delete()

    def unreadable(data, patient=False):
        raise service.transcribe.TranscribeError("bad")

    monkeypatch.setattr(service.transcribe, "to_text", unreadable)
    post_json(client, url)
    jobs.work_once()
    view = client.get(f"{CHAT}/dialogs/{first.dialog_id}/messages").json()["items"]
    row = next(item for item in view if item["id"] == first.pk)
    assert (row["transcript_error"], row["transcribing"]) == ("voice_unreadable", False)
    monkeypatch.setattr(service.transcribe, "to_text", slow)
    again = post_json(client, url).json()
    assert (again["transcript_error"], again["transcribing"]) == ("", True)
    jobs.work_once()
    assert Message.objects.get(pk=first.pk).transcript == "Здравствуйте, нужна глазурь"

    photo = Message.objects.get(remote_id="IN-2")
    assert post_json(client, f"{CHAT}/messages/{photo.pk}/transcribe").json() == {
        "error": "not_voice"
    }
    text = Message.objects.get(remote_id="IN-3")
    assert post_json(client, f"{CHAT}/messages/{text.pk}/transcribe").status_code == 404


def voice_in(client, channel, remote_id, **options):
    voice = media_message("audioMessage", mimetype="audio/ogg", ptt=True, caption="")
    hook(client, upsert(channel.code, remote_id, message=voice, **options))
    return Message.objects.get(remote_id=remote_id)


def test_incoming_voice_goes_to_the_transcription_queue(client, staff, gw, settings, monkeypatch):
    channel = make_channel(staff, owner="m1")
    gw.media = (b"voice-bytes", "audio/ogg", "")
    quiet = voice_in(client, channel, "IN-0")  # служба выключена: заданий нет
    assert Job.objects.count() == 0 and service.transcribing([quiet]) == set()

    settings.TRANSCRIBER_URL, settings.TRANSCRIBER_KEY = "http://transcriber.test", "key"
    first = voice_in(client, channel, "IN-1")
    mine = voice_in(client, channel, "OUT-1", from_me=True)  # голосовое сотрудника с телефона
    hook(client, upsert(channel.code, "IN-2", message=media_message()))
    hook(client, upsert(channel.code, "IN-3"))
    hook(client, upsert(channel.code, "IN-1", message=media_message("audioMessage")))  # повтор
    gw.fail = {"download"}  # шлюз не отдал звук: расшифровывать нечего
    lost = voice_in(client, channel, "IN-4")
    gw.fail = set()
    assert lost.media_error and lost.media_path == ""
    jobs_ = list(Job.objects.order_by("pk"))
    assert [(job.kind, job.payload, job.key, job.lane) for job in jobs_] == [
        ("channels.transcribe", {"message": first.pk}, f"transcribe:{first.pk}", ""),
        ("channels.transcribe", {"message": mine.pk}, f"transcribe:{mine.pk}", ""),
    ]
    login(client, staff["m1"])
    items = client.get(f"{CHAT}/dialogs/{first.dialog_id}/messages").json()["items"]
    assert not any(row["transcribing"] for row in items)  # служба заданий не работает: кнопка
    jobs.beat()
    items = client.get(f"{CHAT}/dialogs/{first.dialog_id}/messages").json()["items"]
    assert {row["id"] for row in items if row["transcribing"]} == {first.pk, mine.pk}

    calls = []

    def fake(data, patient=False):
        assert patient is True  # запрос службы заданий: широкие границы времени
        calls.append(data)
        return "Здравствуйте, нужна глазурь", 7.5, "own"

    monkeypatch.setattr(service.transcribe, "to_text", fake)
    assert jobs.work_once() is True
    assert Message.objects.get(pk=first.pk).transcript == "Здравствуйте, нужна глазурь"
    log = AuditLog.objects.get(action="chat.voice_transcribed")
    assert log.data == {"message": first.pk, "seconds": 7.5, "auto": True, "provider": "own"}
    assert log.actor is None
    assert Job.objects.get(pk=jobs_[0].pk).state == Job.State.DONE
    items = client.get(f"{CHAT}/dialogs/{first.dialog_id}/messages").json()["items"]
    assert {row["id"] for row in items if row["transcribing"]} == {mine.pk}

    # Сотрудник нажал кнопку раньше очереди: задание не зовёт службу второй раз.
    Message.objects.filter(pk=mine.pk).update(transcript="готовый текст")
    assert jobs.work_once() is True and calls == [b"voice-bytes"]
    assert Job.objects.get(pk=jobs_[1].pk).state == Job.State.DONE


def test_transcription_job_handles_each_refusal(client, staff, gw, settings, monkeypatch):
    channel = make_channel(staff, owner="m1")
    gw.media = (b"voice-bytes", "audio/ogg", "")
    settings.TRANSCRIBER_URL, settings.TRANSCRIBER_KEY = "http://transcriber.test", "key"

    def refuse(kind):
        def broken(data, patient=False):
            raise service.transcribe.TranscribeError(kind)

        monkeypatch.setattr(service.transcribe, "to_text", broken)

    def run(remote_id):
        message = voice_in(client, channel, remote_id)
        before = timezone.now()
        assert jobs.work_once() is True
        return message, Job.objects.get(key=f"transcribe:{message.pk}"), before

    refuse("busy")
    _, job, before = run("IN-1")  # служба занята: перенос без попытки
    pause = (job.run_at - before).total_seconds()
    assert (job.state, job.attempts, job.waits) == (Job.State.QUEUED, 0, 1)
    assert service.BUSY_PAUSE <= pause <= service.BUSY_PAUSE + 5
    Job.objects.all().delete()

    refuse("down")
    _, job, _ = run("IN-2")  # служба не отвечает: повтор с паузой
    assert (job.state, job.attempts, job.error) == (Job.State.QUEUED, 1, "transcriber_down")
    Job.objects.all().delete()

    codes = {"bad": "voice_unreadable", "long": "voice_too_long", "off": "transcriber_off"}
    for index, (kind, code) in enumerate(codes.items()):
        refuse(kind)
        message, job, _ = run(f"IN-bad-{index}")  # повтор не поможет: задание закрыто с кодом
        assert (job.state, job.attempts, job.error) == (Job.State.FAILED, 1, code), kind
        assert Message.objects.get(pk=message.pk).transcript_error == code  # причина в ленте
    monkeypatch.setattr(service.transcribe, "to_text", lambda data, patient=False: ("", 2.0, "own"))
    message, job, _ = run("IN-empty")
    assert (job.state, job.error) == (Job.State.FAILED, "voice_empty")
    assert Message.objects.get(pk=message.pk).transcript == ""
    assert not AuditLog.objects.filter(action="chat.voice_transcribed").exists()

    calls = []
    monkeypatch.setattr(
        service.transcribe,
        "to_text",
        lambda data, patient=False: calls.append(1) or ("т", 1.0, "own"),
    )
    gw.media = (b"other-voice", "audio/ogg", "")
    message = voice_in(client, channel, "IN-gone")
    (Path(settings.MEDIA_ROOT) / message.media_path).unlink()
    jobs.work_once()
    job = Job.objects.get(key=f"transcribe:{message.pk}")
    assert (job.state, job.error) == (Job.State.FAILED, "no_file") and calls == []

    message = voice_in(client, channel, "IN-erased", jid="77015556677@s.whatsapp.net")
    login(client, staff["m1"])
    post_json(client, f"{CHAT}/dialogs/{message.dialog_id}/personal", {"personal": True})
    assert not Message.objects.filter(pk=message.pk).exists()
    assert jobs.work_once() is True and calls == []  # сообщение стёрто: работы нет
    assert Job.objects.get(key=f"transcribe:{message.pk}").state == Job.State.DONE


def test_worker_process_knows_the_handlers():
    """Служба worker не читает маршруты API. Обработчики загружает запуск Django."""
    import subprocess
    import sys

    code = "from apps.jobs import service; print(sorted(service.HANDLERS))"
    run = subprocess.run(  # noqa: S603
        [sys.executable, "manage.py", "shell", "-c", code],
        capture_output=True, text=True, timeout=60, cwd=Path(__file__).resolve().parents[1],
    )  # fmt: skip
    assert run.returncode == 0, run.stderr[-300:]
    assert "'channels.transcribe'" in run.stdout and "'jobs.prune'" in run.stdout
    assert "'channels.state'" in run.stdout


def test_transcriber_request(monkeypatch, settings, db):
    from apps.channels import transcribe

    with pytest.raises(transcribe.TranscribeError) as problem:
        transcribe.to_text(b"x")
    assert problem.value.kind == "off" and not transcribe.is_on()
    settings.TRANSCRIBER_URL = "http://gateway.test/"  # адрес есть, ключа нет: служба выключена
    assert not transcribe.is_on()
    settings.TRANSCRIBER_URL, settings.TRANSCRIBER_KEY = "", "voice-key"  # ключ есть, адреса нет
    assert not transcribe.is_on()
    settings.TRANSCRIBER_URL, settings.TRANSCRIBER_KEY = "http://gateway.test/", "voice-key"
    http = FakeHttp({"/transcribe": {"text": " Привет ", "language": "ru", "seconds": 2.5}})
    monkeypatch.setattr(transcribe.urllib.request, "urlopen", http)
    assert transcribe.is_on() and transcribe.to_text(b"audio") == ("Привет", 2.5, "own")
    method, path, _body, headers = http.requests[0]
    assert (method, path) == ("POST", "/transcribe")
    assert headers["Authorization"] == "Bearer voice-key"
    cases = (
        (422, "bad"),
        (413, "bad"),
        ((422, {"error": "bad_audio"}), "bad"),
        ((422, {"error": "audio_too_long"}), "long"),
        ((422, {"error": "too_slow"}), "long"),
        ((422, ["too_slow"]), "bad"),
        ((503, {"error": "busy"}), "busy"),
        ((503, {"error": "no_model"}), "down"),
        (503, "down"),
        (500, "down"),
        (401, "down"),
        (URLError(), "down"),
        (["x"], "down"),
    )
    assert http.timeout == transcribe.TIMEOUT and "X-patient" not in headers
    http.answers["/transcribe"] = {"text": "Привет", "seconds": 2.5}
    transcribe.to_text(b"audio", patient=True)  # запрос службы заданий
    assert http.timeout == transcribe.PATIENT_TIMEOUT
    assert http.requests[-1][3]["X-patient"] == "1"
    for answer, kind in cases:
        http.answers["/transcribe"] = answer
        with pytest.raises(transcribe.TranscribeError) as problem:
            transcribe.to_text(b"audio")
        assert problem.value.kind == kind, answer


ELEVEN = "http://gateway.test/eleven"


def eleven_on(settings, client, staff):
    """Ключ ElevenLabs задан, способ ElevenLabs выбран владельцем платформы."""
    from apps.vault import service as vault

    settings.ELEVENLABS_URL = ELEVEN
    vault.set_value("elevenlabs_key", "xi-test-key-123", actor=staff["boss"])
    login(client, staff["boss"])
    answer = post_json(client, "/api/v1/console/voice", {"provider": "elevenlabs"})
    assert answer.status_code == 200, answer.content
    return answer.json()


def test_elevenlabs_request_and_answers(monkeypatch, settings):
    from apps.channels import elevenlabs

    settings.ELEVENLABS_URL = ELEVEN
    words = [
        {"text": "Сәлем", "end": 0.6},
        {"text": " ", "end": None},
        {"text": "әлем", "end": 1.9},
    ]
    http = FakeHttp({"/eleven": {"text": " Сәлем әлем ", "language_code": "kaz", "words": words}})
    monkeypatch.setattr(elevenlabs.urllib.request, "urlopen", http)
    assert elevenlabs.to_text(b"OGG-BYTES", "xi-key", timeout=33) == ("Сәлем әлем", 1.9)
    method, path, body, headers = http.requests[0]
    assert (method, path, http.timeout) == ("POST", "/eleven", 33)
    assert headers["Xi-api-key"] == "xi-key"
    # Тело запроса: форма с моделью, без меток звуков, и файл звука без правки.
    boundary = headers["Content-type"].split("boundary=")[1]
    parts = body.split(b"--" + boundary.encode())
    assert headers["Content-type"].startswith("multipart/form-data; boundary=")
    assert parts[1] == b'\r\nContent-Disposition: form-data; name="model_id"\r\n\r\nscribe_v2\r\n'
    assert (
        parts[2] == b'\r\nContent-Disposition: form-data; name="tag_audio_events"\r\n\r\nfalse\r\n'
    )
    assert parts[3].startswith(b'\r\nContent-Disposition: form-data; name="file"; filename="voice"')
    assert parts[3].endswith(b"\r\n\r\nOGG-BYTES\r\n") and parts[4] == b"--\r\n"

    http.answers["/eleven"] = {"text": "Привет", "audio_duration_secs": 4.25, "words": words}
    assert elevenlabs.to_text(b"x", "k", timeout=5) == ("Привет", 4.25)  # длина из поля ответа
    for odd in (5, "нет", [None, "x", {"end": "1.5"}, {"end": None}]):
        http.answers["/eleven"] = {"text": None, "words": odd}  # чужой вид поля не роняет запрос
        assert elevenlabs.to_text(b"x", "k", timeout=5) == ("", 0.0)
    cases = (
        (401, "auth"),
        (402, "auth"),
        (403, "auth"),
        (429, "busy"),
        (422, "bad"),
        (400, "bad"),
        (500, "down"),
        (503, "down"),
        (URLError(), "down"),
        (["x"], "down"),
        (b"not json", "down"),
    )
    for answer, kind in cases:
        http.answers["/eleven"] = answer
        with pytest.raises(elevenlabs.Refused) as problem:
            elevenlabs.to_text(b"x", "k", timeout=5)
        assert problem.value.kind == kind, answer


def test_owner_picks_the_voice_provider(client, staff, settings):
    url = "/api/v1/console/voice"
    login(client, staff["m1"])
    assert client.get(url).status_code == 403
    login(client, staff["head"])
    assert post_json(client, url, {"provider": "own"}).status_code == 403
    login(client, staff["boss"])
    start = {"provider": "own", "auto": True, "own_on": False, "key_set": False, "active": ""}
    assert client.get(url).json() == start
    answer = post_json(client, url, {"provider": "elevenlabs"})  # ключа нет: способ не включить
    assert (answer.status_code, answer.json()) == (409, {"error": "voice_key_missing"})
    assert post_json(client, url, {"provider": "google"}).json() == {"error": "bad_provider"}
    assert not AuditLog.objects.filter(action="chat.voice_policy_changed").exists()

    view = eleven_on(settings, client, staff)
    assert view == {**start, "provider": "elevenlabs", "key_set": True, "active": "elevenlabs"}
    log = AuditLog.objects.get(action="chat.voice_policy_changed")
    assert log.data == {"provider": "elevenlabs"} and log.actor_id == staff["boss"].pk
    post_json(client, url, {"provider": "elevenlabs"})  # повтор ничего не меняет
    assert AuditLog.objects.filter(action="chat.voice_policy_changed").count() == 1
    assert post_json(client, url, {"auto": False}).json()["auto"] is False
    post_json(client, url, {"auto": False})  # повтор ничего не меняет
    assert AuditLog.objects.filter(action="chat.voice_policy_changed").count() == 2
    assert AuditLog.objects.filter(action="chat.voice_policy_changed").first().data == {
        "auto": False
    }
    # Ключ удалён: способ остаётся выбранным, но не работает. Своя служба выключена.
    post_json(client, "/api/v1/console/secrets/elevenlabs_key/clear")
    assert client.get(url).json()["active"] == ""
    settings.TRANSCRIBER_URL, settings.TRANSCRIBER_KEY = "http://gateway.test/", "voice-key"
    view = client.get(url).json()
    assert (view["provider"], view["own_on"], view["active"]) == ("elevenlabs", True, "own")
    assert post_json(client, url, {"provider": "own"}).json()["provider"] == "own"


def test_voice_goes_to_elevenlabs_with_a_fallback(client, staff, settings, monkeypatch):
    from apps.channels import transcribe

    eleven_on(settings, client, staff)
    http = FakeHttp({"/eleven": {"text": "Сәлем", "audio_duration_secs": 3.0}})
    monkeypatch.setattr(transcribe.urllib.request, "urlopen", http)
    assert transcribe.is_on() and transcribe.provider() == "elevenlabs"
    assert transcribe.to_text(b"audio") == ("Сәлем", 3.0, "elevenlabs")
    assert http.requests[-1][3]["Xi-api-key"] == "xi-test-key-123"
    assert http.timeout == transcribe.TIMEOUT
    transcribe.to_text(b"audio", patient=True)
    assert http.timeout == transcribe.PATIENT_TIMEOUT

    # Своя служба выключена: отказ ElevenLabs идёт наверх как есть.
    for answer, kind in ((401, "auth"), (500, "down"), (429, "busy"), (422, "bad")):
        http.answers["/eleven"] = answer
        with pytest.raises(transcribe.TranscribeError) as problem:
            transcribe.to_text(b"audio")
        assert problem.value.kind == kind

    # Своя служба включена: она берёт звук, когда ElevenLabs не отвечает или ключ отклонён.
    settings.TRANSCRIBER_URL, settings.TRANSCRIBER_KEY = "http://gateway.test/", "voice-key"
    http.answers["/transcribe"] = {"text": "Привет", "seconds": 2.5}
    for answer in (401, 500, 429):
        http.answers["/eleven"] = answer
        http.requests.clear()
        assert transcribe.to_text(b"audio") == ("Привет", 2.5, "own")
        assert [row[1] for row in http.requests] == ["/eleven", "/transcribe"]
    http.answers["/eleven"] = 422  # звук не разобран: своя служба его тоже не разберёт
    with pytest.raises(transcribe.TranscribeError) as problem:
        transcribe.to_text(b"audio")
    assert problem.value.kind == "bad"

    # Способ «своя служба»: звук не уходит в ElevenLabs, хотя ключ задан.
    login(client, staff["boss"])
    post_json(client, "/api/v1/console/voice", {"provider": "own"})
    http.requests.clear()
    assert transcribe.to_text(b"audio") == ("Привет", 2.5, "own")
    assert [row[1] for row in http.requests] == ["/transcribe"]


def test_elevenlabs_transcript_reaches_the_dialog(client, staff, gw, settings, monkeypatch):
    from apps.channels import transcribe

    channel = make_channel(staff, owner="m1")
    gw.media = (b"voice-bytes", "audio/ogg", "")
    eleven_on(settings, client, staff)
    http = FakeHttp({"/eleven": {"text": "Сәлеметсіз бе", "audio_duration_secs": 5.5}})
    monkeypatch.setattr(transcribe.urllib.request, "urlopen", http)
    first = voice_in(client, channel, "IN-1")
    assert jobs.work_once() is True  # голосовое ушло в очередь и расшифровано само
    assert Message.objects.get(pk=first.pk).transcript == "Сәлеметсіз бе"
    log = AuditLog.objects.get(action="chat.voice_transcribed")
    assert log.data == {"message": first.pk, "seconds": 5.5, "auto": True, "provider": "elevenlabs"}

    # «Расшифровка сразу» выключена: голосовое ждёт кнопку.
    login(client, staff["boss"])
    post_json(client, "/api/v1/console/voice", {"auto": False})
    second = voice_in(client, channel, "IN-2")
    assert not Job.objects.filter(key=f"transcribe:{second.pk}").exists()
    login(client, staff["m1"])
    jobs.beat()
    assert post_json(client, f"{CHAT}/messages/{second.pk}/transcribe").status_code == 200
    assert jobs.work_once() is True  # кнопка ставит задание (T30)
    assert Message.objects.get(pk=second.pk).transcript == "Сәлеметсіз бе"

    # Ключ отклонён, своей службы нет: причина видна в сообщении понятным кодом.
    Message.objects.filter(pk=second.pk).update(transcript="")
    http.answers["/eleven"] = 401
    assert post_json(client, f"{CHAT}/messages/{second.pk}/transcribe").status_code == 200
    jobs.work_once()
    assert Message.objects.get(pk=second.pk).transcript_error == "voice_key_rejected"
    login(client, staff["boss"])
    post_json(client, "/api/v1/console/voice", {"auto": True})
    third = voice_in(client, channel, "IN-3")
    jobs.work_once()
    job = Job.objects.get(key=f"transcribe:{third.pk}")
    assert (job.state, job.error) == (Job.State.FAILED, "voice_key_rejected")


def test_voice_time_limits_fit_each_other():
    """Служба ждёт и работает меньше, чем ждёт сервер CRM. Сервер ждёт меньше, чем gunicorn."""
    from apps.channels import transcribe

    root = Path(__file__).resolve().parents[2]
    dockerfile = (root / "backend/Dockerfile").read_text(encoding="utf-8")
    gunicorn = re.search(r"--timeout (\d+)", dockerfile)
    source = (root / "transcriber/server.py").read_text(encoding="utf-8")
    wait = re.search(r"^MAX_WAIT = (\d+)", source, re.M)
    work = re.search(r"^MAX_WORK = (\d+)", source, re.M)
    assert int(wait[1]) + int(work[1]) < transcribe.TIMEOUT < int(gunicorn[1])
    # Запрос службы заданий: его граница короче срока, после которого задание «зависло».
    wait = re.search(r"^PATIENT_WAIT = (\d+)", source, re.M)
    work = re.search(r"^PATIENT_WORK = (\d+)", source, re.M)
    stale = jobs.STALE.total_seconds()
    assert int(wait[1]) + int(work[1]) < transcribe.PATIENT_TIMEOUT < stale


def test_feed_pages_search_and_read_mark(client, staff, gw):
    channel = make_channel(staff, owner="m1")
    for index in range(service.PAGE + 2):
        hook(client, upsert(channel.code, f"IN-{index}", stamp=1764500000 + index,
                            message={"conversation": f"Сообщение {index}"}))  # fmt: skip
    late = upsert(channel.code, "IN-x", "77015556677@s.whatsapp.net", name="Серик")
    late["data"]["messageTimestamp"] = 1764509999
    hook(client, late)
    dialog = Dialog.objects.get(chat_id=JID)
    login(client, staff["m1"])
    page = client.get(f"{CHAT}/dialogs/{dialog.pk}/messages").json()
    texts = [item["text"] for item in page["items"]]
    assert len(texts) == service.PAGE and texts[0] == "Сообщение 2" and texts[-1] == "Сообщение 51"
    older = client.get(
        f"{CHAT}/dialogs/{dialog.pk}/messages", {"before": page["items"][0]["id"]}
    ).json()
    assert [item["text"] for item in older["items"]] == ["Сообщение 0", "Сообщение 1"]

    def found(query):
        rows = client.get(f"{CHAT}/dialogs", {"q": query}).json()["items"]
        return [row["title"] for row in rows]

    assert found("сери") == ["Серик"] and found("555 66") == ["Серик"] and found("нет") == []
    assert found("５５５ ６６") == ["Серик"]  # цифры полной ширины ищут как 0–9
    # Номер в базе — «+7701…», а человек пишет «8 701…», со скобками и по частям (T62, круг 52).
    for query in ("8 701 555 66 77", "+7 (701) 555-66-77", "87015556677", "8701555", "701 5556677"):
        assert found(query) == ["Серик"], query
    assert found("8 555 66") == [] and found("301 555 66 77") == []
    assert found("") == ["Серик", "Айгуль"]  # новые диалоги сверху
    # «Это Айна, директор»: так человека зовёт карточка, и строка диалога это показывает (круг 100).
    cafe = Client.objects.create(name="Кафе", name_key="кафе")
    Contact.objects.create(client=cafe, phone="+77015556677", name="Айна, директор")
    assert found("айна") == []  # диалог ещё без карточки: этой подписи в нём нет
    Dialog.objects.filter(chat_id="77015556677@s.whatsapp.net").update(client=cafe)
    Contact.objects.create(client=cafe, phone="+77015556688", name="Марат, склад")
    assert found("директор айна") == ["Серик"]
    assert found("марат") == []  # это другой телефон карточки, диалога с ним нет
    assert post_json(client, f"{CHAT}/dialogs/{dialog.pk}/read").json()["unread"] == 0
    assert Dialog.objects.get(pk=dialog.pk).unread == 0


# --- Перевод событий шлюза и запросы к шлюзу -------------------------------------------


def test_parse_reads_the_gateway_shapes():
    wrapped = {"ephemeralMessage": {"message": {"extendedTextMessage": {"text": "Цена?"}}}}
    body = upsert("wa1", "A1", "55555@lid", message=wrapped)
    body["data"]["key"]["remoteJidAlt"] = "77011112233:12@s.whatsapp.net"
    body["data"]["message"]["messageContextInfo"] = {"x": 1}
    code, events = gateway.parse(body)
    assert code == "wa1" and len(events) == 1
    event = events[0]
    assert (event["kind"], event["text"], event["phone"]) == ("text", "Цена?", "+77011112233")
    assert event["chat_id"] == "55555@lid" and event["name"] == "Айгуль" and not event["from_me"]

    rows = [{"key": {"id": "A1"}, "status": "PLAYED"}, {"status": "READ"}, "x"]
    many = {"event": "MESSAGES_UPDATE", "instance": "wa1", "data": rows}
    assert gateway.parse(many)[1] == [{"type": "ack", "remote_id": "A1", "status": "read"}]
    unknown = upsert("wa1", "A2", message={"futureMessage": {"name": "Новый вид"}})
    assert gateway.parse(unknown)[1][0]["kind"] == "other"
    mine = gateway.parse(upsert("wa1", "A3", from_me=True, name="Тимур"))[1][0]
    assert mine["from_me"] and mine["name"] == ""
    assert gateway.parse({"event": "qrcode.updated", "instance": "wa1", "data": {}}) == ("wa1", [])
    assert gateway.parse({}) == ("", [])
    assert gateway.parse(upsert("wa1", "", message=None))[1] == []
    assert not gateway.hook_key_is_good("") and gateway.hook_key_is_good(KEY)


class FakeHttp:
    """Подмена urlopen: помнит запросы и отдаёт ответы по пути."""

    def __init__(self, answers):
        self.answers, self.requests = answers, []

    def __call__(self, request, timeout=None):
        self.timeout = timeout
        path = request.full_url.replace("http://gateway.test", "")
        try:
            body = json.loads(request.data) if request.data else None
        except ValueError:
            body = request.data  # файл звука, а не JSON
        self.requests.append((request.get_method(), path, body, dict(request.header_items())))
        answer = self.answers.get(path, {})
        if isinstance(answer, int):
            raise urllib.error.HTTPError(request.full_url, answer, "error", {}, io.BytesIO(b""))
        if isinstance(answer, tuple):  # (статус, тело): ошибка HTTP с телом JSON
            body = io.BytesIO(json.dumps(answer[1]).encode())
            raise urllib.error.HTTPError(request.full_url, answer[0], "error", {}, body)
        if isinstance(answer, Exception):
            raise answer
        raw = answer if isinstance(answer, bytes) else json.dumps(answer).encode()
        return io.BytesIO(raw)


def test_gateway_requests(monkeypatch, settings):
    http = FakeHttp(
        {
            "/instance/create": 403,
            "/instance/connectionState/wa1": {
                "instance": {"instanceName": "wa1", "state": "connecting"}
            },
            "/instance/connectionState/wa2": 404,
            "/instance/connectionState/wa3": {"instance": {"state": "odd"}},
            "/instance/connect/wa1": {"pairingCode": None, "code": "2@abc", "count": 1},
            "/instance/connect/wa2": {"instance": {"state": "open"}},
            "/instance/fetchInstances?instanceName=wa1": [
                {"ownerJid": "77010000001@s.whatsapp.net"}
            ],
            "/instance/fetchInstances?instanceName=wa2": [],
            "/message/sendText/wa1": {"key": {"remoteJid": JID, "fromMe": True, "id": "OUT-7"}},
            "/message/sendText/wa2": {"status": "PENDING"},
            "/message/sendMedia/wa1": {"key": {"remoteJid": JID, "fromMe": True, "id": "OUT-8"}},
            "/message/sendMedia/wa2": {},
            "/message/sendWhatsAppAudio/wa1": {"key": {"id": "OUT-9"}, "status": "PENDING"},
            "/chat/getBase64FromMediaMessage/wa1": {
                "mimetype": "image/jpeg",
                "fileName": "a.jpg",
                "base64": base64.b64encode(b"picture").decode(),
            },
            "/chat/getBase64FromMediaMessage/wa2": {"base64": "not base64!"},
            "/chat/getBase64FromMediaMessage/wa3": {"base64": ""},
            "/instance/logout/wa1": URLError(),
            "/webhook/set/wa3": b"<html>",
        }
    )
    monkeypatch.setattr(gateway.urllib.request, "urlopen", http)

    assert gateway.start("wa1") == "qr"  # номер уже есть в шлюзе: ответ 403 не ошибка
    create, again, hook_set, begin, _state = http.requests
    assert begin[:2] == ("GET", "/instance/connect/wa1")
    assert create[:2] == ("POST", "/instance/create")
    assert create[2]["instanceName"] == "wa1" and create[2]["groupsIgnore"] is True
    # Вся история чатов: WhatsApp отдаёт её при входе. Старый номер получает настройку заново.
    assert create[2]["syncFullHistory"] is True
    assert again[:3] == ("POST", "/settings/set/wa1", gateway.SETTINGS)
    assert create[3]["Apikey"] == "api-key-for-tests"
    assert hook_set[:2] == ("POST", "/webhook/set/wa1")
    config = hook_set[2]["webhook"]
    assert config["url"] == settings.GATEWAY_HOOK_URL and config["base64"] is False
    assert config["headers"]["Authorization"] == f"Bearer {KEY}"
    assert config["events"] == gateway.HOOK_EVENTS and config["enabled"] is True
    # Вебхук система задаёт и отдельно, по расписанию: запрос короткий, шлюз она долго не ждёт.
    gateway.set_hook("wa2")
    assert http.requests[-1][:3] == ("POST", "/webhook/set/wa2", gateway.hook_config())
    assert http.timeout == gateway.READ_TIMEOUT and len(http.requests) == 6
    with pytest.raises(gateway.GatewayError):
        gateway.set_hook("wa3")

    assert gateway.state("wa2") == "new" and gateway.state("wa3") == "failed"
    assert gateway.qr_text("wa1") == "2@abc"
    with pytest.raises(gateway.GatewayError) as problem:
        gateway.qr_text("wa2")
    assert problem.value.status == 409
    assert gateway.me("wa1") == "+77010000001" and gateway.me("wa2") == ""
    assert gateway.send_text("wa1", JID, "Привет") == "OUT-7"
    assert http.requests[-1][2] == {"number": JID, "text": "Привет"}
    sent = gateway.send_media("wa1", JID, kind="file", mime="application/pdf", name="a.pdf",
                              data=b"pdf", caption="Прайс")  # fmt: skip
    assert sent == "OUT-8" and http.requests[-1][2] == {
        "number": JID,
        "mediatype": "document",
        "mimetype": "application/pdf",
        "media": base64.b64encode(b"pdf").decode(),
        "fileName": "a.pdf",
        "caption": "Прайс",
    }
    gateway.send_media("wa1", JID, kind="image", mime="image/png", name="a.png", data=b"x")
    assert http.requests[-1][2]["mediatype"] == "image"
    # Голосовое: шлюз переводит запись в ogg/opus и показывает «записывает аудио…».
    assert gateway.send_voice("wa1", JID, b"rec", recording_ms=3000) == "OUT-9"
    assert http.requests[-1][:3] == ("POST", "/message/sendWhatsAppAudio/wa1", {
        "number": JID, "audio": base64.b64encode(b"rec").decode(), "encoding": True, "delay": 3000,
    })  # fmt: skip
    assert http.timeout == gateway.TIMEOUT + 3 + gateway.CONVERT_TIMEOUT
    gateway.send_voice("wa1", JID, b"rec")
    assert "delay" not in http.requests[-1][2] and http.timeout == 60
    with pytest.raises(gateway.GatewayError):
        gateway.send_media("wa2", JID, kind="file", mime="x", name="a", data=b"x")
    assert gateway.download("wa1", {"key": {"id": "A"}}, voice=True) == (
        b"picture", "image/jpeg", "a.jpg",
    )  # fmt: skip
    assert http.requests[-1][2] == {"message": {"key": {"id": "A"}}, "convertToMp4": True}
    for call in (
        lambda: gateway.send_text("wa2", JID, "x"),
        lambda: gateway.download("wa2", {}),
        lambda: gateway.download("wa3", {}),
        lambda: gateway.logout("wa1"),
        lambda: gateway.start("wa3"),
    ):
        with pytest.raises(gateway.GatewayError):
            call()

    http.answers["/instance/create"] = 500
    with pytest.raises(gateway.GatewayError) as problem:
        gateway.start("wa1")
    assert problem.value.status == 500
    monkeypatch.setattr(gateway, "MAX_MEDIA_BYTES", 3)
    with pytest.raises(gateway.GatewayError):
        gateway.download("wa1", {})
    settings.GATEWAY_KEY = ""
    before = len(http.requests)
    with pytest.raises(gateway.GatewayError):
        gateway.state("wa1")
    assert len(http.requests) == before


def test_gateway_says_if_a_message_could_go(monkeypatch, settings):
    """Шлюз не подтвердил отправку. unsure: запрос мог дойти — повтор дал бы 2 сообщения."""
    import socket

    settings.GATEWAY_URL, settings.GATEWAY_KEY = "http://gateway.test", "api-key-for-tests"
    http = FakeHttp({})
    monkeypatch.setattr(gateway.urllib.request, "urlopen", http)
    path = "/message/sendText/wa1"
    cases = (
        (400, False),  # шлюз отклонил запрос: у номера нет WhatsApp
        (401, False),
        (403, False),
        (404, False),
        (422, False),
        (500, True),  # шлюз упал после приёма запроса
        (502, True),
        (urllib.error.URLError(ConnectionRefusedError()), False),  # шлюз не работает
        (urllib.error.URLError(socket.gaierror()), False),  # контейнера шлюза нет
        (urllib.error.URLError(TimeoutError()), True),
        (urllib.error.URLError("no route"), True),
        (TimeoutError(), True),  # шлюз принял запрос и не ответил
        (ConnectionResetError(), True),
        ({"key": {}}, True),  # ответ без номера сообщения
        ({}, True),
    )
    for answer, unsure in cases:
        http.answers[path] = answer
        with pytest.raises(gateway.GatewayError) as problem:
            gateway.send_text("wa1", JID, "Привет")
        assert problem.value.unsure is unsure, answer

    # «печатает…»: шлюз держит запрос всё время набора. Граница ожидания растёт на это время.
    http.answers[path] = {"key": {"id": "OUT-1"}}
    assert gateway.send_text("wa1", JID, "Привет", typing_ms=2200) == "OUT-1"
    assert http.requests[-1][2] == {"number": JID, "text": "Привет", "delay": 2200}
    assert http.timeout == gateway.TIMEOUT + 2.2
    gateway.send_text("wa1", JID, "Привет")
    assert http.requests[-1][2] == {"number": JID, "text": "Привет"}  # без набора поля delay нет
    assert http.timeout == gateway.TIMEOUT
    http.answers["/message/sendMedia/wa1"] = {"key": {"id": "OUT-2"}}
    gateway.send_media("wa1", JID, kind="image", mime="image/png", name="a.png", data=b"x",
                       caption="Фото", typing_ms=800)  # fmt: skip
    assert http.requests[-1][2]["delay"] == 800 and http.timeout == gateway.TIMEOUT + 0.8
    # Отметка «прочитано»: сообщения собеседника, короткая граница ожидания.
    http.answers["/chat/markMessageAsRead/wa1"] = {"message": "Read messages", "read": "success"}
    gateway.mark_read("wa1", JID, ["IN-2", "IN-1"])
    assert http.requests[-1][1:3] == (
        "/chat/markMessageAsRead/wa1",
        {"readMessages": [{"remoteJid": JID, "fromMe": False, "id": "IN-2"},
                          {"remoteJid": JID, "fromMe": False, "id": "IN-1"}]},
    )  # fmt: skip
    assert http.timeout == gateway.READ_TIMEOUT == 10

    # Ошибка 463: WhatsApp запретил номеру новые чаты. Сообщение не ушло.
    reachout = (
        (500, {"status": 500, "response": {"message": "Error in ack: 463"}}, True),
        (400, {"status": 400, "response": {"message": ["463"]}}, True),
        # Число 463 внутри номера клиента ошибкой не считается.
        (500, {"status": 500, "response": {"message": [{"number": "77014632233"}]}}, False),
        (500, {"status": 500, "error": "Internal Server Error"}, False),
    )
    for status, body, found in reachout:
        http.answers[path] = (status, body)
        with pytest.raises(gateway.GatewayError) as problem:
            gateway.send_text("wa1", JID, "Привет")
        assert (problem.value.reachout, problem.value.unsure) == (
            found,
            status == 500 and not found,
        )

    # Шлюз закрыл номер и сам его не подключает: причина идёт в событие.
    def closed(data):
        code, events = gateway.parse(
            {"event": "connection.update", "instance": "wa1", "data": data}
        )
        return [(row["state"], row["closed"]) for row in events]

    assert closed({"state": "close", "statusReason": 401}) == [("stopped", "device_removed")]
    for reason in (402, 403, 406):
        assert closed({"state": "close", "statusReason": reason}) == [("stopped", "blocked")]
    assert closed({"state": "close", "statusReason": 428}) == [("stopped", "")]
    assert closed({"state": "close"}) == [("stopped", "")]
    assert closed({"state": "open", "statusReason": 401}) == [("working", "")]


def URLError():
    return urllib.error.URLError("no route")


# --- Сообщения первым ----------------------------------------------------------------


class Clock:
    """Часы теста: время стоит и идёт только по команде."""

    def __init__(self, monkeypatch):
        # Среда, 2 декабря 2026 года, 12:00 по времени сервера: день и час отправки.
        self.set(2, 12)
        monkeypatch.setattr(timezone, "now", lambda: self.now)

    def set(self, day, hour, minute=0):
        # Настоящие часы сервера отдают время UTC: часы теста — тоже.
        self.now = moment(day, hour, minute).astimezone(UTC)

    def step(self, **delta):
        self.now += timedelta(**delta)


def moment(day, hour, minute=0):
    """Время сервера в декабре 2026 года."""
    return timezone.make_aware(datetime(2026, 12, day, hour, minute))


@pytest.fixture
def clock(monkeypatch):
    return Clock(monkeypatch)


TEXT_A = "Данияр, добрый день! Мука высшего сорта снова на складе. Привезти в пятницу?"
TEXT_B = "Айгуль, здравствуйте! Сахар подешевел. Нужен расчёт на декабрь?"
TEXT_C = "Руслан, добрый день! Пришли дрожжи, которые вы ждали. Отложить 5 коробок?"


def sending_number(client, staff, clock, **rules):
    """Номер в режиме отправки."""
    channel = make_channel(staff, owner="m1")
    fields = {"linked_at": clock.now - timedelta(days=30), **rules}
    Channel.objects.filter(pk=channel.pk).update(mode="send", state="working", **fields)
    login(client, staff["m1"])
    return channel


def old_dialog(client, clock, channel, number):
    """Диалог, где клиент писал 60 дней назад и получил ответ. Теперь клиент молчит."""
    jid = f"7701555{number:04d}@s.whatsapp.net"
    stamp = int((clock.now - timedelta(days=60)).timestamp())
    hook(client, upsert(channel.code, f"OLD-IN-{number}", jid, stamp=stamp))
    hook(client, upsert(channel.code, f"OLD-OUT-{number}", jid, from_me=True, stamp=stamp + 60))
    return Dialog.objects.get(channel=channel, chat_id=jid)


def write(client, dialog, text):
    return post_json(client, f"{CHAT}/dialogs/{dialog.pk}/send", {"text": text})


def compose(client, dialog):
    return client.get(f"{CHAT}/dialogs/{dialog.pk}/messages").json()["compose"]


def refused(client, dialog, code, text=TEXT_A):
    answer = write(client, dialog, text)
    assert (answer.status_code, answer.json()) == (409, {"error": code})


def test_company_answers_or_writes_first(client, staff, gw, clock):
    channel = sending_number(client, staff, clock)
    hook(client, upsert(channel.code, "IN-1", stamp=int(clock.now.timestamp())))
    dialog = Dialog.objects.get()

    def opener():
        login(client, staff["m1"])  # сессия живёт 12 часов: часы теста идут быстрее
        return compose(client, dialog)["opener"]

    def sent_as_opener(text):
        return Message.objects.get(pk=write(client, dialog, text).json()["id"]).opener

    clock.step(days=5)
    assert opener() is False  # клиент ждёт ответа: хоть 5 дней
    # Отправка с ошибкой ответом не считается: клиент всё ещё ждёт.
    failed = write(client, dialog, "Не ушло").json()
    Message.objects.filter(pk=failed["id"]).update(status="failed")
    clock.step(days=2)
    assert opener() is False and sent_as_opener("Добрый день") is False
    # 24 часа после первого ответа сотрудник пишет ещё: это тот же ответ.
    clock.step(hours=23, minutes=59)
    assert opener() is False and sent_as_opener("Прайс отправил") is False
    clock.step(minutes=1)
    assert opener() is True  # счёт идёт от первого ответа, а не от последнего
    # Клиент написал снова: компания снова отвечает.
    hook(client, upsert(channel.code, "IN-2", stamp=int(clock.now.timestamp())))
    assert opener() is False

    # Сотрудник написал с телефона новому собеседнику: компания пишет первой.
    stamp = int(clock.now.timestamp())
    hook(
        client,
        upsert(channel.code, "PH-1", "77012223344@s.whatsapp.net", from_me=True, stamp=stamp),
    )
    row = Message.objects.get(remote_id="PH-1")
    assert (row.opener, row.due_at) == (True, row.sent_at)
    # Ответ с телефона первым не считается. Второе сообщение без ответа клиента не запрещено.
    hook(client, upsert(channel.code, "PH-2", from_me=True, stamp=stamp))
    assert Message.objects.get(remote_id="PH-2").opener is False
    assert compose(client, row.dialog) == {"opener": True, "blocked": ""}


def test_correspondence_has_no_limits(client, staff, gw, clock):
    """В переписке лимитов нет (D-062): ни лимита в день, ни прогрева, ни «30 дней», ни часов."""
    # Номер подключили сегодня, сейчас вечер субботы: правила прошлой версии запретили бы всё.
    channel = sending_number(client, staff, clock, linked_at=clock.now, mailing_new_limit=1)
    clock.step(days=4, hours=12)  # суббота, 21:00
    login(client, staff["m1"])
    dialogs = [old_dialog(client, clock, channel, number) for number in range(1, 26)]
    for dialog in dialogs:
        answer = write(client, dialog, TEXT_A)  # 1 текст 25 клиентам, лимит рассылки 1
        assert answer.status_code == 200, answer.json()
        assert compose(client, dialog) == {"opener": True, "blocked": ""}  # первым, но без запрета
    # Второе сообщение без ответа клиента — сразу, без «30 дней».
    again = write(client, dialogs[0], "Добрый вечер! Напомню про муку.")
    assert again.status_code == 200
    sent = Message.objects.filter(origin="system")
    assert sent.count() == 26 and sent.filter(opener=True).count() == 26
    # Сообщение встаёт в очередь номера сразу: отдельного ожидания нет, только темп очереди.
    assert set(Job.objects.values_list("kind", flat=True)) == {"channels.send"}
    assert Job.objects.count() == 26 and "channels.hold" not in jobs.HANDLERS
    assert "channels.reply_share" not in jobs.HANDLERS
    work = 0
    while jobs.work_once(clock.now):
        work += 1
        clock.step(seconds=channel.gap_seconds + 30)
    assert len(gw.sent) == 26
    # Карточка номера без счётчиков «первым» и прогрева: только настройки рассылки.
    item = client.get(f"{CHAT}/channels").json()["items"][0]
    assert {"openers_today", "warm_until", "reply_share", "opener_limit"}.isdisjoint(item)


def test_head_sets_the_mailing_limits(client, staff, gw):
    channel = make_channel(staff, owner="m1")
    url = f"{CHAT}/channels/{channel.pk}"
    login(client, staff["head"])
    item = client.get(f"{CHAT}/channels").json()["items"][0]
    rules = ("mailing_new_limit", "mailing_known_limit", "mailing_pause_from", "mailing_pause_to",
             "hours_from", "hours_to", "send_days")  # fmt: skip
    assert [item[name] for name in rules] == [20, 50, 2, 5, "10:00", "18:00", "12345"]

    body = {"mailing_new_limit": 12, "mailing_known_limit": 120, "mailing_pause_from": 3,
            "mailing_pause_to": 8, "hours_from": "09:30", "hours_to": "17:30",
            "send_days": "6131"}  # fmt: skip
    saved = post_json(client, url, body).json()
    assert [saved[name] for name in rules] == [12, 120, 3, 8, "09:30", "17:30", "136"]
    log = AuditLog.objects.get(action="chat.channel_changed")
    assert log.data == {"mailing_new_limit": 12, "mailing_known_limit": 120,
                        "mailing_pause": [3, 8], "hours": ["09:30", "17:30"],
                        "send_days": "136"}  # fmt: skip
    assert post_json(client, url, body).status_code == 200  # правок нет: записи в журнале нет
    assert AuditLog.objects.filter(action="chat.channel_changed").count() == 1

    def bad(change, code, status=422):
        answer = post_json(client, url, change)
        assert (answer.status_code, answer.json()) == (status, {"error": code}), change

    bad({"mailing_new_limit": 0}, "bad_mailing_limit")
    bad({"mailing_new_limit": 31}, "bad_mailing_limit")
    bad({"mailing_new_limit": 21}, "forbidden", 403)  # выше 20 ставит владелец платформы
    assert post_json(client, url, {"mailing_new_limit": 20}).json()["mailing_new_limit"] == 20
    bad({"mailing_known_limit": 0}, "bad_known_limit")
    bad({"mailing_known_limit": 501}, "bad_known_limit")
    assert post_json(client, url, {"mailing_known_limit": 500}).json()["mailing_known_limit"] == 500
    bad({"mailing_pause_from": 0}, "bad_interval")
    bad({"mailing_pause_from": 9}, "bad_interval")  # «от» больше «до»
    bad({"mailing_pause_to": 61}, "bad_interval")
    assert (
        post_json(client, url, {"mailing_pause_from": 1, "mailing_pause_to": 60}).status_code == 200
    )
    bad({"hours_from": "17:30"}, "bad_hours")  # начало равно концу
    bad({"hours_from": "18:00", "hours_to": "10:00"}, "bad_hours")
    bad({"hours_from": "09:29"}, "bad_hours")  # дольше 8 часов
    bad({"hours_to": "25:00"}, "bad_hours")
    bad({"hours_from": "утро"}, "bad_hours")
    bad({"hours_from": "10:00+05"}, "bad_hours")  # время без пояса: часы идут по времени сервера
    assert post_json(client, url, {"hours_to": "17:00"}).json()["hours_to"] == "17:00"
    bad({"send_days": ""}, "bad_days")
    bad({"send_days": "128"}, "bad_days")
    bad({"send_days": "пн"}, "bad_days")
    channel.refresh_from_db()
    assert (channel.mailing_new_limit, channel.send_days, channel.hours_from.hour) == (20, "136", 9)

    login(client, staff["boss"])
    assert post_json(client, url, {"mailing_new_limit": 30}).json()["mailing_new_limit"] == 30
    login(client, staff["head"])
    # Руководитель не трогает лимит выше 20, пока шлёт его без правки.
    body = {"mailing_new_limit": 30, "title": "Номер склада"}
    assert post_json(client, url, body).status_code == 200
    bad({"mailing_new_limit": 25}, "forbidden", 403)


def test_client_says_stop(client, staff, gw, clock):
    channel = sending_number(client, staff, clock)
    a, b, c = (old_dialog(client, clock, channel, number) for number in (1, 2, 3))
    other = make_channel(staff, owner="m2", title="Второй номер")
    Channel.objects.filter(pk=other.pk).update(
        mode="send", state="working", linked_at=clock.now - timedelta(days=30)
    )
    same_person = old_dialog(client, clock, other, 1)  # тот же телефон на другом номере

    def said(dialog, remote_id, text, *, from_me=False):
        body = upsert(dialog.channel.code, remote_id, dialog.chat_id, from_me=from_me,
                      message={"conversation": text}, stamp=int(clock.now.timestamp()))  # fmt: skip
        hook(client, body)
        return Stop.objects.filter(contact=dialog.phone).exists()

    # Слово в составе фразы и слово сотрудника с телефона отказом не считаются.
    assert said(a, "IN-A1", "Стоп, а какая цена на муку?") is False
    assert said(a, "PH-A1", "Стоп", from_me=True) is False
    assert not AuditLog.objects.filter(action="chat.client_stopped").exists()
    # Всё сообщение — слово «стоп»: регистр, пробелы и знаки не важны.
    assert said(a, "IN-A2", "  СТОП!!! ") is True
    stop = Stop.objects.get()
    assert (stop.contact, stop.dialog, stop.by) == (a.phone, a, None)
    log = AuditLog.objects.get(action="chat.client_stopped")
    assert (log.data, log.actor) == ({"by": "client"}, None)
    assert said(a, "IN-A3", "стоп") is True  # повтор: записи и строки журнала нет
    assert Stop.objects.count() == 1
    assert AuditLog.objects.filter(action="chat.client_stopped").count() == 1
    assert said(old_dialog(client, clock, channel, 4), "IN-D1", "Stop.") is True  # и по-английски

    # Клиент написал сам: ответ ему идёт как обычно.
    feed = client.get(f"{CHAT}/dialogs/{a.pk}/messages").json()
    # Клиент ждёт ответа: запрета в поле ввода нет, отметка «стоп» видна.
    assert (feed["stopped"], feed["compose"]) == (True, {"opener": False, "blocked": ""})
    clock.step(minutes=1)
    assert write(client, a, "Хорошо, больше не пишем.").status_code == 200
    assert jobs.work_once() is True
    # Первой компания ему больше не пишет: ни с этого номера, ни с другого.
    clock.step(days=2)  # пятница
    login(client, staff["m1"])
    assert compose(client, a)["blocked"] == "client_stopped"
    refused(client, a, "client_stopped")
    login(client, staff["m2"])
    assert compose(client, same_person)["blocked"] == "client_stopped"
    refused(client, same_person, "client_stopped")

    # Клиент написал «стоп», пока сообщение первым ждало в очереди номера: оно не уходит.
    login(client, staff["m1"])
    assert write(client, b, TEXT_B).status_code == 200
    held = write(client, c, TEXT_C).json()  # ждёт интервал очереди после сообщения для b
    assert said(c, "IN-C1", "Стоп") is True
    assert jobs.work_once() is True and jobs.work_once() is False  # сообщение для b ушло
    clock.step(minutes=2)
    assert jobs.work_once() is True  # очередь дошла до c: отказ
    row = Message.objects.get(pk=held["id"])
    assert (row.status, row.fail_code) == ("failed", "client_stopped")
    assert [sent[2] for sent in gw.sent] == ["Хорошо, больше не пишем.", TEXT_B]


def test_employee_marks_and_head_lifts_the_stop(client, staff, gw, clock):
    channel = sending_number(client, staff, clock)
    a = old_dialog(client, clock, channel, 1)
    hook(client, upsert(channel.code, "LID-1", "123456789@lid", stamp=int(clock.now.timestamp())))
    no_phone = Dialog.objects.get(chat_id="123456789@lid")
    url = f"{CHAT}/dialogs/{a.pk}/stop"

    login(client, staff["m2"])
    assert post_json(client, url, {"stopped": True}).status_code == 404  # чужой номер
    login(client, staff["m1"])
    # Клиент попросил по телефону: сотрудник ставит отметку.
    assert post_json(client, url, {"stopped": True}).json() == {"done": True}
    stop = Stop.objects.get()
    assert (stop.contact, stop.dialog, stop.by) == (a.phone, a, staff["m1"])
    log = AuditLog.objects.get(action="chat.client_stopped")
    assert (log.data, log.actor) == ({"by": "employee"}, staff["m1"])
    assert post_json(client, url, {"stopped": True}).json() == {"done": True}  # повтор: без записи
    assert AuditLog.objects.filter(action="chat.client_stopped").count() == 1
    feed = client.get(f"{CHAT}/dialogs/{a.pk}/messages").json()
    assert (feed["stopped"], feed["compose"]["blocked"]) == (True, "client_stopped")
    # У диалога без телефона запись идёт по имени собеседника в канале.
    assert (
        post_json(client, f"{CHAT}/dialogs/{no_phone.pk}/stop", {"stopped": True}).status_code
        == 200
    )
    assert Stop.objects.filter(contact="123456789@lid").exists()

    # Отметку снимает руководитель.
    answer = post_json(client, url, {"stopped": False})
    assert (answer.status_code, answer.json()) == (403, {"error": "forbidden"})
    assert Stop.objects.count() == 2
    login(client, staff["head"])
    assert post_json(client, url, {"stopped": False}).json() == {"done": True}
    assert list(Stop.objects.values_list("contact", flat=True)) == ["123456789@lid"]
    log = AuditLog.objects.get(action="chat.stop_lifted")
    assert log.actor == staff["head"] and log.object_id == str(a.pk)
    assert post_json(client, url, {"stopped": False}).json() == {"done": True}
    assert AuditLog.objects.filter(action="chat.stop_lifted").count() == 1
    feed = client.get(f"{CHAT}/dialogs/{a.pk}/messages").json()
    assert (feed["stopped"], feed["compose"]["blocked"]) == (False, "")


def test_system_marks_the_dialog_read_before_it_answers(client, staff, gw, monkeypatch):
    channel, dialog, url = open_dialog(client, staff)
    hook(client, upsert(channel.code, "IN-2", stamp=1764500100))
    hook(client, upsert(channel.code, "PH-1", from_me=True, stamp=1764499000))

    def statuses():
        rows = Message.objects.filter(direction="in").order_by("sent_at")
        return [row.status for row in rows]

    # Шлюз отклонил отметку: сообщение всё равно уходит. Отметка идёт со следующим сообщением.
    gw.fail = {"read"}
    post_json(client, url, {"text": "Добрый день"})
    assert jobs.work_once() is True
    assert (gw.calls, gw.read, statuses()) == (["send"], [], ["received", "received"])
    # Собеседник видит: сообщения прочли, потом пришёл ответ. Отметка — только на его сообщениях.
    gw.fail = set()
    monkeypatch.setattr(service, "SEEN_BATCH", 1)
    post_json(client, url, {"text": "Прайс отправлю"})
    assert jobs.work_once(later()) is True
    assert gw.calls == ["send", "read", "send"]
    assert gw.read == [(channel.code, JID, ["IN-2"])]  # не больше 1 сообщения за раз: новое
    assert statuses() == ["received", "read"]
    monkeypatch.setattr(service, "SEEN_BATCH", 50)
    post_json(client, url, {"text": "Спасибо"})
    assert jobs.work_once(later()) is True
    assert gw.read[-1] == (channel.code, JID, ["IN-1"]) and statuses() == ["read", "read"]
    # Новых сообщений собеседника нет: отметки нет.
    post_json(client, url, {"text": "До связи"})
    assert jobs.work_once(later()) is True
    assert len(gw.read) == 2 and gw.calls[-2:] == ["send", "send"]
    assert Message.objects.get(remote_id="PH-1").status == "sent"


# --- Сигнал риска: пауза номера ---------------------------------------------------


def test_risk_signal_pauses_the_number(client, staff, gw, clock):
    channel = sending_number(client, staff, clock)
    a, b, c = (old_dialog(client, clock, channel, number) for number in (1, 2, 3))
    hook(client, upsert(channel.code, "IN-9", stamp=int(clock.now.timestamp())))
    waiting = Dialog.objects.get(chat_id=JID)  # этот клиент ждёт ответа

    def number():
        row = client.get(f"{CHAT}/channels").json()["items"][0]
        return row["paused"], row["pause_reason"]

    def set_pause(paused, reason=""):
        body = {"paused": paused, "reason": reason} if reason else {"paused": paused}
        return post_json(client, f"{CHAT}/channels/{channel.pk}/pause", body)

    # WhatsApp ответил ошибкой 463: сообщение не ушло, номер встал на паузу.
    first = write(client, a, TEXT_A).json()["id"]
    held = write(client, b, TEXT_B).json()["id"]  # ждёт в очереди номера после первого
    gw.fail = {"send_463"}
    assert jobs.work_once() is True
    row = Message.objects.get(pk=first)
    assert (row.status, row.fail_code) == ("failed", "reachout_limit")
    channel.refresh_from_db()
    assert (channel.paused_at, channel.pause_reason, channel.paused_by) == (
        clock.now, "reachout_limit", None,
    )  # fmt: skip
    log = AuditLog.objects.get(action="chat.channel_paused")
    assert (log.data, log.actor) == ({"reason": "reachout_limit"}, None)
    assert number() == (True, "reachout_limit") and gw.starts == 0  # сессию система не трогает
    # Сообщение первым ждало в очереди, когда номер встал на паузу: оно не уходит.
    clock.step(seconds=60)
    assert jobs.work_once() is True
    row = Message.objects.get(pk=held)
    assert (row.status, row.fail_code) == ("failed", "number_paused")
    # Номер на паузе не пишет первым. Новая ошибка 463 второй записи в журнал не даёт.
    assert compose(client, c)["blocked"] == "number_paused"
    refused(client, c, "number_paused", TEXT_C)
    reply = write(client, waiting, "Здравствуйте")
    assert reply.status_code == 200
    clock.step(seconds=60)
    assert jobs.work_once() is True
    assert Message.objects.get(pk=reply.json()["id"]).fail_code == "reachout_limit"
    assert AuditLog.objects.filter(action="chat.channel_paused").count() == 1
    # Ответ клиенту идёт и на паузе.
    gw.fail = set()
    retried = post_json(client, f"{CHAT}/messages/{reply.json()['id']}/retry")
    assert retried.status_code == 200
    clock.step(seconds=30)
    assert jobs.work_once() is True and gw.sent[-1][2] == "Здравствуйте"
    assert len(gw.sent) == 1

    # Руководитель и владелец платформы видят строку о паузе. Менеджер — нет.
    assert client.get(f"{CHAT}/alerts").status_code == 403
    login(client, staff["head"])
    assert client.get(f"{CHAT}/alerts").json() == {
        "items": [
            {
                "channel_id": channel.pk,
                "title": channel.title,
                "reason": "reachout_limit",
                "paused_at": client.get(f"{CHAT}/alerts").json()["items"][0]["paused_at"],
            }
        ],
        "lost": [],
        "blind": [],
    }
    # Паузу снимает владелец платформы.
    answer = set_pause(False)
    assert (answer.status_code, answer.json()) == (403, {"error": "forbidden"})
    assert number() == (True, "reachout_limit")
    login(client, staff["boss"])
    clock.step(minutes=5)
    lifted = set_pause(False).json()
    assert (lifted["paused"], lifted["pause_reason"]) == (False, "")
    channel.refresh_from_db()
    assert (channel.paused_at, channel.paused_by, channel.resumed_at) == (None, None, clock.now)
    log = AuditLog.objects.get(action="chat.channel_resumed")
    assert (log.data, log.actor) == ({"reason": "reachout_limit"}, staff["boss"])
    assert set_pause(False).status_code == 200  # паузы нет: записи в журнале нет
    assert AuditLog.objects.filter(action="chat.channel_resumed").count() == 1
    assert client.get(f"{CHAT}/alerts").json() == {"items": [], "lost": [], "blind": []}
    login(client, staff["m1"])
    assert compose(client, c)["blocked"] == ""

    # Жалоба клиента: паузу ставит руководитель. Причину системы человек не ставит.
    assert set_pause(True, "complaint").status_code == 403  # менеджер номера не ведёт
    login(client, staff["head"])
    for reason in ("", "low_replies", "reachout_limit", "что-то"):
        answer = set_pause(True, reason)
        assert (answer.status_code, answer.json()) == (422, {"error": "bad_pause"}), reason
    assert number() == (False, "")
    paused = set_pause(True, "complaint").json()
    assert (paused["paused"], paused["pause_reason"]) == (True, "complaint")
    channel.refresh_from_db()
    assert channel.paused_by == staff["head"]
    log = AuditLog.objects.filter(action="chat.channel_paused").order_by("-id").first()
    assert (log.data, log.actor) == ({"reason": "complaint"}, staff["head"])
    # Номер уже на паузе: вторая пауза причину не меняет.
    assert set_pause(True, "manual").json()["pause_reason"] == "complaint"
    assert AuditLog.objects.filter(action="chat.channel_paused").count() == 2
    # После снятия паузы номер не помнит, кто её ставил.
    login(client, staff["boss"])
    assert set_pause(False).json()["paused"] is False
    channel.refresh_from_db()
    assert (channel.paused_at, channel.pause_reason, channel.paused_by) == (None, "", None)


def test_migration_lifts_the_old_low_replies_pause(staff):
    """Пауза «мало ответов» больше не правило (D-062). Пауза по сигналу WhatsApp остаётся."""
    from django.apps import apps

    module = importlib.import_module("apps.channels.migrations.0010_mailing_limits")
    quiet = make_channel(staff, title="Номер 1")
    blocked = make_channel(staff, title="Номер 2")
    Channel.objects.filter(pk=quiet.pk).update(paused_at=timezone.now(), pause_reason="low_replies")
    Channel.objects.filter(pk=blocked.pk).update(
        paused_at=timezone.now(), pause_reason="reachout_limit"
    )
    module.lift_low_replies(apps, None)
    quiet.refresh_from_db()
    blocked.refresh_from_db()
    assert (quiet.paused_at, quiet.pause_reason) == (None, "")
    assert blocked.pause_reason == "reachout_limit" and blocked.paused_at is not None


def test_gateway_close_event_pauses_a_working_number(client, staff, gw, clock):
    channel = make_channel(staff, owner="m1")
    Channel.objects.filter(pk=channel.pk).update(mode="send", state="qr")

    def event(state, reason=None):
        data = {"state": state} if reason is None else {"state": state, "statusReason": reason}
        hook(client, {"event": "connection.update", "instance": channel.code, "data": data})
        channel.refresh_from_db()
        return channel.state, channel.pause_reason or ("без причины" if channel.paused_at else "")

    # Номер не был подключён: отказ входа по QR-коду сигналом не считается.
    assert event("close", 401) == ("stopped", "")
    assert event("open") == ("working", "")
    # Шлюз переподключает номер сам (потеря связи): сигнала нет.
    assert event("close", 428) == ("stopped", "")
    assert event("open") == ("working", "")
    # Устройство отключили от номера в WhatsApp: пауза. Сессию система не запускает.
    assert event("close", 401) == ("stopped", "device_removed")
    log = AuditLog.objects.get(action="chat.channel_paused")
    assert (log.data, log.actor) == ({"reason": "device_removed"}, None) and gw.starts == 0
    # Руководитель подключил номер снова: пауза остаётся до решения владельца платформы.
    assert event("open") == ("working", "device_removed")
    Channel.objects.update(paused_at=None, pause_reason="")
    # WhatsApp закрыл доступ номеру.
    assert event("close", 403) == ("stopped", "blocked")
    Channel.objects.update(paused_at=None, pause_reason="", state="working")

    # Руководитель отключил номер из системы: событие шлюза о выходе — не сигнал риска.
    real = gw.logout

    def logout_with_event(code):
        real(code)
        hook(client, {"event": "connection.update", "instance": code,
                      "data": {"state": "close", "statusReason": 401}})  # fmt: skip

    gw_logout = "apps.channels.gateway.logout"
    import unittest.mock

    login(client, staff["head"])
    with unittest.mock.patch(gw_logout, logout_with_event):
        assert post_json(client, f"{CHAT}/channels/{channel.pk}/logout").status_code == 200
    channel.refresh_from_db()
    assert (channel.state, channel.paused_at) == ("stopped", None)
    # Шлюз не ответил на выход: номер остаётся в прежнем состоянии.
    Channel.objects.update(state="working")
    gw.fail = {"logout"}
    assert post_json(client, f"{CHAT}/channels/{channel.pk}/logout").status_code == 502
    channel.refresh_from_db()
    assert channel.state == "working"


# --- Сообщение клиенту из карточки -------------------------------------------------


def test_employee_writes_to_a_client_from_the_card(client, staff, gw, clock):
    channel = sending_number(client, staff, clock)
    other = make_channel(staff, owner="m2", title="Второй номер")
    Channel.objects.filter(pk=other.pk).update(
        mode="send", state="working", linked_at=clock.now - timedelta(days=30)
    )
    card = Client.objects.create(name="ТОО Наурыз", name_key="наурыз")
    main = Contact.objects.create(client=card, phone="+77013334455", name="Данияр", is_primary=True)
    desk = Contact.objects.create(client=card, phone="+77272334455", kind="landline")
    second = Contact.objects.create(client=card, phone="+77015556677")
    office = Client.objects.create(name="ИП Городской", name_key="городской")
    Contact.objects.create(client=office, phone="+77172445566", kind="landline", is_primary=True)
    empty = Client.objects.create(name="ИП Без телефона", name_key="без телефона")

    def reach(**body):
        answer = post_json(client, f"{CHAT}/dialogs", body)
        return answer.status_code, answer.json()

    # Телефон система берёт из карточки: главный мобильный контакт. Номер — номер сотрудника.
    status, data = reach(client_id=card.pk)
    assert (status, data["created"]) == (200, True)
    dialog = Dialog.objects.get(pk=data["dialog_id"])
    assert (dialog.channel, dialog.chat_id, dialog.phone) == (
        channel, "77013334455@s.whatsapp.net", "+77013334455",
    )  # fmt: skip
    assert (dialog.title, dialog.client) == ("Данияр", card)
    log = AuditLog.objects.get(action="chat.dialog_started")
    assert log.data == {"client": card.pk, "channel": channel.pk} and log.actor == staff["m1"]
    assert log.object_id == str(dialog.pk)
    # Повтор открывает тот же диалог: записи в журнале нет.
    assert reach(client_id=card.pk) == (200, {"dialog_id": dialog.pk, "created": False})
    assert reach(client_id=card.pk, contact_id=main.pk)[1]["dialog_id"] == dialog.pk
    assert AuditLog.objects.filter(action="chat.dialog_started").count() == 1

    # Первое сообщение новому контакту — сообщение первым, без лимита переписки (D-062).
    assert compose(client, dialog) == {"opener": True, "blocked": ""}
    sent = write(client, dialog, TEXT_A)
    assert sent.status_code == 200 and Message.objects.get(pk=sent.json()["id"]).opener is True
    assert jobs.work_once() is True
    assert gw.sent == [(channel.code, "77013334455@s.whatsapp.net", TEXT_A)]
    # Ответ клиента приходит в этот же диалог.
    stamp = int(clock.now.timestamp()) + 60
    hook(client, upsert(channel.code, "IN-CARD", dialog.chat_id, stamp=stamp))
    assert Dialog.objects.filter(phone="+77013334455").count() == 1
    assert dialog.messages.filter(direction="in").count() == 1

    # Другой мобильный контакт карточки — другой собеседник. Подписи нет: имя берём у клиента.
    status, data = reach(client_id=card.pk, contact_id=second.pk)
    assert (status, data["created"]) == (200, True)
    assert Dialog.objects.get(pk=data["dialog_id"]).title == "ТОО Наурыз"
    # Городской телефон, чужой контакт и карточка без мобильного телефона.
    assert reach(client_id=card.pk, contact_id=desk.pk) == (422, {"error": "no_mobile_phone"})
    assert reach(client_id=office.pk, contact_id=main.pk) == (404, {"error": "not_found"})
    assert reach(client_id=office.pk) == (422, {"error": "no_mobile_phone"})
    assert reach(client_id=empty.pk) == (422, {"error": "no_mobile_phone"})
    assert reach(client_id=999999) == (404, {"error": "not_found"})
    # Телефон в карточке записан не по форме «+7…»: имя собеседника из него не построить.
    Contact.objects.create(client=empty, phone="8 701 000 11 22")
    assert reach(client_id=empty.pk) == (422, {"error": "no_mobile_phone"})

    # С клиентом переписываются с номера, которого сотрудник не видит: новый контакт не нужен.
    login(client, staff["m2"])
    assert reach(client_id=card.pk) == (409, {"error": "other_number"})
    assert reach(client_id=card.pk, channel_id=other.pk) == (409, {"error": "other_number"})
    assert Dialog.objects.filter(channel=other).count() == 0
    # Руководитель видит все номера: система открывает ему старый диалог.
    login(client, staff["head"])
    assert reach(client_id=card.pk, channel_id=other.pk) == (
        200, {"dialog_id": dialog.pk, "created": False},
    )  # fmt: skip
    # Диалог с этим телефоном под другим именем в канале — тот же собеседник.
    Dialog.objects.filter(pk=dialog.pk).update(chat_id="998877@lid")
    assert reach(client_id=card.pk)[1] == {"dialog_id": dialog.pk, "created": False}
    Dialog.objects.filter(pk=dialog.pk).update(chat_id="77013334455@s.whatsapp.net", phone="")
    assert reach(client_id=card.pk)[1] == {"dialog_id": dialog.pk, "created": False}
    Dialog.objects.filter(pk=dialog.pk).update(phone="+77013334455")
    # Клиент есть в диалогах 2 номеров: система открывает тот, где писали позже.
    late = Dialog.objects.create(
        channel=other,
        chat_id=dialog.chat_id,
        phone=dialog.phone,
        last_at=clock.now + timedelta(days=1),
    )
    assert reach(client_id=card.pk)[1]["dialog_id"] == late.pk
    # Там писали позже, но ответить нельзя: диалог личный или номер только читает.
    Dialog.objects.filter(pk=late.pk).update(is_personal=True)
    assert reach(client_id=card.pk)[1]["dialog_id"] == dialog.pk
    Dialog.objects.filter(pk=late.pk).update(is_personal=False)
    Channel.objects.filter(pk=other.pk).update(mode="mirror")
    assert reach(client_id=card.pk)[1]["dialog_id"] == dialog.pk
    # Номер без связи вернётся: диалог прежний, причину назовёт сама отправка.
    Channel.objects.filter(pk=other.pk).update(mode="send", state="failed")
    assert reach(client_id=card.pk)[1]["dialog_id"] == late.pk
    Channel.objects.filter(pk=other.pk).update(state="working")
    Dialog.objects.filter(pk=late.pk).update(last_at=None)
    assert reach(client_id=card.pk)[1]["dialog_id"] == dialog.pk
    late.delete()
    # Личный диалог сотрудника система не открывает.
    Dialog.objects.filter(pk=dialog.pk).update(is_personal=True)
    assert reach(client_id=card.pk) == (409, {"error": "personal_dialog"})
    Dialog.objects.filter(pk=dialog.pk).update(is_personal=False)


def test_new_contact_goes_from_a_sending_number_of_the_employee(
    client, staff, gw, clock, monkeypatch
):
    channel = sending_number(client, staff, clock)
    other = make_channel(staff, owner="m2", title="Второй номер")
    Channel.objects.filter(pk=other.pk).update(mode="send", state="working")
    card = Client.objects.create(name="ИП Айгуль", name_key="айгуль")
    Contact.objects.create(client=card, phone="+77019998877", is_primary=True)

    def reach(**body):
        answer = post_json(client, f"{CHAT}/dialogs", {"client_id": card.pk, **body})
        return answer.status_code, answer.json()

    # Раздел «Сообщения» закрыт: маршрут не отвечает.
    login(client, staff["tech"])
    assert reach()[0] == 403
    # Сотрудник видит 2 номера с отправкой: система просит выбрать номер.
    login(client, staff["head"])
    assert reach() == (409, {"error": "choose_number"})
    assert Dialog.objects.count() == 0
    # Чужой номер и номер «только чтение» для нового контакта не подходят.
    login(client, staff["m1"])
    assert reach(channel_id=other.pk) == (404, {"error": "not_found"})
    Channel.objects.filter(pk=channel.pk).update(mode="mirror")
    assert reach(channel_id=channel.pk) == (404, {"error": "not_found"})
    assert reach() == (409, {"error": "no_sending_number"})
    Channel.objects.filter(pk=channel.pk).update(mode="send", kind="instagram")
    assert reach() == (409, {"error": "no_sending_number"})  # новый контакт — только WhatsApp
    Channel.objects.filter(pk=channel.pk).update(kind="whatsapp")
    assert Dialog.objects.count() == 0
    # Руководитель называет номер: новый контакт идёт с него.
    login(client, staff["head"])
    status, data = reach(channel_id=other.pk)
    assert (status, data["created"]) == (200, True)
    assert Dialog.objects.get(pk=data["dialog_id"]).channel == other
    log = AuditLog.objects.get(action="chat.dialog_started")
    assert log.data == {"client": card.pk, "channel": other.pk} and log.actor == staff["head"]

    # 2 сотрудника нажали «Написать» в одну секунду: диалог 1, запись в журнале 1.
    twin = Client.objects.create(name="ИП Близнец", name_key="близнец")
    Contact.objects.create(client=twin, phone="+77015550000", is_primary=True)
    real = service._reach_channel

    def other_request_was_first(user, channel_id):
        found = real(user, channel_id)
        Dialog.objects.create(
            channel=found, chat_id="77015550000@s.whatsapp.net", phone="+77015550000"
        )
        return found

    monkeypatch.setattr(service, "_reach_channel", other_request_was_first)
    answer = post_json(client, f"{CHAT}/dialogs", {"client_id": twin.pk, "channel_id": other.pk})
    assert (answer.status_code, answer.json()["created"]) == (200, False)
    assert Dialog.objects.filter(phone="+77015550000").count() == 1
    assert AuditLog.objects.filter(action="chat.dialog_started").count() == 1


# --- Звонки ------------------------------------------------------------------------

CALL_AT = datetime(2026, 12, 1, 5, tzinfo=UTC)
LID = "55555@lid"


def call(code, call_id, status="offer", jid=JID, *, pn="", **more):
    """Событие шлюза о звонке. Шлюз шлёт его на каждый шаг звонка."""
    data = {"chatId": jid, "from": jid, "id": call_id, "date": "2026-12-01T05:00:00.000Z",
            "status": status, "offline": False, **more}  # fmt: skip
    if pn:
        data["callerPn"] = pn
    return {"event": "call", "instance": code, "data": data, "apikey": "token-of-the-instance"}


def test_parse_reads_a_call():
    assert "CALL" in gateway.HOOK_EVENTS
    body = call("wa1", "C1", jid=LID, pn="77011112233:5@s.whatsapp.net", isVideo=True)
    assert gateway.parse(body) == ("wa1", [{
        "type": "call", "remote_id": "call-C1", "chat_id": LID, "phone": "+77011112233",
        "state": "ringing", "video": True, "sent_at": int(CALL_AT.timestamp()),
    }])  # fmt: skip

    def one(status="offer", jid=JID, **more):
        events = gateway.parse(call("wa1", "C2", status, jid, **more))[1]
        return events[0] if events else None

    states = {"offer": "ringing", "ringing": "ringing", "preaccept": "ringing",
              "transport": "ringing", "relaylatency": "ringing", "new-step": "ringing",
              "timeout": "missed", "reject": "declined", "accept": "answered",
              "terminate": "ended"}  # fmt: skip
    assert {status: one(status)["state"] for status in states} == states
    # Номер был не на связи: шаг звонка пришёл позже. Звонок уже не идёт.
    assert (
        one(offline=True)["state"] == "ended" and one("timeout", offline=True)["state"] == "missed"
    )
    assert one("accept", offline=True)["state"] == "answered"
    plain = one()
    assert (plain["chat_id"], plain["phone"], plain["video"]) == (JID, "+77011112233", False)
    # Скрытый адрес без телефона звонящего: телефона нет.
    assert one(jid=LID)["phone"] == ""
    hidden = call("wa1", "C3", jid=LID)
    hidden["data"]["from"] = JID
    seen = gateway.parse(hidden)[1][0]
    assert (seen["chat_id"], seen["phone"]) == (LID, "+77011112233")
    del hidden["data"]["chatId"]
    assert gateway.parse(hidden)[1][0]["chat_id"] == JID
    # Адрес чата с телефоном, адрес звонящего скрытый: телефон система берёт из адреса чата.
    mixed = call("wa1", "C5")
    mixed["data"]["from"] = LID
    assert gateway.parse(mixed)[1][0]["phone"] == "+77011112233"
    # Время: текст ISO без зоны (это UTC, а не время сервера: Django держит Asia/Almaty),
    # число секунд, мусор.
    assert one(date="2026-12-01T05:00:00")["sent_at"] == int(CALL_AT.timestamp())
    assert one(date=1764500000)["sent_at"] == 1764500000
    assert one(date="вчера")["sent_at"] == 0 and one(date=None)["sent_at"] == 0
    assert one(date={"x": 1})["sent_at"] == 0 and one(date="1960-01-01T00:00:00Z")["sent_at"] == 0
    # Групповой звонок и событие без номера звонка система не берёт.
    assert one(isGroup=True) is None and one(jid="1203630-1@g.us") is None
    assert gateway.parse(call("wa1", ""))[1] == []
    upper = call("wa1", "C4")
    upper["event"] = "CALL"
    assert gateway.parse(upper)[1][0]["remote_id"] == "call-C4"
    long_id = gateway.parse(call("wa1", "C" * 300))[1][0]["remote_id"]
    assert len(long_id) == 160 and long_id.startswith("call-C")


def test_client_call_enters_the_dialog(client, staff, gw):
    channel = make_channel(staff, owner="m1")

    def step(call_id, status="offer", **more):
        return hook(client, call(channel.code, call_id, status, **more)).json()["done"]

    def row(call_id):
        message = Message.objects.get(remote_id=f"call-{call_id}")
        return message.call_state, message.call_video

    # Новый собеседник позвонил: система делает диалог и лид, как после сообщения.
    assert step("C1") == ["stored"]
    dialog = Dialog.objects.get()
    assert (dialog.chat_id, dialog.phone, dialog.unread) == (JID, "+77011112233", 1)
    assert (dialog.last_kind, dialog.last_text, dialog.last_at) == ("call", "", CALL_AT)
    message = Message.objects.get()
    assert (message.direction, message.origin, message.kind) == ("in", "client", "call")
    assert (message.status, message.text, message.sent_at) == ("received", "", CALL_AT)
    assert row("C1") == ("ringing", False)
    assert dialog.client == Client.objects.get() and Deal.objects.get().owner == staff["m1"]
    assert Task.objects.get().assignee == staff["m1"]

    # Никто не ответил: звонок пропущен. Повтор события и конец звонка итог не меняют.
    assert step("C1", "timeout") == ["updated"]
    assert step("C1", "timeout") == ["duplicate"]
    assert step("C1", "terminate") == ["duplicate"]
    assert step("C1") == ["duplicate"] and step("C1", "accept") == ["duplicate"]
    dialog.refresh_from_db()
    assert row("C1") == ("missed", False) and (Message.objects.count(), dialog.unread) == (1, 1)

    # Принятый звонок: конец разговора итог не меняет.
    assert step("C2", isVideo=True) == ["stored"] and row("C2") == ("ringing", True)
    assert step("C2", "accept", isVideo=True) == ["updated"]
    assert step("C2", "terminate") == ["duplicate"] and step("C2", "timeout") == ["duplicate"]
    assert row("C2") == ("answered", True)
    # Звонок кончился без ответа и без отказа: система не знает, говорили ли с телефона.
    step("C3")
    assert step("C3", "terminate") == ["updated"] and row("C3") == ("ended", False)
    assert step("C3", "ringing") == ["duplicate"] and row("C3") == ("ended", False)
    assert step("C3", "timeout") == ["updated"] and row("C3") == ("missed", False)
    # Номер был не на связи: первый шаг пришёл позже. Точный итог приходит следом.
    assert step("C4", offline=True) == ["stored"] and row("C4") == ("ended", False)
    assert step("C4", "reject", isVideo=True) == ["updated"] and row("C4") == ("declined", True)
    assert step("C4", "accept") == ["duplicate"] and row("C4") == ("declined", True)
    # Система увидела звонок с отказа: начало звонка шлюз не прислал.
    assert step("C5", "reject") == ["stored"] and row("C5") == ("declined", False)
    # Признак видеозвонка шлюз назвал позже: итог тот же, признак система берёт.
    assert step("C5", "terminate", isVideo=True) == ["updated"]
    assert step("C5", "terminate", isVideo=True) == ["duplicate"]
    assert row("C5") == ("declined", True)
    dialog.refresh_from_db()
    assert (Message.objects.count(), dialog.unread, Dialog.objects.count()) == (5, 5, 1)
    assert Client.objects.count() == 1 and Deal.objects.count() == 1

    # Лента показывает звонок и его итог. Сообщение без звонка итога не имеет.
    hook(client, upsert(channel.code, "IN-1", stamp=int(CALL_AT.timestamp()) + 60))
    login(client, staff["m1"])
    feed = client.get(f"{CHAT}/dialogs/{dialog.pk}/messages").json()
    assert [(item["kind"], item["call_state"], item["call_video"]) for item in feed["items"]] == [
        ("call", "missed", False), ("call", "answered", True), ("call", "missed", False),
        ("call", "declined", True), ("call", "declined", True), ("text", "", False),
    ]  # fmt: skip
    assert (feed["dialog"]["last_kind"], feed["dialog"]["last_text"]) == ("text", "Здравствуйте")
    # Звонок раньше последнего сообщения строку списка не меняет.
    earlier = call(channel.code, "C6", date="2026-12-01T04:00:00.000Z")
    assert hook(client, earlier).json() == {"done": ["stored"]}
    dialog.refresh_from_db()
    assert (dialog.last_kind, dialog.last_text) == ("text", "Здравствуйте")
    assert Message.objects.get(remote_id="call-C6").sent_at == CALL_AT - timedelta(hours=1)
    # Звонок в ту же секунду, что и сообщение: строка списка называет звонок.
    same = call(channel.code, "C8", date=(CALL_AT + timedelta(seconds=60)).isoformat())
    hook(client, same)
    dialog.refresh_from_db()
    assert (dialog.last_kind, dialog.last_text) == ("call", "")
    listed = client.get(f"{CHAT}/dialogs").json()["items"][0]
    assert (listed["id"], listed["last_kind"], listed["last_text"]) == (dialog.pk, "call", "")
    # Событие без времени: время звонка — время события.
    before = timezone.now()
    hook(client, call(channel.code, "C7", date=None))
    assert before <= Message.objects.get(remote_id="call-C7").sent_at <= timezone.now()


def test_call_is_a_contact_but_not_a_message(client, staff, gw, clock):
    channel = sending_number(client, staff, clock)
    stamp = int(clock.now.timestamp())
    at = clock.now.isoformat()

    # Человек позвонил компании сам: ответ ему не «сообщение первым».
    hook(client, call(channel.code, "C1", "timeout", date=at))
    dialog = Dialog.objects.get()
    assert compose(client, dialog)["opener"] is False
    # Звонок не ждёт ответа агента: агент отвечает на сообщения.
    assert service.awaiting(dialog) is None
    hook(client, upsert(channel.code, "IN-1", stamp=stamp + 60))
    hook(
        client,
        call(channel.code, "C2", "timeout", date=(clock.now + timedelta(minutes=2)).isoformat()),
    )
    assert service.awaiting(dialog).remote_id == "IN-1"
    assert [row.kind for row in service.history(dialog)] == ["call", "text", "call"]

    # Отметку «прочитано» система ставит сообщениям. У звонка её нет.
    clock.step(minutes=5)
    assert write(client, dialog, "Здравствуйте, вы звонили").status_code == 200
    assert jobs.work_once() is True
    assert gw.read == [(channel.code, JID, ["IN-1"])]
    kinds = {row.kind: row.status for row in Message.objects.filter(direction="in")}
    assert kinds == {"call": "received", "text": "read"}
    assert Message.objects.get(direction="out").opener is False
    dialog.refresh_from_db()
    assert (dialog.last_kind, dialog.last_text) == ("text", "Здравствуйте, вы звонили")
    # Компания ответила последней: новый звонок ответа агента не ждёт.
    hook(client, call(channel.code, "C3", date=(clock.now + timedelta(minutes=1)).isoformat()))
    assert service.awaiting(dialog) is None

    # Личный диалог сотрудника: звонок система не хранит.
    post_json(client, f"{CHAT}/dialogs/{dialog.pk}/personal", {"personal": True})
    assert hook(client, call(channel.code, "C4", date=at)).json() == {"done": ["personal"]}
    dialog.refresh_from_db()
    assert Message.objects.count() == 0 and (dialog.last_kind, dialog.unread) == ("text", 0)
    # Звонок с телефона самого номера — не звонок клиента.
    Channel.objects.filter(pk=channel.pk).update(phone="+77019998877")
    own = call(channel.code, "C5", jid="77019998877@s.whatsapp.net", date=at)
    assert hook(client, own).json() == {"done": ["own"]}
    assert Dialog.objects.count() == 1 and Message.objects.count() == 0
    assert hook(client, call("no-such-number", "C6")).json() == {"done": ["unknown_channel"]}
    # Собеседник сам задаёт номера сообщений: номер «как у звонка» систему не ломает.
    hook(client, upsert(channel.code, "call-C7", "77015556677@s.whatsapp.net"))
    fake = call(channel.code, "C7", "timeout", "77015556677@s.whatsapp.net", date=at)
    assert hook(client, fake).json() == {"done": ["duplicate"]}
    odd = Message.objects.get(remote_id="call-C7")
    assert (odd.kind, odd.call_state) == ("text", "")


def test_one_person_keeps_one_dialog_under_two_addresses(client, staff, gw, monkeypatch):
    channel = make_channel(staff, owner="m1")
    other = make_channel(staff, owner="m2", title="Второй номер")

    def message(remote_id, jid, alt="", code=channel.code, **more):
        body = upsert(code, remote_id, jid, **more)
        if alt:
            body["data"]["key"]["remoteJidAlt"] = alt
        return hook(client, body).json()["done"]

    # WhatsApp даёт 1 человеку 2 адреса: с телефоном и скрытый. Диалог у человека 1.
    assert message("IN-1", JID) == ["stored"]
    assert message("IN-2", LID, JID, stamp=1764500060) == ["stored"]
    assert message("IN-2", LID, JID) == ["duplicate"]
    assert hook(client, call(channel.code, "C1", jid=LID, pn=JID)).json() == {"done": ["stored"]}
    dialog = Dialog.objects.get()
    assert (dialog.chat_id, dialog.phone, dialog.messages.count()) == (JID, "+77011112233", 3)
    assert Client.objects.count() == 1 and Deal.objects.count() == 1

    # Скрытый адрес без телефона: система не знает человека. Это другой диалог без карточки.
    assert message("IN-3", "66666@lid", name="Данияр") == ["stored"]
    hidden = Dialog.objects.get(chat_id="66666@lid")
    assert (hidden.phone, hidden.client) == ("", None)
    # 2 скрытых адреса без телефона — 2 человека. Звонок с такого адреса — звонок клиента.
    assert message("IN-3b", "88888@lid") == ["stored"]
    assert hook(client, call(channel.code, "C3", jid="99999@lid")).json() == {"done": ["stored"]}
    assert Dialog.objects.filter(channel=channel, phone="").count() == 3
    assert Client.objects.count() == 1
    # Шлюз назвал телефон позже: диалог получает телефон и карточку.
    assert message("IN-4", "66666@lid", "77015556677@s.whatsapp.net", name="Данияр") == ["stored"]
    hidden.refresh_from_db()
    assert hidden.phone == "+77015556677" and hidden.client.name == "Данияр"
    # Телефон звонящего шлюз назвал на втором шаге звонка: то же самое, лид 1.
    late_pn = call(channel.code, "C3", "timeout", "99999@lid", pn="77018889900@s.whatsapp.net")
    assert hook(client, late_pn).json() == {"done": ["updated"]}
    assert hook(client, late_pn).json() == {"done": ["duplicate"]}
    caller = Dialog.objects.get(chat_id="99999@lid")
    assert caller.phone == "+77018889900" and caller.client.name == "+77018889900"
    assert Deal.objects.filter(client=caller.client).count() == 1
    assert (Dialog.objects.count(), Client.objects.count(), Deal.objects.count()) == (4, 3, 3)
    # Телефон диалога система не меняет: шлюз назвал этому адресу другой телефон.
    assert message("IN-5", "66666@lid", "77010000000@s.whatsapp.net") == ["stored"]
    hidden.refresh_from_db()
    assert hidden.phone == "+77015556677" and Dialog.objects.count() == 4
    # Старые данные: у 1 телефона 2 диалога. Новый адрес человека идёт в первый из них.
    late = Dialog.objects.create(channel=channel, chat_id="old-copy@lid", phone="+77011112233")
    assert message("IN-5b", "44444@lid", JID) == ["stored"]
    assert late.messages.count() == 0 and dialog.messages.filter(remote_id="IN-5b").exists()
    late.delete()
    # Диалог с тем же человеком на другом номере компании — свой.
    assert message("IN-6", LID, JID, code=other.code) == ["stored"]
    assert Dialog.objects.filter(channel=other).get().chat_id == LID

    # Личный диалог остаётся личным под любым адресом человека.
    login(client, staff["m1"])
    post_json(client, f"{CHAT}/dialogs/{dialog.pk}/personal", {"personal": True})
    assert message("IN-7", LID, JID) == ["personal"]
    # Файл личного диалога система из шлюза не забирает.
    assert message("IN-7b", LID, JID, message=media_message()) == ["personal"]
    assert gw.downloads == []
    assert hook(client, call(channel.code, "C2", jid=LID, pn=JID)).json() == {"done": ["personal"]}
    assert dialog.messages.count() == 0 and Dialog.objects.count() == 5

    # 2 события нового человека пришли в 1 секунду: первое создало диалог, второе нашло его.
    real, seen = service._find_dialog, []

    def first_look_is_empty(number, chat_id, phone, *, lock=False):
        seen.append(lock)
        if len(seen) == 1:  # взгляд до транзакции: диалога ещё нет
            return None
        if len(seen) == 2:  # взгляд в транзакции: диалога нет, второе событие создаёт его
            Dialog.objects.create(channel=number, chat_id="77017770000@s.whatsapp.net",
                                  phone="+77017770000")  # fmt: skip
            return None
        return real(number, chat_id, phone, lock=lock)

    monkeypatch.setattr(service, "_find_dialog", first_look_is_empty)
    with CaptureQueriesContext(connection) as queries:
        assert message("IN-8", "77777@lid", "77017770000@s.whatsapp.net") == ["stored"]
    assert seen == [False, True, True]
    lock = f"pg_advisory_xact_lock({service.DIALOG_LOCK}, {channel.pk})"
    assert [lock in row["sql"] for row in queries].count(True) == 1
    assert any("FOR UPDATE" in row["sql"] and "channels_dialog" in row["sql"] for row in queries)
    twin = Dialog.objects.get(phone="+77017770000")
    assert twin.messages.get().remote_id == "IN-8"
    # Знакомый человек: замок номера системе не нужен.
    monkeypatch.setattr(service, "_find_dialog", real)
    with CaptureQueriesContext(connection) as queries:
        assert message("IN-9", "77777@lid", "77017770000@s.whatsapp.net") == ["stored"]
    assert not [row for row in queries if lock in row["sql"]]
    assert any("FOR UPDATE" in row["sql"] and "channels_dialog" in row["sql"] for row in queries)


# --- Состояние номера по расписанию -------------------------------------------------


def test_system_reads_the_state_of_numbers_by_schedule(client, staff, gw):
    working = make_channel(staff, owner="m1")
    waiting = make_channel(staff, owner="m2", title="Второй номер")
    make_channel(staff, owner="m1", title="Не запущен")
    mail = make_channel(staff, owner="m1", title="Почта")
    Channel.objects.filter(pk=working.pk).update(state="working", phone="+77010000009")
    Channel.objects.filter(pk=waiting.pk).update(state="qr")
    Channel.objects.filter(pk=mail.pk).update(state="working", kind="email")
    states, hooks, asked = gw.states, gw.hooks, gw.asked
    states.update({working.code: "working", waiting.code: "working"})
    job = jobs.HANDLERS["channels.state"]
    assert job.every == 300

    def run(error=""):
        asked.clear(), hooks.clear()
        if error:  # задание закрыто с ошибкой: её видит консоль платформы
            with pytest.raises(jobs.Failed) as problem:
                job.run({})
            assert problem.value.code == error
        else:
            job.run({})
        rows = Channel.objects.order_by("id")
        return [row.state for row in rows]

    # Система читает только запущенные номера WhatsApp. Сессию номера она не запускает.
    assert run() == ["working", "working", "new", "working"]
    assert asked == [working.code, waiting.code] and hooks == [working.code, waiting.code]
    waiting.refresh_from_db(), working.refresh_from_db()
    assert waiting.phone == "+77010000001" and waiting.linked_at is not None
    assert working.phone == "+77010000009"  # телефон номера система уже знает
    log = AuditLog.objects.get(action="chat.channel_state")
    assert log.object_id == str(waiting.pk) and log.data == {"state": "working"}
    run()
    assert AuditLog.objects.filter(action="chat.channel_state").count() == 1
    assert gw.starts == 0

    # Номер потерял связь, пока система не слышала шлюз: состояние приходит по расписанию.
    states[working.code] = "stopped"
    assert run()[0] == "stopped" and hooks == [waiting.code]
    assert AuditLog.objects.filter(action="chat.channel_state").count() == 2
    # Телефон номера система спрашивает только у подключённого номера.
    Channel.objects.filter(pk=working.pk).update(phone="")
    states[working.code] = "qr"
    assert run()[0] == "qr" and hooks == [working.code, waiting.code]
    assert Channel.objects.get(pk=working.pk).phone == ""
    # Шлюз отклонил запрос по 1 номеру: система читает остальные.
    states[working.code] = "working"
    gw.fail = {f"state:{working.code}"}
    Channel.objects.filter(pk=waiting.pk).update(state="qr")
    assert run("gateway_error")[:2] == ["qr", "working"] and asked == [working.code, waiting.code]
    gw.fail = {f"hook:{working.code}"}
    assert run("gateway_error")[:2] == ["working", "working"] and hooks == [waiting.code]
    gw.fail = set()
    assert run()[:2] == ["working", "working"]  # ошибка прошла: задание снова зелёное
    # Шлюз не отвечает: система не ждёт его по каждому номеру.
    gw.fail = {"state"}
    Channel.objects.filter(pk=waiting.pk).update(state="qr")
    assert run("gateway_down")[:2] == ["working", "qr"] and asked == [working.code]
    assert gw.starts == 0

    # Кнопка «Обновить» читает состояние тем же путём: запись в журнале есть.
    gw.fail = set()
    login(client, staff["head"])
    count = AuditLog.objects.filter(action="chat.channel_state").count()
    answer = post_json(client, f"{CHAT}/channels/{waiting.pk}/refresh")
    assert (answer.status_code, answer.json()["state"]) == (200, "working")
    assert AuditLog.objects.filter(action="chat.channel_state").count() == count + 1
    gw.fail = {"state"}
    answer = post_json(client, f"{CHAT}/channels/{waiting.pk}/refresh")
    assert (answer.status_code, answer.json()) == (502, {"error": "gateway_down"})


def test_lost_number_is_seen_and_a_switched_off_one_is_not(client, staff, gw, clock):
    """Номер терял связь молча: клиенты писали, а CRM показывала тихий список (T62)."""
    number = make_channel(staff, owner="m1")
    Channel.objects.filter(pk=number.pk).update(state="working", linked_at=clock.now)
    job = jobs.HANDLERS["channels.state"]
    began = clock.now

    def seen(who):
        login(client, staff[who])
        rows = client.get(f"{CHAT}/channels").json()["items"]
        return next(row["lost_at"] for row in rows if row["id"] == number.pk)

    def day():
        login(client, staff["head"])
        return client.get(f"{CHAT}/alerts").json()

    def lost_at():
        return Channel.objects.get(pk=number.pk).lost_at

    gw.states[number.code] = "stopped"
    job.run({})
    assert lost_at() == began
    clock.step(minutes=9)
    # Короткий обрыв не в счёт: номер переподключается сам.
    assert day() == {"items": [], "lost": [], "blind": []} and seen("m1") is None
    clock.step(minutes=1)
    job.run({})  # время первой потери не сдвигается
    assert lost_at() == began
    [row] = day()["lost"]
    assert (row["channel_id"], row["title"], row["kind"]) == (number.pk, number.title, "whatsapp")
    assert datetime.fromisoformat(row["lost_at"]) == began
    assert datetime.fromisoformat(seen("m1")) == began
    # Номер ещё и на паузе: строка 1, о связи — она важнее.
    Channel.objects.filter(pk=number.pk).update(paused_at=began, pause_reason="complaint")
    assert day()["items"] == [] and len(day()["lost"]) == 1
    Channel.objects.filter(pk=number.pk).update(paused_at=None, pause_reason="")
    # Номер ждёт QR-код: связи всё ещё нет.
    gw.states[number.code] = "qr"
    job.run({})
    assert lost_at() == began and len(day()["lost"]) == 1
    gw.states[number.code] = "working"
    job.run({})
    assert lost_at() is None and day() == {"items": [], "lost": [], "blind": []}

    # Шлюз не отвечает: по номеру тоже ничего не приходит, хотя состояние прежнее.
    gw.fail = {"state"}
    with pytest.raises(jobs.Failed):
        job.run({})
    clock.step(minutes=5)
    with pytest.raises(jobs.Failed):
        job.run({})
    clock.step(minutes=5)
    assert Channel.objects.get(pk=number.pk).state == "working"
    assert datetime.fromisoformat(day()["lost"][0]["lost_at"]) == clock.now - timedelta(minutes=10)
    gw.fail = set()
    job.run({})
    assert day()["lost"] == []

    # Номер отключил человек: это не потеря связи.
    login(client, staff["head"])
    assert post_json(client, f"{CHAT}/channels/{number.pk}/logout").status_code == 200
    clock.step(hours=1)
    gw.states[number.code] = "stopped"
    job.run({})
    assert lost_at() is None and day()["lost"] == [] and seen("m1") is None
    # Новый номер ещё не подключали: терять было нечего.
    other = make_channel(staff, owner="m2", title="Новый")
    Channel.objects.filter(pk=other.pk).update(state="qr")
    gw.states[other.code] = "failed"
    job.run({})
    clock.step(hours=1)
    assert day()["lost"] == []
    # Шлюз замолчал: отключённый и не подключённый номера от этого «потерянными» не стали.
    gw.fail = {"state"}
    with pytest.raises(jobs.Failed):
        job.run({})
    clock.step(hours=1)
    assert day()["lost"] == []


# --- Голосовое из системы ------------------------------------------------------------

WEBM = b"\x1a\x45\xdf\xa3" + b"\x00" * 7996  # запись Chrome: 8000 байт = 2 секунды
OGG = b"OggS" + b"\x00" * 396
M4A = b"\x00\x00\x00\x20ftypM4A " + b"\x00" * 388


def test_employee_sends_a_voice_message(client, staff, gw, settings, monkeypatch):
    channel, dialog, _ = open_dialog(client, staff, typing_max=25, gap_seconds=15)
    url = f"{CHAT}/dialogs/{dialog.pk}/send-voice"
    settings.TRANSCRIBER_URL, settings.TRANSCRIBER_KEY = "http://transcriber.test", "key"

    def post(data, name="blob", kind="audio/webm"):
        return client.post(url, {"file": SimpleUploadedFile(name, data, content_type=kind)})

    def refused(data, code, status=422, **more):
        answer = post(data, **more)
        assert (answer.status_code, answer.json()) == (status, {"error": code})

    # Вид записи система узнаёт по первым байтам, а не по имени и типу из браузера.
    refused(b"", "file_required")
    refused(b"%PDF-1.4 price", "voice_format", name="voice.webm")
    refused(b"\x00\x00\x00\x20moov" + b"\x00" * 50, "voice_format", name="a.m4a")
    # Метка вида стоит в начале файла: та же метка внутри файла — чужой файл.
    refused(b"ID3" + OGG, "voice_format", kind="audio/ogg")
    refused(b"\x00" + WEBM, "voice_format")
    refused(b"\x00" * 8 + b"ftypM4A ", "voice_format", kind="audio/mp4")
    # Сервер читает запись не дальше предела: большой файл не занимает память целиком.
    seen, real_send = [], service.send_voice

    def spy(user, dialog_id, *, data, reply_to=None, request=None):
        seen.append(len(data))
        return real_send(user, dialog_id, data=data, request=request)

    monkeypatch.setattr(service, "send_voice", spy)
    monkeypatch.setattr(service, "MAX_VOICE", len(WEBM) - 1)
    refused(WEBM + b"\x00" * 5000, "voice_too_big")
    assert seen == [len(WEBM)]
    monkeypatch.setattr(service, "send_voice", real_send)
    monkeypatch.setattr(service, "MAX_VOICE", len(WEBM))
    assert Message.objects.filter(direction="out").count() == 0 and gw.sent == []
    assert not list(Path(settings.MEDIA_ROOT).rglob("*.*"))

    answer = post(WEBM, name="запись клиента.webm")
    assert answer.status_code == 200
    data = answer.json()
    assert (data["kind"], data["text"], data["origin"], data["status"]) == (
        "voice", "", "system", "queued",
    )  # fmt: skip
    assert (data["media"]["mime"], data["media"]["name"]) == ("audio/webm", "voice.webm")
    log = AuditLog.objects.get(action="chat.voice_sent")
    assert log.data == {"message": data["id"], "size": len(WEBM)} and log.actor == staff["m1"]
    dialog.refresh_from_db()
    assert (dialog.last_kind, dialog.last_text, dialog.unread) == ("voice", "", 0)
    # Своё голосовое система расшифровывает: текст будет виден в ленте.
    transcript = Job.objects.filter(kind="channels.transcribe")
    assert [row.payload for row in transcript] == [{"message": data["id"]}]
    transcript.delete()
    settings.TRANSCRIBER_KEY = ""  # дальше очередь держит только отправку
    # Номер занят на длину записи и интервал: следующее сообщение ждёт.
    channel.refresh_from_db()
    message = Message.objects.get(pk=data["id"])
    assert channel.next_send_at == message.due_at + timedelta(seconds=2 + 15)

    assert jobs.work_once() is True
    assert gw.sent == [(channel.code, JID, "voice", WEBM)] and gw.typing == [2000]
    assert gw.calls == ["read", "voice"]  # сначала «прочитано», потом голосовое
    assert Message.objects.get(pk=data["id"]).status == "sent"

    # Шлюз прислал копию голосового раньше ответа на запрос: копия и её файл уходят.
    real, ids = gw.send_voice, iter(range(2, 100))

    def echo_first(code, chat_id, data, *, recording_ms=0, quoted=None):
        gw.next_id = f"V-{next(ids)}"
        audio = media_message("audioMessage", ptt=True, mimetype="audio/ogg; codecs=opus")
        hook(client, upsert(code, gw.next_id, from_me=True, message=audio, stamp=1764600000))
        return real(code, chat_id, data, recording_ms=recording_ms)

    monkeypatch.setattr(service.gateway, "send_voice", echo_first)
    gw.media = (b"converted-by-gateway", "audio/ogg", "")
    # Запись Firefox и Safari. Длинная запись: «записывает аудио…» не дольше предела номера.
    Channel.objects.update(typing_max=1)
    assert post(OGG, kind="audio/ogg").json()["media"]["mime"] == "audio/ogg"
    assert jobs.work_once(later()) is True and gw.typing[-1] == 100
    assert len(gw.downloads) == 1 and Message.objects.filter(remote_id="V-2").count() == 1
    assert post(WEBM).status_code == 200
    assert jobs.work_once(later()) is True and gw.typing[-1] == 1000
    Channel.objects.update(typing_on=False)
    safari = post(M4A, kind="audio/mp4").json()
    assert (safari["media"]["mime"], safari["media"]["name"]) == ("audio/mp4", "voice.m4a")
    assert jobs.work_once(later()) is True and gw.typing[-1] == 0
    voices = Message.objects.filter(kind="voice", direction="out").order_by("id")
    assert [(row.origin, row.remote_id, row.status) for row in voices] == [
        ("system", "OUT-1", "sent"), ("system", "V-2", "sent"), ("system", "V-3", "sent"),
        ("system", "V-4", "sent"),
    ]  # fmt: skip
    disk = {path.relative_to(settings.MEDIA_ROOT).as_posix()
            for path in Path(settings.MEDIA_ROOT).rglob("*.*")}  # fmt: skip
    assert disk == {row.media_path for row in voices}  # файла копии на диске нет
    monkeypatch.setattr(service.gateway, "send_voice", real)
    assert [row[3] for row in gw.sent] == [WEBM, OGG, WEBM, M4A]
    # Файл .ogg из кнопки «Прикрепить» — это аудио, а не голосовое: он идёт файлом.
    gw.next_id = "V-6"
    clip = client.post(
        f"{CHAT}/dialogs/{dialog.pk}/send-file",
        {"file": SimpleUploadedFile("песня.ogg", OGG, content_type="audio/ogg")},
    )
    assert clip.json()["kind"] == "audio"
    assert jobs.work_once(later()) is True and gw.sent[-1][2] == "audio"

    # Шлюз отклонил голосовое: ошибка с причиной, как у текста.
    gw.fail, gw.next_id = {"send"}, "V-7"
    failed = post(WEBM).json()
    assert jobs.work_once(later()) is True
    failed = Message.objects.get(pk=failed["id"])
    assert (failed.status, failed.fail_code) == ("failed", "gateway_refused")
    gw.fail = set()

    # Голосовое первым проходит запрет «стоп», как текст.
    other = Dialog.objects.create(channel=channel, chat_id="77015550001@s.whatsapp.net",
                                  phone="+77015550001")  # fmt: skip
    Stop.objects.create(contact="+77015550001", dialog=other)  # клиент просил не писать
    before = Message.objects.count()
    lone = WEBM[:-4] + b"warm"  # своя запись той же длины: файл ни с чем не общий
    answer = client.post(
        f"{CHAT}/dialogs/{other.pk}/send-voice",
        {"file": SimpleUploadedFile("v", lone, content_type="audio/webm")},
    )
    assert (answer.status_code, answer.json()) == (409, {"error": "client_stopped"})
    assert Message.objects.count() == before
    kept = {row.media_path for row in Message.objects.exclude(media_path="")}
    assert {path.relative_to(settings.MEDIA_ROOT).as_posix()
            for path in Path(settings.MEDIA_ROOT).rglob("*.*")} == kept  # fmt: skip

    # Личный диалог и номер в режиме «зеркало»: голосового нет.
    Channel.objects.update(mode="mirror")
    refused(WEBM, "mirror_mode", status=409)
    login(client, staff["m2"])  # чужой номер
    assert post(WEBM).status_code == 404
