"""Почтовый ящик как канал (S25): чтение писем по IMAP, отправка по SMTP, разбор письма.

Модуль не знает о базе: он получает настройки ящика и пароль, отдаёт письма словарями.
Текст письма — данные: система хранит только текст, HTML письма она не показывает.
"""

import email
import hashlib
import imaplib
import re
import smtplib
import ssl
from datetime import UTC, datetime
from email.message import EmailMessage
from email.policy import default as policy
from email.utils import formataddr, make_msgid, parseaddr, parsedate_to_datetime
from html import unescape
from html.parser import HTMLParser

TIMEOUT = 30
# За 1 проход система берёт не больше 50 писем: остальные — в следующий проход.
MAX_BATCH = 50
MAX_TEXT = 8000
# Вложение больше 20 МБ система не хранит: письмо приходит с отметкой.
MAX_ATTACHMENT = 20 * 1024 * 1024
# Почта ящика: адрес до 254 знаков, имя сервера из букв, цифр, точек и дефисов.
ADDRESS = re.compile(r"[^@\s<>\"']{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,24}")
HOST = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?")
# Начало цитаты прошлого письма: всё ниже — старая переписка.
QUOTE_START = re.compile(
    r"^(-{2,}\s*(original message|исходное сообщение|пересылаемое сообщение)\s*-{2,}"
    r"|on .{3,200} wrote:"
    r"|.{3,200}\b(пишет|написал|написала):)\s*$",
    re.IGNORECASE,
)


class MailError(Exception):
    """Ящик не ответил или отказал. code — для экрана. retry: повтор может помочь."""

    def __init__(self, code: str, *, retry: bool = False):
        super().__init__(code)
        self.code = code
        self.retry = retry


def valid_address(value: str) -> bool:
    return bool(ADDRESS.fullmatch(value or ""))


def valid_host(value: str) -> bool:
    return bool(HOST.fullmatch(value or "")) and ".." not in value


class _Text(HTMLParser):
    """Текст из HTML письма: строки по блокам, без скриптов и стилей."""

    BLOCKS = {"br", "p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "table"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head"):
            self.skip += 1
        elif tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "head"):
            self.skip = max(0, self.skip - 1)
        elif tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    parser = _Text()
    parser.feed(html)
    parser.close()
    return unescape("".join(parser.parts))


def clean_text(text: str) -> str:
    """Текст письма: без цитаты прошлого письма, без лишних пустых строк."""
    lines = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = " ".join(raw.replace("\xa0", " ").split())
        if line.startswith(">"):
            continue
        if QUOTE_START.match(line) and any(lines):
            break
        lines.append(line)
    body = "\n".join(lines)
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    return body[:MAX_TEXT]


def reply_subject(subject: str) -> str:
    """Тема ответа: «Re: » 1 раз, без цепочки «Re: Re:»."""
    base = re.sub(r"^\s*((re|fw|fwd|ответ)\s*(\[\d+\])?\s*:\s*)+", "", subject or "", flags=re.I)
    return f"Re: {base}".strip()[:255] if base else ""


def _header(message, name: str) -> str:
    try:
        return " ".join(str(message.get(name, "") or "").split())
    except (ValueError, TypeError, IndexError):
        return ""  # заголовок письма испорчен: система его пропускает


def _robot(message) -> bool:
    """Автоответ, рассылка или письмо робота: система на него не отвечает и лид не делает."""
    auto = _header(message, "Auto-Submitted").lower()
    precedence = _header(message, "Precedence").lower()
    return (
        (auto != "" and auto != "no")
        or precedence in ("bulk", "list", "junk", "auto_reply")
        or bool(_header(message, "List-Id") or _header(message, "List-Unsubscribe"))
    )


