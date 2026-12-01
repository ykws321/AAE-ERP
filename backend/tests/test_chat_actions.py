"""Действия с сообщением (S29): ответ с цитатой, реакции, правка, удаление у всех,
закрепление, избранное, заметка клиента и пересылка."""

from datetime import timedelta
from pathlib import Path

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from apps.accounts.roles import ACTIONS
from apps.audit.models import AuditLog
from apps.channels import gateway, service
from apps.channels.models import Channel, Dialog, Message
from apps.clients.models import Client
from apps.jobs import service as jobs

from . import test_channels as base
from .conftest import post_json

CHAT, JID, PNG = base.CHAT, base.JID, base.PNG
login, hook, upsert, later = base.login, base.hook, base.upsert, base.later
# Фикстуры общего файла: шлюз для тестов, сотрудники и настройки шлюза.
gateway_settings, gw, staff = base.gateway_settings, base.gw, base.staff
OTHER = "77015556677@s.whatsapp.net"


def sent_out(client, dialog, text="Добрый день", next_id="OUT-1", gw=None):
    """Сообщение компании из системы, которое уже ушло в WhatsApp."""
    gw.next_id = next_id
    row = post_json(client, f"{CHAT}/dialogs/{dialog.pk}/send", {"text": text}).json()
    assert jobs.work_once(later()) is True
    message = Message.objects.get(pk=row["id"])
    assert message.remote_id == next_id and message.status == "sent"
    return message


def feed(client, dialog):
    return client.get(f"{CHAT}/dialogs/{dialog.pk}/messages").json()


def item(client, dialog, message):
    return next(row for row in feed(client, dialog)["items"] if row["id"] == message.pk)


@pytest.fixture
def chat(client, staff, gw):
    """Номер в режиме отправки и диалог: клиент написал «Здравствуйте» (IN-1)."""
    channel, dialog, _ = base.open_dialog(client, staff)
    return channel, dialog, Message.objects.get(remote_id="IN-1")


# --- Шлюз: формы событий и запросов ----------------------------------------------------


def protocol(key, **fields):
    return {"event": "messages.edited", "instance": "wa1", "data": {"key": key, **fields}}


def test_parse_reads_reactions_edits_deletes_and_quotes():
    like = {"reactionMessage": {"key": {"id": "IN-1"}, "text": "👍"}}
    reaction = upsert("wa1", "R1", message=like)
    assert gateway.parse(reaction)[1] == [
        {"type": "reaction", "chat_id": JID, "remote_id": "IN-1", "from_me": False, "emoji": "👍"}
    ]
    taken = upsert("wa1", "R2", from_me=True,
                   message={"reactionMessage": {"key": {"id": "IN-1"}, "text": ""}})  # fmt: skip
    assert gateway.parse(taken)[1][0] | {} == {
        "type": "reaction", "chat_id": JID, "remote_id": "IN-1", "from_me": True, "emoji": ""
    }  # fmt: skip
    group = upsert("wa1", "R3", "120363@g.us",
                   message={"reactionMessage": {"key": {"id": "IN-1"}, "text": "👍"}})  # fmt: skip
    assert gateway.parse(group)[1] == []
    no_target = upsert("wa1", "R4", message={"reactionMessage": {"key": {}, "text": "👍"}})
    assert gateway.parse(no_target)[1] == []

    key = {"remoteJid": JID, "fromMe": False, "id": "IN-1"}
    edit = protocol(key, type="MESSAGE_EDIT", editedMessage={"conversation": "Новый текст"})
    assert gateway.parse(edit)[1] == [{"type": "edited", "chat_id": JID, "remote_id": "IN-1",
                                       "from_me": False, "text": "Новый текст"}]  # fmt: skip
    caption = protocol(key, type=14, editedMessage={"imageMessage": {"caption": "Подпись"}})
    assert gateway.parse(caption)[1][0]["text"] == "Подпись"
    for kind in ("REVOKE", 0):
        assert gateway.parse(protocol(key, type=kind))[1] == [
            {"type": "deleted", "chat_id": JID, "remote_id": "IN-1", "from_me": False}
        ]
    # Другие протокольные сообщения идут тем же событием: в ленту они не идут.
    assert gateway.parse(protocol(key, type="EPHEMERAL_SETTING"))[1] == []
    assert gateway.parse(protocol(key))[1] == []
    assert gateway.parse(protocol({"remoteJid": JID}, type="REVOKE"))[1] == []

    gone = {"remoteJid": JID, "fromMe": True, "id": "OUT-1", "status": "DELETED"}
    phone = {"event": "messages.delete", "instance": "wa1", "data": gone}
    assert gateway.parse(phone)[1] == [
        {"type": "deleted", "chat_id": JID, "remote_id": "OUT-1", "from_me": True}
    ]
    # Удаление через шлюз: id — номер строки шлюза, номер сообщения лежит в key.
    target = {"remoteJid": JID, "fromMe": True, "id": "OUT-2"}
    api = {"event": "messages.delete", "instance": "wa1", "data": {"id": "row-77", "key": target}}
    assert gateway.parse(api)[1][0]["remote_id"] == "OUT-2"
    lost = {"event": "messages.delete", "instance": "wa1", "data": {"id": "row-78"}}
    assert gateway.parse(lost)[1] == []

    answer = upsert("wa1", "IN-2", message={"extendedTextMessage": {
        "text": "Да", "contextInfo": {"stanzaId": "OUT-1", "isForwarded": True}}})  # fmt: skip
    event = gateway.parse(answer)[1][0]
    assert (event["reply_to"], event["forwarded"], event["text"]) == ("OUT-1", True, "Да")
    answer["data"]["message"] = {"conversation": "Нет"}
    answer["data"]["contextInfo"] = {"stanzaId": "OUT-2"}
    event = gateway.parse(answer)[1][0]
    assert (event["reply_to"], event["forwarded"]) == ("OUT-2", False)
    plain = gateway.parse(upsert("wa1", "IN-3"))[1][0]
    assert (plain["reply_to"], plain["forwarded"]) == ("", False)


