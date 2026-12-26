"""Товары, типы цен и цены. Источник данных — 1С. Система строит эти таблицы из сырого слоя."""

from django.conf import settings
from django.db import models

from config.bases import Base


class Product(models.Model):
    # База 1С записи (D-169). Товар второй базы с тем же названием и единицей — копия главной
    # записи официальной базы (group_duplicates): «товар по имени» (S69).
    base = models.CharField("база 1С", max_length=10, choices=Base.choices, default=Base.MAIN)
    onec_ref = models.CharField(max_length=36)
    code = models.CharField("код 1С", max_length=20, blank=True, db_index=True)
    name = models.CharField("название", max_length=255)
    name_key = models.CharField(max_length=255, db_index=True)
    article = models.CharField("артикул", max_length=80, blank=True)
    unit = models.CharField("единица", max_length=20, blank=True)
    group_name = models.CharField("группа", max_length=255, blank=True)
    is_service = models.BooleanField(default=False)
    # Фасовка из названия: «(25кг)» даёт 25 и «кг». Нет веса в названии — фасовка из строки
    # прайса Excel, связанной с товаром (T16): тогда pack_from_price.
    pack_size = models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True)
    pack_unit = models.CharField(max_length=10, blank=True)
    pack_from_price = models.BooleanField(default=False)
    # Товар помечен на удаление в 1С или пропал из 1С.
    is_active = models.BooleanField(default=True, db_index=True)
    # 1С хранит 1 товар под 2–3 кодами. Главная запись — 1, другие записи — её копии.
    duplicate_of = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="copies"
    )
    # Человек выбрал эту запись главной. Система этот выбор не меняет.
    main_fixed = models.BooleanField(default=False)
    # Замены (S35, D-141): товары, которые закуп предлагает вместо этого товара, когда его нет.
    # Связь в 1 сторону: «A заменяет B» не значит «B заменяет A».
    substitutes = models.ManyToManyField(
        "self", symmetrical=False, blank=True, related_name="replaces"
    )
    synced_at = models.DateTimeField()
    # Товар впервые пришёл из 1С (S102, D-188): событие «Новинка». Первая загрузка базы и записи
    # до этого поля — пусто: они не новинки.
    first_seen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["name_key", "id"]
        constraints = [
            models.UniqueConstraint(fields=["base", "onec_ref"], name="catalog_product_ref_uniq")
        ]
        verbose_name = "товар"
        verbose_name_plural = "товары"

    def __str__(self):
        return self.name


class PriceType(models.Model):
    class Use(models.TextChoices):
        UNSET = "", "не задано"
        SALE = "sale", "для клиентов"
        COST = "cost", "закупочный"

    onec_ref = models.CharField(max_length=36, unique=True)
    name = models.CharField(max_length=120)
    currency = models.CharField(max_length=10, blank=True)
    with_vat = models.BooleanField(default=True)  # отметка 1С «Цена включает НДС» (D-354)
    is_active = models.BooleanField(default=True)
    # Цена поставщика (T93, D-336): видит право catalog.cost. Клиенту и агенту такой цены нет.
    # «Не задано» закрыто так же: открывает тип человек.
    use = models.CharField(max_length=8, choices=Use.choices, default=Use.UNSET, blank=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "тип цен"
        verbose_name_plural = "типы цен"

    def __str__(self):
        return self.name

    @property
    def label(self) -> str:
        """Имя для человека: цена без НДС не выдаёт себя за полную. Неразрывный пробел держит
        «без НДС» вместе в узком столбце прайса."""
        said = "без ндс" in self.name.casefold()
        return self.name if self.with_vat or said else f"{self.name} (без\u00a0НДС)"

    @property
    def for_sale(self) -> bool:
        """Цена, которую называют клиенту: прайс, заказ, условия, сообщение, агент, сайт."""
        return self.is_active and self.use == self.Use.SALE


class Price(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="prices")
    price_type = models.ForeignKey(PriceType, on_delete=models.CASCADE, related_name="prices")
    value = models.DecimalField(max_digits=15, decimal_places=2)
    currency = models.CharField(max_length=10, blank=True)
    period = models.DateField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["product", "price_type"], name="catalog_price_uniq")
        ]
        verbose_name = "цена"
        verbose_name_plural = "цены"

    def __str__(self):
        return f"{self.product_id} {self.price_type_id} {self.value}"


