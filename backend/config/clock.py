"""Границы местных суток сервера и дата, которую прислал человек: 1 реализация для всех модулей."""

from datetime import date, datetime, timedelta
from typing import Annotated

from django.utils import timezone
from pydantic import AfterValidator

from config.errors import ApiProblem

# «2026» в поле даты набирают по цифре: 0002, 0020, 0202. Время года 0001 база пишет, но не
# читает, и карточка сделки с такой задачей больше не открывалась (T62, круг 111).
FIRST_DAY, LAST_DAY = date(2000, 1, 1), date(2099, 12, 31)


def real_day(day: date) -> date:
    """Дата из жизни компании: с 2000 по 2099 год. Иначе — bad_date."""
    if not FIRST_DAY <= day <= LAST_DAY:
        raise ApiProblem(422, "bad_date")
    return day


# Дата в запросе. Поле схемы и параметр адреса берут этот тип, а не date.
Day = Annotated[date, AfterValidator(real_day)]


def read_day(value) -> date:
    """Дата из текста «ГГГГ-ММ-ДД». Не дата или не наш век — bad_date."""
    try:
        return real_day(date.fromisoformat(value))
    except TypeError, ValueError:
        raise ApiProblem(422, "bad_date") from None


def day_start(moment: datetime | None = None) -> datetime:
    """Начало местных суток, в которые попадает moment. Без moment — сегодня."""
    return timezone.localtime(moment).replace(hour=0, minute=0, second=0, microsecond=0)


def day_end(moment: datetime | None = None) -> datetime:
    """Начало следующих местных суток: граница «сегодня» для сроков задач."""
    tomorrow = timezone.localtime(moment).date() + timedelta(days=1)
    return timezone.make_aware(datetime.combine(tomorrow, datetime.min.time()))
