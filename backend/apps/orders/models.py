"""Заказы (S09): воронка 2 «Заказ» и условия клиента.

Источник: вкладка «Процессы и воронки» документа проекта. Заказ идёт по этапам:
черновик → проверка → резерв → документы → оплата и отгрузка → закрыт.
Порядок оплаты и отгрузки зависит от условий оплаты: предоплата или отсрочка.
1С остаётся главной книгой учёта: CRM готовит накладную, проводит её бухгалтерия (S10).
"""

from django.conf import settings
from django.db import models


class Terms(models.Model):
    """Условия клиента для заказа. Их утверждает РОП (воронка 1, этап «Условия»).

    Заказ в пределах условий идёт без согласования. Отступление ждёт решения РОП.
    """

    class Docs(models.TextChoices):
        ALWAYS = "always", "всегда"
        ON_REQUEST = "on_request", "по запросу"
        NOT_NEEDED = "not_needed", "не нужны"

    client = models.OneToOneField(
        "clients.Client", on_delete=models.CASCADE, related_name="order_terms"
    )
    price_type = models.ForeignKey(
        "catalog.PriceType", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # 0 — предоплата. Больше 0 — отсрочка в днях от отгрузки.
    deferral_days = models.PositiveSmallIntegerField(default=0)
    # Предел неоплаченных отгрузок клиента по заказам системы.
    credit_limit = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    docs = models.CharField(max_length=12, choices=Docs.choices, default=Docs.ON_REQUEST)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "условия клиента"
        verbose_name_plural = "условия клиентов"

    def __str__(self):
        return f"условия {self.client_id}"


class Order(models.Model):
    class Stage(models.TextChoices):
        DRAFT = "draft", "черновик"
        CHECK = "check", "проверка"
        RESERVE = "reserve", "резерв"
        DOCUMENTS = "documents", "документы"
        PAYMENT = "payment", "оплата"
        SHIPMENT = "shipment", "отгрузка"
        CLOSED = "closed", "закрыт"
        CANCELLED = "cancelled", "отменён"

    class Docs(models.TextChoices):
        WITH = "with", "с документами"
        WITHOUT = "without", "без документов"

    class Way(models.TextChoices):
        DELIVERY = "delivery", "доставка"
        PICKUP = "pickup", "самовывоз"

    client = models.ForeignKey("clients.Client", on_delete=models.PROTECT, related_name="orders")
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="менеджер",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="orders",
    )
    stage = models.CharField(max_length=12, choices=Stage.choices, default=Stage.DRAFT)
    stage_at = models.DateTimeField()
    # 1 заказ берёт товар только 1 режима документов (вкладка «Товары и документы»).
    docs = models.CharField(max_length=8, choices=Docs.choices, default=Docs.WITH)
    price_type = models.ForeignKey(
        "catalog.PriceType", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    deferral_days = models.PositiveSmallIntegerField(default=0)
    note = models.CharField("заметка для склада и бухгалтерии", max_length=500, blank=True)
    # Когда и куда везти (T75): что менеджер обещал клиенту. Склад собирает заказы по этой дате.
    ship_on = models.DateField("дата отгрузки", null=True, blank=True)
    ship_way = models.CharField(max_length=8, choices=Way.choices, blank=True)
    ship_to = models.CharField("адрес доставки", max_length=300, blank=True)
    total = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    # Итог последней проверки: [{"code": ..., "level": block|approval|info, ...}].
    checks = models.JSONField(default=list, blank=True)
    # Решение РОП: причина возврата в черновик или заметка к согласию.
    approval_note = models.CharField(max_length=500, blank=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    # Резерв снимается через 3 дня без оплаты или отгрузки, а названный день отгрузки его держит
    # (D-306). reserve_released_at — товар снова свободен для других заказов.
    reserved_until = models.DateTimeField(null=True, blank=True)
    reserve_released_at = models.DateTimeField(null=True, blank=True)
    docs_ready_at = models.DateTimeField(null=True, blank=True)
    docs_handed_at = models.DateTimeField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    # Заказ не оплачен целиком, а в 1С уже есть часть оплаты, возврат или скидка (T78). Пишет
    # проверка оплат: сколько оплачено и сколько клиент ещё должен. Пусто — должен всю сумму.
    paid_sum = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    left_sum = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True)
    # Состав подтверждённого заказа уменьшили (D-304): документы, которые старше, — на прежний.
    changed_at = models.DateTimeField(null=True, blank=True)
    paid_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    shipped_at = models.DateTimeField(null=True, blank=True)
    shipped_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    ship_note = models.CharField(max_length=500, blank=True)
    # На кого 1С выписывает документы заказа, когда у клиента 2 покупателя 1С и больше (D-331):
    # номер покупателя. Пусто — покупатель 1 или человек ещё не выбрал.
    onec_buyer = models.PositiveBigIntegerField(null=True, blank=True)
    # Склад собрал заказ. «Не собран» очищает отметку.
    packed_at = models.DateTimeField(null=True, blank=True)
    packed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # Коробку собрали, а заказ потом изменили или отменили (D-307): {"at", "lines"} — что в ней.
    old_box = models.JSONField(null=True, blank=True)
    # Кладовщик разложил такую коробку по полкам.
    apart_at = models.DateTimeField(null=True, blank=True)
    # Срок оплаты по отсрочке: дата отгрузки + дни отсрочки.
    due_on = models.DateField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=20, blank=True)
    cancel_note = models.CharField(max_length=255, blank=True)
    # Оплаченный заказ просят отменить (D-305): заказ стоит, пока бухгалтерия не вернёт деньги.
    refund_asked_at = models.DateTimeField(null=True, blank=True)
    repeat_of = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-id"]
        verbose_name = "заказ"
        verbose_name_plural = "заказы"
        indexes = [models.Index(fields=["stage", "owner"])]

    def __str__(self):
        return f"заказ {self.pk}"


