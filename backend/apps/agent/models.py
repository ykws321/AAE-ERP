from django.conf import settings
from django.db import models

from apps.channels.models import Dialog, Message


class Policy(models.Model):
    """Настройка агента общения. В таблице 1 строка: её меняет владелец платформы в консоли."""

    drafts_on = models.BooleanField("черновики включены", default=False)
    # Как агент называет себя, решает компания (limits.md, пункт 4).
    intro = models.CharField("представление", max_length=200, blank=True)
    model = models.CharField("модель ИИ", max_length=60, default="claude-sonnet-5-5")
    daily_limit = models.PositiveIntegerField("черновиков в день", default=200)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        verbose_name = "настройка агента"
        verbose_name_plural = "настройка агента"

    def __str__(self):
        return "настройка агента"


class Draft(models.Model):
    """Черновик ответа агента на сообщение клиента. Клиенту его отправляет только человек."""

    class Status(models.TextChoices):
        READY = "ready", "готов"
        HANDOFF = "handoff", "агент передал диалог человеку"
        USED = "used", "сотрудник ответил"
        DROPPED = "dropped", "убран"

    dialog = models.ForeignKey(Dialog, on_delete=models.CASCADE, related_name="drafts")
    # Сообщение клиента, на которое отвечает черновик. Система стёрла сообщение — стёрт и черновик.
    message = models.ForeignKey(Message, on_delete=models.CASCADE, related_name="drafts")
    status = models.CharField(max_length=10, choices=Status.choices)
    reason = models.CharField("причина передачи", max_length=20, blank=True)
    text = models.TextField(blank=True)
    note = models.CharField("сводка для менеджера", max_length=500, blank=True)
    instruction = models.CharField("правка менеджера", max_length=500, blank=True)
    # Ответ, который сотрудник отправил на самом деле. Нужен для обучения агента.
    final_text = models.TextField(blank=True)
    edited = models.BooleanField(default=False)
    asked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    model = models.CharField(max_length=60, blank=True)
    tokens_in = models.PositiveIntegerField(default=0)
    tokens_out = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "черновик агента"
        verbose_name_plural = "черновики агента"
        ordering = ["-id"]

    def __str__(self):
        return f"{self.dialog_id}:{self.status}"
