"""Web Push: пустой сигнал через службу уведомлений браузера (RFC 8030, RFC 8292).

В сигнале нет ни имени, ни текста, ни числа: служба Google, Apple, Mozilla или Microsoft видит
только, что CRM позвала это устройство. Слова уведомления лежат в web/public/sw.js.
"""

import base64
import json
import re
import time
import urllib.error
import urllib.request
from functools import cache
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from django.conf import settings

from config import net

TIMEOUT = 10
TOKEN_SECONDS = 12 * 60 * 60  # служба принимает подпись не дольше суток
KEEP_SECONDS = 60 * 60  # устройство без связи дольше часа: о сообщении скажет сама CRM
# Адрес присылает браузер, а стучится по нему сервер: чужой адрес сюда не попадает.
HOSTS = (
    "fcm.googleapis.com",
    "jmt17.google.com",
    "updates.push.services.mozilla.com",
)
FAMILIES = (".push.apple.com", ".notify.windows.com")
HOST = re.compile(r"([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]+")
ORDER = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551  # порядок кривой P-256


class PushError(Exception):
    """Сигнал не ушёл. gone — адрес больше не работает: устройство надо забыть."""

    def __init__(self, gone: bool):
        super().__init__("gone" if gone else "down")
        self.gone = gone


class _Stay(urllib.request.HTTPRedirectHandler):
    """Служба не переадресует: ответ «иди туда» увёл бы сервер по чужому адресу."""

    def redirect_request(self, *args, **kwargs):
        return None


_opener = urllib.request.build_opener(_Stay)


def _text(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


@cache
def _key(secret: str) -> ec.EllipticCurvePrivateKey:
    """Ключ подписи CRM. Он выводится из SECRET_KEY: нового секрета хранить не надо."""
    raw = HKDF(hashes.SHA256(), 48, None, b"aae-crm web push").derive(secret.encode())
    return ec.derive_private_key(int.from_bytes(raw) % (ORDER - 1) + 1, ec.SECP256R1())


def public_key() -> str:
    """Открытый ключ: браузер привязывает к нему адрес, и чужой сервер по адресу не напишет."""
    point = serialization.PublicFormat.UncompressedPoint
    return _text(
        _key(settings.SECRET_KEY).public_key().public_bytes(serialization.Encoding.X962, point)
    )


def is_ours(endpoint: str) -> bool:
    """Адрес принадлежит службе уведомлений браузера. Имя службы проверяем по строгому образцу:
    пробел, перенос строки, «\\», «@» и чужой порт в нём не проходят."""
    if not re.fullmatch(r"[!-~]+", endpoint):
        return False
    try:
        parts = urlsplit(endpoint)
        host = parts.hostname or ""
    except ValueError:
        return False
    return (
        parts.scheme == "https"
        and parts.netloc.lower() in (host, f"{host}:443")
        and HOST.fullmatch(host) is not None
        and (host in HOSTS or host.endswith(FAMILIES))
    )


def _sign(origin: str) -> str:
    """Подпись запроса: для какой службы, до какого часа и чья CRM."""
    site = settings.CRM_NAME or "almatyagroexport.kz"
    claims = {"aud": origin, "exp": int(time.time()) + TOKEN_SECONDS, "sub": f"https://{site}"}
    head = {"typ": "JWT", "alg": "ES256"}
    body = ".".join(
        _text(json.dumps(part, separators=(",", ":")).encode()) for part in (head, claims)
    )
    der = _key(settings.SECRET_KEY).sign(body.encode(), ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der)
    return f"{body}.{_text(r.to_bytes(32) + s.to_bytes(32))}"


def send(endpoint: str) -> None:
    """Пустой сигнал 1 устройству."""
    if not is_ours(endpoint):
        raise PushError(gone=True)
    parts = urlsplit(endpoint)
    request = urllib.request.Request(
        endpoint,
        method="POST",
        data=b"",
        headers={
            "Authorization": f"vapid t={_sign(f'https://{parts.hostname}')}, k={public_key()}",
            "Content-Type": "application/octet-stream",
            "TTL": str(KEEP_SECONDS),
            "Urgency": "high",
            "Topic": "chat",  # устройство было без связи — придёт 1 сигнал, а не все
        },
    )
    try:
        with _opener.open(request, timeout=TIMEOUT):
            return
    except urllib.error.HTTPError as problem:
        # 404 и 410 — адреса нет, 400 и 403 — он привязан к другому ключу CRM.
        raise PushError(gone=problem.code in (400, 403, 404, 410)) from None
    except net.LOST:
        raise PushError(gone=False) from None
