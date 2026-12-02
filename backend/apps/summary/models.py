"""Утренняя сводка в WhatsApp (S56, D-100). Переключатель компании выключен. Получатели —
сотрудники с учётной записью CRM, не больше 5. Номер получателя вводит владелец платформы."""

from django.conf import settings
from django.db import models

# Каталог чисел сводки по порядку строк сообщения. Получатель видит свой набор (D-100).
METRICS = ("shipped", "paid", "leads", "new_clients", "dialogs", "overdue", "plan")


def all_metrics() -> list[str]:
    """Набор чисел по умолчанию: весь каталог."""
    return list(METRICS)


class Switch(models.Model):
    """1 строка: сводка в WhatsApp включена и номер компании, с которого она уходит."""

    on = models.BooleanField(default=False)
    channel = models.ForeignKey(
        "channels.Channel", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "сводка в WhatsApp"
        verbose_name_plural = "сводка в WhatsApp"

    def __str__(self):
        return "включена" if self.on else "выключена"


class Recipient(models.Model):
    """Сотрудник, которому сводка уходит в WhatsApp, и его набор чисел."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="summary_recipients"
    )
    phone = models.CharField(max_length=20, unique=True)
    metrics = models.JSONField(default=all_metrics)
    # День последней сводки и её сообщение: статус берётся из сообщения, не из факта очереди.
    sent_on = models.DateField(null=True, blank=True)
    message = models.ForeignKey(
        "channels.Message", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # Код причины, по которой сводка не встала в очередь в последний раз. Пусто — причины нет.
    error = models.CharField(max_length=40, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "получатель сводки"
        verbose_name_plural = "получатели сводки"
        ordering = ["id"]

    def __str__(self):
        return f"сводка {self.user_id}"
