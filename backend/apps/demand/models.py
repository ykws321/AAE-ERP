"""Лист ожидания и упущенный спрос (S35, D-141; вкладка «Товары и документы»).

Лист ожидания: клиент ждёт товар. Приход в 1С даёт менеджеру задачу и черновик сообщения.
Упущенный спрос: отказ клиента с товаром, количеством и причиной. Отчёт показывает его закупу.
"""

from django.conf import settings
from django.db import models
from django.db.models import Q


class Docs(models.TextChoices):
    """Режим документов: те же значения, что у заказа."""

    WITH = "with", "с документами"
    WITHOUT = "without", "без документов"


class Waiting(models.Model):
    class State(models.TextChoices):
        WAITING = "waiting", "ждёт"
        ARRIVED = "arrived", "товар пришёл"
        DONE = "done", "клиенту сообщили"
        CANCELLED = "cancelled", "снято"

    client = models.ForeignKey("clients.Client", on_delete=models.CASCADE, related_name="+")
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="+")
    quantity = models.DecimalField(max_digits=12, decimal_places=3)
    docs = models.CharField(max_length=10, choices=Docs.choices)
    # Заказ, в котором товара не хватило. Пусто — запись не из заказа.
    order = models.ForeignKey(
        "orders.Order", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # Сотрудник, который получит задачу о приходе.
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    state = models.CharField(max_length=10, choices=State.choices, default=State.WAITING)
    created_at = models.DateTimeField(auto_now_add=True)
    arrived_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        verbose_name = "лист ожидания"
        verbose_name_plural = "лист ожидания"
        ordering = ["-id"]
        constraints = [
            # 1 открытая запись на клиента, товар и режим документов.
            models.UniqueConstraint(
                fields=["client", "product", "docs"],
                condition=Q(state__in=["waiting", "arrived"]),
                name="demand_one_open_waiting",
            )
        ]

    def __str__(self):
        return f"{self.client_id}:{self.product_id}:{self.state}"


class Lost(models.Model):
    class Reason(models.TextChoices):
        NO_STOCK = "no_stock", "нет на складе"
        NO_DOCS = "no_docs", "нет с документами"
        NOT_IN_RANGE = "not_in_range", "нет в ассортименте"
        PRICE = "price", "цена"
        TERM = "term", "срок"

    client = models.ForeignKey("clients.Client", on_delete=models.CASCADE, related_name="+")
    # Товара нет в ассортименте — пусто, название в name.
    product = models.ForeignKey(
        "catalog.Product", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    name = models.CharField(max_length=255)
    quantity = models.DecimalField(max_digits=12, decimal_places=3)
    # Цена клиента на день записи: отчёт считает спрос в деньгах. Цены нет — пусто.
    price = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    reason = models.CharField(max_length=15, choices=Reason.choices)
    docs = models.CharField(max_length=10, choices=Docs.choices)
    order = models.ForeignKey(
        "orders.Order", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "упущенный спрос"
        verbose_name_plural = "упущенный спрос"
        ordering = ["-id"]

    def __str__(self):
        return f"{self.name}:{self.reason}"
