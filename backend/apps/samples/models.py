"""Заявка на образцы (вкладка «Процессы и воронки», воронки 1 и 3, этап «Образцы»).

Менеджер создаёт заявку из сделки. Склад выдаёт образцы. Менеджер или технолог
записывает отзыв клиента. Технолог помогает с тестом и пишет заметку.
"""

from django.conf import settings
from django.db import models

from apps.catalog.models import Product
from apps.clients.models import Client
from apps.deals.models import Deal


class SampleRequest(models.Model):
    class Status(models.TextChoices):
        REQUESTED = "requested", "ждёт выдачи"
        ISSUED = "issued", "выдано"
        DONE = "done", "есть отзыв"
        CANCELLED = "cancelled", "отменена"

    class Result(models.TextChoices):
        GOOD = "good", "подошло"
        BAD = "bad", "не подошло"
        NONE = "none", "нет ответа"

    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="sample_requests")
    deal = models.ForeignKey(
        Deal, null=True, blank=True, on_delete=models.SET_NULL, related_name="sample_requests"
    )
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.REQUESTED)
    note = models.CharField("заметка менеджера", max_length=500, blank=True)
    tech_note = models.CharField("заметка технолога", max_length=1000, blank=True)
    result = models.CharField(max_length=5, choices=Result.choices, blank=True)
    result_note = models.CharField("отзыв клиента", max_length=1000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    issued_at = models.DateTimeField(null=True, blank=True)
    issued_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    done_at = models.DateTimeField(null=True, blank=True)
    done_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    cancelled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-id"]
        verbose_name = "заявка на образцы"
        verbose_name_plural = "заявки на образцы"

    def __str__(self):
        return f"Образцы {self.pk}"


class SampleLine(models.Model):
    request = models.ForeignKey(SampleRequest, on_delete=models.CASCADE, related_name="lines")
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="+")
    quantity = models.DecimalField(max_digits=10, decimal_places=3)
    unit = models.CharField(max_length=20, blank=True)
    # Склад: этого образца нет (D-309). Заявка ждёт решения менеджера.
    missing = models.BooleanField("на складе нет", default=False)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"{self.product_id} × {self.quantity}"
