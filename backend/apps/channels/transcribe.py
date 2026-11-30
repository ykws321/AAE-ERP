"""Запрос к службе расшифровки голосовых: соседний контейнер transcriber. Звук не уходит из сети."""

import json
import urllib.error
import urllib.request

from django.conf import settings

TIMEOUT = 180


class TranscribeError(Exception):
    """Служба не дала текст. kind: off (выключена), down (не отвечает), bad (звук не разобран)."""

    def __init__(self, kind: str):
        super().__init__(kind)
        self.kind = kind


def is_on() -> bool:
    return bool(settings.TRANSCRIBER_URL and settings.TRANSCRIBER_KEY)


def to_text(data: bytes) -> tuple[str, float]:
    """Текст голосового сообщения и длина звука в секундах."""
    if not is_on():
        raise TranscribeError("off")
    request = urllib.request.Request(
        settings.TRANSCRIBER_URL.rstrip("/") + "/transcribe",
        method="POST",
        data=data,
        headers={
            "Authorization": f"Bearer {settings.TRANSCRIBER_KEY}",
            "Content-Type": "application/octet-stream",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:  # noqa: S310
            answer = json.loads(response.read(1024 * 1024))
    except urllib.error.HTTPError as problem:
        raise TranscribeError("bad" if problem.code in (413, 422) else "down") from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        raise TranscribeError("down") from None
    if not isinstance(answer, dict):
        raise TranscribeError("down")
    return str(answer.get("text") or "").strip(), float(answer.get("seconds") or 0)