def test_gateway_sends_quotes_reactions_edits_and_deletes(monkeypatch, settings):
    sent = {"key": {"remoteJid": JID, "fromMe": True, "id": "OUT-5"}}
    http = base.FakeHttp({"/message/sendText/wa1": sent, "/message/sendMedia/wa1": sent,
                          "/message/sendWhatsAppAudio/wa1": sent, "/message/sendReaction/wa1": {},
                          "/chat/updateMessage/wa1": {}, "/chat/deleteMessageForEveryone/wa1": {},
                          "/message/sendReaction/wa2": 400})  # fmt: skip
    monkeypatch.setattr(gateway.urllib.request, "urlopen", http)
    quoted = gateway.quote(JID, "IN-1", False, "Цена?")
    assert quoted == {"key": {"remoteJid": JID, "fromMe": False, "id": "IN-1"},
                      "message": {"conversation": "Цена?"}}  # fmt: skip
    gateway.send_text("wa1", JID, "10 000 тг", quoted=quoted)
    gateway.send_text("wa1", JID, "Без цитаты")
    gateway.send_media("wa1", JID, kind="image", mime="image/png", name="a.png", data=PNG,
                       quoted=quoted)  # fmt: skip
    gateway.send_voice("wa1", JID, b"OggS", quoted=quoted)
    bodies = [body for _, _, body, _ in http.requests]
    assert [body.get("quoted") for body in bodies] == [quoted, None, quoted, quoted]

    gateway.send_reaction("wa1", JID, "IN-1", False, "👍")
    gateway.edit_text("wa1", JID, "OUT-5", "Новый текст")
    gateway.delete_for_all("wa1", JID, "OUT-5")
    assert [(method, path, body) for method, path, body, _ in http.requests[4:]] == [
        ("POST", "/message/sendReaction/wa1",
         {"key": {"remoteJid": JID, "fromMe": False, "id": "IN-1"}, "reaction": "👍"}),
        ("POST", "/chat/updateMessage/wa1",
         {"number": JID, "text": "Новый текст",
          "key": {"remoteJid": JID, "fromMe": True, "id": "OUT-5"}}),
        ("DELETE", "/chat/deleteMessageForEveryone/wa1",
         {"id": "OUT-5", "remoteJid": JID, "fromMe": True}),
    ]  # fmt: skip
    with pytest.raises(gateway.GatewayError) as problem:
        gateway.send_reaction("wa2", JID, "IN-1", False, "")
    assert problem.value.status == 400
    assert "MESSAGES_EDITED" in gateway.HOOK_EVENTS and "MESSAGES_DELETE" in gateway.HOOK_EVENTS


