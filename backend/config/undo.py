"""«Вернуть»: путь назад у шага в 1 нажатие (T62, D-237).

Человек промахнулся на телефоне и закрыл чужую строку списка. Свой шаг он возвращает сам в течение
часа. Позже запись уже вошла в работу и отчёты: её правят обычным путём.
"""

from datetime import timedelta

from django.utils import timezone

from config.errors import ApiProblem

UNDO_TIME = timedelta(hours=1)


def can_undo(user, by_id: int | None, at) -> bool:
    """by_id и at — кто и когда сделал шаг."""
    return by_id == user.pk and at is not None and timezone.now() - at <= UNDO_TIME


def need_undo(user, by_id: int | None, at) -> None:
    if not can_undo(user, by_id, at):
        raise ApiProblem(409, "undo_late")
