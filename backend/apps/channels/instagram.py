"""Instagram компании через Meta Graph API (S71, D-123). Модуль знает только HTTP.

Сервер сам спрашивает Meta о новых сообщениях: вход из интернета не нужен. Источник формата:
developers.facebook.com, «Conversations API» и «Send API» для Instagram (Messenger Platform).
Токен приходит аргументом из хранилища ключей и идёт в заголовке, не в адресе запроса.
"""

import hashlib
import hmac
import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

from django.conf import settings

from config import net

TIMEOUT = 30
# Сколько страниц бесед система смотрит за 1 проход. 1 страница — 25 бесед.
MAX_PAGES = 4
PAGE_SIZE = 25
# Meta отдаёт подробно только 20 последних сообщений беседы.
LAST_MESSAGES = 20
# Instagram принимает текст сообщения не длиннее 1000 знаков.
MAX_TEXT = 1000
MAX_FILE = 20 * 1024 * 1024
# Коды ошибок Graph API -> код системы. 190 — токен не принят, 4/17/32/613 — лимит запросов.
TOKEN_CODES = {190, 102}
BUSY_CODES = {4, 17, 32, 613}
# Ответ вне окна 24 часов после последнего сообщения собеседника: Meta отказывает.
WINDOW_SUBCODES = {2534022, 2018278}
ACCOUNT_FIELDS = "id,name,instagram_business_account{id,username}"
MESSAGE_FIELDS = (
    "participants,messages.limit({limit}){{id,created_time,from,message,"
    "attachments{{mime_type,name,size,image_data,video_data,file_url}}}}"
)


class InstagramError(Exception):
    """Meta не ответила или отказала. retry: повтор позже может пройти."""

    def __init__(self, code: str, *, retry: bool = False):
        super().__init__(code)
        self.code = code
        self.retry = retry


def _proof(token: str, secret: str) -> str:
    """Подпись токена секретом приложения: Meta проверяет, что запрос идёт от сервера компании."""
    return hmac.new(secret.encode(), token.encode(), hashlib.sha256).hexdigest()


def _problem(status: int, body: bytes) -> InstagramError:
    """Отказ Meta словами системы. Тело пустое или другого вида — решает статус."""
    try:
        answer = net.parse(body or b"{}")
    except ValueError:
        answer = None
    error = answer.get("error") if isinstance(answer, dict) else None
    error = error if isinstance(error, dict) else {}
    code, subcode = error.get("code"), error.get("error_subcode")
    if code in TOKEN_CODES or status == 401:
        return InstagramError("ig_token")
    if code in BUSY_CODES or status == 429:
        return InstagramError("ig_busy", retry=True)
    if subcode in WINDOW_SUBCODES or (code == 10 and "window" in str(error.get("message", ""))):
        return InstagramError("ig_window")
    if code == 100 and "accounts" in str(error.get("message", "")):
        return InstagramError("ig_not_user")
    if status >= 500:
        return InstagramError("ig_down", retry=True)
    return InstagramError("ig_refused")


