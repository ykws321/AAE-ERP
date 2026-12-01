from datetime import time

from django.conf import settings
from django.db import models

from apps.channels.models import Channel, Dialog, Message


class Policy(models.Model):
    """Настройка агента общения. В таблице 1 строка: её меняет владелец платформы в консоли."""

    drafts_on = models.BooleanField("черновики включены", default=False)
    # Как агент называет себя, решает компания (limits.md, пункт 4).
    intro = models.CharField("представление", max_length=200, blank=True)
    model = models.CharField("модель ИИ", max_length=60, default="claude-sonnet-5-5")
    daily_limit = models.PositiveIntegerField("запросов к модели в день", default=200)
    # Кнопка «Стоп»: все запуски агента стоят, пока владелец платформы не снимет остановку.
    stopped_at = models.DateTimeField(null=True, blank=True)
    stopped_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # Рабочее время компании: агент ждёт ответ менеджера и пишет сроки передачи.
    work_from = models.TimeField(default=time(9, 0))
    work_to = models.TimeField(default=time(18, 0))
    work_days = models.CharField(max_length=7, default="12345")
    # Первый ответ в рабочее время: агент ждёт менеджера столько минут.
    wait_minutes = models.PositiveSmallIntegerField(default=3)
    # Текст клиенту при передаче диалога человеку в режиме «сам». Его задаёт компания.
    handoff_text = models.CharField(
        max_length=300,
        default=("Спасибо! Передаю ваш вопрос менеджеру. Он ответит вам в рабочее время."),
    )
    # Агент называет цену из каталога. Совет проекта: после 4 недель черновиков без ошибок.
    prices_on = models.BooleanField("агент называет цены", default=False)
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


class Launch(models.Model):
    """Карточка запуска: скилл задач, функция агента и условия, с которыми он работает."""

    class Function(models.TextChoices):
        LEARN = "learn", "обучение"
        DRAFT = "draft", "черновики"
        AUTO = "auto", "сам"

    class Circle(models.TextChoices):
        NEW_LEADS = "new_leads", "новые лиды"
        LEADS = "leads", "лиды"
        CLIENTS = "clients", "клиенты"
        ALL = "all", "все"

    class State(models.TextChoices):
        # Запуск владельца платформы работает сразу после сохранения (решение D-060).
        ON = "on", "работает"
        PAUSED = "paused", "на паузе"
        OFF = "off", "выключен"

    class Hours(models.TextChoices):
        ALWAYS = "always", "круглые сутки"
        WORK = "work", "рабочее время"
        OFF_HOURS = "off_hours", "нерабочее время"

    skill = models.CharField(max_length=20)
    function = models.CharField(max_length=10, choices=Function.choices)
    circle = models.CharField(max_length=10, choices=Circle.choices, default=Circle.ALL)
    # Пустой список: все номера.
    channels = models.ManyToManyField(Channel, blank=True, related_name="+")
    hours = models.CharField(max_length=10, choices=Hours.choices, default=Hours.ALWAYS)
    # Сообщений агента в 1 диалоге до передачи менеджеру. Пусто — без предела.
    max_messages = models.PositiveSmallIntegerField(null=True, blank=True)
    # Диалогов, после которых запуск встаёт на паузу и ждёт разбора. Пусто — без паузы.
    volume = models.PositiveIntegerField(null=True, blank=True)
    daily_dialogs = models.PositiveIntegerField(default=30)
    # Как агент называет себя в этом запуске. Пусто — поле «Представление» настройки агента.
    intro = models.CharField(max_length=200, blank=True)
    stop_on_complaint = models.BooleanField(default=True)
    state = models.CharField(max_length=10, choices=State.choices, default=State.ON)
    reason = models.CharField("причина паузы", max_length=30, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    started_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "карточка запуска"
        verbose_name_plural = "карточки запуска"
        ordering = ["id"]

    def __str__(self):
        return f"{self.skill}:{self.function}:{self.circle}"


class Run(models.Model):
    """1 ответ агента по запуску: в стол, черновиком или клиенту. Журнал агента и обучение."""

    class Status(models.TextChoices):
        SHADOW = "shadow", "ответ в стол"
        DRAFT = "draft", "черновик менеджеру"
        SENT = "sent", "агент ответил клиенту"
        HANDOFF = "handoff", "передал человеку"
        BLOCKED = "blocked", "контролёр остановил"
        FAILED = "failed", "ошибка модели"

    class Review(models.TextChoices):
        MATCH = "match", "совпадает по смыслу"
        DIFFERS = "differs", "отличается"
        CRITICAL = "critical", "критичная ошибка"

    launch = models.ForeignKey(Launch, null=True, on_delete=models.SET_NULL, related_name="runs")
    skill = models.CharField(max_length=20)
    function = models.CharField(max_length=10)
    dialog = models.ForeignKey(Dialog, on_delete=models.CASCADE, related_name="agent_runs")
    # Сообщение клиента, на которое отвечал агент.
    message = models.ForeignKey(Message, on_delete=models.CASCADE, related_name="agent_runs")
    status = models.CharField(max_length=10, choices=Status.choices)
    reason = models.CharField(max_length=30, blank=True)
    text = models.TextField(blank=True)
    note = models.CharField("сводка для менеджера", max_length=500, blank=True)
    draft = models.ForeignKey(
        "Draft", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    sent = models.ForeignKey(
        Message, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # Ответ человека на то же сообщение клиента: с ним система сравнивает ответ в стол.
    human_text = models.TextField(blank=True)
    review = models.CharField(max_length=10, choices=Review.choices, blank=True)
    review_note = models.CharField(max_length=300, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    model = models.CharField(max_length=60, blank=True)
    tokens_in = models.PositiveIntegerField(default=0)
    tokens_out = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "ответ агента"
        verbose_name_plural = "ответы агента"
        ordering = ["-id"]

    def __str__(self):
        return f"{self.skill}:{self.status}"
