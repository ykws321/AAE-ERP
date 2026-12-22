"""Расшифровка голосовых: выбор способа и запрос к службе.

Способ own — своя служба в соседнем контейнере transcriber: звук не уходит с сервера.
Способ elevenlabs — платная служба ElevenLabs: звук уходит на её серверы (D-046).
Способ выбирает владелец платформы в консоли. По умолчанию: своя служба.
"""

import json
import urllib.error
import urllib.request

from django.conf import settings

from apps.vault import service as vault

from . import elevenlabs
from .models import VoicePolicy

# Служба ждёт очередь 15 секунд и работает 80 секунд. Сервер gunicorn рвёт запрос через 120.
TIMEOUT = 100
# Запрос службы заданий не держит экран. Служба ждёт очередь 30 секунд и работает 420 секунд.
# Задание «идёт» дольше 600 секунд очередь считает зависшим.
PATIENT_TIMEOUT = 480
LONG = ("audio_too_long", "too_slow")


OWN, ELEVENLABS = VoicePolicy.Provider.OWN, VoicePolicy.Provider.ELEVENLABS
# ElevenLabs не дала текст по своей причине: система берёт свою службу, когда она включена.
FALLBACK = ("down", "auth", "busy")


class TranscribeError(Exception):
    """Служба не дала текст.

    kind: off (выключена), down (не отвечает), busy (занята другим сообщением),
    bad (звук не разобран), long (звук длиннее границы службы), auth (ключ отклонён).
    """

    def __init__(self, kind: str):
        super().__init__(kind)
        self.kind = kind


def own_is_on() -> bool:
    """Своя служба расшифровки включена: адрес и ключ заданы."""
    return bool(settings.TRANSCRIBER_URL and settings.TRANSCRIBER_KEY)


def policy() -> VoicePolicy:
    """Настройка расшифровки. Чтение строку не создаёт: просмотр экрана (S96) — без записи."""
    return VoicePolicy.objects.filter(pk=1).first() or VoicePolicy(pk=1)


def provider() -> str:
    """Способ расшифровки сейчас: own, elevenlabs или пустая строка (расшифровка выключена)."""
    if policy().provider == ELEVENLABS and vault.get("elevenlabs_key"):
        return ELEVENLABS
    return OWN if own_is_on() else ""


def is_on() -> bool:
    return bool(provider())


def _kind(problem: urllib.error.HTTPError) -> str:
    """Вид отказа службы по статусу и коду в теле ответа."""
    try:
        body = json.loads(problem.read(1024))
    except ValueError, OSError:
        body = None
    code = body.get("error") if isinstance(body, dict) else None
    if problem.code == 503 and code == "busy":
        return "busy"
    if problem.code in (413, 422):
        return "long" if code in LONG else "bad"
    return "down"


def to_text(data: bytes, *, patient: bool = False) -> tuple[str, float, str]:
    """Текст голосового сообщения, длина звука в секундах и способ расшифровки.

    patient — запрос службы заданий: служба расшифровки даёт ему больше времени.
    """
    kind = provider()
    if not kind:
        raise TranscribeError("off")
    limit = PATIENT_TIMEOUT if patient else TIMEOUT
    if kind == ELEVENLABS:
        try:
            text, seconds = elevenlabs.to_text(data, vault.get("elevenlabs_key"), timeout=limit)
            return text, seconds, ELEVENLABS
        except elevenlabs.Refused as problem:
            if problem.kind not in FALLBACK or not own_is_on():
                raise TranscribeError(problem.kind) from None
    return (*_own(data, patient=patient, limit=limit), OWN)


def _own(data: bytes, *, patient: bool, limit: float) -> tuple[str, float]:
    """Запрос к своей службе расшифровки."""
    headers = {
        "Authorization": f"Bearer {settings.TRANSCRIBER_KEY}",
        "Content-Type": "application/octet-stream",
    }
    if patient:
        headers["X-Patient"] = "1"
    request = urllib.request.Request(
        settings.TRANSCRIBER_URL.rstrip("/") + "/transcribe",
        method="POST",
        data=data,
        headers=headers,
    )
    try:
        with urllib.request.urlopen(request, timeout=limit) as response:  # noqa: S310
            answer = json.loads(response.read(1024 * 1024))
    except urllib.error.HTTPError as problem:
        raise TranscribeError(_kind(problem)) from None
    except urllib.error.URLError, TimeoutError, OSError, ValueError:
        raise TranscribeError("down") from None
    if not isinstance(answer, dict):
        raise TranscribeError("down")
    return str(answer.get("text") or "").strip(), float(answer.get("seconds") or 0)
