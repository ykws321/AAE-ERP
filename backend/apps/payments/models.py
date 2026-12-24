"""Оплата отгрузок (T32, D-168): отметка оплаты у каждой накладной 1С и заказа «без документов».

Отметку ставит CRM по оплате 1С или человек. Человек меняет любую отметку; журнал хранит все.
"""

from django.conf import settings
from django.db import models


class Check(models.Model):
    """Оплата отгрузки: заказ CRM («o:<номер>») или накладная 1С без заказа («s:<ссылка>»)."""

    class State(models.TextChoices):
        NEW = "new", "не проверено"
        PAID = "paid", "оплачено"
        WAITING = "waiting", "ждём"
        UNPAID = "unpaid", "не оплачено"

    class Method(models.TextChoices):
        CASH = "cash", "наличные"
        KASPI_QR = "kaspi_qr", "Kaspi QR"
        KASPI_INVOICE = "kaspi_invoice", "счёт Kaspi"
        KASPI_PAY = "kaspi_pay", "Kaspi Pay"
        KASPI_GOLD = "kaspi_gold", "Kaspi Gold"
        BANK = "bank", "банк"
        CARD = "card", "карта"

    class Source(models.TextChoices):
        ONEC = "onec", "оплата 1С"
        TERMS = "terms", "отсрочка клиента"
        ORDER = "order", "отметка в заказе"
        PERSON = "person", "человек"

    key = models.CharField(max_length=48, unique=True)
    day = models.DateField(db_index=True)
    order_id = models.PositiveIntegerField(null=True, blank=True, db_index=True)
    # Ссылка накладной 1С; у второй базы — с меткой «second:» (T38).
    sale_ref = models.CharField(max_length=48, blank=True, db_index=True)
    client = models.ForeignKey(
        "clients.Client", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # Имя контрагента 1С, если карточки клиента нет.
    party = models.CharField(max_length=255, blank=True)
    number = models.CharField(max_length=40, blank=True)
    total = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    # Менеджер: заказа или последнего заказа клиента. Менеджер отмечает свои строки.
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    state = models.CharField(max_length=8, choices=State.choices, default=State.NEW)
    method = models.CharField(max_length=14, choices=Method.choices, blank=True)
    source = models.CharField(max_length=6, choices=Source.choices, blank=True)
    wait_until = models.DateField(null=True, blank=True)
    note = models.CharField(max_length=255, blank=True)
    # Оплачено в 1С по этой отгрузке и оплата 1С на ту же сумму без связи (подсказка).
    onec_paid = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    # Возвраты товара по накладной этой отгрузки (T78): клиент за них не платит.
    returned = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    hint = models.CharField(max_length=40, blank=True)
    # Оплаты 1С, которые CRM уже применила: отменённую человеком оплату CRM не ставит снова.
    seen = models.JSONField(default=list, blank=True)
    checked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    checked_at = models.DateTimeField(null=True, blank=True)
    # Накладная пропала из 1С или заказ отменён: строки нет в списках.
    gone = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "оплата отгрузки"
        verbose_name_plural = "оплаты отгрузок"
        indexes = [models.Index(fields=["state", "day"])]

    def __str__(self):
        return self.key


class Setting(models.Model):
    """Настройка модуля. start — день первой сборки: отгрузки раньше в проверку не идут."""

    key = models.CharField(max_length=40, unique=True)
    value = models.JSONField()

    class Meta:
        verbose_name = "настройка оплат"
        verbose_name_plural = "настройки оплат"

    def __str__(self):
        return self.key