def parse(raw: bytes, own_address: str) -> dict | None:
    """1 письмо. None: письмо самого ящика, письмо робота или письмо без адреса отправителя."""
    message = email.message_from_bytes(raw, policy=policy)
    name, address = parseaddr(_header(message, "From"))
    address = address.strip().lower()
    if not valid_address(address) or address == own_address.lower() or _robot(message):
        return None
    message_id = _header(message, "Message-ID")
    if not message_id or len(message_id) > 160:
        message_id = f"<{hashlib.sha256(raw).hexdigest()[:40]}@mail>"
    try:
        sent_at = parsedate_to_datetime(_header(message, "Date"))
        if sent_at.tzinfo is None:
            sent_at = sent_at.replace(tzinfo=UTC)
    except (TypeError, ValueError, IndexError):
        sent_at = datetime.now(UTC)
    text = ""
    body = message.get_body(preferencelist=("plain", "html"))
    if body is not None:
        try:
            content = body.get_content()
        except (LookupError, ValueError):
            content = ""  # кодировка письма неизвестна: письмо приходит без текста
        text = content if body.get_content_type() == "text/plain" else html_to_text(content)
    files = []
    for part in message.iter_attachments():
        data = part.get_payload(decode=True) or b""
        files.append({
            "name": (part.get_filename() or "file").replace("/", "_")[-255:],
            "mime": part.get_content_type()[:120],
            "data": data if len(data) <= MAX_ATTACHMENT else b"",
            "lost": len(data) > MAX_ATTACHMENT or not data,
        })  # fmt: skip
    return {
        "address": address,
        "name": " ".join(name.split())[:120],
        "message_id": message_id,
        "subject": _header(message, "Subject")[:255],
        "sent_at": sent_at,
        "text": clean_text(text),
        "files": files,
    }


def _context() -> ssl.SSLContext:
    return ssl.create_default_context()


def _imap(settings: dict, password: str) -> imaplib.IMAP4_SSL:
    try:
        box = imaplib.IMAP4_SSL(settings["imap_host"], settings["imap_port"],
                                ssl_context=_context(), timeout=TIMEOUT)  # fmt: skip
    except (OSError, imaplib.IMAP4.error):
        raise MailError("mail_unreachable", retry=True) from None
    try:
        box.login(settings["login"], password)
    except imaplib.IMAP4.error:
        _close(box)
        raise MailError("mail_login") from None
    except OSError:
        raise MailError("mail_unreachable", retry=True) from None
    return box


def _close(box) -> None:
    try:
        box.logout()
    except (OSError, imaplib.IMAP4.error):
        pass  # связь уже закрыта


def _select(box) -> tuple[int, int]:
    """Открывает «Входящие» только для чтения. Отдаёт UIDVALIDITY и последний UID."""
    status, _ = box.select("INBOX", readonly=True)
    if status != "OK":
        raise MailError("mail_inbox")
    validity = box.untagged_responses.get("UIDVALIDITY", [b"0"])[-1]
    uid_next = box.untagged_responses.get("UIDNEXT")
    if uid_next:
        return int(validity), max(0, int(uid_next[-1]) - 1)
    # Сервер не назвал UIDNEXT: последний UID — из поиска всех писем.
    status, found = box.uid("SEARCH", None, "ALL")
    uids = [int(uid) for uid in (found[0] or b"").split()] if status == "OK" else []
    return int(validity), max(uids, default=0)


def check(settings: dict, password: str) -> dict:
    """Проверка ящика при подключении: вход IMAP и SMTP. Отдаёт место, с которого читать."""
    box = _imap(settings, password)
    try:
        validity, last = _select(box)
    except (OSError, imaplib.IMAP4.error, ValueError):
        raise MailError("mail_inbox") from None
    finally:
        _close(box)
    with _smtp(settings, password):
        pass
    return {"uidvalidity": validity, "uid": last}