# --- Действия собеседника через шлюз ------------------------------------------------------


def test_client_reacts_edits_and_deletes(client, staff, gw, chat):
    channel, dialog, first = chat

    def change(row):
        assert hook(client, row).status_code == 200

    react = {"reactionMessage": {"key": {"id": "IN-1"}, "text": "❤️"}}
    change(upsert(channel.code, "R1", message=react))
    first.refresh_from_db()
    assert first.reactions == {"client": "❤️"}
    assert Message.objects.count() == 1  # реакция — не сообщение ленты
    phone = {"reactionMessage": {"key": {"id": "IN-1"}, "text": "👍"}}
    change(upsert(channel.code, "R2", from_me=True, message=phone))
    first.refresh_from_db()
    assert first.reactions == {"client": "❤️", "company": "👍"}
    change(upsert(channel.code, "R3", message={"reactionMessage": {"key": {"id": "IN-1"},
                                                                   "text": ""}}))  # fmt: skip
    first.refresh_from_db()
    assert first.reactions == {"company": "👍"}

    key = {"remoteJid": JID, "fromMe": False, "id": "IN-1"}
    for text in ("Здравствуйте, нужна гречка", "Здравствуйте, нужен рис"):
        row = protocol(key, type="MESSAGE_EDIT", editedMessage={"conversation": text})
        change(row | {"instance": channel.code})
    first.refresh_from_db()
    # Первый текст система хранит после 2 правок.
    assert (first.text, first.original_text) == ("Здравствуйте, нужен рис", "Здравствуйте")
    assert first.edited_at is not None
    assert Dialog.objects.get().last_text == "Здравствуйте, нужен рис"

    change(protocol(key, type="REVOKE") | {"instance": channel.code})
    first.refresh_from_db()
    # Текст остаётся в системе: лента показывает метку «удалено».
    assert (first.deleted, first.text) == ("client", "Здравствуйте, нужен рис")
    row = item(client, dialog, first)
    assert (row["deleted"], row["edited"], row["original_text"]) == (
        "client", True, "Здравствуйте"
    )  # fmt: skip
    assert row["reactions"] == {"company": "👍"}

    # Сообщения нет в системе: событие мимо. Личный диалог система не трогает.
    stranger = {"remoteJid": JID, "fromMe": False, "id": "NOPE"}
    change(protocol(stranger, type="REVOKE") | {"instance": channel.code})
    Dialog.objects.update(is_personal=True)
    change(upsert(channel.code, "R4", message={"reactionMessage": {"key": {"id": "IN-1"},
                                                                   "text": "😂"}}))  # fmt: skip
    first.refresh_from_db()
    assert first.reactions == {"company": "👍"}


# --- Ответ с цитатой ----------------------------------------------------------------------


def test_reply_quotes_the_message(client, staff, gw, settings, chat):
    channel, dialog, first = chat
    url = f"{CHAT}/dialogs/{dialog.pk}/send"
    answer = post_json(client, url, {"text": "Есть", "reply_to": first.pk})
    assert answer.status_code == 200
    queued = Message.objects.get(pk=answer.json()["id"])
    assert queued.reply_to == first and answer.json()["quote"]["text"] == "Здравствуйте"
    assert jobs.work_once(later()) is True
    assert gw.quotes == [{"key": {"remoteJid": JID, "fromMe": False, "id": "IN-1"},
                          "message": {"conversation": "Здравствуйте"}}]  # fmt: skip
    # Сообщение из очереди ещё не в WhatsApp: цитата невозможна.
    waiting = post_json(client, url, {"text": "Второе"}).json()
    reply = post_json(client, url, {"text": "Третье", "reply_to": waiting["id"]})
    assert reply.status_code == 409 and reply.json() == {"error": "message_not_sent"}
    assert post_json(client, f"{CHAT}/messages/{waiting['id']}/cancel", {}).status_code == 200

    # Файл и голосовое тоже отвечают с цитатой. Ответ своему сообщению: fromMe.
    upload = SimpleUploadedFile("photo.png", PNG, content_type="image/png")
    client.post(f"{CHAT}/dialogs/{dialog.pk}/send-file",
                {"file": upload, "reply_to": str(queued.pk)})  # fmt: skip
    gw.next_id = "OUT-2"
    assert jobs.work_once(later()) is True
    voice = SimpleUploadedFile("voice.ogg", b"OggS" + b"\0" * 40, content_type="audio/ogg")
    assert client.post(f"{CHAT}/dialogs/{dialog.pk}/send-voice",
                       {"file": voice, "reply_to": str(first.pk)}).status_code == 200  # fmt: skip
    gw.next_id = "OUT-3"
    assert jobs.work_once(later()) is True
    assert gw.quotes[1]["key"] == {"remoteJid": JID, "fromMe": True, "id": "OUT-1"}
    assert gw.quotes[1]["message"] == {"conversation": "Есть"}
    assert gw.quotes[2]["key"]["id"] == "IN-1"

    # Чужой диалог и звонок: ответа с цитатой нет.
    hook(client, upsert(channel.code, "IN-9", OTHER, name="Берик"))
    other = Message.objects.get(remote_id="IN-9")
    assert post_json(client, url, {"text": "x", "reply_to": other.pk}).status_code == 404
    Message.objects.filter(pk=other.pk).update(dialog=dialog, kind="call")
    refused = post_json(client, url, {"text": "x", "reply_to": other.pk})
    assert refused.json() == {"error": "cannot_reply"}

    # Ответ клиента с цитатой: система связывает его с сообщением компании.
    reply_in = upsert(channel.code, "IN-5", message={"extendedTextMessage": {
        "text": "Беру", "contextInfo": {"stanzaId": "OUT-1"}}})  # fmt: skip
    hook(client, reply_in)
    taken = Message.objects.get(remote_id="IN-5")
    assert taken.reply_to == queued
    assert item(client, dialog, taken)["quote"]["text"] == "Есть"


