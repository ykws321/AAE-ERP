"""Instagram компании (S71, D-123): опрос Meta без входа из интернета, ответ, запреты."""

import io
import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime, timedelta

import pytest
from django.core.management import CommandError, call_command
from django.utils import timezone

from apps.accounts.models import Role
from apps.agent import prompt
from apps.audit.models import AuditLog
from apps.channels import instagram, service
from apps.channels.models import Channel, Dialog, Message
from apps.clients.models import Client
from apps.deals.models import Deal
from apps.jobs import service as jobs
from apps.vault import service as vault

from .conftest import do_login, post_json

CHAT = "/api/v1/chat"
TOKEN = "probe-page-token"
PAGE, IG = "100200", "17841400000000001"
BUYER, BUYER_NAME = "880011", "cafe_arai"


def stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S+0000")


class Reply(io.BytesIO):
    def __init__(self, data: bytes, mime="application/json"):
        super().__init__(data)
        self.headers = type("H", (), {"get_content_type": staticmethod(lambda: mime)})()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


PHOTO = "https://lookaside.fbsbx.com/ig_messaging_cdn/?asset_id=1&signature=probe"


def failure(status: int, error: dict) -> urllib.error.HTTPError:
    body = io.BytesIO(json.dumps({"error": error}).encode())
    return urllib.error.HTTPError("https://graph.test", status, "error", {}, body)


class FakeMeta:
    """Meta Graph API для тестов: беседы и сообщения в списках, отправка пишет в список."""

    def __init__(self):
        self.page_token = True  # токен страницы: /me — сама страница
        self.has_instagram = True
        self.conversations: dict[str, dict] = {}
        self.sent: list[dict] = []
        self.requests: list[tuple[str, str, dict, dict]] = []
        self.files = {PHOTO: b"\xff\xd8probe-jpeg"}
        self.downloads = 0
        self.error = None  # (часть пути, функция, которая создаёт ошибку)
        self.number = 0
        self.tail = ""  # настоящий номер Meta длиннее 160 знаков

    def message(self, text, *, at, mine=False, files=()):
        self.number += 1
        item = {
            "id": f"m_{self.number}{self.tail}",
            "created_time": stamp(at),
            "from": {"id": IG, "username": "almaty_agro_export"} if mine
            else {"id": BUYER, "username": BUYER_NAME},
            "message": text,
        }  # fmt: skip
        if files:
            item["attachments"] = {"data": list(files)}
        talk = self.conversations.setdefault("c_1", {"updated": at, "messages": []})
        talk["messages"].insert(0, item)  # Meta отдаёт новые сообщения первыми
        talk["updated"] = max(talk["updated"], at)
        return item["id"]

    def __call__(self, request, timeout=None):
        url = request if isinstance(request, str) else request.full_url
        if url in self.files:
            self.downloads += 1
            return Reply(self.files[url], "image/jpeg")
        parts = urllib.parse.urlsplit(url)
        query = dict(urllib.parse.parse_qsl(parts.query))
        path = parts.path.split("/", 2)[-1]
        method = request.get_method()
        body = json.loads(request.data) if request.data else {}
        self.requests.append((method, path, body, query))
        assert request.get_header("Authorization") in (f"Bearer {TOKEN}", "Bearer page-of-user")
        assert TOKEN not in url  # токен идёт в заголовке, не в адресе
        if self.error and self.error[0] in path:
            raise self.error[1]()
        if path == "me":
            if not self.page_token:
                raise failure(400, {"code": 100, "message": "nonexisting field on node User"})
            return self.reply(self.page())
        if path == "me/accounts":
            if self.page_token:
                raise failure(400, {"code": 100, "message": "nonexisting field (accounts)"})
            pages = [{"id": "1", "name": "Без Instagram"},
                     {**self.page(), "access_token": "page-of-user"}]  # fmt: skip
            return self.reply({"data": pages})
        if path == f"{PAGE}/conversations":
            rows = sorted(
                self.conversations.items(), key=lambda pair: -pair[1]["updated"].timestamp()
            )
            return self.reply({"data": [{"id": key, "updated_time": stamp(value["updated"])}
                                        for key, value in rows]})  # fmt: skip
        if path in self.conversations:
            assert "messages.limit(20)" in query["fields"]
            people = [{"id": IG, "username": "almaty_agro_export"},
                      {"id": BUYER, "username": BUYER_NAME}]  # fmt: skip
            messages = self.conversations[path]["messages"]
            return self.reply({"participants": {"data": people}, "messages": {"data": messages}})
        if path == f"{PAGE}/messages" and method == "POST":
            if "sender_action" in body:
                return self.reply({"recipient_id": body["recipient"]["id"]})
            self.sent.append(body)
            remote = self.message(body["message"]["text"], at=timezone.now(), mine=True)
            return self.reply({"recipient_id": body["recipient"]["id"], "message_id": remote})
        raise AssertionError(f"нет ответа для {method} {path}")

    def page(self):
        page = {"id": PAGE, "name": "AlmatyAgroExport"}
        if self.has_instagram:
            page["instagram_business_account"] = {"id": IG, "username": "almaty_agro_export"}
        return page

    @staticmethod
    def reply(data):
        return Reply(json.dumps(data).encode())


