"""Раздел «Склад»: очереди сборки и отгрузки. Данные заказов берёт модуль заказов.

Остатки 1С появятся здесь после чтения склада (задача S03).
"""

from apps.orders import service as orders
from apps.samples import service as samples_module
from config.errors import ApiProblem


def queue(user, *, view: str, q: str = "") -> dict:
    return orders.stock_queue(user, view=view, q=q)


# Склад видит только 2 вида заявок на образцы: выдать и выдано.
SAMPLE_VIEWS = ("requested", "issued")


def samples(user, *, view: str, offset: int = 0) -> dict:
    if view not in SAMPLE_VIEWS:
        raise ApiProblem(422, "bad_view")
    data = samples_module.listing(user, view=view, offset=offset)
    return {**data, "counts": {key: data["counts"][key] for key in SAMPLE_VIEWS}}


def issue_sample(user, request_id: int, *, request=None) -> dict:
    return samples_module.out(samples_module.issue(user, request_id, request=request))