# --- Реакция, правка и удаление компании ----------------------------------------------------


@pytest.mark.parametrize(
    ("emoji", "good"),
    [("👍", True), ("❤️", True), ("👍🏽", True), ("1️⃣", True), ("👨‍👩‍👧", True), ("", True),
     ("ok", False), ("a👍", False), ("👍 ", False), ("\x00👍", False), ("1", False),
     ("👍" * 17, False)],
)  # fmt: skip
def test_reaction_is_an_emoji(emoji, good):
    assert service._good_emoji(emoji) is good


def test_company_reacts_edits_and_deletes(client, staff, gw, chat):
    channel, dialog, first = chat
    url = f"{CHAT}/messages/{first.pk}"
    answer = post_json(client, f"{url}/react", {"emoji": "🙏"})
    assert answer.status_code == 200 and answer.json()["reactions"] == {"company": "🙏"}
    assert gw.actions == [("react", channel.code, JID, "IN-1", False, "🙏")]
    assert post_json(client, f"{url}/react", {"emoji": ""}).json()["reactions"] == {}
    bad = post_json(client, f"{url}/react", {"emoji": "ok"})
    assert bad.status_code == 422 and bad.json() == {"error": "bad_reaction"}

    mine = sent_out(client, dialog, gw=gw)
    edit = f"{CHAT}/messages/{mine.pk}/edit"
    answer = post_json(client, edit, {"text": "Добрый вечер"})
    assert answer.status_code == 200
    assert (answer.json()["text"], answer.json()["edited"]) == ("Добрый вечер", True)
    assert answer.json()["original_text"] == "Добрый день"
    assert gw.actions[-1] == ("edit", channel.code, JID, "OUT-1", "Добрый вечер")
    post_json(client, edit, {"text": "Добрый вечер!"})
    mine.refresh_from_db()
    assert (mine.text, mine.original_text) == ("Добрый вечер!", "Добрый день")
    assert Dialog.objects.get().last_text == "Добрый вечер!"
    # Тот же текст: запроса к шлюзу нет.
    count = len(gw.actions)
    assert post_json(client, edit, {"text": " Добрый вечер! "}).status_code == 200
    assert len(gw.actions) == count
    assert post_json(client, edit, {"text": "  "}).json() == {"error": "text_required"}
    refused = post_json(client, f"{url}/edit", {"text": "Чужое"})
    assert refused.status_code == 409 and refused.json() == {"error": "cannot_edit"}

    # Шлюз отклонил или не ответил: в системе прежний текст.
    gw.fail.add("action")
    answer = post_json(client, edit, {"text": "Не уйдёт"})
    assert answer.status_code == 502 and answer.json() == {"error": "action_refused"}
    gw.fail = {"action_down"}
    assert post_json(client, edit, {"text": "Не уйдёт"}).json() == {"error": "gateway_down"}
    gw.fail = set()
    mine.refresh_from_db()
    assert mine.text == "Добрый вечер!"

    Message.objects.filter(pk=mine.pk).update(sent_at=timezone.now() - timedelta(minutes=16))
    assert post_json(client, edit, {"text": "Поздно"}).json() == {"error": "edit_too_late"}

    delete = f"{CHAT}/messages/{mine.pk}/delete"
    answer = post_json(client, delete, {})
    assert answer.status_code == 200 and answer.json()["deleted"] == "company"
    assert gw.actions[-1] == ("delete", channel.code, JID, "OUT-1")
    mine.refresh_from_db()
    assert mine.text == "Добрый вечер!"  # текст остаётся в системе (limits.md, п. 1)
    assert post_json(client, edit, {"text": "x"}).json() == {"error": "message_deleted"}
    count = len(gw.actions)
    assert post_json(client, delete, {}).status_code == 200 and len(gw.actions) == count
    assert post_json(client, f"{url}/delete", {}).json() == {"error": "cannot_delete"}
    old = sent_out(client, dialog, "Старое", "OUT-2", gw=gw)
    Message.objects.filter(pk=old.pk).update(sent_at=timezone.now() - timedelta(days=3))
    late = post_json(client, f"{CHAT}/messages/{old.pk}/delete", {})
    assert late.json() == {"error": "delete_too_late"}

    # Сообщение в очереди ещё не в WhatsApp. Звонок без реакции.
    waiting = post_json(client, f"{CHAT}/dialogs/{dialog.pk}/send", {"text": "Ждёт"}).json()
    react = post_json(client, f"{CHAT}/messages/{waiting['id']}/react", {"emoji": "👍"})
    assert react.json() == {"error": "message_not_sent"}
    Message.objects.filter(pk=old.pk).update(kind="call")
    react = post_json(client, f"{CHAT}/messages/{old.pk}/react", {"emoji": "👍"})
    assert react.json() == {"error": "cannot_act_on_call"}

    # Номер в режиме «зеркало» только читает. Сотрудник чужого номера не видит сообщение.
    Channel.objects.update(mode="mirror")
    assert post_json(client, f"{url}/react", {"emoji": "👍"}).json() == {"error": "mirror_mode"}
    Channel.objects.update(mode="send")
    login(client, staff["m2"])
    assert post_json(client, f"{url}/react", {"emoji": "👍"}).status_code == 404

    # Журнал хранит факт действия. Текста правки в журнале нет.
    actions = list(AuditLog.objects.filter(action__startswith="chat.message_").values_list(
        "action", "data"))  # fmt: skip
    names = [name for name, _ in actions]
    assert names.count("chat.message_reacted") == 2 and names.count("chat.message_edited") == 2
    assert names.count("chat.message_deleted") == 1
    assert all("Добрый" not in str(data) for _, data in actions)


