"""Сырой слой 1С: записи как их отдал коннектор, ключи коннектора и прогоны."""

from django.conf import settings
from django.db import models

from config.bases import Base


class ConnectorToken(models.Model):
    """Ключ коннектора. База хранит только хеш ключа. Ключ знает свою базу 1С (D-169)."""

    name = models.CharField(max_length=80, unique=True)
    token_hash = models.CharField(max_length=64, unique=True)
    base = models.CharField("база 1С", max_length=10, choices=Base.choices, default=Base.MAIN)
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

    # База 1С записи — база ключа коннектора. Ссылки двух баз могут совпасть (копия базы).
    base = models.CharField(max_length=10, choices=Base.choices, default=Base.MAIN)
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
            models.UniqueConstraint(fields=["base", "entity", "key"], name="onec_rawrecord_uniq")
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


class DocTasks(models.Manager):
    """Задания 1 вида документа: счёт не считается накладной ни в резерве, ни в сверке (T88)."""

    def __init__(self, doc: str):
        super().__init__()
        self.doc = doc

    def get_queryset(self):
        return super().get_queryset().filter(doc=self.doc)


class WriteTask(models.Model):
    """Задание записи в 1С (S10, D-121): накладная или счёт на оплату (T88) из заказа CRM.

    CRM кладёт задание. Коннектор на ПК с 1С берёт его, создаёт в 1С непроведённый документ
    и шлёт ответ. Документ проводит бухгалтерия.

    При 2 базах (T43, D-171) у заказа с документами 2 задания: официальная и вторая база; без
    документов — 1, во вторую. Коннектор берёт только задания базы своего ключа."""

    class Status(models.TextChoices):
        QUEUED = "queued", "ждёт обмена"
        TAKEN = "taken", "коннектор пишет"
        DONE = "done", "создан в 1С"
        FAILED = "failed", "ошибка 1С"

    class Doc(models.TextChoices):
        SALE = "sale", "накладная"
        BILL = "bill", "счёт на оплату"

    order_id = models.PositiveIntegerField(db_index=True)
    doc = models.CharField(max_length=4, choices=Doc.choices, default=Doc.SALE)
    base = models.CharField("база 1С", max_length=10, choices=Base.choices, default=Base.MAIN)
    # Печатную форму в заказ даёт своя база заказа (T43): с документами — официальная.
    print_form = models.BooleanField(default=True)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.QUEUED)
    # Что записать: клиент, строки, комментарий. Ссылки 1С, а не данные людей.
    payload = models.JSONField()
    onec_ref = models.CharField(max_length=36, blank=True)
    onec_number = models.CharField(max_length=40, blank=True)
    # Документ проведён коннектором (режим A-022). Не проведён — проводит бухгалтерия.
    posted = models.BooleanField(default=False)
    error = models.CharField(max_length=40, blank=True)
    error_text = models.CharField(max_length=500, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    taken_at = models.DateTimeField(null=True, blank=True)
    done_at = models.DateTimeField(null=True, blank=True)
    # Печатная форма документа в заказе (S90): файл заказа модуля orders.
    file_id = models.BigIntegerField(null=True, blank=True)
    # Накладную исправили в 1С под новый состав заказа (T82): когда CRM попросила новую форму.
    # Прежние формы этого же документа помнит old_files: резерв они тоже не снимают.
    reprint_at = models.DateTimeField(null=True, blank=True)
    old_files = models.JSONField(default=list, blank=True)

    objects = models.Manager()
    sales = DocTasks("sale")
    bills = DocTasks("bill")

    class Meta:
        ordering = ["-id"]
        # 1 живое задание на заказ в каждой базе: 2 нажатия разом не дают 2 документа в 1С. Счёт
        # на прежний состав остаётся в 1С, а клиенту нужен новый: созданный счёт место не держит.
        constraints = [
            models.UniqueConstraint(
                fields=["order_id", "base"],
                condition=models.Q(doc="sale", status__in=["queued", "taken", "done"]),
                name="onec_writetask_one_alive",
            ),
            models.UniqueConstraint(
                fields=["order_id", "base"],
                condition=models.Q(doc="bill", status__in=["queued", "taken"]),
                name="onec_writetask_one_bill",
            ),
        ]
        verbose_name = "задание записи в 1С"
        verbose_name_plural = "задания записи в 1С"

    def __str__(self):
        return f"заказ {self.order_id}, {self.base}: {self.status}"


class ActTask(models.Model):
    """Акт сверки по запросу менеджера (A-031, D-165).

    CRM кладёт задание: клиент и период. Коннектор на ПК с 1С заполняет документ «Акт сверки
    взаиморасчетов» по проводкам счетов расчётов, записывает его без проведения и печатает
    форму 1С в PDF. Файл ложится в задание: менеджер скачивает его в карточке клиента."""

    class Status(models.TextChoices):
        QUEUED = "queued", "ждёт обмена"
        TAKEN = "taken", "коннектор печатает"
        DONE = "done", "готов"
        FAILED = "failed", "ошибка 1С"

    client_id = models.PositiveIntegerField(db_index=True)
    client_ref = models.CharField(max_length=36)
    start = models.DateField()
    end = models.DateField()
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.QUEUED)
    onec_number = models.CharField(max_length=40, blank=True)
    error = models.CharField(max_length=40, blank=True)
    error_text = models.CharField(max_length=500, blank=True)
    name = models.CharField(max_length=255, blank=True)
    path = models.CharField(max_length=255, blank=True)
    size = models.PositiveIntegerField(default=0)
    digest = models.CharField(max_length=64, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    taken_at = models.DateTimeField(null=True, blank=True)
    done_at = models.DateTimeField(null=True, blank=True)
    # Тот, кто просил акт, увидел ответ 1С (T62): до этого он стоит на «Моём дне».
    seen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-id"]
        # 1 акт в работе на клиента: 2 нажатия разом не дают 2 документа в 1С.
        constraints = [
            models.UniqueConstraint(
                fields=["client_id"],
                condition=models.Q(status__in=["queued", "taken"]),
                name="onec_acttask_one_alive",
            )
        ]

    def __str__(self) -> str:
        return f"Акт сверки {self.pk}: клиент {self.client_id}, {self.start}–{self.end}"
