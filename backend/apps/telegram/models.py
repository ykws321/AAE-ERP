"""Утренняя сводка в Telegram (S55). Компания Telegram не использует: переключатель выключен
(D-098). Владелец платформы включает его в консоли, если компания решит иначе."""

from django.conf import settings
from django.db import models

from apps.summary.models import all_metrics


class Switch(models.Model):
    """1 строка: сводка включена, имя бота, номер следующего обновления Telegram."""

    on = models.BooleanField(default=False)
    bot_name = models.CharField(max_length=64, blank=True)
    offset = models.BigIntegerField(default=0)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "сводка в Telegram"
        verbose_name_plural = "сводка в Telegram"

    def __str__(self):
        return "включена" if self.on else "выключена"


class Link(models.Model):
    """Чат Telegram сотрудника. Код привязки хранится как хеш и живёт 15 минут."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                related_name="telegram")  # fmt: skip
    chat_id = models.CharField(max_length=40, blank=True)
    code_hash = models.CharField(max_length=64, blank=True, db_index=True)
    code_until = models.DateTimeField(null=True, blank=True)
    linked_at = models.DateTimeField(null=True, blank=True)
    morning = models.BooleanField(default=True)
    # Набор чисел сводки (S56, D-100). Его задаёт владелец платформы в консоли.
    metrics = models.JSONField(default=all_metrics)
    sent_on = models.DateField(null=True, blank=True)

    class Meta:
        verbose_name = "чат Telegram"
        verbose_name_plural = "чаты Telegram"

    def __str__(self):
        return f"Telegram {self.user_id}"
