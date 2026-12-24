"""Раздел «Склад»: очереди сборки и отгрузки. Данные заказов берёт модуль заказов.

Остатки 1С появятся здесь после чтения склада (задача S03).
"""

from apps.orders import service as orders
from apps.samples import service as samples_module
from config.errors import ApiProblem


def queue(user, *, view: str, q: str = "", limit: int) -> dict:
    return orders.stock_queue(user, view=view, q=q, limit=limit)


# Склад видит только 2 вида заявок на образцы: выдать и выдано.
SAMPLE_VIEWS = ("requested", "issued")


def samples(user, *, view: str, offset: int = 0, limit: int) -> dict:
    if view not in SAMPLE_VIEWS:
        raise ApiProblem(422, "bad_view")
    data = samples_module.listing(user, view=view, offset=offset, limit=limit)
    return {**data, "counts": {key: data["counts"][key] for key in SAMPLE_VIEWS}}


def _seen(item) -> dict:
    """Заявка для склада. Вне 2 видов склада (отменена, есть отзыв) он видит только состояние и
    товары: отзыв клиента и заметка технолога — не для него (D-309)."""
    data = samples_module.out(item)
    if item.status not in SAMPLE_VIEWS:
        data |= {"result": "", "result_note": "", "tech_note": ""}
    return data


def issue_sample(user, request_id: int, *, request=None) -> dict:
    return _seen(samples_module.issue(user, request_id, request=request))


def sample(user, request_id: int) -> dict:
    """1 заявка заново: пока окно было открыто, менеджер её отменил."""
    return _seen(samples_module.get_request(user, request_id))


def sample_missing(user, request_id: int, product_id: int, *, missing: bool, request=None) -> dict:
    item = samples_module.mark_missing(
        user, request_id, product_id, missing=missing, request=request
    )
    return _seen(item)


def sample_back(user, request_id: int, *, request=None) -> dict:
    return _seen(samples_module.take_back(user, request_id, request=request))
