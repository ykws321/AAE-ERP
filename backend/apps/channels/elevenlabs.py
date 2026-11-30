"""Запрос к службе ElevenLabs: расшифровка голосового моделью Scribe.

Способ платный. Звук клиента уходит на серверы ElevenLabs. Способ включает владелец
платформы в консоли (D-046). Ключ лежит в хранилище ключей и идёт только в заголовок запроса.
"""

import json
import urllib.error
import urllib.request
import uuid

from django.conf import settings

MODEL = "scribe_v2"
MAX_ANSWER = 4 * 1024 * 1024
# Статус ответа → вид отказа. Ключ отклонён или кончился баланс: auth.
KINDS = {401: "auth", 402: "auth", 403: "auth", 429: "busy"}


class Refused(Exception):
    """Служба не дала текст. kind: auth (ключ отклонён), busy, bad (звук не разобран), down."""

    def __init__(self, kind: str):
        super().__init__(kind)
        self.kind = kind


def _form(fields: dict[str, str], data: bytes) -> tuple[bytes, str]:
    """Тело запроса multipart/form-data: поля формы и файл звука."""
    boundary = uuid.uuid4().hex
    lines = []
    for name, value in fields.items():
        lines += [f"--{boundary}", f'Content-Disposition: form-data; name="{name}"', "", value]
    lines += [
        f"--{boundary}",
        'Content-Disposition: form-data; name="file"; filename="voice"',
        "Content-Type: application/octet-stream",
        "",
        "",
    ]
    tail = f"\r\n--{boundary}--\r\n".encode()
    return "\r\n".join(lines).encode() + data + tail, f"multipart/form-data; boundary={boundary}"


def _seconds(answer: dict) -> float:
    """Длина звука: поле ответа или конец последнего слова."""
    seconds = answer.get("audio_duration_secs")
    if isinstance(seconds, int | float) and not isinstance(seconds, bool):
        return float(seconds)
    words = answer.get("words")
    ends = [
        word["end"]
        for word in (words if isinstance(words, list) else [])
        if isinstance(word, dict) and isinstance(word.get("end"), int | float)
    ]
    return float(max(ends, default=0))


def to_text(data: bytes, key: str, *, timeout: float) -> tuple[str, float]:
    """Текст голосового сообщения и длина звука в секундах."""
    # Метки звуков («(смех)») в тексте не нужны: менеджер читает слова клиента.
    body, content_type = _form({"model_id": MODEL, "tag_audio_events": "false"}, data)
    request = urllib.request.Request(
        settings.ELEVENLABS_URL,
        method="POST",
        data=body,
        headers={"xi-api-key": key, "Content-Type": content_type},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
            answer = json.loads(response.read(MAX_ANSWER))
    except urllib.error.HTTPError as problem:
        default = "down" if problem.code >= 500 else "bad"
        raise Refused(KINDS.get(problem.code, default)) from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        raise Refused("down") from None
    if not isinstance(answer, dict):
        raise Refused("down")
    return str(answer.get("text") or "").strip(), _seconds(answer)
