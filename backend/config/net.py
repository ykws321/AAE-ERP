"""Чужие ответы: сайт, WhatsApp, Instagram, модель ИИ, расшифровка, Telegram.

Одно правило для всех модулей (D-232): связь рвётся и посреди ответа, а в тексте бывают знаки,
которые база не хранит.
"""

import http.client
import json
import re
import urllib.error

from config.text import storable

# Связи нет или она оборвалась. URLError и TimeoutError — тоже OSError. Обрыв посреди ответа
# (IncompleteRead) — нет: без него такой обрыв ронял задание и отдавал экрану ошибку 500 (T62).
LOST = (OSError, http.client.HTTPException)


def parse(raw: bytes | str):
    """JSON извне без знаков, которые база не хранит (D-230). Не JSON — ValueError."""
    return storable(json.loads(raw))


def refusal(problem: urllib.error.HTTPError, limit: int = 4096) -> bytes:
    """Тело отказа. Тела нет или оно оборвано — пусто: сам отказ известен по статусу."""
    try:
        return problem.read(limit) or b""
    except (*LOST, AttributeError, ValueError):
        return b""


def embedded(text: str) -> dict | None:
    """Словарь JSON из ответа модели: слова вокруг него не мешают. Нет словаря — None."""
    found = re.search(r"\{.*\}", text or "", re.S)
    try:
        return parse(found.group()) if found else None
    except ValueError:
        return None
