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
    # Товар сегментов «Покупатели товара» и «Лист ожидания».
    product = models.ForeignKey(
        "catalog.Product", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    # «Белое пятно»: клиент берёт группу group и не берёт group_without.
    group = models.CharField("группа товара", max_length=255, blank=True)
    group_without = models.CharField("группа, которой нет", max_length=255, blank=True)
    channel = models.ForeignKey("channels.Channel", on_delete=models.PROTECT, related_name="+")
    text = models.TextField("текст")
    # Второй вариант текста: половина сегмента получает его.
    text_b = models.TextField("текст B", blank=True)
    # Тема письма: кампания с почтового ящика (S75). У WhatsApp темы нет.
    subject = models.CharField("тема письма", max_length=160, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    # Черновик по событию (S102, D-188): вид автосообщения, который его подготовил
    # («new_product», «personal_price»). Пусто — кампанию собрал человек.
    origin = models.CharField(max_length=20, blank=True)
    size = models.PositiveIntegerField(default=0)
    control_size = models.PositiveIntegerField(default=0)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    # Время правки: 2 человека не стирают правки друг друга (D-236).
    updated_at = models.DateTimeField(auto_now=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    # РОП вернул кампанию автору: причина стоит в черновике до нового запуска (D-258).
    return_note = models.CharField("причина возврата", max_length=500, blank=True)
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


class AutoMessage(models.Model):
    """Автосообщение: событие заказа отправляет клиенту текст (виды кампаний 1–3 и 11)."""

    kind = models.CharField("событие", max_length=20, unique=True)
    enabled = models.BooleanField(default=False)
    text = models.TextField("текст")
    # Пусто: номер, где клиент писал последним.
    channel = models.ForeignKey(
        "channels.Channel", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # Включение: заказы до этого момента сообщение не получают.
    enabled_at = models.DateTimeField(null=True, blank=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.kind


class AutoSent(models.Model):
    """1 автосообщение на 1 событие: повторный обход не пишет клиенту второй раз.

    Событие заказа — заказ; «Снова в наличии» (S43, D-186) — запись листа ожидания."""

    class State(models.TextChoices):
        SENT = "sent", "отправлено"
        SKIPPED = "skipped", "пропущено"

    kind = models.CharField(max_length=20)
    order = models.ForeignKey(
        "orders.Order", null=True, blank=True, on_delete=models.CASCADE, related_name="+"
    )
    waiting = models.ForeignKey(
        "demand.Waiting", null=True, blank=True, on_delete=models.CASCADE, related_name="+"
    )
    client = models.ForeignKey("clients.Client", on_delete=models.CASCADE, related_name="+")
    dialog_id = models.BigIntegerField(null=True, blank=True)
    message_id = models.BigIntegerField(null=True, blank=True)
    state = models.CharField(max_length=10, choices=State.choices)
    reason = models.CharField(max_length=30, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["kind", "order"], name="campaigns_autosent_uniq"),
            models.UniqueConstraint(
                fields=["kind", "waiting"],
                condition=models.Q(waiting__isnull=False),
                name="campaigns_autosent_waiting_uniq",
            ),  # fmt: skip
            # Ровно 1 источник события: заказ или запись листа ожидания.
            models.CheckConstraint(
                condition=models.Q(order__isnull=False, waiting__isnull=True)
                | models.Q(order__isnull=True, waiting__isnull=False),
                name="campaigns_autosent_one_source",
            ),
        ]
        indexes = [models.Index(fields=["kind", "created_at"])]

    def __str__(self):
        return f"{self.kind}:{self.order_id or self.waiting_id}"


class Chain(models.Model):
    """Цепочка шагов (S103, D-190): событие запуска — сделка воронки открыта; затем шаги по дням.

    Шаг: день от запуска, условие, действие (сообщение или задача) и ветка «иначе»."""

    name = models.CharField("название", max_length=120)
    trigger = models.CharField("событие запуска", max_length=20)
    # Номер сообщений цепочки. Пусто — номер, где клиент писал последним.
    channel = models.ForeignKey(
        "channels.Channel", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # [{"day": 3, "if": "no_reply", "do": "task", "to": "owner", "text": "…", "else": {…}}]
    steps = models.JSONField(default=list)
    enabled = models.BooleanField(default=False)
    enabled_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return self.name


class ChainRun(models.Model):
    """Проход 1 сделки по цепочке. Сделка закрыта успехом — цель; отказом — цепочка остановлена."""

    class State(models.TextChoices):
        RUNNING = "running", "идёт"
        GOAL = "goal", "цель"
        DONE = "done", "шаги пройдены"
        STOPPED = "stopped", "остановлена"

    chain = models.ForeignKey(Chain, on_delete=models.CASCADE, related_name="runs")
    deal = models.ForeignKey("deals.Deal", on_delete=models.CASCADE, related_name="+")
    client = models.ForeignKey("clients.Client", on_delete=models.CASCADE, related_name="+")
    started_at = models.DateTimeField()
    step = models.PositiveSmallIntegerField(default=0)
    state = models.CharField(max_length=10, choices=State.choices, default=State.RUNNING)
    # Что сделал каждый шаг: [{"step": 0, "did": "message", "at": "…", "reason": "",
    # "message": 5}].
    log = models.JSONField(default=list)
    # Последнее сообщение цепочки: 1 рекламное сообщение в 7 дней считает и его.
    last_message_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["chain", "deal"], name="campaigns_chainrun_uniq")
        ]
        indexes = [models.Index(fields=["state"])]

    def __str__(self):
        return f"{self.chain_id}:{self.deal_id}"
