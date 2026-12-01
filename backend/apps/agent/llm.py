"""Запрос к модели ИИ: Claude API, метод Messages. Модуль знает только HTTP.

Источник формата: docs.claude.com, «Using the Messages API». Ключ приходит аргументом
из хранилища ключей. В текст запроса ключ и секреты системы не идут.
"""

import json
import urllib.error
import urllib.request
from dataclasses import dataclass

from django.conf import settings

VERSION = "2023-06-01"
TIMEOUT = 60


# Вид ошибки модели -> код ошибки для экрана и журнала агента.
CODES = {"auth": "ai_key_rejected", "busy": "ai_busy", "down": "ai_down", "bad": "ai_down"}


class LlmError(Exception):
    """Модель не ответила. kind: auth (ключ не принят), busy (лимит службы), down, bad."""

    def __init__(self, kind: str):
        super().__init__(kind)
        self.kind = kind
        self.code = CODES[kind]


@dataclass
class Answer:
    text: str
    tokens_in: int
    tokens_out: int


def complete(system: str, user: str, *, model: str, key: str, max_tokens: int = 700) -> Answer:
    body = {
        "model": model,
        "max_tokens": max_tokens,
        "system": system,
        "messages": [{"role": "user", "content": user}],
    }
    request = urllib.request.Request(
        settings.AI_URL,
        method="POST",
        data=json.dumps(body).encode(),
        headers={
            "x-api-key": key,
            "anthropic-version": VERSION,
            "content-type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:  # noqa: S310
            data = json.loads(response.read(2 * 1024 * 1024))
    except urllib.error.HTTPError as problem:
        kinds = {401: "auth", 403: "auth", 429: "busy", 529: "busy"}
        raise LlmError(kinds.get(problem.code, "down" if problem.code >= 500 else "bad")) from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        raise LlmError("down") from None
    parts = data.get("content") if isinstance(data, dict) else None
    text = "".join(p.get("text", "") for p in parts or [] if p.get("type") == "text").strip()
    if not text:
        raise LlmError("bad")
    usage = data.get("usage") or {}
    return Answer(text, int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0))
