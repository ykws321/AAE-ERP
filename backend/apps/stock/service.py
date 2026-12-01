"""Раздел «Склад»: очереди сборки и отгрузки. Данные заказов берёт модуль заказов.

Остатки 1С появятся здесь после чтения склада (задача S03).
"""

from apps.orders import service as orders


def queue(user, *, view: str, q: str = "") -> dict:
    return orders.stock_queue(user, view=view, q=q)
