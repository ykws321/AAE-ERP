"""Разбор ИИ по прогнозу компании (S57): 1 запись на день. Повторный разбор за день не идёт к
модели: экран берёт запись дня. Человек может попросить разбор заново."""

from django.conf import settings
from django.db import models


class Analysis(models.Model):
    day = models.DateField(unique=True)
    text = models.TextField()
    made_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    made_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "разбор ИИ"
        verbose_name_plural = "разборы ИИ"

    def __str__(self):
        return f"разбор {self.day}"