def fetch(settings: dict, password: str, *, after: int, validity: int) -> dict:
    """Новые письма «Входящих» после UID after. Ящик сменил UIDVALIDITY — чтение с конца."""
    box = _imap(settings, password)
    try:
        current, last = _select(box)
        if current != validity:
            # Сервер пересоздал папку: старые UID ничего не значат. Старые письма не читаем.
            return {"uidvalidity": current, "uid": last, "mails": []}
        status, found = box.uid("SEARCH", None, f"UID {after + 1}:*")
        if status != "OK":
            raise MailError("mail_inbox", retry=True)
        uids = sorted(int(uid) for uid in (found[0] or b"").split() if int(uid) > after)
        mails, done = [], after
        for uid in uids[:MAX_BATCH]:
            status, data = box.uid("FETCH", str(uid), "(BODY.PEEK[])")
            raw = next((part[1] for part in data if isinstance(part, tuple)), b"")
            if status != "OK" or not raw:
                raise MailError("mail_inbox", retry=True)
            parsed = parse(raw, settings["address"])
            if parsed is not None:
                mails.append(parsed)
            done = uid
        return {"uidvalidity": current, "uid": done, "mails": mails}
    except (OSError, imaplib.IMAP4.error, ValueError):
        raise MailError("mail_unreachable", retry=True) from None
    finally:
        _close(box)


class _smtp:
    """Вход в SMTP: порт 465 — сразу TLS, другой порт — STARTTLS."""

    def __init__(self, settings: dict, password: str):
        self.settings, self.password, self.server = settings, password, None

    def __enter__(self):
        host, port = self.settings["smtp_host"], self.settings["smtp_port"]
        try:
            if port == 465:
                self.server = smtplib.SMTP_SSL(host, port, timeout=TIMEOUT, context=_context())
            else:
                self.server = smtplib.SMTP(host, port, timeout=TIMEOUT)
                self.server.starttls(context=_context())
            self.server.login(self.settings["login"], self.password)
        except smtplib.SMTPAuthenticationError:
            self.__exit__(None, None, None)
            raise MailError("mail_login") from None
        except (OSError, smtplib.SMTPException):
            self.__exit__(None, None, None)
            raise MailError("mail_unreachable", retry=True) from None
        return self.server

    def __exit__(self, *_):
        if self.server is not None:
            try:
                self.server.quit()
            except (OSError, smtplib.SMTPException):
                pass  # связь уже закрыта


def compose(settings: dict, *, title: str, to: str, name: str, subject: str, text: str,
            reply_to: str = "", files=()) -> EmailMessage:  # fmt: skip
    """Письмо ответа. Message-ID ставит система: по нему она узнаёт своё письмо."""
    message = EmailMessage()
    domain = settings["address"].rsplit("@", 1)[-1]
    message["From"] = formataddr((title, settings["address"]))
    message["To"] = formataddr((name, to))
    message["Subject"] = subject
    message["Message-ID"] = make_msgid(domain=domain)
    if reply_to:
        message["In-Reply-To"] = reply_to
        message["References"] = reply_to
    message.set_content(text or "")
    for file_name, mime, data in files:
        main, _, sub = mime.partition("/")
        message.add_attachment(data, maintype=main or "application",
                               subtype=sub or "octet-stream", filename=file_name)  # fmt: skip
    return message


def send(settings: dict, password: str, message: EmailMessage) -> str:
    """Отправка письма. Отдаёт Message-ID. Отказ сервера — MailError без повтора."""
    with _smtp(settings, password) as server:
        try:
            server.send_message(message)
        except smtplib.SMTPRecipientsRefused:
            raise MailError("mail_refused") from None
        except smtplib.SMTPResponseException as problem:
            raise MailError("mail_refused", retry=400 <= problem.smtp_code < 500) from None
        except (OSError, smtplib.SMTPServerDisconnected):
            # Связь оборвалась посреди письма: оно могло уйти. Повтор дал бы 2 письма.
            raise MailError("mail_unsure") from None
    return str(message["Message-ID"])
