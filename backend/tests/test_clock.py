"""Границы местных суток (config/clock.py): 1 реализация для «сегодня» во всех модулях."""

from datetime import UTC, datetime

from django.utils import timezone

from config import clock


def local(*parts):
    return timezone.make_aware(datetime(*parts))


def test_day_bounds_are_local_midnights(settings):
    settings.TIME_ZONE = "Asia/Almaty"
    late = local(2026, 12, 2, 23, 59)
    assert (clock.day_start(late), clock.day_end(late)) == (local(2026, 12, 2), local(2026, 12, 3))
    # Полночь — уже новые сутки.
    midnight = local(2026, 12, 3)
    assert (clock.day_start(midnight), clock.day_end(midnight)) == (midnight, local(2026, 12, 4))
    # Время в UTC: 20:00 UTC — это 01:00 следующего дня в Алматы (UTC+5).
    evening = datetime(2026, 12, 2, 20, 0, tzinfo=UTC)
    assert (clock.day_start(evening), clock.day_end(evening)) == (midnight, local(2026, 12, 4))
