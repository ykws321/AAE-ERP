"""Кампания = 1 рассылка WhatsApp по сегменту (вкладка «Кампании и рассылки»)."""

from django.conf import settings
from django.db import models


class Campaign(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "черновик"
        APPROVAL = "approval", "ждёт РОП"
        RUNNING = "running", "идёт"
        DONE = "done", "завершена"
        STOPPED = "stopped", "остановлена"

    name = models.CharField("название", max_length=120)
    segment = models.CharField("сегмент", max_length=20)
    city = models.CharField("город сегмента", max_length=120, blank=True)
    channel = models.ForeignKey("channels.Channel", on_delete=models.PROTECT, related_name="+")
    text = models.TextField("текст")
    # Второй вариант текста: половина сегмента получает его.
    text_b = models.TextField("текст B", blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    size = models.PositiveIntegerField(default=0)
    control_size = models.PositiveIntegerField(default=0)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-id"]

    def __str__(self):
        return self.name


class Recipient(models.Model):
    class State(models.TextChoices):
        PENDING = "pending", "ждёт"
        SENT = "sent", "отправлено"
        SKIPPED = "skipped", "пропущен"

    campaign = models.ForeignKey(Campaign, on_delete=models.CASCADE, related_name="recipients")
    client = models.ForeignKey("clients.Client", on_delete=models.CASCADE, related_name="+")
    dialog_id = models.BigIntegerField()
    variant = models.CharField(max_length=1, default="a")
    # Контрольная группа: сообщение не получает, по ней считают чистый эффект.
    control = models.BooleanField(default=False)
    state = models.CharField(max_length=10, choices=State.choices, default=State.PENDING)
    reason = models.CharField(max_length=30, blank=True)
    message_id = models.BigIntegerField(null=True, blank=True)
    due_at = models.DateTimeField(db_index=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["campaign", "client"], name="campaigns_recipient_uniq")
        ]
        ordering = ["due_at", "id"]

    def __str__(self):
        return f"{self.campaign_id}:{self.client_id}"
