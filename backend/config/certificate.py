"""Срок сертификата адреса CRM по имени (D-246).

Caddy продлевает сертификат сам, за 30 дней до конца. Ключ Cloudflare отозвали или роутер не
пустил — продления нет, а узнаёт об этом компания в день, когда браузеры не открыли CRM ни у кого.
Сервер читает только дату у своего же Caddy в сети Docker. Доверия к сертификату он тут не решает,
поэтому цепочку не проверяет: просроченный сертификат тоже должен назвать свою дату.
"""

import socket
import ssl
import time
from datetime import datetime, timedelta

from cryptography import x509
from django.conf import settings
from django.utils import timezone

# Caddy начинает за 30 дней до конца. Осталось 20 — 10 дней попыток не удались.
WARN = timedelta(days=20)
READ_EVERY = 3600  # секунд: «Мой день» открывают часто, дата меняется раз в 2 месяца
WAIT = 2  # секунды: молчащий Caddy не держит экран дня

_seen: dict = {"at": None, "until": None}


def read(name: str) -> datetime | None:
    """День конца сертификата у Caddy или None: имени нет, Caddy молчит, ответ не разобран."""
    context = ssl._create_unverified_context()
    try:
        with (
            socket.create_connection(("web", 443), timeout=WAIT) as plain,
            context.wrap_socket(plain, server_hostname=name) as secure,
        ):
            raw = secure.getpeercert(binary_form=True)
        return x509.load_der_x509_certificate(raw).not_valid_after_utc
    except (OSError, ValueError, TypeError):  # fmt: skip
        return None


def until() -> datetime | None:
    moment = time.monotonic()
    if _seen["at"] is None or moment - _seen["at"] >= READ_EVERY:
        _seen.update(at=moment, until=read(settings.CRM_NAME) if settings.CRM_NAME else None)
    return _seen["until"]


def troubles(now: datetime | None = None) -> list[dict]:
    """Беда для «Моего дня» владельца: сертификат скоро кончится и сам не продлился."""
    end = until()
    if end is None or end - (now or timezone.now()) >= WARN:
        return []
    return [{"kind": "certificate", "free": None, "at": end}]
