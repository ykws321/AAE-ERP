from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.clients.models import Client


class Deal(models.Model):
    """Сделка: работа с клиентом в 1 воронке от старта до результата."""

    class Result(models.TextChoices):
        OPEN = "open", "идёт"
        WON = "won", "успех"
        LOST = "lost", "отказ"

    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="deals")
    funnel = models.CharField("воронка", max_length=20)
    stage = models.CharField("этап", max_length=20)
    result = models.CharField(max_length=10, choices=Result.choices, default=Result.OPEN)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="ответственный",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="deals",
    )
    source = models.CharField("источник", max_length=20, blank=True)
    title = models.CharField("о чём сделка", max_length=200, blank=True)
    facts = models.JSONField("квалификация", default=dict, blank=True)
    lost_reason = models.CharField("причина отказа", max_length=30, blank=True)
    lost_note = models.CharField("пояснение к отказу", max_length=255, blank=True)
    stage_at = models.DateTimeField("вход в этап")
    due_at = models.DateTimeField("срок этапа", null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "сделка"
        verbose_name_plural = "сделки"
        indexes = [models.Index(fields=["funnel", "result", "stage"])]
        constraints = [
            # У клиента 1 открытая сделка в 1 воронке.
            models.UniqueConstraint(
                fields=["client", "funnel"],
                condition=Q(result="open"),
                name="deals_one_open_per_funnel",
            )
        ]

    def __str__(self):
        return f"{self.funnel}: {self.client_id}"


class Task(models.Model):
    """Задача по сделке. Задачу этапа ставит система, другие задачи ставит человек."""

    class State(models.TextChoices):
        OPEN = "open", "открыта"
        DONE = "done", "сделана"
        CANCELLED = "cancelled", "снята"

    deal = models.ForeignKey(Deal, on_delete=models.CASCADE, related_name="tasks")
    assignee = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="tasks",
    )
    kind = models.CharField("код задачи этапа", max_length=20, blank=True)
    title = models.CharField("задача", max_length=200, blank=True)
    due_at = models.DateTimeField("срок")
    state = models.CharField(max_length=10, choices=State.choices, default=State.OPEN)
    done_at = models.DateTimeField(null=True, blank=True)
    done_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "задача"
        verbose_name_plural = "задачи"
        ordering = ["due_at", "id"]
        indexes = [models.Index(fields=["state", "due_at"])]

    def __str__(self):
        return self.title or self.kind
