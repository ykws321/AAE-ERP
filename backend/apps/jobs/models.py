"""Фоновые задания: очередь в базе. Исполняет служба worker (команда runjobs)."""

from django.db import models
from django.db.models import Q


class Job(models.Model):
    class State(models.TextChoices):
        QUEUED = "queued", "в очереди"
        RUNNING = "running", "идёт"
        DONE = "done", "готово"
        FAILED = "failed", "ошибка"
        CANCELLED = "cancelled", "отменено"

    kind = models.CharField("вид", max_length=60)
    # Задания 1 полосы идут строго по очереди, по 1 за раз. Пример полосы: номер WhatsApp.
    lane = models.CharField("полоса", max_length=60, blank=True, default="")
    # Система держит 1 живое задание на ключ.
    key = models.CharField("ключ", max_length=120, blank=True, default="")
    # Данные для обработчика: только номера записей. Текст клиентов и ключи сюда не идут.
    payload = models.JSONField("данные", default=dict, blank=True)
    state = models.CharField(
        "состояние", max_length=12, choices=State.choices, default=State.QUEUED
    )
    run_at = models.DateTimeField("запуск не раньше")
    attempts = models.PositiveSmallIntegerField("попыток", default=0)
    waits = models.PositiveSmallIntegerField("переносов", default=0)
    error = models.CharField("код ошибки", max_length=60, blank=True, default="")
    created_at = models.DateTimeField("создано", auto_now_add=True)
    started_at = models.DateTimeField("начато", null=True, blank=True)
    finished_at = models.DateTimeField("закрыто", null=True, blank=True)

    class Meta:
        verbose_name = "фоновое задание"
        verbose_name_plural = "фоновые задания"
        indexes = [
            models.Index(fields=["state", "run_at"], name="jobs_state_run_at"),
            models.Index(fields=["lane", "state"], name="jobs_lane_state"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["key"],
                condition=Q(state__in=["queued", "running"]) & ~Q(key=""),
                name="jobs_one_live_job_per_key",
            )
        ]

    def __str__(self) -> str:
        return f"{self.kind} #{self.pk} ({self.state})"


class Beat(models.Model):
    """Отметка службы worker: 1 строка. Служба обновляет время раз в несколько секунд."""

    seen_at = models.DateTimeField("служба отвечала")

    class Meta:
        verbose_name = "отметка службы заданий"
        verbose_name_plural = "отметка службы заданий"

    def __str__(self) -> str:
        return f"служба отвечала {self.seen_at:%Y-%m-%d %H:%M:%S}"


class Gap(models.Model):
    """Простой CRM (T102): отметки службы не было. ПК спал, был выключен или стояли службы."""

    since = models.DateTimeField("последняя отметка до простоя")
    until = models.DateTimeField("первая отметка после", db_index=True)

    class Meta:
        verbose_name = "простой CRM"
        verbose_name_plural = "простои CRM"
        ordering = ["-until", "-id"]

    def __str__(self) -> str:
        return f"{self.since:%Y-%m-%d %H:%M} – {self.until:%Y-%m-%d %H:%M}"
