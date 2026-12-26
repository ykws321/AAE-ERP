"""Сбои экрана (T92, D-365): упал раздел или окно CRM — владелец платформы узнаёт сам, без снимка.

Экран шлёт место, текст ошибки браузера и версию. Повтор того же сбоя растит счётчик.
Текст ошибки может нести данные клиента: в запись идёт только то, что пишет сам браузер.
"""

import re
from datetime import datetime, timedelta

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from .models import ScreenFault

# Строка живёт 30 дней после последнего повтора. Больше 200 разных сбоев не храним.
KEEP = timedelta(days=30)
MAX_ROWS = 200
SHOWN = 20
# Беда «Моего дня»: сбой был за последние сутки.
FRESH = timedelta(days=1)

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
    now = now or timezone.now()
    place = place if PLACE.fullmatch(place) else ""
    build = build if BUILD.fullmatch(build) else ""
    with transaction.atomic():
        row, made = ScreenFault.objects.get_or_create(
            place=place, cause=clean(cause),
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
