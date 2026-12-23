"""1 запись правят 2 человека или 2 окна (T62, D-236).

Запись, которую форма пишет целиком (строки заказа, цели плана, правила сетки), приходит с временем
правки, которое человек видел. За это время её изменил кто-то другой — отказ: чужая правка не
стирается молча. Без заголовка пишет старая вкладка: она работает по-прежнему.
"""

from django.core.serializers.json import DjangoJSONEncoder

from config.errors import ApiProblem

HEADER = "X-Seen"
NEW = "none"  # записи ещё нет: форма открыта пустой


def stamp(moment) -> str:
    """Время правки тем же текстом, каким его отдаёт API."""
    return NEW if moment is None else DjangoJSONEncoder().default(moment)


def need_seen(request, moment) -> None:
    """moment — время последней правки записи под замком. None — записи не было."""
    seen = request.headers.get(HEADER) if request is not None else None
    if seen is not None and seen != stamp(moment):
        raise ApiProblem(409, "changed_elsewhere")
