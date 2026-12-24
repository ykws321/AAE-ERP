"""Претензия клиента (вкладка «Процессы и воронки», воронка 5 «Рекламация»).

Этапы ведёт сделка воронки «Рекламация»: принята, проверка, решение, исполнение.
Здесь лежат данные претензии: заказ, товар, партия, фото, проверка, решение, источник.
"""

from django.conf import settings
from django.db import models

from apps.catalog.models import Product
from apps.deals.models import Deal
from apps.orders.models import Order


class Claim(models.Model):
    class Decision(models.TextChoices):
        REPLACE = "replace", "замена"
        RETURN = "return", "возврат"
        DISCOUNT = "discount", "скидка"
        REFUSE = "refuse", "отказ"

    class Source(models.TextChoices):
        SUPPLIER = "supplier", "поставщик"
        WAREHOUSE = "warehouse", "склад"
        DELIVERY = "delivery", "доставка"
        NONE = "none", "претензия не подтвердилась"

    deal = models.OneToOneField(Deal, on_delete=models.CASCADE, related_name="claim")
    order = models.ForeignKey(
        Order, null=True, blank=True, on_delete=models.SET_NULL, related_name="claims"
    )
    product = models.ForeignKey(
        Product, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    batch = models.CharField("партия", max_length=80, blank=True)
    problem = models.CharField("что не так", max_length=2000, blank=True)
    check_note = models.CharField("итог проверки", max_length=2000, blank=True)
    checked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    checked_at = models.DateTimeField(null=True, blank=True)
    decision = models.CharField(max_length=10, choices=Decision.choices, blank=True)
    source = models.CharField(
        "источник проблемы", max_length=10, choices=Source.choices, blank=True
    )
    decision_note = models.CharField(max_length=1000, blank=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    execution_note = models.CharField(max_length=1000, blank=True)
    executed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    executed_at = models.DateTimeField(null=True, blank=True)
    # Менеджер сообщил клиенту решение (D-257). told_by пусто — решение было до этой отметки.
    told_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    told_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]
        verbose_name = "претензия"
        verbose_name_plural = "претензии"

    def __str__(self):
        return f"Претензия {self.pk}"


class ClaimPhoto(models.Model):
    claim = models.ForeignKey(Claim, on_delete=models.CASCADE, related_name="photos")
    name = models.CharField(max_length=255)
    # Файл на диске: MEDIA_ROOT/claims/…
    path = models.CharField(max_length=255)
    size = models.PositiveIntegerField()
    mime = models.CharField(max_length=120)
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return self.name