def test_gateway_event_before_the_answer_keeps_the_first_text(client, staff, gw, chat, monkeypatch):
    """Событие шлюза о правке пришло раньше ответа шлюза: первый текст не теряется."""
    channel, dialog, _ = chat
    mine = sent_out(client, dialog, gw=gw)

    def edit_with_echo(code, chat_id, remote_id, text):
        key = {"remoteJid": chat_id, "fromMe": True, "id": remote_id}
        row = protocol(key, type="MESSAGE_EDIT", editedMessage={"conversation": text})
        assert hook(client, row | {"instance": code}).status_code == 200

    monkeypatch.setattr(service.gateway, "edit_text", edit_with_echo)
    answer = post_json(client, f"{CHAT}/messages/{mine.pk}/edit", {"text": "Вечер"})
    assert answer.status_code == 200
    mine.refresh_from_db()
    assert (mine.text, mine.original_text) == ("Вечер", "Добрый день")


# --- Закрепление, избранное, заметка клиента -------------------------------------------------


def test_pin_star_and_note(client, staff, gw, chat, monkeypatch):
    channel, dialog, first = chat
    rows = [first] + [sent_out(client, dialog, f"Текст {n}", f"OUT-{n}", gw=gw) for n in (1, 2, 3)]
    for row in rows:
        assert post_json(client, f"{CHAT}/messages/{row.pk}/pin", {"on": True}).json()["pinned"]
    # 4-е закреплённое снимает самое старое: в диалоге 3 закреплённых, новые сверху.
    assert [row["id"] for row in feed(client, dialog)["pinned"]] == [r.pk for r in rows[:0:-1]]
    assert item(client, dialog, first)["pinned"] is False
    post_json(client, f"{CHAT}/messages/{rows[3].pk}/pin", {"on": False})
    assert [row["id"] for row in feed(client, dialog)["pinned"]] == [rows[2].pk, rows[1].pk]

    # Избранное — своё у каждого сотрудника.
    assert post_json(client, f"{CHAT}/messages/{first.pk}/star", {"on": True}).json()["starred"]
    data = feed(client, dialog)
    assert [row["id"] for row in data["starred"]] == [first.pk]
    assert item(client, dialog, first)["starred"] is True
    login(client, staff["head"])
    assert feed(client, dialog)["starred"] == [] and item(client, dialog, first)["starred"] is False
    login(client, staff["m1"])
    post_json(client, f"{CHAT}/messages/{first.pk}/star", {"on": False})
    assert feed(client, dialog)["starred"] == []

    # Заметка клиента: строки с датой идут в конец.
    note = f"{CHAT}/messages/{first.pk}/to-note"
    assert post_json(client, note, {}).status_code == 200
    post_json(client, f"{CHAT}/messages/{rows[1].pk}/to-note", {})
    lines = Client.objects.get(pk=dialog.client_id).note.splitlines()
    stamp = timezone.localtime(first.sent_at).strftime("%d.%m.%Y %H:%M")
    assert lines == [f"{stamp} Здравствуйте", lines[1]] and lines[1].endswith(" Текст 1")
    log = AuditLog.objects.filter(action="clients.updated").order_by("pk").last()
    assert log.data["fields"] == ["note"] and "Здравствуйте" not in str(log.data)
    monkeypatch.setitem(ACTIONS, "clients.edit", set())
    assert post_json(client, note, {}).json() == {"error": "forbidden"}
    monkeypatch.undo()
    Dialog.objects.update(client=None)
    assert post_json(client, note, {}).json() == {"error": "no_client"}