def _call(path: str, *, token: str, secret: str = "", params=None, body=None) -> dict:
    query = dict(params or {})
    if secret:
        query["appsecret_proof"] = _proof(token, secret)
    url = f"{settings.META_URL.rstrip('/')}/{path.lstrip('/')}"
    if query:
        url += "?" + urllib.parse.urlencode(query)
    request = urllib.request.Request(
        url,
        method="POST" if body is not None else "GET",
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:  # noqa: S310
            answer = net.parse(response.read(4 * 1024 * 1024) or b"{}")
    except urllib.error.HTTPError as problem:
        raise _problem(problem.code, net.refusal(problem, 64 * 1024)) from None
    except (*net.LOST, ValueError):
        raise InstagramError("ig_down", retry=True) from None
    if not isinstance(answer, dict):
        raise InstagramError("ig_down", retry=True)
    return answer


def _link(page: dict, token: str) -> dict | None:
    account = page.get("instagram_business_account") or {}
    if not account.get("id"):
        return None
    return {
        "page_id": str(page["id"]),
        "token": page.get("access_token") or token,
        "ig_id": str(account["id"]),
        "username": str(account.get("username") or ""),
    }


def account(token: str, secret: str = "") -> dict:
    """Страница Facebook и Instagram компании по токену.

    Токен страницы: /me — сама страница. Токен системного пользователя: /me/accounts даёт
    страницы с их токенами. Отдаёт page_id, token (токен страницы), ig_id и username.
    """
    try:
        found = _link(_call("me", token=token, secret=secret,
                            params={"fields": ACCOUNT_FIELDS}), token)  # fmt: skip
    except InstagramError as problem:
        if problem.code not in ("ig_refused", "ig_not_user"):
            raise
        found = None
    if found is not None:
        return found
    try:
        pages = _call("me/accounts", token=token, secret=secret,
                      params={"fields": f"{ACCOUNT_FIELDS},access_token"})  # fmt: skip
    except InstagramError as problem:
        if problem.code == "ig_not_user":
            # Токен страницы без Instagram: страниц у токена нет.
            raise InstagramError("ig_no_account") from None
        raise
    for page in pages.get("data") or []:
        found = _link(page, token)
        if found is not None:
            return found
    raise InstagramError("ig_no_account")


def moment(text: str) -> float:
    """Время Meta «2026-12-03T10:00:00+0000» -> секунды Unix."""
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%S%z").timestamp()


def _file(item: dict) -> dict | None:
    """Вложение сообщения: адрес файла, тип и имя. Ссылку без адреса система пропускает."""
    for name in ("image_data", "video_data"):
        data = item.get(name) or {}
        if data.get("url"):
            mime = item.get("mime_type") or ("image/jpeg" if name == "image_data" else "video/mp4")
            return {"url": data["url"], "mime": mime, "name": item.get("name") or ""}
    if item.get("file_url"):
        return {"url": item["file_url"], "mime": item.get("mime_type") or "",
                "name": item.get("name") or ""}  # fmt: skip
    return None


def _messages(link: dict, conversation: str, secret: str) -> dict:
    fields = MESSAGE_FIELDS.format(limit=LAST_MESSAGES)
    return _call(conversation, token=link["token"], secret=secret, params={"fields": fields})


def fetch(link: dict, *, since: float, secret: str = "") -> dict:
    """Сообщения бесед, которые менялись после since (секунды Unix).

    Отдаёт events — сообщения по времени — и until: время последней изменённой беседы.
    Своё сообщение (с телефона или из системы) приходит с from_me=True.
    """
    events, until = [], since
    params = {"platform": "instagram", "fields": "id,updated_time", "limit": PAGE_SIZE}
    path = f"{link['page_id']}/conversations"
    for _ in range(MAX_PAGES):
        page = _call(path, token=link["token"], secret=secret, params=params)
        rows = page.get("data") or []
        older = False
        for row in rows:
            changed = moment(row["updated_time"])
            if changed <= since:
                older = True  # беседы идут от новых к старым: дальше только старые
                break
            until = max(until, changed)
            events.extend(_conversation_events(link, row["id"], since, secret))
        after = ((page.get("paging") or {}).get("cursors") or {}).get("after")
        if older or not rows or not after or not (page.get("paging") or {}).get("next"):
            break
        params = {**params, "after": after}
    events.sort(key=lambda event: event["sent_at"])
    return {"events": events, "until": until}


def _conversation_events(link: dict, conversation: str, since: float, secret: str) -> list[dict]:
    data = _messages(link, conversation, secret)
    people = (data.get("participants") or {}).get("data") or []
    other = next((person for person in people if str(person.get("id")) != link["ig_id"]), {})
    found = []
    for item in (data.get("messages") or {}).get("data") or []:
        sent_at = moment(item["created_time"])
        if sent_at <= since:
            continue
        author = item.get("from") or {}
        from_me = str(author.get("id")) == link["ig_id"]
        files = [entry for entry in map(_file, (item.get("attachments") or {}).get("data") or [])
                 if entry]  # fmt: skip
        found.append({
            "chat_id": str(other.get("id") or author.get("id") or ""),
            "name": str(other.get("username") or ""),
            "from_me": from_me,
            "remote_id": str(item["id"]),
            "sent_at": sent_at,
            "text": item.get("message") or "",
            "files": files,
        })  # fmt: skip
    return [event for event in found if event["chat_id"]]


# Хосты файлов Meta (T41): вложения Instagram отдаёт lookaside.fbsbx.com/ig_messaging_cdn, по
# перенаправлению — CDN Meta. Ссылку присылает событие из сети: чужой адрес сервер не открывает,
# иначе ссылка вела бы его в сеть компании или на чужой сайт.
FILE_HOSTS = ("fbsbx.com", "fbcdn.net", "cdninstagram.com")


def meta_file(url: str) -> bool:
    """Ссылка на файл Meta: https, хост Meta или его поддомен, порт по умолчанию, без имени."""
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    host = (parts.hostname or "").lower().rstrip(".")
    return (
        parts.scheme == "https"
        and port in (None, 443)
        and not parts.username
        and any(host == name or host.endswith("." + name) for name in FILE_HOSTS)
    )


class _MetaRedirect(urllib.request.HTTPRedirectHandler):
    """Перенаправление файла идёт только на хост Meta: чужой адрес — отказ до запроса."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not meta_file(newurl):
            raise InstagramError("ig_file")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_FILES = urllib.request.build_opener(_MetaRedirect())


def _fetch(url: str):
    return _FILES.open(url, timeout=TIMEOUT)


def download(url: str) -> tuple[bytes, str]:
    """Файл вложения по ссылке Meta. Ссылка уже подписана: токен не нужен."""
    if not meta_file(url):
        raise InstagramError("ig_file")
    try:
        with _fetch(url) as response:
            data = response.read(MAX_FILE + 1)
            mime = response.headers.get_content_type() or ""
    except net.LOST:
        raise InstagramError("ig_file", retry=True) from None
    if len(data) > MAX_FILE:
        raise InstagramError("ig_file")
    return data, mime


def action(link: dict, recipient: str, what: str, secret: str = "") -> None:
    """«Прочитано» (mark_seen) или «печатает…» (typing_on) в беседе."""
    _call(f"{link['page_id']}/messages", token=link["token"], secret=secret,
          body={"recipient": {"id": recipient}, "sender_action": what})  # fmt: skip


def send_text(link: dict, recipient: str, text: str, secret: str = "") -> str:
    """Текст собеседнику. Отдаёт id сообщения в Instagram."""
    if not text or len(text) > MAX_TEXT:
        raise InstagramError("ig_too_long")
    answer = _call(f"{link['page_id']}/messages", token=link["token"], secret=secret,
                   body={"recipient": {"id": recipient}, "message": {"text": text}})  # fmt: skip
    remote = str(answer.get("message_id") or "")
    if not remote:
        raise InstagramError("ig_unsure")
    return remote
