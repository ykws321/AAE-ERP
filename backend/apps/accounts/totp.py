"""Код второго фактора: TOTP по RFC 6238 (HMAC-SHA1, 6 цифр, шаг 30 секунд).

Приложения кодов (Google Authenticator, Microsoft Authenticator, 2FAS) дают тот же код.
"""

import base64
import hashlib
import hmac
import secrets
import struct
from datetime import datetime
from urllib.parse import quote

from config.text import number_text

STEP_SECONDS = 30
DIGITS = 6
# Часы телефона могут отставать: код прошлого и следующего шага тоже верен.
DRIFT = 1


def new_secret() -> str:
    """Новый ключ: 20 случайных байт в base32 без «=»."""
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def step_of(moment: datetime) -> int:
    return int(moment.timestamp()) // STEP_SECONDS


def code_at(secret: str, step: int) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8), casefold=True)
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10**DIGITS).zfill(DIGITS)


def match(secret: str, code: str, moment: datetime, last_step: int) -> int | None:
    """Шаг, которому подходит код. Код шага не новее last_step не подходит: защита от повтора."""
    # Цифры приводятся к 0–9: compare_digest не принимает другие знаки, а «１２» даёт телефон Китая.
    code = number_text("".join(code.split()), DIGITS)
    if code is None:
        return None
    now = step_of(moment)
    for step in range(now - DRIFT, now + DRIFT + 1):
        if step > last_step and hmac.compare_digest(code_at(secret, step), code):
            return step
    return None


def uri(secret: str, email: str, issuer: str) -> str:
    """Ссылка otpauth:// для QR-кода приложения кодов."""
    label = quote(f"{issuer}:{email}")
    return f"otpauth://totp/{label}?secret={secret}&issuer={quote(issuer)}&digits={DIGITS}&period={STEP_SECONDS}"