# --- Пересылка ---------------------------------------------------------------------------


def test_forward_copies_messages_to_dialogs(client, staff, gw, settings, chat):
    channel, dialog, first = chat
    hook(client, upsert(channel.code, "IN-2", OTHER, name="Берик"))
    second = Dialog.objects.get(chat_id=OTHER)
    upload = SimpleUploadedFile("photo.png", PNG, content_type="image/png")
    client.post(f"{CHAT}/dialogs/{dialog.pk}/send-file", {"file": upload, "caption": "Фото"})
    jobs.work_once(later())
    photo = Message.objects.get(kind="image")

    url = f"{CHAT}/messages/forward"
    answer = post_json(client, url, {"messages": [photo.pk, first.pk], "dialogs": [second.pk]})
    assert answer.status_code == 200
    assert answer.json() == [{"dialog": second.pk, "sent": 2, "error": ""}]
    copies = list(second.messages.filter(direction="out").order_by("id"))
    # Порядок как в ленте: сначала «Здравствуйте», потом фото.
    assert [(row.kind, row.text, row.forwarded) for row in copies] == [
        ("text", "Здравствуйте", True), ("image", "Фото", True)
    ]  # fmt: skip
    assert copies[1].media_path and copies[1].media_name == "photo.png"
    # Отмена копии не стирает файл оригинала.
    post_json(client, f"{CHAT}/messages/{copies[1].pk}/cancel", {})
    assert (Path(settings.MEDIA_ROOT) / photo.media_path).exists()

    # Компания пишет первой, а собеседник просил «стоп»: в этот диалог ничего не идёт.
    hook(client, upsert(channel.code, "OUT-P", "77019998877@s.whatsapp.net", from_me=True))
    third = Dialog.objects.get(chat_id="77019998877@s.whatsapp.net")
    service._stop(third)
    answer = post_json(client, url, {"messages": [first.pk], "dialogs": [third.pk, second.pk]})
    assert answer.json() == [{"dialog": third.pk, "sent": 0, "error": "client_stopped"},
                             {"dialog": second.pk, "sent": 1, "error": ""}]  # fmt: skip
    log = AuditLog.objects.filter(action="chat.messages_forwarded").order_by("pk").last()
    assert log.data == {"messages": [first.pk], "dialogs": [third.pk, second.pk], "sent": 1}

    # Проверки до первой отправки: ничего не встаёт в очередь.
    count = Message.objects.count()
    for body, code in (
        ({"messages": [], "dialogs": [second.pk]}, "bad_forward"),
        ({"messages": [first.pk], "dialogs": []}, "bad_forward"),
        ({"messages": [first.pk], "dialogs": [second.pk, 999999]}, "not_found"),
        ({"messages": [first.pk, 999999], "dialogs": [second.pk]}, "not_found"),
    ):
        refused = post_json(client, url, body)
        assert refused.json() == {"error": code}, body
    many = post_json(client, url, {"messages": [first.pk], "dialogs": list(range(1, 7))})
    assert many.status_code == 422
    # Личный диалог и номер без связи: отказ до первой отправки во все диалоги.
    Dialog.objects.filter(pk=third.pk).update(is_personal=True)
    refused = post_json(client, url, {"messages": [first.pk], "dialogs": [second.pk, third.pk]})
    assert refused.json() == {"error": "personal_dialog"}
    Dialog.objects.filter(pk=third.pk).update(is_personal=False)
    Channel.objects.update(state="failed")
    refused = post_json(client, url, {"messages": [first.pk], "dialogs": [second.pk]})
    assert refused.json() == {"error": "channel_offline"}
    Channel.objects.update(state="working")
    (Path(settings.MEDIA_ROOT) / photo.media_path).rename(Path(settings.MEDIA_ROOT) / "away")
    refused = post_json(client, url, {"messages": [photo.pk], "dialogs": [second.pk]})
    assert refused.json() == {"error": "no_file"}
    (Path(settings.MEDIA_ROOT) / "away").rename(Path(settings.MEDIA_ROOT) / photo.media_path)
    Message.objects.filter(pk=first.pk).update(deleted="client")
    refused = post_json(client, url, {"messages": [first.pk], "dialogs": [second.pk]})
    assert refused.json() == {"error": "message_deleted"}
    Message.objects.filter(pk=first.pk).update(deleted="", kind="call")
    refused = post_json(client, url, {"messages": [first.pk], "dialogs": [second.pk]})
    assert refused.json() == {"error": "cannot_forward"}
    Message.objects.filter(pk=photo.pk).update(media_path="")
    refused = post_json(client, url, {"messages": [photo.pk], "dialogs": [second.pk]})
    assert refused.json() == {"error": "cannot_forward"}
    assert Message.objects.count() == count


