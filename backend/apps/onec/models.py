"""Сырой слой 1С: записи как их отдал коннектор, ключи коннектора и прогоны."""

from django.db import models


class ConnectorToken(models.Model):
    """Ключ коннектора. База хранит только хеш ключа."""

    name = models.CharField(max_length=80, unique=True)
    token_hash = models.CharField(max_length=64, unique=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "ключ коннектора"
        verbose_name_plural = "ключи коннектора"

    def __str__(self):
        return self.name


class RawRecord(models.Model):
    """1 запись 1С без изменений. Остальные таблицы строятся из этих записей."""

    entity = models.CharField(max_length=120)
    key = models.CharField(max_length=160)
    payload = models.JSONField()
    content_hash = models.CharField(max_length=64)
    seen_run = models.CharField(max_length=40)
    # Запись пропала из полного чтения 1С. Строку не удаляем.
    gone = models.BooleanField(default=False)
    fetched_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["entity", "key"], name="onec_rawrecord_uniq")
        ]
        verbose_name = "запись 1С"
        verbose_name_plural = "записи 1С"

    def __str__(self):
        return f"{self.entity} {self.key}"


class SyncRun(models.Model):
    run = models.CharField(max_length=40, unique=True)
    token = models.ForeignKey(ConnectorToken, null=True, on_delete=models.SET_NULL)
    started_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    stats = models.JSONField(default=dict)
    # Новые и изменённые записи прогона (T15) и их число на момент последней сборки таблиц.
    # changes > built_changes у любого прогона — таблицы отстают от сырого слоя.
    changes = models.PositiveIntegerField(default=0)
    built_changes = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-id"]
        verbose_name = "прогон обмена"
        verbose_name_plural = "прогоны обмена"

    def __str__(self):
        return self.run
