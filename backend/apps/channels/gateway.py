"""Свой шлюз WhatsApp: программа Evolution API в соседнем контейнере. Шлюз закрыт от интернета.

Модуль знает только HTTP шлюза и переводит его события в события системы. Правила лежат
в service.py. Источник имён и полей: документация Evolution API v2 (doc.evolution-api.com)
и исходный код шлюза версии 2.3.8 (whatsapp.baileys.service.ts, instance.controller.ts,
webhook.controller.ts, createJid.ts).

Событие системы — словарь с ключом type:
- state: состояние номера (state, phone);
- ack: статус доставки (remote_id, status);
- message: сообщение (remote_id, chat_id, phone, from_me, sent_at, name, text, kind, media);
- call: шаг звонка собеседника (remote_id, chat_id, phone, state, video, sent_at). Поля звонка:
  тип WACallEvent библиотеки Baileys (Types/Call.ts), шлюз шлёт его без изменений.
"""

import base64
import binascii
import hmac
import json
import logging
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from decimal import Decimal

from django.conf import settings
from django.utils import timezone

from apps.printing import service as printing
from config import net
from config.text import ascii_digits

# MESSAGES_SET: история чатов, которую WhatsApp отдаёт номеру при входе по QR-коду (D-061).
# MESSAGES_EDITED и MESSAGES_DELETE: правка и удаление сообщения у всех (S29).
HOOK_EVENTS = ["MESSAGES_UPSERT", "MESSAGES_UPDATE", "SEND_MESSAGE", "CONNECTION_UPDATE", "CALL",
               "MESSAGES_SET", "MESSAGES_EDITED", "MESSAGES_DELETE"]  # fmt: skip
# Удаление у всех приходит протокольным сообщением этого вида.
REVOKE = ("REVOKE", 0, "0")
log = logging.getLogger(__name__)
# Контактов в 1 сообщении система берёт не больше.
MAX_CONTACTS = 10
# Настройки номера в шлюзе. syncFullHistory: при входе WhatsApp отдаёт всю историю чатов.
SETTINGS = {
    "groupsIgnore": True,
    "rejectCall": False,
    "alwaysOnline": False,
    "readMessages": False,
    "readStatus": False,
    "syncFullHistory": True,
}
TIMEOUT = 30
# Отметка «прочитано» идёт перед отправкой: она не держит сообщение долго.
READ_TIMEOUT = 10
# Шлюз переводит голосовое в ogg/opus программой ffmpeg: запрос ждёт столько секунд сверх обычного.
CONVERT_TIMEOUT = 30
MAX_MEDIA_BYTES = 25 * 1024 * 1024
# Состояние соединения в шлюзе -> состояние номера в системе.
# «refused»: шлюз показал QR-код 30 раз и остановил вход.
STATES = {"open": "working", "connecting": "qr", "close": "stopped", "refused": "stopped"}
# Статус доставки в шлюзе -> статус сообщения в системе.
ACKS = {
    "ERROR": "failed",
    "PENDING": "pending",
    "SERVER_ACK": "sent",
    "DELIVERY_ACK": "delivered",
    "READ": "read",
    "PLAYED": "read",
}
# Собеседник-человек. Группы, статусы и каналы-рассылки система не читает.
STICKER = "Стикер"  # картинка вместо слов: имя в списке диалогов, а не текст клиента
PERSON = re.compile(r"^[\w.:-]+@(s\.whatsapp\.net|c\.us|lid)$")
PHONE_JID = re.compile(r"^(\d{10,15})(:\d+)?@(s\.whatsapp\.net|c\.us)$")
# Обёртки сообщения: настоящее сообщение лежит внутри.
WRAPPERS = (
    "ephemeralMessage",
    "documentWithCaptionMessage",
    "editedMessage",
    "associatedChildMessage",
    "botForwardedMessage",
    "botInvokeMessage",
    "commentMessage",
    "deviceSentMessage",
    "groupMentionedMessage",
    "lottieStickerMessage",
    "pollCreationMessageV4",
    "questionMessage",
    "questionReplyMessage",
)
# Сообщение «посмотреть 1 раз»: система не хранит его вложение.
ONCE = ("viewOnceMessage", "viewOnceMessageV2", "viewOnceMessageV2Extension")
# Служебные сообщения: реакции, правки, ключи, пометка «несколько фото» (сами фото идут следом).
# В ленту не идут.
SERVICE = {
    "reactionMessage",
    "protocolMessage",
    "senderKeyDistributionMessage",
    "pollUpdateMessage",
    "keepInChatMessage",
    "albumMessage",
    "encEventResponseMessage",
    "encReactionMessage",
    "fastRatchetKeySenderKeyDistributionMessage",
    "groupStatusMentionMessage",
    "limitSharingMessage",
    "messageHistoryBundle",
    "messageHistoryNotice",
    "pinInChatMessage",
    "statusMentionMessage",
    "stickerSyncRmrMessage",
}
# Второй файл того же фото или видео: копия в высоком качестве, «живое» фото. Само фото WhatsApp
# шлёт отдельно: копия в ленте — повтор. Вид связи приходит числом или словом.
COPIES = {
    "5", "HD_VIDEO_DUAL_UPLOAD", "10", "HD_IMAGE_DUAL_UPLOAD",
    "12", "MOTION_PHOTO", "19", "HEVC_VIDEO_DUAL_UPLOAD",
}  # fmt: skip
MEDIA = {
    "imageMessage": "image",
    "stickerMessage": "image",
    "videoMessage": "video",
    "ptvMessage": "video",
    "audioMessage": "audio",
    "documentMessage": "file",
}
# Слова сообщения особого вида: где они лежат. Ответ кнопкой, список и письмо с кнопками (T77).
HYDRATED = ("hydratedTitleText", "hydratedContentText", "hydratedFooterText")
SPOKEN = {
    "buttonsResponseMessage": ("selectedDisplayText",),
    "templateButtonReplyMessage": ("selectedDisplayText",),
    "listResponseMessage": ("title", "description"),
    "interactiveResponseMessage": ("body.text",),
    "buttonsMessage": ("text", "contentText", "footerText"),
    "listMessage": ("title", "description", "footerText"),
    "interactiveMessage": ("header.title", "body.text", "footer.text"),
    "templateMessage": (
        *(f"hydratedTemplate.{name}" for name in HYDRATED),
        *(f"hydratedFourRowTemplate.{name}" for name in HYDRATED),
        "interactiveMessageTemplate.body.text",
    ),
    "highlyStructuredMessage": tuple(f"hydratedHsm.hydratedTemplate.{name}" for name in HYDRATED),
}
POLLS = ("pollCreationMessage", "pollCreationMessageV2", "pollCreationMessageV3",
         "pollCreationMessageV5")  # fmt: skip
