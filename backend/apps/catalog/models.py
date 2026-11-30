"""Товары, типы цен и цены. Источник данных — 1С. Система строит эти таблицы из сырого слоя."""

from django.db import models


class Product(models.Model):
    onec_ref = models.CharField(max_length=36, unique=True)
    code = models.CharField("код 1С", max_length=20, blank=True, db_index=True)
    name = models.CharField("название", max_length=255)
    name_key = models.CharField(max_length=255, db_index=True)
    article = models.CharField("артикул", max_length=80, blank=True)
    unit = models.CharField("единица", max_length=20, blank=True)
    group_name = models.CharField("группа", max_length=255, blank=True)
    is_service = models.BooleanField(default=False)
    # Фасовка из конца названия: «(25кг)» даёт 25 и «кг».
    pack_size = models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True)
    pack_unit = models.CharField(max_length=10, blank=True)
    # Товар помечен на удаление в 1С или пропал из 1С.
    is_active = models.BooleanField(default=True, db_index=True)
    # 1С хранит 1 товар под 2–3 кодами. Главная запись — 1, другие записи — её копии.
    duplicate_of = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="copies"
    )
    # Человек выбрал эту запись главной. Система этот выбор не меняет.
    main_fixed = models.BooleanField(default=False)
    synced_at = models.DateTimeField()

    class Meta:
        ordering = ["name_key", "id"]
        verbose_name = "товар"
        verbose_name_plural = "товары"

    def __str__(self):
        return self.name


class PriceType(models.Model):
    onec_ref = models.CharField(max_length=36, unique=True)
    name = models.CharField(max_length=120)
    currency = models.CharField(max_length=10, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "тип цен"
        verbose_name_plural = "типы цен"

    def __str__(self):
        return self.name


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