class Line(models.Model):
    """Строка заказа. Название, единица и упаковка — снимок товара в момент заказа."""

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="lines")
    position = models.PositiveSmallIntegerField()
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="+")
    code = models.CharField(max_length=20, blank=True)
    name = models.CharField(max_length=255)
    unit = models.CharField(max_length=20, blank=True)
    # Упаковка в базовых единицах: ведро 13 кг даёт 13. Нет упаковки — пусто.
    pack_base = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    pack_label = models.CharField(max_length=40, blank=True)
    packs = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    # Количество в базовой единице: это число уходит в 1С.
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    # Цена прайса для типа цен заказа и цена строки. manual — цену ввёл человек.
    list_price = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True)
    price = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True)
    manual = models.BooleanField(default=False)
    amount = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    # Товара нет: отмечает склад или, пока склад вне CRM, отдел продаж (D-148).
    missing = models.BooleanField(default=False)
    missing_note = models.CharField(max_length=200, blank=True)
    missing_at = models.DateTimeField(null=True, blank=True)
    missing_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # Задача закупа (S65, D-147): РОП или менеджер по закупу отмечает «Заказали у поставщика».
    # Поступление 1С товара после этой отметки закрывает задачу само.
    purchase_ordered_at = models.DateTimeField(null=True, blank=True)
    purchase_ordered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    purchase_note = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["position", "id"]
        verbose_name = "строка заказа"
        verbose_name_plural = "строки заказа"

    def __str__(self):
        return self.name


class File(models.Model):
    """Файл заказа: документ 1С от бухгалтерии или копия заказа, которую получил клиент."""

    class Kind(models.TextChoices):
        INVOICE = "invoice", "счёт"
        WAYBILL = "waybill", "накладная"
        OTHER = "other", "другой документ"
        ORDER = "order", "заказ для клиента"

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="files")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    name = models.CharField(max_length=255)
    # Файл на диске: MEDIA_ROOT/orders/…
    path = models.CharField(max_length=255)
    size = models.PositiveIntegerField()
    mime = models.CharField(max_length=120)
    digest = models.CharField(max_length=64)
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    added_at = models.DateTimeField(auto_now_add=True)
    # Последняя отправка клиенту: номер сообщения в модуле channels.
    message_id = models.BigIntegerField(null=True, blank=True)
    sent_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["id"]
        verbose_name = "файл заказа"
        verbose_name_plural = "файлы заказа"

    def __str__(self):
        return self.name


class OrderSetting(models.Model):
    """Настройка заказов без программиста (S65, D-148): «Склад работает в CRM».

    Журнал действий хранит каждую правку."""

    key = models.CharField(max_length=80, unique=True)
    value = models.JSONField(null=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "настройка заказов"
        verbose_name_plural = "настройки заказов"

    def __str__(self):
        return self.key