# Место на карте по координатам: формат ссылки из документации Google Maps.
MAP = "https://www.google.com/maps/search/?api=1&query={lat},{lon}"


# Шаг звонка в шлюзе → итог звонка в системе. Другой шаг значит: звонок идёт.
CALL_STATES = {"timeout": "missed", "reject": "declined", "accept": "answered",
               "terminate": "ended"}  # fmt: skip

# Ответы шлюза, после которых сообщение точно не ушло: ошибка в запросе, ключе или номере.
REFUSED = (400, 401, 403, 404, 422)
# Причина разрыва, после которой шлюз не подключает номер сам: устройство отключили
# от номера (401) или WhatsApp закрыл доступ (402, 403, 406). Это сигналы риска.
CLOSED = {401: "device_removed", 402: "blocked", 403: "blocked", 406: "blocked"}
# Ошибка 463: WhatsApp запретил номеру начинать новые чаты. Число стоит отдельно от цифр.
REACHOUT = re.compile(rb"(?<!\d)463(?!\d)")


class GatewayError(Exception):
    """Шлюз не ответил или ответил ошибкой. status — код ответа HTTP, 0 — нет ответа.

    unsure — запрос мог дойти до шлюза: действие могло пройти. Повтор запроса на отправку
    дал бы клиенту 2 одинаковых сообщения.
    """

    def __init__(self, text: str, status: int = 0, *, unsure: bool = False, reachout=False):
        super().__init__(text)
        self.status = status
        self.unsure = unsure
        # Шлюз назвал ошибку 463: номер не может писать первым.
        self.reachout = reachout


