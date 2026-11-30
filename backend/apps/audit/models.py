from django.conf import settings
from django.db import models


class AuditLog(models.Model):
    """1 запись = 1 действие. Записи только добавляются.

    Журнал растёт без предела. Срок хранения записей нужно задать до запуска в работу.
    """

    created_at = models.DateTimeField("время", auto_now_add=True, db_index=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="кто",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    # Почта хранится отдельно: запись остаётся понятной после удаления сотрудника.
    actor_email = models.CharField("почта", max_length=254, blank=True, db_index=True)
    action = models.CharField("действие", max_length=64, db_index=True)
    object_type = models.CharField("тип объекта", max_length=64, blank=True)
    object_id = models.CharField("номер объекта", max_length=64, blank=True)
    data = models.JSONField("данные", default=dict, blank=True)
    ip = models.GenericIPAddressField("адрес", null=True, blank=True)

    class Meta:
        verbose_name = "запись журнала"
        verbose_name_plural = "журнал действий"
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"{self.created_at:%Y-%m-%d %H:%M} {self.action} {self.actor_email}"