class PriceSheet(models.Model):
    """Прайс Excel компании (T16). Система хранит последний файл: новый файл заменяет строки."""

    file_name = models.CharField(max_length=255)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "прайс Excel"
        verbose_name_plural = "прайсы Excel"

    def __str__(self):
        return self.file_name


class PriceRow(models.Model):
    """Строка прайса Excel и её товар 1С. 2 цены через дробь: первая — без документов, вторая —
    с документами. 1 цена — для обоих режимов. Нет цены — вопрос «нет в наличии?»."""

    class Status(models.TextChoices):
        AUTO = "auto", "связана системой"
        LINKED = "linked", "связал человек"
        ABSENT = "absent", "нет в 1С"
        QUESTION = "question", "вопрос"

    sheet = models.ForeignKey(PriceSheet, on_delete=models.CASCADE, related_name="rows")
    position = models.PositiveIntegerField()
    group = models.CharField(max_length=255, blank=True)
    name = models.CharField(max_length=255)
    name_key = models.CharField(max_length=255, db_index=True)
    price = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True)
    price_docs = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True)
    pack_size = models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True)
    pack_unit = models.CharField(max_length=10, blank=True)
    product = models.ForeignKey(
        Product, null=True, blank=True, on_delete=models.SET_NULL, related_name="price_rows"
    )
    status = models.CharField(max_length=10, choices=Status.choices)
    candidates = models.JSONField(default=list)

    class Meta:
        ordering = ["sheet", "position"]
        verbose_name = "строка прайса"
        verbose_name_plural = "строки прайса"

    def __str__(self):
        return self.name


class PriceLink(models.Model):
    """Решение человека по строке прайса: товар 1С или «нет в 1С» (product пуст). Ключ —
    название строки: решение остаётся для следующего прайса с той же строкой."""

    name_key = models.CharField(max_length=255, unique=True)
    product = models.ForeignKey(Product, null=True, blank=True, on_delete=models.CASCADE)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    decided_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "связь строки прайса"
        verbose_name_plural = "связи строк прайса"

    def __str__(self):
        return self.name_key


class Warehouse(models.Model):
    """Склад 1С (S35, D-113). Режим документов задаёт владелец платформы: заказ берёт остаток
    складов своего режима и общих складов (решение 7 проекта: 1 заказ не смешивает режимы)."""

    class Docs(models.TextChoices):
        UNSET = "", "не задан"
        WITH = "with", "с документами"
        WITHOUT = "without", "без документов"
        # 1 склад на оба режима: так у компании сейчас (ответ РОП, вопрос 23, 30.11.2026).
        BOTH = "both", "общий"

    # Склад второй базы — всегда «без документов» (D-169): режим ставит сборка.
    base = models.CharField("база 1С", max_length=10, choices=Base.choices, default=Base.MAIN)
    onec_ref = models.CharField(max_length=36)
    name = models.CharField("склад", max_length=255, blank=True)
    docs = models.CharField("режим документов", max_length=10, choices=Docs.choices, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name", "id"]
        constraints = [
            models.UniqueConstraint(fields=["base", "onec_ref"], name="catalog_warehouse_ref_uniq")
        ]
        verbose_name = "склад"
        verbose_name_plural = "склады"

    def __str__(self):
        return self.name


class StockLine(models.Model):
    """Остаток товара на складе 1С (S35): срез счетов 1310–1330 из сырого слоя (S03, D-112)."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="stock")
    base = models.CharField(max_length=10, choices=Base.choices, default=Base.MAIN)
    warehouse_ref = models.CharField(max_length=36, blank=True)
    warehouse = models.CharField("склад", max_length=255, blank=True)
    quantity = models.DecimalField("остаток", max_digits=16, decimal_places=3)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["product", "base", "warehouse_ref"], name="catalog_stockline_uniq"
            )
        ]
        verbose_name = "остаток"
        verbose_name_plural = "остатки"

    def __str__(self):
        return f"{self.product_id} {self.warehouse} {self.quantity}"
