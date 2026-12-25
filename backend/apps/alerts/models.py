"""Устройства сотрудников, которым CRM сообщает о новом сообщении клиента (T67, D-314)."""

from django.conf import settings
from django.db import models


class Device(models.Model):
    """Адрес уведомлений, который дал браузер. «Выйти» и «Закрыть вход» уведомления останавливают,
    а простой — нет: утром телефон скажет о сообщении раньше, чем сотрудник откроет CRM."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    login = models.ForeignKey("accounts.LoginSession", on_delete=models.CASCADE, related_name="+")
    endpoint = models.CharField(max_length=1000, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "устройство с уведомлениями"
        verbose_name_plural = "устройства с уведомлениями"

    def __str__(self):
        return f"{self.user_id}:{self.login_id}"
