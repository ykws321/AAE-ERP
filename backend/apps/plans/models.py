"""Планы продаж на месяц и правила бонуса (S53, вкладка «Отчёты и прогнозы»: «Планы и KPI»).

РОП ставит план по менеджеру, группе товара и новым клиентам. Директор утверждает план и
правила бонуса. Бонус система считает для справки: выплату решает человек.
"""

from django.conf import settings
from django.db import models


class Plan(models.Model):
    class Status(models.TextChoices):
        APPROVAL = "approval", "ждёт директора"
        APPROVED = "approved", "утверждён"

    month = models.DateField("месяц", unique=True)  # первое число месяца
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.APPROVAL)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    updated_at = models.DateTimeField(auto_now=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    # Цели, которые утвердил директор. Правка РОП ждёт решения, а расчёт идёт по ним (D-346).
    approved_lines = models.JSONField("утверждённые цели", null=True, blank=True)

    class Meta:
        verbose_name = "план месяца"
        verbose_name_plural = "планы месяца"
        ordering = ["-month"]

    def __str__(self):
        return f"план {self.month:%m.%Y}"


class Line(models.Model):
    """1 цель плана: сумма отгрузок менеджера, новые клиенты менеджера или сумма группы."""

    class Metric(models.TextChoices):
        SHIPPED = "shipped_sum", "сумма отгрузок"
        NEW = "new_clients", "новые клиенты"

    plan = models.ForeignKey(Plan, on_delete=models.CASCADE, related_name="lines")
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    group = models.CharField("группа товара", max_length=255, blank=True)
    metric = models.CharField(max_length=12, choices=Metric.choices)
    target = models.DecimalField(max_digits=15, decimal_places=2)

    class Meta:
        verbose_name = "цель плана"
        verbose_name_plural = "цели плана"
        constraints = [
            models.UniqueConstraint(fields=["plan", "owner", "group", "metric"],
                                    name="plans_line_uniq"),
        ]  # fmt: skip

    def __str__(self):
        return f"{self.metric}: {self.target}"


class Grid(models.Model):
    """Сетка бонусов (S59, D-105): набор правил. РОП ведёт черновик и проверяет его на истории.
    Директор вводит сетку в работу с месяца; прошлая сетка уходит в архив с последним месяцем.

    Правила лежат списком в rules: форму каждого правила проверяет service.clean_rules."""

    class Status(models.TextChoices):
        DRAFT = "draft", "черновик"
        ACTIVE = "active", "в работе"
        ARCHIVE = "archive", "архив"

    name = models.CharField("название", max_length=120)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    rules = models.JSONField(default=list)
    since = models.DateField("первый месяц", null=True, blank=True)
    until = models.DateField("последний месяц", null=True, blank=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    updated_at = models.DateTimeField(auto_now=True)
    activated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    activated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "сетка бонусов"
        verbose_name_plural = "сетки бонусов"
        ordering = ["-id"]

    def __str__(self):
        return self.name