# --- Контакт -------------------------------------------------------------------------------

VCARD = (
    "BEGIN:VCARD\nVERSION:3.0\nN:Иван\nFN:Иван Петров\nORG:Пекарня «Колос»;\n"
    "item1.TEL;waid=77017654321:+7 701 765 43 21\nitem1.X-ABLabel:Celular\nEND:VCARD"
)


def test_parse_reads_contact_cards():
    card = {"contactMessage": {"displayName": "Иван", "vcard": VCARD}}
    single = upsert("wa1", "C1", message=card)
    event = gateway.parse(single)[1][0]
    assert (event["kind"], event["text"]) == ("contact", "")
    assert event["card"] == {"contacts": [
        {"name": "Иван", "phone": "+77017654321", "company": "Пекарня «Колос»"}
    ]}  # fmt: skip
    plain = "BEGIN:VCARD\nFN:Алия\nTEL;type=CELL:8 (701) 222-33-44\nEND:VCARD"
    many = {"contactsArrayMessage": {"displayName": "2 contacts", "contacts": [
        {"vcard": plain}, {"displayName": "Без телефона", "vcard": "BEGIN:VCARD\nEND:VCARD"},
        {"vcard": "BEGIN:VCARD\nEND:VCARD"}, "x"]}}  # fmt: skip
    event = gateway.parse(upsert("wa1", "C2", message=many))[1][0]
    assert event["card"] == {"contacts": [
        {"name": "Алия", "phone": "+77012223344", "company": ""},
        {"name": "Без телефона", "phone": "", "company": ""},
    ]}  # fmt: skip
    wide = "BEGIN:VCARD\nFN:Ли\nTEL:+７ ７０１ ２２２ ３３ ４４\nEND:VCARD"
    row = upsert("wa1", "C4", message={"contactMessage": {"vcard": wide}})
    assert gateway.parse(row)[1][0]["card"]["contacts"][0]["phone"] == "+77012223344"
    short = "BEGIN:VCARD\nFN:Короткий\nTEL:12345\nEND:VCARD"
    row = upsert("wa1", "C3", message={"contactMessage": {"vcard": short}})
    event = gateway.parse(row)[1][0]
    assert event["card"]["contacts"][0]["phone"] == ""  # не номер: телефона нет


