"""Хранилище ключей и токенов. Другие модули читают ключ только через get().

Значение шифрует Fernet (AES и HMAC). Ключ шифра система выводит из SECRET_KEY.
Смена SECRET_KEY делает старые значения нечитаемыми: владелец платформы вводит их заново.
Значение не идёт в ответ API, в журнал действий и в запрос к модели ИИ.
"""

import base64

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from django.conf import settings

from apps.audit.service import record
from config.errors import ApiProblem

from .models import Secret

# Имена ключей. Подпись и подсказка каждого имени лежат в web/src/strings.ts.
NAMES = (
    "ai_key",
    "elevenlabs_key",
    "meta_app_secret",
    "meta_page_token",
    "cloudflare_tunnel_token",
    "telegram_bot_token",
)
MAX_LENGTH = 4000


def _cipher() -> Fernet:
    key = HKDF(
        algorithm=hashes.SHA256(), length=32, salt=b"aae-crm-vault", info=b"secrets-v1"
    ).derive(settings.SECRET_KEY.encode())
    return Fernet(base64.urlsafe_b64encode(key))


def seal(text: str) -> str:
    """Шифрует значение для хранения в базе другим модулем: ключ второго фактора."""
    return _cipher().encrypt(text.encode()).decode()


def unseal(token: str) -> str | None:
    """Открывает значение seal(). SECRET_KEY сменили или строку испортили — None."""
    try:
        return _cipher().decrypt(token.encode()).decode()
    except (InvalidToken, ValueError):
        return None


def _open(secret: Secret) -> str | None:
    return unseal(secret.token)


def _known(name: str) -> str:
    if name not in NAMES:
        raise ApiProblem(404, "not_found")
    return name


def get(name: str) -> str:
    """Значение ключа для работы системы. Ключа нет или он не читается — пустая строка."""
    secret = Secret.objects.filter(name=name).first()
    return (_open(secret) or "") if secret else ""


def overview() -> list[dict]:
    """Состояние каждого ключа из списка. Значение в ответ не идёт."""
    have = {secret.name: secret for secret in Secret.objects.select_related("updated_by")}
    rows = []
    for name in NAMES:
        secret = have.get(name)
        rows.append(
            {
                "name": name,
                "is_set": secret is not None,
                "readable": secret is not None and _open(secret) is not None,
                "updated_at": secret.updated_at if secret else None,
                "updated_by": secret.updated_by if secret else None,
            }
        )
    return rows


def set_value(name: str, value: str, *, actor, request=None) -> None:
    value = str(value or "").strip()
    if not value:
        raise ApiProblem(422, "value_required")
    if len(value) > MAX_LENGTH:
        raise ApiProblem(422, "too_long")
    token = _cipher().encrypt(value.encode()).decode()
    _, created = Secret.objects.update_or_create(
        name=_known(name), defaults={"token": token, "updated_by": actor}
    )
    # Журнал хранит имя ключа. Значение в журнал не идёт.
    record("console.secret_set", actor=actor, request=request,
           data={"name": name, "replaced": not created})  # fmt: skip


def clear(name: str, *, actor, request=None) -> None:
    deleted, _ = Secret.objects.filter(name=_known(name)).delete()
    if deleted:
        record("console.secret_cleared", actor=actor, request=request, data={"name": name})
