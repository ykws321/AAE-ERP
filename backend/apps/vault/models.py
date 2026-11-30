from django.conf import settings
from django.db import models


class Secret(models.Model):
    """Ключ или токен внешней службы. Значение лежит в базе в зашифрованном виде."""

    name = models.CharField("имя", max_length=40, unique=True)
    token = models.TextField("зашифрованное значение")
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        verbose_name = "ключ"
        verbose_name_plural = "ключи"
        ordering = ["name"]

    def __str__(self):
        return self.name
