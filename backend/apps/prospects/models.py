"""Поиск компаний (S78, D-139): критерии с историей версий и найденные компании."""

from django.conf import settings
from django.db import models

from apps.channels.models import Channel, Dialog
from apps.clients.models import Client


class Criteria(models.Model):
    """Критерии поиска. Правка не меняет старую версию: она даёт новую (история критериев)."""

    name = models.CharField(max_length=120)
    current = models.ForeignKey(
        "CriteriaVersion", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "критерии поиска"
        verbose_name_plural = "критерии поиска"
        ordering = ["id"]

    def __str__(self):
        return self.name


class CriteriaVersion(models.Model):
    """1 версия критериев. Компания помнит версию, по которой её оценили."""

    criteria = models.ForeignKey(Criteria, on_delete=models.CASCADE, related_name="versions")
    number = models.PositiveSmallIntegerField()
    # Города и рубрики через запятую. Пусто — любой город, любая рубрика.
    cities = models.CharField(max_length=500, blank=True)
    rubrics = models.CharField(max_length=500, blank=True)
    min_rating = models.DecimalField(max_digits=2, decimal_places=1, null=True, blank=True)
    min_reviews = models.PositiveIntegerField(default=0)
    # Подписчики Instagram: пусто в файле — признак не проверяется.
    min_followers = models.PositiveIntegerField(default=0)
    max_branches = models.PositiveSmallIntegerField(null=True, blank=True)
    need_whatsapp = models.BooleanField(default=True)
    note = models.CharField("что изменено", max_length=300, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "версия критериев"
        verbose_name_plural = "версии критериев"
        ordering = ["criteria_id", "-number"]
        constraints = [
            models.UniqueConstraint(fields=["criteria", "number"], name="criteria_version_number")
        ]

    def __str__(self):
        return f"{self.criteria_id}:v{self.number}"


class Prospect(models.Model):
    """Компания из поиска: данные источника, оценка по версии критериев и первое касание."""

    class State(models.TextChoices):
        NEW = "new", "найдена"
        IN_BASE = "in_base", "уже в базе"
        SENT = "sent", "первое касание"
        REJECTED = "rejected", "не подходит"

    criteria = models.ForeignKey(Criteria, on_delete=models.CASCADE, related_name="prospects")
    version = models.ForeignKey(CriteriaVersion, null=True, on_delete=models.SET_NULL,
                                related_name="prospects")  # fmt: skip
    name = models.CharField(max_length=200)
    name_key = models.CharField(max_length=200, db_index=True)
    city = models.CharField(max_length=80, blank=True)
    rubric = models.CharField(max_length=300, blank=True)
    phone = models.CharField(max_length=20, blank=True, db_index=True)
    whatsapp = models.CharField(max_length=20, blank=True)
    instagram = models.CharField(max_length=80, blank=True)
    email = models.CharField(max_length=200, blank=True)
    site = models.CharField(max_length=300, blank=True)
    address = models.CharField(max_length=300, blank=True)
    rating = models.DecimalField(max_digits=2, decimal_places=1, null=True, blank=True)
    reviews = models.PositiveIntegerField(null=True, blank=True)
    followers = models.PositiveIntegerField(null=True, blank=True)
    branches = models.PositiveSmallIntegerField(null=True, blank=True)
    source = models.CharField(max_length=10)
    # Ключ источника: ссылка 2ГИС или телефон. 1 компания — 1 строка в критериях.
    source_ref = models.CharField(max_length=300)
    score = models.PositiveSmallIntegerField(default=0)
    fit = models.BooleanField(default=False)
    reasons = models.JSONField(default=list, blank=True)
    state = models.CharField(max_length=10, choices=State.choices, default=State.NEW)
    client = models.ForeignKey(Client, null=True, blank=True, on_delete=models.SET_NULL,
                               related_name="+")  # fmt: skip
    channel = models.ForeignKey(Channel, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="+")  # fmt: skip
    dialog = models.ForeignKey(Dialog, null=True, blank=True, on_delete=models.SET_NULL,
                               related_name="+")  # fmt: skip
    touched_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    touched_at = models.DateTimeField(null=True, blank=True, db_index=True)
    found_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "компания из поиска"
        verbose_name_plural = "компании из поиска"
        ordering = ["-score", "id"]
        constraints = [
            models.UniqueConstraint(fields=["criteria", "source_ref"], name="prospect_source_ref")
        ]

    def __str__(self):
        return self.name
