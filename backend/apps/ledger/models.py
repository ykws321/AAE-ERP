"""Продажи, возвраты и закупки из 1С (S58, D-103). Только для чтения: таблицы строятся из сырого
слоя заново при каждом обмене. 1С остаётся главной книгой учёта."""

from django.conf import settings
from django.db import models

from config.bases import Base


class Counterparty(models.Model):
    """Контрагент 1С: покупатель или поставщик. Клиент CRM — по БИН или ИИН, иначе — по ответу
    человека в окне «Покупатели 1С без карточки» (T72)."""

    class Decision(models.TextChoices):
        NONE = "", "не решено"
        LINK = "link", "связан с карточкой"
        SKIP = "skip", "карточка не нужна"

    # База 1С документа (D-169, T38): ссылки 2 баз не связаны, ключ — база и ссылка.
    base = models.CharField("база 1С", max_length=10, choices=Base.choices, default=Base.MAIN)
    onec_ref = models.CharField(max_length=36)
    name = models.CharField(max_length=255)
    bin = models.CharField(max_length=12, blank=True, db_index=True)
    client = models.ForeignKey(
        "clients.Client", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    is_active = models.BooleanField(default=True)
    # Сальдо расчётов в 1С (T71): плюс — покупатель должен, минус — его аванс. 1С долгов не
    # прислала — пусто: это не «должен 0».
    owed = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    # Ответ человека сильнее БИН: обмен с 1С связь не снимает.
    decision = models.CharField(max_length=4, choices=Decision.choices, blank=True, default="")
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    # БИН карточки взят у этого покупателя: «Вернуть» снимает и его.
    filled_bin = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["base", "onec_ref"], name="ledger_counterparty_ref_uniq"
            )
        ]
        verbose_name = "контрагент 1С"
        verbose_name_plural = "контрагенты 1С"

    def __str__(self):
        return self.name


class Sale(models.Model):
    """Проведённая реализация или возврат от покупателя."""

    class Kind(models.TextChoices):
        SALE = "sale", "реализация"
        RETURN = "return", "возврат"

    # База 1С документа (D-169, T38): ссылки 2 баз не связаны, ключ — база и ссылка.
    base = models.CharField("база 1С", max_length=10, choices=Base.choices, default=Base.MAIN)
    onec_ref = models.CharField(max_length=36)
    kind = models.CharField(max_length=6, choices=Kind.choices)
    number = models.CharField(max_length=40, blank=True)
    day = models.DateField(db_index=True)
    counterparty = models.ForeignKey(
        Counterparty, null=True, blank=True, on_delete=models.SET_NULL, related_name="sales"
    )
    total = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    # Реализация, по которой этот возврат (T78). У реализации и возврата без неё — пусто.
    sale_ref = models.CharField(max_length=36, blank=True, db_index=True)
    # Отпечаток шапки и строк: тот же отпечаток при обмене — строки не пишутся заново.
    digest = models.CharField(max_length=64)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["base", "onec_ref"], name="ledger_sale_ref_uniq")
        ]
        verbose_name = "продажа 1С"
        verbose_name_plural = "продажи 1С"

    def __str__(self):
        return f"{self.get_kind_display()} {self.number}"


class SaleLine(models.Model):
    """Строка продажи: выручка без НДС, НДС и себестоимость 1С. У возврата числа со знаком минус."""

    sale = models.ForeignKey(Sale, on_delete=models.CASCADE, related_name="lines")
    line = models.PositiveIntegerField()
    product_ref = models.CharField(max_length=36)
    product = models.ForeignKey(
        "catalog.Product", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    quantity = models.DecimalField(max_digits=15, decimal_places=3)
    revenue = models.DecimalField(max_digits=15, decimal_places=2)
    vat = models.DecimalField(max_digits=15, decimal_places=2)
    cost = models.DecimalField(max_digits=15, decimal_places=2)

    class Meta:
        verbose_name = "строка продажи 1С"
        verbose_name_plural = "строки продаж 1С"
        constraints = [models.UniqueConstraint(fields=["sale", "line"], name="ledger_line_uniq")]

    def __str__(self):
        return f"{self.sale_id}:{self.line}"


class Purchase(models.Model):
    """Проведённое поступление товаров от поставщика."""

    # База 1С документа (D-169, T38): ссылки 2 баз не связаны, ключ — база и ссылка.
    base = models.CharField("база 1С", max_length=10, choices=Base.choices, default=Base.MAIN)
    onec_ref = models.CharField(max_length=36)
    number = models.CharField(max_length=40, blank=True)
    day = models.DateField(db_index=True)
    supplier = models.ForeignKey(
        Counterparty, null=True, blank=True, on_delete=models.SET_NULL, related_name="purchases"
    )
    total = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    digest = models.CharField(max_length=64)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["base", "onec_ref"], name="ledger_purchase_ref_uniq")
        ]
        verbose_name = "закупка 1С"
        verbose_name_plural = "закупки 1С"

    def __str__(self):
        return self.number


class Payment(models.Model):
    """Проведённая оплата покупателя из 1С (T10, D-167): банк, касса или платёжная карта."""

    class Kind(models.TextChoices):
        BANK = "bank", "банк"
        CASH = "cash", "касса"
        CARD = "card", "карта"

    # База 1С документа (D-169, T38): ссылки 2 баз не связаны, ключ — база и ссылка.
    base = models.CharField("база 1С", max_length=10, choices=Base.choices, default=Base.MAIN)
    onec_ref = models.CharField(max_length=36)
    kind = models.CharField(max_length=4, choices=Kind.choices)
    number = models.CharField(max_length=40, blank=True)
    day = models.DateField(db_index=True)
    counterparty = models.ForeignKey(
        Counterparty, null=True, blank=True, on_delete=models.SET_NULL, related_name="payments"
    )
    total = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    # Код валюты 1С: 398 — тенге. Пусто — валюта не указана.
    currency = models.CharField(max_length=3, blank=True)
    # Назначение платежа (банк) или основание (касса).
    purpose = models.CharField(max_length=500, blank=True)
    # Реализации 1С из расшифровки платежа: [{"sale": ссылка, "sum": "62000.00"}].
    sales = models.JSONField(default=list, blank=True)
    digest = models.CharField(max_length=64)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["base", "onec_ref"], name="ledger_payment_ref_uniq")
        ]
        verbose_name = "оплата 1С"
        verbose_name_plural = "оплаты 1С"

    def __str__(self):
        return f"{self.get_kind_display()} {self.number}"


class PurchaseLine(models.Model):
    purchase = models.ForeignKey(Purchase, on_delete=models.CASCADE, related_name="lines")
    line = models.PositiveIntegerField()
    product_ref = models.CharField(max_length=36)
    product = models.ForeignKey(
        "catalog.Product", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    quantity = models.DecimalField(max_digits=15, decimal_places=3)
    price = models.DecimalField(max_digits=15, decimal_places=2)
    amount = models.DecimalField(max_digits=15, decimal_places=2)

    class Meta:
        verbose_name = "строка закупки 1С"
        verbose_name_plural = "строки закупок 1С"
        constraints = [
            models.UniqueConstraint(fields=["purchase", "line"], name="ledger_purchase_line_uniq")
        ]

    def __str__(self):
        return f"{self.purchase_id}:{self.line}"
