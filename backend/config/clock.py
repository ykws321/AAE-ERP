"""Границы местных суток сервера: 1 реализация для всех модулей."""

from datetime import datetime, timedelta

from django.utils import timezone


def day_start(moment: datetime | None = None) -> datetime:
    """Начало местных суток, в которые попадает moment. Без moment — сегодня."""
    return timezone.localtime(moment).replace(hour=0, minute=0, second=0, microsecond=0)


def day_end(moment: datetime | None = None) -> datetime:
    """Начало следующих местных суток: граница «сегодня» для сроков задач."""
    tomorrow = timezone.localtime(moment).date() + timedelta(days=1)
    return timezone.make_aware(datetime.combine(tomorrow, datetime.min.time()))
