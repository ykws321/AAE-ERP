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

    class Supply(models.TextChoices):
        ORDERED = "ordered", "заказали у поставщика"
        REFUSED = "refused", "не закупаем"

    client = models.ForeignKey("clients.Client", on_delete=models.CASCADE, related_name="+")
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="+")
    quantity = models.DecimalField(max_digits=12, decimal_places=3)
    # Единица на день записи: 1С сменила «кг» на «шт» — клиент ждёт те же 100 кг (T62).
    unit = models.CharField(max_length=20, blank=True)
    docs = models.CharField(max_length=10, choices=Docs.choices)
    # Заказ, в котором товара не хватило. Пусто — запись не из заказа.
    order = models.ForeignKey(
        "orders.Order", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # Клиент ждёт это сверх того, что уже в заказе: остаток уменьшенного заказа (D-304, D-312).
    rest = models.BooleanField(default=False)
    # Ответ закупа о товаре: заказали или не закупаем, и что об этом сказать клиенту (D-312).
    supply = models.CharField(max_length=10, choices=Supply.choices, blank=True)
    supply_note = models.CharField(max_length=200, blank=True)
    supply_at = models.DateTimeField(null=True, blank=True)
    supply_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # Задача сделки «Товар пришёл»: она и запись — 1 дело и закрываются вместе (D-312).
    task = models.ForeignKey(
        "deals.Task", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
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


class Pair(models.Model):
    """Пара товаров, которую система нашла в продажах 1С (S80). Человек отвечает на каждую.

    swap — «other вместо product»: принятая пара идёт в замены товара.
    together — «other берут вместе с product»: принятую пару предлагает форма заказа.
    """

    class Kind(models.TextChoices):
        SWAP = "swap", "замена"
        TOGETHER = "together", "берут вместе"

    class State(models.TextChoices):
        NEW = "new", "ждёт ответа"
        ACCEPTED = "accepted", "принята"
        REJECTED = "rejected", "отклонена"

    kind = models.CharField(max_length=8, choices=Kind.choices)
    product = models.ForeignKey("catalog.Product", on_delete=models.CASCADE, related_name="+")
    other = models.ForeignKey("catalog.Product", on_delete=models.CASCADE, related_name="+")
    clients = models.PositiveIntegerField()  # сколько клиентов дали этот признак
    state = models.CharField(max_length=8, choices=State.choices, default=State.NEW)
    found_at = models.DateTimeField(auto_now=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        verbose_name = "пара товаров"
        verbose_name_plural = "пары товаров"
        ordering = ["-clients", "id"]
        constraints = [
            models.UniqueConstraint(fields=["kind", "product", "other"], name="demand_pair_uniq")
        ]

    def __str__(self):
        return f"{self.kind}:{self.product_id}:{self.other_id}"


class Ask(models.Model):
    """Вопрос клиента о товаре, которого нет (S80): «есть ли у вас…» в переписке.

    Система только предлагает. Менеджер пишет отказ в упущенный спрос или закрывает подсказку."""

    class State(models.TextChoices):
        NEW = "new", "ждёт ответа"
        LOGGED = "logged", "записан отказ"
        WAITS = "waits", "в листе ожидания"
        DISMISSED = "dismissed", "не спрос"

    message = models.OneToOneField("channels.Message", on_delete=models.CASCADE, related_name="+")
    # Товар каталога без свободного остатка. Пусто — такого товара в каталоге нет.
    product = models.ForeignKey(
        "catalog.Product", null=True, blank=True, on_delete=models.CASCADE, related_name="+"
    )
    name = models.CharField(max_length=255)  # товар словами клиента или название из каталога
    state = models.CharField(max_length=10, choices=State.choices, default=State.NEW)
    lost = models.ForeignKey(
        Lost, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        verbose_name = "вопрос о товаре"
        verbose_name_plural = "вопросы о товаре"
        ordering = ["-id"]

    def __str__(self):
        return f"{self.message_id}:{self.name}:{self.state}"