def test_gateway_sends_a_contact_card(monkeypatch, settings):
    sent = {"key": {"remoteJid": JID, "fromMe": True, "id": "OUT-C"}}
    http = base.FakeHttp({"/message/sendContact/wa1": sent})
    monkeypatch.setattr(gateway.urllib.request, "urlopen", http)
    assert gateway.send_contact("wa1", JID, "Отдел продаж", "+77010000001", "AAE") == "OUT-C"
    assert gateway.send_contact("wa1", JID, "Тимур", "+77010000002") == "OUT-C"
    assert [body for _, _, body, _ in http.requests] == [
        {"number": JID, "contact": [{"fullName": "Отдел продаж", "wuid": "77010000001",
                                     "phoneNumber": "+77010000001", "organization": "AAE"}]},
        {"number": JID, "contact": [{"fullName": "Тимур", "wuid": "77010000002",
                                     "phoneNumber": "+77010000002"}]},
    ]  # fmt: skip


def test_employee_sends_and_forwards_a_contact(client, staff, gw, chat):
    channel, dialog, first = chat
    url = f"{CHAT}/dialogs/{dialog.pk}/send-contact"
    for body, code in (
        ({"name": " ", "phone": "+77010000001"}, "contact_name_required"),
        ({"name": "Склад", "phone": "12345"}, "bad_phone"),
        ({"name": "Склад", "phone": "8 727 250 00 00"}, "bad_phone"),  # городской: не WhatsApp
        ({"name": "С" * 121, "phone": "+77010000001"}, "too_long"),
    ):
        refused = post_json(client, url, body)
        assert (refused.status_code, refused.json()) == (422, {"error": code}), body
    answer = post_json(client, url, {"name": " Отдел  продаж ", "phone": "8 (701) 000-00-01",
                                     "company": "AAE"})  # fmt: skip
    assert answer.status_code == 200
    data = answer.json()
    assert (data["kind"], data["text"], data["status"]) == ("contact", "", "queued")
    assert data["contacts"] == [{"name": "Отдел продаж", "phone": "+77010000001", "company": "AAE"}]
    assert jobs.work_once(later()) is True
    assert gw.sent[-1] == (channel.code, JID, "contact", "Отдел продаж", "+77010000001", "AAE")
    assert Dialog.objects.get().last_kind == "contact"
    log = AuditLog.objects.filter(action="chat.contact_sent").get()
    assert "Отдел" not in str(log.data) and "7010000001" not in str(log.data)

    # Контакт от клиента: карточка в ленте, текст в заметку, пересылка 1 контакта.
    vcard = {"contactMessage": {"displayName": "Иван", "vcard": VCARD}}
    hook(client, upsert(channel.code, "IN-C", message=vcard))
    card = Message.objects.get(remote_id="IN-C")
    assert item(client, dialog, card)["contacts"][0]["phone"] == "+77017654321"
    assert post_json(client, f"{CHAT}/messages/{card.pk}/to-note", {}).status_code == 200
    assert Client.objects.get(pk=dialog.client_id).note.endswith(" Иван +77017654321")
    hook(client, upsert(channel.code, "IN-9", OTHER, name="Берик"))
    second = Dialog.objects.get(chat_id=OTHER)
    forward = {"messages": [card.pk], "dialogs": [second.pk]}
    assert post_json(client, f"{CHAT}/messages/forward", forward).json()[0]["sent"] == 1
    copy = second.messages.get(kind="contact")
    assert (copy.card, copy.forwarded) == (card.card, True)
    # Несколько контактов или контакт без телефона шлюз не отправит: пересылки нет.
    Message.objects.filter(pk=card.pk).update(card={"contacts": [{"name": "Без", "phone": ""}]})
    refused = post_json(client, f"{CHAT}/messages/forward", forward)
    assert refused.json() == {"error": "cannot_forward"}

    Channel.objects.update(mode="mirror")
    assert post_json(client, url, {"name": "Склад", "phone": "+77010000001"}).json() == {
        "error": "mirror_mode"
    }
