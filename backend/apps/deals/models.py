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
    # Компания написала первой: до due_at ход за клиентом. Вход в этап отметку снимает (D-259).
    client_turn = models.BooleanField("ход за клиентом", default=False)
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
            # У клиента 1 открытая сделка в 1 воронке. Претензий может быть несколько:
            # каждая претензия — своя сделка воронки «Рекламация» (S45).
            models.UniqueConstraint(
                fields=["client", "funnel"],
                condition=Q(result="open") & ~Q(funnel="complaint"),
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


class Rhythm(models.Model):
    """Ритм заказов клиента (S24): обычный интервал между заказами и порог сигнала.

    Строку пересчитывает система по истории заказов. Человек её не правит.
    """

    client = models.OneToOneField(Client, on_delete=models.CASCADE, related_name="rhythm")
    orders = models.PositiveIntegerField()
    last_order_on = models.DateField()
    # Медиана интервалов в днях. У клиента с 1 заказом интервала нет.
    interval_days = models.PositiveIntegerField(null=True, blank=True)
    threshold_days = models.PositiveIntegerField()
    expected_on = models.DateField()
    days = models.PositiveIntegerField()
    ratio = models.DecimalField(max_digits=7, decimal_places=2)
    status = models.CharField(max_length=10, db_index=True)
    # Сигналы, кроме ритма: падение суммы, ушедшая группа товара.
    signals = models.JSONField(default=list, blank=True)
    # Менеджер последнего заказа или тот, кому передали работу: ему идёт сделка «Возврат клиента».
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # Когда клиента передали («Передать работу»). Заказ после этого дня снова решает, чей клиент.
    handed_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "ритм клиента"
        verbose_name_plural = "ритмы клиентов"

    def __str__(self):
        return f"ритм {self.client_id}"


class Setting(models.Model):
    """Настройка воронок без программиста: срок этапа, параметры ритма. Журнал хранит правку."""

    key = models.CharField(max_length=80, unique=True)
    value = models.JSONField(null=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "настройка воронок"
        verbose_name_plural = "настройки воронок"

    def __str__(self):
        return self.key


class Handover(models.Model):
    """Передача работы (S48, D-302): что ушло, кому и как это вернуть.

    away — на время: отпуск, болезнь. Работу возвращает руководитель в любой день. Передачу
    насовсем возвращает только тот, кто её сделал, и в течение часа: он промахнулся.
    """

    # Пусто — сделки, у которых менеджера не было.
    source = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE, related_name="+"
    )
    target = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    away = models.BooleanField("на время", default=False)
    # Последний день отсутствия. Пусто — срок не знают.
    until = models.DateField("до какого дня", null=True, blank=True)
    # Номера записей по видам. У задачи — номер и прежний исполнитель.
    items = models.JSONField(default=dict)
    made_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    made_at = models.DateTimeField()
    returned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    returned_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "передача работы"
        verbose_name_plural = "передачи работы"
        indexes = [
            models.Index(
                fields=["source"],
                condition=Q(away=True, returned_at=None),
                name="deals_handover_away",
            )
        ]

    def __str__(self):
        return f"передача {self.source_id} → {self.target_id}"