def _call(
    method: str,
    path: str,
    body: dict | None = None,
    limit: int = 2 * 1024 * 1024,
    timeout: float = TIMEOUT,
) -> dict:
    if not settings.GATEWAY_URL or not settings.GATEWAY_KEY:
        raise GatewayError("gateway is not configured")
    request = urllib.request.Request(
        settings.GATEWAY_URL.rstrip("/") + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"apikey": settings.GATEWAY_KEY, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
            raw = response.read(limit + 1)
    except urllib.error.HTTPError as problem:
        # Текст ошибки система не хранит и не пишет в журнал: в нём бывает номер клиента.
        reachout = bool(REACHOUT.search(net.refusal(problem)))
        unsure = problem.code not in REFUSED and not reachout
        raise GatewayError(
            f"gateway answered {problem.code}", problem.code, unsure=unsure, reachout=reachout
        ) from None
    except urllib.error.URLError as problem:
        # Шлюз не принял соединение или его имя не найдено: запрос до него не дошёл.
        closed = isinstance(problem.reason, ConnectionRefusedError | socket.gaierror)
        raise GatewayError("gateway is not reachable", unsure=not closed) from None
    except net.LOST:
        raise GatewayError("gateway is not reachable", unsure=True) from None
    # Запрос принят (200), но ответ не прочитать: сообщение могло уйти.
    if len(raw) > limit:
        raise GatewayError("gateway answer is too big", unsure=True)
    try:
        data = net.parse(raw or b"{}")
    except ValueError:
        raise GatewayError("gateway answered with bad JSON", unsure=True) from None
    return data if isinstance(data, dict) else {"items": data}


def _path(template: str, code: str) -> str:
    return template.format(code=urllib.parse.quote(code, safe=""))


def hook_config() -> dict:
    """Куда шлюз шлёт события. Ключ вебхука идёт в заголовке Authorization."""
    return {
        "webhook": {
            "enabled": True,
            "url": settings.GATEWAY_HOOK_URL,
            "headers": {
                "Authorization": f"Bearer {settings.GATEWAY_HOOK_KEY}",
                "Content-Type": "application/json",
            },
            "byEvents": False,
            "base64": False,  # файл система забирает отдельным запросом: тело события малое
            "events": HOOK_EVENTS,
        }
    }


def set_hook(code: str) -> None:
    """Задаёт номеру вебхук: адрес, ключ и список событий. Повтор запроса ничего не ломает."""
    _call("POST", _path("/webhook/set/{code}", code), hook_config(), timeout=READ_TIMEOUT)


def start(code: str) -> str:
    """Создаёт номер в шлюзе, задаёт вебхук и начинает подключение. Отдаёт состояние."""
    try:
        _call(
            "POST",
            "/instance/create",
            {"instanceName": code, "integration": "WHATSAPP-BAILEYS", "qrcode": False, **SETTINGS},
        )
    except GatewayError as problem:
        if problem.status not in (403, 409):  # номер с этим кодом уже есть в шлюзе
            raise
        # Номер создан раньше: настройки задаются заново, история придёт при следующем входе.
        _call("POST", _path("/settings/set/{code}", code), SETTINGS)
    set_hook(code)
    # Этот запрос начинает вход номера. Шлюз отвечает на него QR-кодом или состоянием.
    _call("GET", _path("/instance/connect/{code}", code))
    return state(code)


def state(code: str) -> str:
    """Состояние номера. Шлюз не знает номер — «new»."""
    try:
        answer = _call("GET", _path("/instance/connectionState/{code}", code))
    except GatewayError as problem:
        if problem.status == 404:
            return "new"
        raise
    return STATES.get(str((answer.get("instance") or {}).get("state")), "failed")


def qr_text(code: str) -> str:
    """Текст QR-кода для входа. Шлюз меняет его каждые 20–60 секунд."""
    answer = _call("GET", _path("/instance/connect/{code}", code))
    text = str(answer.get("code") or "")
    if not text:
        raise GatewayError("gateway gave no QR code", 409)
    return text


def me(code: str) -> str:
    """Телефон подключённого номера в виде +7… Нет телефона — пустая строка."""
    query = urllib.parse.urlencode({"instanceName": code})
    answer = _call("GET", f"/instance/fetchInstances?{query}")
    rows = answer.get("items") or [answer]
    first = rows[0] if rows and isinstance(rows[0], dict) else {}
    return _phone(str(first.get("ownerJid") or first.get("owner") or ""))


def logout(code: str) -> None:
    _call("DELETE", _path("/instance/logout/{code}", code))


def _sent_id(answer: dict) -> str:
    found = (answer.get("key") or {}).get("id")
    if not found:
        # Шлюз принял запрос, но не назвал сообщение: оно могло уйти.
        raise GatewayError("gateway gave no message id", unsure=True)
    return str(found)


def _typing(body: dict, typing_ms: int) -> tuple[dict, float]:
    """Запрос с «печатает…»: шлюз показывает набор typing_ms миллисекунд и шлёт сообщение."""
    if typing_ms > 0:
        body = {**body, "delay": typing_ms}
    return body, TIMEOUT + max(typing_ms, 0) / 1000


def quote(chat_id: str, remote_id: str, from_me: bool, text: str) -> dict:
    """Цитата ответа: сообщение, на которое отвечает компания."""
    return {
        "key": {"remoteJid": chat_id, "fromMe": from_me, "id": remote_id},
        "message": {"conversation": text},
    }


def _with_quote(body: dict, quoted: dict | None) -> dict:
    return {**body, "quoted": quoted} if quoted else body


def send_text(code: str, chat_id: str, text: str, *, typing_ms: int = 0,
              quoted: dict | None = None) -> str:  # fmt: skip
    """Отправляет текст. Отдаёт номер сообщения в канале. quoted — ответ на сообщение."""
    body = _with_quote({"number": chat_id, "text": text}, quoted)
    body, timeout = _typing(body, typing_ms)
    return _sent_id(_call("POST", _path("/message/sendText/{code}", code), body, timeout=timeout))


def send_media(code: str, chat_id: str, *, kind: str, mime: str, name: str, data: bytes,
               caption: str = "", typing_ms: int = 0,
               quoted: dict | None = None) -> str:  # fmt: skip
    """Отправляет файл: фото, видео, аудио или документ. Отдаёт номер сообщения в канале."""
    body = {
        "number": chat_id,
        "mediatype": kind if kind in ("image", "video", "audio") else "document",
        "mimetype": mime,
        "media": base64.b64encode(data).decode(),
        "fileName": name,
        "caption": caption,
    }
    body, timeout = _typing(_with_quote(body, quoted), typing_ms)
    return _sent_id(_call("POST", _path("/message/sendMedia/{code}", code), body, timeout=timeout))


def send_voice(code: str, chat_id: str, data: bytes, *, recording_ms: int = 0,
               quoted: dict | None = None) -> str:  # fmt: skip
    """Голосовое сообщение. Шлюз переводит запись в ogg/opus и шлёт её как голосовое.

    Пока идёт пауза recording_ms, собеседник видит «записывает аудио…». Перевод звука
    занимает время: запрос ждёт дольше обычного.
    """
    body = {"number": chat_id, "audio": base64.b64encode(data).decode(), "encoding": True}
    body, timeout = _typing(_with_quote(body, quoted), recording_ms)
    path = _path("/message/sendWhatsAppAudio/{code}", code)
    return _sent_id(_call("POST", path, body, timeout=timeout + CONVERT_TIMEOUT))


def send_contact(code: str, chat_id: str, name: str, phone: str, company: str = "") -> str:
    """Карточка контакта. Шлюз собирает vCard сам; «печатает…» и цитату он здесь не берёт."""
    digits = ascii_digits(phone)
    card = {"fullName": name, "wuid": digits, "phoneNumber": f"+{digits}"}
    if company:
        card["organization"] = company
    body = {"number": chat_id, "contact": [card]}
    return _sent_id(_call("POST", _path("/message/sendContact/{code}", code), body))


def send_reaction(code: str, chat_id: str, remote_id: str, from_me: bool, emoji: str) -> None:
    """Реакция компании на сообщение. Пустая реакция снимает прошлую."""
    body = {"key": {"remoteJid": chat_id, "fromMe": from_me, "id": remote_id}, "reaction": emoji}
    _call("POST", _path("/message/sendReaction/{code}", code), body)


def edit_text(code: str, chat_id: str, remote_id: str, text: str) -> None:
    """Правка своего текста у собеседника. WhatsApp даёт править 15 минут."""
    body = {"number": chat_id, "text": text,
            "key": {"remoteJid": chat_id, "fromMe": True, "id": remote_id}}  # fmt: skip
    _call("POST", _path("/chat/updateMessage/{code}", code), body)


def delete_for_all(code: str, chat_id: str, remote_id: str) -> None:
    """Удаление своего сообщения у собеседника."""
    body = {"id": remote_id, "remoteJid": chat_id, "fromMe": True}
    _call("DELETE", _path("/chat/deleteMessageForEveryone/{code}", code), body)


def mark_read(code: str, chat_id: str, remote_ids: list[str]) -> None:
    """Отмечает сообщения собеседника прочитанными: он видит 2 синие галочки."""
    rows = [{"remoteJid": chat_id, "fromMe": False, "id": remote_id} for remote_id in remote_ids]
    _call("POST", _path("/chat/markMessageAsRead/{code}", code), {"readMessages": rows},
          timeout=READ_TIMEOUT)  # fmt: skip


def download(code: str, raw: dict, *, voice: bool = False) -> tuple[bytes, str, str]:
    """Файл вложения: данные, тип и имя. Голосовое шлюз переводит в mp4 для любого браузера."""
    answer = _call(
        "POST",
        _path("/chat/getBase64FromMediaMessage/{code}", code),
        {"message": raw, "convertToMp4": voice},
        limit=MAX_MEDIA_BYTES * 4 // 3 + 4096,
    )
    try:
        data = base64.b64decode(str(answer.get("base64") or ""), validate=True)
    except binascii.Error, ValueError:
        raise GatewayError("gateway gave bad media") from None
    if not data:
        raise GatewayError("gateway gave no media")
    if len(data) > MAX_MEDIA_BYTES:
        raise GatewayError("media is too big")
    return data, str(answer.get("mimetype") or ""), str(answer.get("fileName") or "")


def hook_key_is_good(given: str) -> bool:
    """Ключ вебхука из заголовка Authorization. Пустой ключ в настройках закрывает вебхук."""
    wanted = settings.GATEWAY_HOOK_KEY
    if not wanted or not given:
        return False
    return hmac.compare_digest(wanted.encode(), given.encode())


# --- Перевод событий шлюза -------------------------------------------------------


def _phone(jid: str) -> str:
    match = PHONE_JID.match(jid)
    return f"+{match.group(1)}" if match else ""


def _size(value) -> int:
    try:
        if isinstance(value, dict):  # длинное число: 2 половины по 32 бита, младшая — со знаком
            value = (int(value["high"]) << 32) + (int(value["low"]) & 0xFFFFFFFF)
        return max(int(value), 0)
    except KeyError, TypeError, ValueError, OverflowError:
        return 0


def _stamp(value) -> int:
    """Время события в секундах. Шлюз шлёт число секунд или текст ISO. Иначе 0."""
    if isinstance(value, str):
        try:
            moment = datetime.fromisoformat(value)
        except ValueError:
            return 0
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
        return max(int(moment.timestamp()), 0)
    return _size(value)


def _call_event(data: dict) -> dict | None:
    """Шаг звонка собеседника. Групповой звонок система не берёт."""
    chat_id, call_id = str(data.get("chatId") or data.get("from") or ""), str(data.get("id") or "")
    if not call_id or data.get("isGroup") or not PERSON.match(chat_id):
        return None
    state = CALL_STATES.get(str(data.get("status")), "ringing")
    if state == "ringing" and data.get("offline"):
        state = "ended"  # номер был не на связи: шаг пришёл позже, звонок уже не идёт
    return {
        "type": "call",
        "remote_id": f"call-{call_id}"[:160],
        "chat_id": chat_id,
        # Адрес вида …@lid скрывает телефон. Шлюз кладёт телефон звонящего в соседнее поле.
        "phone": _phone(chat_id)
        or _phone(str(data.get("callerPn") or ""))
        or _phone(str(data.get("from") or "")),
        "state": state,
        "video": bool(data.get("isVideo")),
        "sent_at": _stamp(data.get("date")),
    }


def _content(message: dict) -> tuple[str, dict, bool]:
    """Вид и тело сообщения без обёрток. Третье значение: сообщение «посмотреть 1 раз»."""
    once = False
    for _ in range(4):
        wrapper = next((name for name in (*WRAPPERS, *ONCE) if name in message), None)
        outer = message.get(wrapper) if wrapper else None
        inner = outer.get("message") if isinstance(outer, dict) else None
        if not isinstance(inner, dict):
            break
        once = once or wrapper in ONCE
        message = inner
    for name, body in message.items():
        if name in ("messageContextInfo", "base64", "mediaUrl"):
            continue
        return name, body if isinstance(body, dict) else {"text": body}, once
    return "", {}, once


def _vcard_value(line: str) -> str:
    return line.split(":", 1)[1].strip() if ":" in line else ""


def _card(row: dict) -> dict | None:
    """Контакт из сообщения WhatsApp: имя, телефон и компания из vCard."""
    if not isinstance(row, dict):
        return None
    name, phone, company = str(row.get("displayName") or ""), "", ""
    for line in str(row.get("vcard") or "").splitlines():
        head = line.split(":", 1)[0].upper()
        if head == "FN" and not name:
            name = _vcard_value(line)
        elif head == "ORG":
            company = _vcard_value(line).strip(";").replace(";", " ").strip()
        elif (head.startswith("TEL") or ".TEL" in head) and not phone:
            waid = re.search(r"waid=(\d{10,15})", line, re.IGNORECASE)
            value = _vcard_value(line)
            digits = ascii_digits(waid.group(1) if waid else value)
            if not waid and not value.startswith("+") and len(digits) == 11 and digits[0] == "8":
                digits = "7" + digits[1:]  # «8 701 …»: номер Казахстана без кода страны
            phone = f"+{digits}" if 10 <= len(digits) <= 15 else ""
    if not name and not phone:
        return None
    return {"name": name[:120], "phone": phone, "company": company[:120]}


def _reaction(key: dict, body: dict) -> dict | None:
    """Реакция собеседника или компании: сообщение-цель и эмодзи. Пустой эмодзи снимает реакцию."""
    target = body.get("key") or {}
    chat_id, remote_id = str(key.get("remoteJid") or ""), str(target.get("id") or "")
    if not remote_id or not PERSON.match(chat_id):
        return None
    emoji = str(body.get("text") or "")[:16]
    return {"type": "reaction", "chat_id": chat_id, "remote_id": remote_id,
            "from_me": bool(key.get("fromMe")), "emoji": emoji}  # fmt: skip


def _at(body: dict, path: str) -> str:
    """Строка по пути «body.text». Нет её — пусто."""
    for name in path.split("."):
        body = body.get(name) if isinstance(body, dict) else None
    return body.strip() if isinstance(body, str) else ""


def _lines(*parts: str) -> str:
    """Строки текста без пустых и повторов: письмо с кнопками шлёт 1 текст в 2 полях."""
    return "\n".join(dict.fromkeys(part for part in parts if part))


def _sum(thousandths, currency: str) -> str:
    """Сумма из каталога WhatsApp: она приходит в тысячных долях."""
    value = Decimal(_size(thousandths)) / 1000
    return printing.money(value, currency) if value else ""


def _when(value) -> str:
    """Начало встречи по часам компании. Времени нет или оно невозможное — пусто."""
    try:
        start = timezone.localtime(datetime.fromtimestamp(_size(value), UTC))
    except ValueError, OverflowError, OSError:
        return ""
    return f"Начало: {start:%d.%m.%Y %H:%M}" if _size(value) else ""


def _place(body: dict) -> str:
    """Место на карте: название, адрес и ссылка, которая откроет точку в картах телефона."""
    try:
        lat, lon = float(body["degreesLatitude"]), float(body["degreesLongitude"])
    except KeyError, TypeError, ValueError, OverflowError:
        return ""
    if not (abs(lat) <= 90 and abs(lon) <= 180):  # NaN сравнение тоже не проходит
        return ""
    name = _at(body, "name") or _at(body, "caption")
    link = MAP.format(lat=f"{lat:.6f}", lon=f"{lon:.6f}")
    return _lines(
        f"Место на карте: {name}" if name else "Место на карте", _at(body, "address"), link
    )


def _spoken(kind: str, body: dict) -> str:
    """Слова сообщения, которое WhatsApp показывает карточкой: место, заказ, товар, опрос, кнопки.

    Пусто — CRM не знает этого вида: лента просит открыть сообщение в телефоне.
    """
    if kind in ("conversation", "extendedTextMessage"):
        return str(body.get("text") or "")
    if kind in SPOKEN:
        return _lines(*(_at(body, path) for path in SPOKEN[kind]))
    if kind in ("locationMessage", "liveLocationMessage"):
        return _place(body)
    if kind == "orderMessage":
        total = _sum(body.get("totalAmount1000"), _at(body, "totalCurrencyCode"))
        count = _size(body.get("itemCount"))
        head = [f"товаров: {count}" if count else "", f"сумма {total}" if total else ""]
        facts = ", ".join(part for part in head if part)
        return _lines(
            f"Заказ из каталога WhatsApp{': ' if facts else ''}{facts}. "
            "Список товаров откройте в телефоне.",
            _at(body, "message"),
        )
    if kind == "productMessage":
        product = body.get("product") if isinstance(body.get("product"), dict) else {}
        price = _sum(product.get("priceAmount1000"), _at(product, "currencyCode"))
        title = ", ".join(part for part in (_at(product, "title"), price) if part)
        head = f"Товар из каталога WhatsApp: {title}" if title else ""
        return _lines(head, _at(body, "body"))
    if kind in POLLS:
        rows = body.get("options") if isinstance(body.get("options"), list) else []
        options = [_at(row, "optionName") for row in rows]
        name = _at(body, "name")
        return _lines(f"Опрос: {name}" if name else "", *(f"• {row}" for row in options if row))
    if kind == "eventMessage":
        name = _at(body, "name")
        return _lines(f"Встреча: {name}" if name else "", _when(body.get("startTime")),
                      _at(body, "location.name"), _at(body, "description"),
                      _at(body, "joinLink"))  # fmt: skip
    if kind == "stickerMessage":
        return STICKER  # только анимированный: его файл браузер не показывает
    if kind == "groupInviteMessage":
        name = _at(body, "groupName")
        return _lines(f"Приглашение в группу «{name}»" if name else "", _at(body, "caption"))
    return ""


def _is_copy(message: dict) -> bool:
    """Второй файл того же фото: в ленте уже есть первый."""
    outer = message.get("associatedChildMessage")
    inner = outer.get("message") if isinstance(outer, dict) else None
    if not isinstance(inner, dict):
        return False
    for part in (message, inner):
        info = part.get("messageContextInfo")
        link = info.get("messageAssociation") if isinstance(info, dict) else None
        if isinstance(link, dict) and str(link.get("associationType")) in COPIES:
            return True
    return False


def _text_of(message: dict) -> str:
    kind, body, _ = _content(message or {})
    return str(body.get("caption") or "") if kind in MEDIA else _spoken(kind, body)


def _changed(row: dict) -> dict | None:
    """Правка или удаление у всех: протокольное сообщение шлюза."""
    key = row.get("key") or {}
    chat_id, remote_id = str(key.get("remoteJid") or ""), str(key.get("id") or "")
    if not remote_id or not PERSON.match(chat_id):
        return None
    event = {"chat_id": chat_id, "remote_id": remote_id, "from_me": bool(key.get("fromMe"))}
    if row.get("type") in REVOKE:
        return {"type": "deleted", **event}
    # Шлюз шлёт этим событием и другие протокольные сообщения. Правка — только с новым текстом.
    edited = row.get("editedMessage")
    if not isinstance(edited, dict):
        return None
    return {"type": "edited", **event, "text": _text_of(edited)}


def _message(data: dict) -> dict | None:
    key = data.get("key") or {}
    chat_id, remote_id = str(key.get("remoteJid") or ""), str(key.get("id") or "")
    if not remote_id or not PERSON.match(chat_id):
        return None
    kind, body, once = _content(data.get("message") or {})
    if kind == "reactionMessage":
        return _reaction(key, body)
    if not kind or kind in SERVICE or _is_copy(data.get("message") or {}):
        return None
    context = data.get("contextInfo") or body.get("contextInfo") or {}
    event = {
        "type": "message",
        "remote_id": remote_id,
        "chat_id": chat_id,
        # Адрес вида …@lid скрывает телефон. Шлюз кладёт телефон в соседнее поле.
        "phone": _phone(chat_id)
        or _phone(str(key.get("remoteJidAlt") or key.get("senderPn") or "")),
        "from_me": bool(key.get("fromMe")),
        "sent_at": _size(data.get("messageTimestamp")),
        "name": "" if key.get("fromMe") else str(data.get("pushName") or ""),
        "text": "",
        "kind": "other",
        "media": None,
        # Ответ собеседника на сообщение: номер сообщения-цитаты. Пересланное: метка WhatsApp.
        "reply_to": str(context.get("stanzaId") or "") if isinstance(context, dict) else "",
        "forwarded": bool(isinstance(context, dict) and context.get("isForwarded")),
    }
    if kind in ("conversation", "extendedTextMessage"):
        event["kind"], event["text"] = "text", str(body.get("text") or "")
    elif kind in ("contactMessage", "contactsArrayMessage"):
        rows = body.get("contacts") if kind == "contactsArrayMessage" else [body]
        cards = [_card(row) for row in (rows if isinstance(rows, list) else [])[:MAX_CONTACTS]]
        event["kind"], event["card"] = "contact", {"contacts": [card for card in cards if card]}
    elif kind in MEDIA and not body.get("isLottie"):
        event["kind"] = "voice" if kind == "audioMessage" and body.get("ptt") else MEDIA[kind]
        # Стикер в списке диалогов назывался «Фото» (T62).
        event["text"] = STICKER if kind == "stickerMessage" else str(body.get("caption") or "")
        if not once:
            event["media"] = {
                "mime": str(body.get("mimetype") or "").split(";")[0].strip().lower(),
                "name": str(body.get("fileName") or ""),
                "size": _size(body.get("fileLength")),
                "raw": {"key": key, "message": data.get("message")},
            }
    elif words := _spoken(kind, body):
        event["kind"], event["text"] = "text", words
    else:
        # Вид, которого CRM не знает: его имя помнит запись — по ней вид добавят сюда.
        event["card"] = {"type": kind[:60]}
    return event


def _events(kind: str, row: dict) -> list[dict]:
    """События системы из 1 строки запроса шлюза."""
    if kind == "connection.update":
        state_name = STATES.get(str(row.get("state")))
        if not state_name:
            return []
        # Шлюз сообщает «close», когда сам номер не переподключает.
        closed = CLOSED.get(row.get("statusReason"), "") if row.get("state") == "close" else ""
        return [{"type": "state", "state": state_name, "phone": _phone(str(row.get("wuid") or "")),
                 "closed": closed}]  # fmt: skip
    if kind == "messages.update":
        status = ACKS.get(str(row.get("status")))
        remote_id = str(row.get("keyId") or (row.get("key") or {}).get("id") or "")
        found = {"type": "ack", "remote_id": remote_id, "status": status}
        return [found] if status and remote_id else []
    if kind == "messages.delete":
        # Удаление с телефона: поля ключа лежат в строке. Удаление через шлюз: в поле key.
        target = row["key"] if isinstance(row.get("key"), dict) else row
        remote_id, chat_id = str(target.get("id") or ""), str(target.get("remoteJid") or "")
        if not remote_id or not PERSON.match(chat_id):
            return []
        return [{"type": "deleted", "chat_id": chat_id, "remote_id": remote_id,
                 "from_me": bool(target.get("fromMe"))}]  # fmt: skip
    event = None
    if kind in ("messages.upsert", "send.message", "messages.set"):
        event = _message(row)
        if event and kind == "messages.set":
            event["history"] = True  # сообщения прошлых дней: агент на них не отвечает
    elif kind == "call":
        event = _call_event(row)
    elif kind == "messages.edited":
        event = _changed(row)
    return [event] if event else []


def parse(body: dict) -> tuple[str, list[dict]]:
    """Код номера и события системы из 1 запроса шлюза. Чужое событие — пустой список."""
    code, kind = str(body.get("instance") or ""), str(body.get("event") or "")
    kind = kind.lower().replace("_", ".")
    data = body.get("data")
    events = []
    for row in data if isinstance(data, list) else [data]:
        if not isinstance(row, dict):
            continue
        try:
            events.extend(_events(kind, row))
        except Exception:
            # 1 испорченное сообщение не теряет соседние: история чатов идёт частями по сотне.
            # Текста сообщения в журнале сервера нет.
            log.exception("gateway row was not read: %s", kind[:40])
    if kind == "messages.set":
        # Шлюз шлёт историю частями. Ход загрузки — в процентах, последняя часть — isLatest.
        events.append({"type": "history", "progress": min(_size(body.get("progress")), 100),
                       "latest": body.get("isLatest") is True})  # fmt: skip
    return code, events