@pytest.fixture
def meta(monkeypatch, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path / "media"
    settings.META_URL = "https://graph.test/v24.0"
    fake = FakeMeta()
    monkeypatch.setattr(instagram.urllib.request, "urlopen", fake)
    monkeypatch.setattr(instagram, "_fetch", fake)
    monkeypatch.setattr(service.time, "sleep", lambda seconds: None)
    return fake


@pytest.fixture
def staff(make_user):
    return {
        "m1": make_user(email="m1@example.kz", role=Role.MANAGER, first_name="Тимур"),
        "head": make_user(email="head@example.kz", role=Role.SALES_HEAD),
        "boss": make_user(email="boss@example.kz", role=Role.PLATFORM_OWNER),
    }


def login(client, user):
    client.logout()
    do_login(client, email=user.email)


def new_account(client, staff):
    login(client, staff["head"])
    body = {"kind": "instagram", "title": "Instagram компании", "owner_id": staff["m1"].pk}
    return post_json(client, f"{CHAT}/channels", body)


# --- Модуль instagram: только HTTP -------------------------------------------------------


def test_account_from_page_token_and_from_system_user_token(meta):
    link = instagram.account(TOKEN)
    assert link == {"page_id": PAGE, "token": TOKEN, "ig_id": IG, "username": "almaty_agro_export"}
    # Токен системного пользователя: страница и её токен приходят из /me/accounts.
    meta.page_token = False
    link = instagram.account(TOKEN)
    assert (link["page_id"], link["token"], link["ig_id"]) == (PAGE, "page-of-user", IG)
    # Страница без Instagram — понятная ошибка.
    meta.page_token, meta.has_instagram = True, False
    with pytest.raises(instagram.InstagramError) as problem:
        instagram.account(TOKEN)
    assert problem.value.code == "ig_no_account"


def test_secret_signs_requests(meta):
    instagram.account(TOKEN, "app-secret")
    method, path, _, query = meta.requests[0]
    assert (method, path) == ("GET", "me")
    # Подпись — HMAC токена секретом; сам секрет в запрос не идёт.
    assert query["appsecret_proof"] == instagram._proof(TOKEN, "app-secret")
    assert len(query["appsecret_proof"]) == 64 and "app-secret" not in str(meta.requests)
    instagram.account(TOKEN)
    assert "appsecret_proof" not in meta.requests[-1][3]


def test_fetch_reads_only_changed_conversations_and_new_messages(meta):
    now = timezone.now()
    meta.message("Старое", at=now - timedelta(hours=2))
    meta.message("Сколько стоит глазурь?", at=now - timedelta(minutes=1))
    meta.message("Отвечу через 5 минут", at=now - timedelta(seconds=30), mine=True)
    meta.message("", at=now - timedelta(seconds=20), files=[
        {"mime_type": "image/jpeg", "image_data": {"url": PHOTO}},
        {"mime_type": "text/plain"},  # вложение без ссылки система пропускает
    ])  # fmt: skip
    link = instagram.account(TOKEN)
    found = instagram.fetch(link, since=(now - timedelta(hours=1)).timestamp())
    assert [(e["text"], e["from_me"], e["chat_id"], e["name"]) for e in found["events"]] == [
        ("Сколько стоит глазурь?", False, BUYER, BUYER_NAME),
        ("Отвечу через 5 минут", True, BUYER, BUYER_NAME),
        ("", False, BUYER, BUYER_NAME),
    ]
    assert found["events"][2]["files"] == [{"url": PHOTO, "mime": "image/jpeg", "name": ""}]
    assert found["until"] == pytest.approx((now - timedelta(seconds=20)).timestamp(), abs=1)
    # Беседа не менялась после since: сообщения система не спрашивает.
    calls = len(meta.requests)
    assert instagram.fetch(link, since=now.timestamp())["events"] == []
    assert len(meta.requests) == calls + 1  # только список бесед


def test_probe_reads_the_account_and_prints_no_text_and_no_token(meta, monkeypatch):
    now = timezone.now()
    meta.message("Сколько стоит глазурь?", at=now - timedelta(hours=1))
    meta.message("Отвечу через 5 минут", at=now - timedelta(minutes=30), mine=True)
    meta.message("", at=now - timedelta(minutes=10), files=[
        {"mime_type": "image/jpeg", "image_data": {"url": PHOTO}},
    ])  # fmt: skip
    monkeypatch.setenv("IG_PROBE_TOKEN", TOKEN)
    out = io.StringIO()
    call_command("instagram_probe", "--days", "1", stdout=out)
    text = out.getvalue()
    assert f"Аккаунт: @almaty_agro_export, страница {PAGE}." in text
    assert "бесед 1, сообщений 3: входящих 2, своих 1." in text
    assert "Хост файла: lookaside.fbsbx.com — Meta." in text
    # Проба только читает: ни текста клиента, ни токена в выводе, ни отправки, ни скачивания.
    assert "глазурь" not in text and TOKEN not in text
    assert {method for method, *_ in meta.requests} == {"GET"}
    assert meta.sent == [] and meta.downloads == 0


def test_probe_needs_a_token_and_flags_a_meta_refusal_and_a_foreign_file_host(meta, monkeypatch):
    monkeypatch.delenv("IG_PROBE_TOKEN", raising=False)
    with pytest.raises(CommandError, match="IG_PROBE_TOKEN"):
        call_command("instagram_probe")
    monkeypatch.setenv("IG_PROBE_TOKEN", TOKEN)
    with pytest.raises(CommandError, match="от 1 до 60"):
        call_command("instagram_probe", "--days", "0")
    meta.error = ("me", lambda: failure(400, {"code": 190, "message": "token expired"}))
    with pytest.raises(CommandError, match="ig_token"):
        call_command("instagram_probe")
    meta.error = None
    meta.message("", at=timezone.now() - timedelta(minutes=5), files=[
        {"mime_type": "image/jpeg", "image_data": {"url": "https://files.example.com/a.jpg"}},
    ])  # fmt: skip
    out = io.StringIO()
    with pytest.raises(CommandError, match="files.example.com"):
        call_command("instagram_probe", stdout=out)
    assert "Хост файла: files.example.com — чужой" in out.getvalue()


def test_meta_errors_get_system_codes():
    cases = [
        (401, {"code": 190}, "ig_token", False),
        (400, {"code": 190, "error_subcode": 463}, "ig_token", False),
        (400, {"code": 4}, "ig_busy", True),
        (429, {}, "ig_busy", True),
        (400, {"code": 10, "error_subcode": 2534022}, "ig_window", False),
        (500, {"code": 1}, "ig_down", True),
        (400, {"code": 100, "message": "Invalid parameter"}, "ig_refused", False),
    ]
    for status, error, code, retry in cases:
        problem = instagram._problem(status, json.dumps({"error": error}).encode())
        assert (problem.code, problem.retry) == (code, retry), error
    assert instagram._problem(502, b"<html>").code == "ig_down"


def test_text_longer_than_1000_signs_is_not_sent(meta):
    link = instagram.account(TOKEN)
    with pytest.raises(instagram.InstagramError) as problem:
        instagram.send_text(link, BUYER, "а" * 1001)
    assert problem.value.code == "ig_too_long" and meta.sent == []
    assert instagram.send_text(link, BUYER, "а" * 1000).startswith("m_")


@pytest.mark.parametrize(
    "url",
    [
        "http://lookaside.fbsbx.com/ig_messaging_cdn/?asset_id=1",
        "https://cdn.test/photo.jpg",
        "https://lookaside.fbsbx.com.evil.test/ig_messaging_cdn/",
        "https://evilfbsbx.com/photo.jpg",
        "https://user@lookaside.fbsbx.com/photo.jpg",
        "https://lookaside.fbsbx.com:8443/photo.jpg",
        "https://192.168.1.5/photo.jpg",
        "https://[::1/photo.jpg",
    ],
)
def test_download_opens_only_meta_hosts(meta, url):
    """T41: ссылку присылает событие из сети — чужой адрес сервер не открывает вовсе."""
    with pytest.raises(instagram.InstagramError) as problem:
        instagram.download(url)
    assert problem.value.code == "ig_file" and meta.downloads == 0


def test_redirect_goes_only_to_a_meta_host():
    """lookaside.fbsbx.com отдаёт файл перенаправлением на CDN Meta; на чужой адрес — отказ."""
    handler, request = instagram._MetaRedirect(), urllib.request.Request(PHOTO)
    cdn = "https://scontent-ams2-1.cdninstagram.com/v/t51/photo.jpg?oh=1"
    assert handler.redirect_request(request, None, 302, "Found", {}, cdn).full_url == cdn
    with pytest.raises(instagram.InstagramError):
        handler.redirect_request(request, None, 302, "Found", {}, "http://10.0.0.5/admin")


def test_download_takes_only_https_and_limits_size(meta, monkeypatch):
    with pytest.raises(instagram.InstagramError):
        instagram.download(PHOTO.replace("https://", "http://"))
    assert instagram.download(PHOTO) == (b"\xff\xd8probe-jpeg", "image/jpeg")
    monkeypatch.setattr(instagram, "MAX_FILE", 4)
    with pytest.raises(instagram.InstagramError) as problem:
        instagram.download(PHOTO)
    assert problem.value.code == "ig_file"


# --- Instagram в системе ------------------------------------------------------------------


def test_head_adds_instagram_and_connect_needs_the_page_token(client, staff, meta):
    made = new_account(client, staff)
    assert made.status_code == 200, made.content
    data = made.json()
    assert (data["kind"], data["state"], data["ig_username"]) == ("instagram", "new", "")
    channel = Channel.objects.get()
    assert channel.code == f"ig{channel.pk}"
    # Токена нет: подключение называет причину.
    failed = post_json(client, f"{CHAT}/channels/{channel.pk}/connect").json()
    assert (failed["state"], failed["link_error"]) == ("failed", "ig_no_token")
    vault.set_value("meta_page_token", TOKEN, actor=staff["boss"])
    connected = post_json(client, f"{CHAT}/channels/{channel.pk}/connect").json()
    assert (connected["state"], connected["link_error"], connected["ig_username"]) == (
        "working", "", "almaty_agro_export")  # fmt: skip
    channel.refresh_from_db()
    assert (channel.ig_page_id, channel.ig_account_id) == (PAGE, IG)
    assert channel.ig_read_at is not None
    # Токен не попал ни в ответ, ни в журнал.
    assert TOKEN not in json.dumps(connected)
    assert all(TOKEN not in str(row.data) for row in AuditLog.objects.all())
    # QR-кода у Instagram нет, рассылки WhatsApp с него не идут.
    answer = client.get(f"{CHAT}/channels/{channel.pk}/qr")
    assert (answer.status_code, answer.json()) == (422, {"error": "not_in_instagram"})
    assert service.mailing_channels() == []


@pytest.fixture
def account(client, staff, meta):
    vault.set_value("meta_page_token", TOKEN, actor=staff["boss"])
    channel_id = new_account(client, staff).json()["id"]
    post_json(client, f"{CHAT}/channels/{channel_id}/connect")
    return Channel.objects.get(pk=channel_id)


def test_poll_stores_new_messages_once_and_makes_a_lead(client, staff, meta, account):
    now = timezone.now()
    meta.message("До подключения", at=now - timedelta(hours=1))
    meta.message("Есть ли глазурь?", at=now + timedelta(seconds=5))
    photo = {"mime_type": "image/jpeg", "image_data": {"url": PHOTO}}
    meta.message("", at=now + timedelta(seconds=6), files=[photo])
    meta.message("Да, есть", at=now + timedelta(seconds=7), mine=True)  # ответ с телефона
    service._instagram_job({})
    dialog = Dialog.objects.get()
    assert (dialog.chat_id, dialog.phone, dialog.title, dialog.channel) == (
        BUYER, "", BUYER_NAME, account)  # fmt: skip
    rows = list(dialog.messages.order_by("sent_at", "id"))
    assert [(m.kind, m.direction, m.origin, m.text) for m in rows] == [
        ("text", "in", "client", "Есть ли глазурь?"),
        ("image", "in", "client", ""),
        ("text", "out", "phone", "Да, есть"),
    ]
    assert rows[1].media_path and rows[1].media_mime == "image/jpeg"
    card = Client.objects.get()
    assert (card.name, card.note) == (f"@{BUYER_NAME}", f"Instagram: @{BUYER_NAME}")
    lead = Deal.objects.get()
    assert (lead.client, lead.owner, lead.source, lead.funnel) == (
        card, staff["m1"], "instagram", "new_client")  # fmt: skip
    read_at = Channel.objects.get().ig_read_at
    assert read_at >= now + timedelta(seconds=6)
    # Повтор прохода с перекрытием не пишет дублей и не качает файл снова.
    Channel.objects.update(ig_read_at=now)
    assert meta.downloads == 1
    service._instagram_job({})
    assert (Message.objects.count(), Client.objects.count(), Deal.objects.count()) == (3, 1, 1)
    assert meta.downloads == 1
    # Диалог Instagram — лид: фильтр «Лиды» его показывает.
    login(client, staff["m1"])
    leads = client.get(f"{CHAT}/dialogs", {"kind": "leads"}).json()["items"]
    assert [(row["id"], row["channel_kind"], row["lead"]) for row in leads] == [
        (dialog.pk, "instagram", True)
    ]


def test_long_meta_number_does_not_stop_reading(client, staff, meta, account):
    """Номер сообщения у Meta — около 160 знаков, у файла ещё «#1»: база отказывала (T62).
    Там же знаки, которые база не хранит."""
    photo = {"mime_type": "image/jpeg", "image_data": {"url": PHOTO}}
    meta.message("Вот\0 фото \ud83d", at=timezone.now() + timedelta(seconds=5), files=[photo])
    number = meta.conversations["c_1"]["messages"][0]["id"] = "aWdf" + "Z" * 180
    service._instagram_job({})
    assert Channel.objects.get().link_error == ""
    assert {m.remote_id.removeprefix(number) for m in Message.objects.all()} == {"", "#1"}
    assert Message.objects.get(kind="text").text == "Вот фото ?"


@pytest.fixture
def talk(client, staff, meta, account):
    meta.message("Есть ли глазурь?", at=timezone.now() + timedelta(seconds=5))
    service._instagram_job({})
    Channel.objects.update(mode="send")
    login(client, staff["m1"])
    return Dialog.objects.get()


def test_manager_reply_goes_to_instagram_once(client, staff, meta, talk):
    url = f"{CHAT}/dialogs/{talk.pk}/send"
    data = post_json(client, url, {"text": "Да, глазурь есть. Какой объём нужен?"}).json()
    assert data["status"] == "queued"
    assert jobs.work_once(timezone.now() + timedelta(minutes=5)) is True
    assert meta.sent == [{"recipient": {"id": BUYER},
                          "message": {"text": "Да, глазурь есть. Какой объём нужен?"}}]  # fmt: skip
    actions = [body["sender_action"] for _, _, body, _ in meta.requests if "sender_action" in body]
    assert actions == ["mark_seen", "typing_on"]
    row = Message.objects.get(pk=data["id"])
    assert (row.status, row.remote_id) == ("sent", "m_2")
    assert talk.messages.get(direction="in").status == "read"
    # Своё сообщение приходит назад при опросе: система его не повторяет.
    Channel.objects.update(ig_read_at=timezone.now() - timedelta(minutes=1))
    service._instagram_job({})
    assert talk.messages.filter(direction="out").count() == 1


def test_instagram_takes_only_short_text(client, staff, meta, talk):
    url = f"{CHAT}/dialogs/{talk.pk}/send"
    answer = post_json(client, url, {"text": "а" * 1001})
    assert (answer.status_code, answer.json()) == (422, {"error": "ig_too_long"})
    incoming = talk.messages.get(direction="in")
    answer = post_json(client, f"{CHAT}/messages/{incoming.pk}/react", {"emoji": "👍"})
    assert (answer.status_code, answer.json()) == (422, {"error": "not_in_instagram"})
    card = {"name": "Тимур", "phone": "+77011234567"}
    answer = post_json(client, f"{CHAT}/dialogs/{talk.pk}/send-contact", card)
    assert (answer.status_code, answer.json()) == (422, {"error": "not_in_instagram"})
    # Файл в Instagram не уходит: правило стоит в общей функции исходящих.
    with pytest.raises(service.ApiProblem) as problem:
        service.send_file(staff["m1"], talk.pk, name="прайс.pdf", data=b"%PDF-probe")
    assert problem.value.code == "not_in_instagram"
    assert talk.messages.filter(direction="out").count() == 0
    assert service.reply_rules(talk) == {"max_text": 1000, "files": False}


def test_long_text_and_files_still_go_to_whatsapp(db):
    """Отрицательная проверка: правила Instagram не трогают WhatsApp и почту."""
    for kind in ("whatsapp", "email"):
        number = Channel.objects.create(code=f"x{kind}", title="Номер", kind=kind)
        dialog = Dialog.objects.create(channel=number, chat_id=f"{kind}-1")
        assert service.reply_rules(dialog) == {"max_text": None, "files": True}
        service._instagram_rules(dialog, "а" * 1500, {"kind": "image", "media_path": "x.jpg"})


def test_own_reply_with_a_long_number_is_not_stored_twice(client, staff, meta, talk):
    """Номер отправленного резался до 160 знаков: при чтении своё сообщение не узнавалось и
    вставало в диалог второй раз (T62)."""
    meta.tail = "Z" * 180
    data = post_json(client, f"{CHAT}/dialogs/{talk.pk}/send", {"text": "Глазурь есть"}).json()
    assert jobs.work_once(timezone.now() + timedelta(minutes=5)) is True
    assert Message.objects.get(pk=data["id"]).remote_id == f"m_2{meta.tail}"
    service._instagram_job({})
    assert talk.messages.filter(direction="out").count() == 1


def test_reply_after_24_hours_fails_and_lost_link_is_unsure(client, staff, meta, talk):
    url = f"{CHAT}/dialogs/{talk.pk}/send"
    later = timezone.now() + timedelta(minutes=5)
    first = post_json(client, url, {"text": "Первое"}).json()
    meta.error = (f"{PAGE}/messages", lambda: failure(400, {"code": 10, "error_subcode": 2534022}))
    jobs.work_once(later)
    row = Message.objects.get(pk=first["id"])
    assert (row.status, row.fail_code) == ("failed", "ig_window")
    second = post_json(client, url, {"text": "Второе"}).json()
    meta.error = (f"{PAGE}/messages", lambda: urllib.error.URLError("reset"))
    jobs.work_once(later)
    row = Message.objects.get(pk=second["id"])
    assert (row.status, row.fail_code) == ("unsure", "send_unsure")
    assert meta.sent == []


def test_rejected_token_stops_reading_and_busy_meta_does_not(client, staff, meta, account):
    meta.error = ("conversations", lambda: failure(400, {"code": 190}))
    with pytest.raises(jobs.Failed):
        service._instagram_job({})
    channel = Channel.objects.get()
    assert (channel.state, channel.link_error) == ("failed", "ig_token")
    assert channel.lost_at is not None
    Channel.objects.update(state="working", lost_at=None)
    meta.error = ("conversations", lambda: failure(400, {"code": 4}))
    with pytest.raises(jobs.Failed):
        service._instagram_job({})
    channel = Channel.objects.get()
    assert channel.state == "working" and channel.lost_at is not None  # сообщения не приходят (T62)
    meta.error = None
    service._instagram_job({})
    assert Channel.objects.get().lost_at is None
    # Токен другого аккаунта: старые диалоги принадлежат прежнему аккаунту.
    meta.error = None
    Channel.objects.update(ig_account_id="999")
    with pytest.raises(jobs.Failed):
        service._instagram_job({})
    assert Channel.objects.get().link_error == "ig_other_account"


def test_agent_knows_the_instagram_limit(db):
    text = prompt.system("", max_text=1000)
    assert "не длиннее 1000 знаков" in text
    assert "не длиннее" not in prompt.system("")


def test_own_message_still_sending_is_not_stored_twice(client, staff, meta, talk):
    """Опрос пришёл, пока задание отправки ждёт id от Meta: сообщение пишет только задание."""
    waiting = Message.objects.create(dialog=talk, remote_id="local-1", direction="out",
                                     origin="system", text="Цена 2400 тенге", status="pending",
                                     sent_at=timezone.now())  # fmt: skip
    meta.message("Цена 2400 тенге", at=timezone.now() + timedelta(seconds=10), mine=True)
    service._instagram_job({})
    assert list(talk.messages.filter(direction="out").values_list("pk", flat=True)) == [waiting.pk]


def test_manager_draft_for_instagram_has_no_files_and_knows_the_limit(
    client, staff, meta, talk, monkeypatch
):
    """Черновик по кнопке менеджера идёт тем же правилом канала, что и ответ агента."""
    from apps.agent import llm
    from apps.agent import service as agent

    seen = {}

    def model(system, user, **options):
        seen["system"], seen["user"] = system, user
        return llm.Answer('{"action": "draft", "text": "Да, есть", "note": "Лид"}', 10, 5)

    monkeypatch.setattr(agent.llm, "complete", model)
    monkeypatch.setattr(agent.runner, "offer_files", lambda said: [object()])
    vault.set_value("ai_key", "sk-probe", actor=staff["boss"])
    agent.set_policy({"drafts_on": True}, actor=staff["boss"])
    draft = agent.make(staff["m1"], talk.pk)
    assert draft.text == "Да, есть"
    assert "не длиннее 1000 знаков" in seen["system"]
    assert "# Файлы базы" not in seen["user"]


def test_order_message_skips_the_instagram_dialog(db):
    # Instagram пускает сообщение только 24 часа после клиента (S71). Автосообщение заказа
    # идёт туда, где клиент писал последним, но только на номер или ящик рассылки (S75).
    card = Client.objects.create(name="Асель", name_key="асель")
    moment = timezone.now() - timedelta(days=3)
    for kind, delay in (("whatsapp", 0), ("instagram", 1)):
        number = Channel.objects.create(code=f"x{kind}", title=kind, kind=kind, mode="send")
        talk = Dialog.objects.create(channel=number, chat_id=f"{kind}-1", client=card,
                                     last_at=moment + timedelta(days=delay))  # fmt: skip
        Message.objects.create(dialog=talk, remote_id=f"R{kind}", direction="in",
                               origin="client", text="Здравствуйте",
                               sent_at=moment + timedelta(days=delay))  # fmt: skip
    found = Dialog.objects.get(pk=service.client_dialog(card.pk))
    assert found.channel.kind == "whatsapp"
