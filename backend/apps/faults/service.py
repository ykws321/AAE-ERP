"""Сбои CRM (T92, T100): упал экран или сервер ответил ошибкой — владелец платформы узнаёт сам.

Экран шлёт место, текст ошибки браузера и версию. Повтор того же сбоя растит счётчик.
Текст ошибки может нести данные клиента: в запись идёт только то, что пишет сам браузер.
Ошибка сервера (код 500) идёт без текста вовсе: маршрут, вид ошибки и место в коде (D-366).
"""

import logging
import re
import sys
import traceback
from datetime import datetime, timedelta
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.http import UnreadablePostError
from django.utils import timezone

from .models import ScreenFault

# Строка живёт 30 дней после последнего повтора. Больше 200 разных сбоев не храним.
KEEP = timedelta(days=30)
MAX_ROWS = 200
SHOWN = 20
# Беда «Моего дня»: сбой был за последние сутки.
FRESH = timedelta(days=1)

# Место сбоя, который случился на сервере. С экрана такое место не приходит.
SERVER = "server"

log = logging.getLogger(__name__)

PLACE = re.compile(r"[a-z_]{1,30}(/[a-z0-9_-]{1,30})?", re.ASCII)
BUILD = re.compile(r"[\w./ -]{1,120}", re.ASCII)
EMAIL = re.compile(r"\S+@\S+")
# Слово в кавычках остаётся, если это имя поля или функции: reading 'name'. Апостроф внутри слова
# (can't) — не кавычка.
QUOTED = re.compile(r"(?<!\w)(['\"`])(?![\w$.]{1,40}\1)(.*?)\1(?!\w)", re.ASCII)
FOREIGN = re.compile(r"[^\x20-\x7e]+(?:\s+[^\x20-\x7e]+)*")
NUMBER = re.compile(r"\+?\d[\d\s()-]{2,}\d")


def clean(text: str) -> str:
    """Текст ошибки без данных клиента: без имён, телефонов, почты и содержания записей."""
    text = EMAIL.sub("…", " ".join(text.split()))
    text = QUOTED.sub(r"\1…\1", text)
    text = NUMBER.sub("N", text)
    return FOREIGN.sub("…", text)[:300]


def report(user, place: str, cause: str, build: str, now: datetime | None = None) -> None:
    """Сбой с экрана сотрудника. Место и версия не по образцу — пустые: сам сбой важнее."""
    place = place if PLACE.fullmatch(place) and place != SERVER else ""
    build = build if BUILD.fullmatch(build) else ""
    _keep(user, place, clean(cause), build, now or timezone.now())


def on_server_error(sender, request=None, **kwargs) -> None:
    """Запрос закончился кодом 500. Человек видит «CRM не отвечает», причина оставалась в журнале
    контейнера, а его никто не читает (T100). Запись не удалась — ответ на запрос важнее."""
    problem = sys.exc_info()[1]
    # Связь телефона оборвалась посреди файла: это не ошибка CRM.
    if problem is None or isinstance(problem, UnreadablePostError):
        return
    try:
        user = getattr(request, "user", None)
        user = user if user is not None and user.is_authenticated else None
        _keep(user, SERVER, server_cause(request, problem), "", timezone.now())
    except Exception:
        log.exception("сбой сервера не записан")


def server_cause(request, problem: BaseException) -> str:
    """«GET orders/<order_id> · ValueError · apps/orders/service.py:12»: без текста и номеров."""
    found = getattr(request, "resolver_match", None)
    route = found.route.removeprefix("api/v1/") if found else ""
    # Последний шаг в своём коде: библиотека под ним причину не называет.
    where = ""
    for step in traceback.extract_tb(problem.__traceback__):
        path = Path(step.filename)
        if any(path.is_relative_to(settings.BASE_DIR / own) for own in ("apps", "config")):
            where = f"{path.relative_to(settings.BASE_DIR).as_posix()}:{step.lineno}"
    parts = [f"{request.method} {route}".strip(), type(problem).__name__, where]
    return " · ".join(part for part in parts if part)[:300]


def _keep(user, place: str, cause: str, build: str, now: datetime) -> None:
    with transaction.atomic():
        row, made = ScreenFault.objects.get_or_create(
            place=place, cause=cause,
            defaults={"build": build, "first_at": now, "last_at": now, "last_by": user},
        )  # fmt: skip
        if not made:
            ScreenFault.objects.filter(pk=row.pk).update(
                times=F("times") + 1, build=build, last_at=now, last_by=user
            )
    if made:
        _prune(now)


def _prune(now: datetime) -> None:
    ScreenFault.objects.filter(last_at__lt=now - KEEP).delete()
    extra = ScreenFault.objects.values_list("pk", flat=True)[MAX_ROWS:]
    ScreenFault.objects.filter(pk__in=list(extra)).delete()


def overview(now: datetime | None = None) -> dict:
    """Последние сбои для консоли платформы."""
    since = (now or timezone.now()) - KEEP
    rows = ScreenFault.objects.filter(last_at__gte=since).select_related("last_by")[:SHOWN]
    return {
        "items": [
            {"place": row.place, "cause": row.cause, "build": row.build, "times": row.times,
             "last_at": row.last_at, "last_by": _name(row.last_by)}
            for row in rows
        ]
    }  # fmt: skip


def _name(user) -> str:
    return (user.get_full_name() or user.email) if user else ""


def troubles(now: datetime | None = None) -> list[dict]:
    """Беда для «Моего дня» владельца: консоль открывают редко (D-246)."""
    row = ScreenFault.objects.first()
    if row is None or row.last_at < (now or timezone.now()) - FRESH:
        return []
    return [{"kind": "screens", "free": None, "at": row.last_at}]
