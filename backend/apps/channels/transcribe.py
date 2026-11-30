"""Запрос к службе расшифровки голосовых: соседний контейнер transcriber. Звук не уходит из сети."""

import json
import urllib.error
import urllib.request

from django.conf import settings

# Служба ждёт очередь 15 секунд и работает 80 секунд. Сервер gunicorn рвёт запрос через 120.
TIMEOUT = 100
# Запрос службы заданий не держит экран. Служба ждёт очередь 30 секунд и работает 420 секунд.
# Задание «идёт» дольше 600 секунд очередь считает зависшим.
PATIENT_TIMEOUT = 480
LONG = ("audio_too_long", "too_slow")


class TranscribeError(Exception):
    """Служба не дала текст.

    kind: off (выключена), down (не отвечает), busy (занята другим сообщением),
    bad (звук не разобран), long (звук длиннее границы службы).
    """

    def __init__(self, kind: str):
        super().__init__(kind)
        self.kind = kind


def is_on() -> bool:
    return bool(settings.TRANSCRIBER_URL and settings.TRANSCRIBER_KEY)


def _kind(problem: urllib.error.HTTPError) -> str:
    """Вид отказа службы по статусу и коду в теле ответа."""
    try:
        body = json.loads(problem.read(1024))
    except (ValueError, OSError):
        body = None
    code = body.get("error") if isinstance(body, dict) else None
    if problem.code == 503 and code == "busy":
        return "busy"
    if problem.code in (413, 422):
        return "long" if code in LONG else "bad"
    return "down"


def to_text(data: bytes, *, patient: bool = False) -> tuple[str, float]:
    """Текст голосового сообщения и длина звука в секундах.

    patient — запрос службы заданий: служба расшифровки даёт ему больше времени.
    """
    if not is_on():
        raise TranscribeError("off")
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
    limit = PATIENT_TIMEOUT if patient else TIMEOUT
    try:
        with urllib.request.urlopen(request, timeout=limit) as response:  # noqa: S310
            answer = json.loads(response.read(1024 * 1024))
    except urllib.error.HTTPError as problem:
        raise TranscribeError(_kind(problem)) from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        raise TranscribeError("down") from None
    if not isinstance(answer, dict):
        raise TranscribeError("down")
    return str(answer.get("text") or "").strip(), float(answer.get("seconds") or 0)
