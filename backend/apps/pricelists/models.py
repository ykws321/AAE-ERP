"""Раздел «Прайс» (S34): индустрии, шаблоны прайса и история отправок.

Цены и товары система берёт из 1С (модуль catalog). Здесь лежит только то, что решают люди:
каким индустриям подходит товар, как собран прайс и кому он ушёл.
"""

from django.conf import settings
from django.db import models


class Industry(models.Model):
    """Индустрия клиента: кондитерское производство, пекарня, мясопереработка и другие.

    Товар подходит индустрии по 3 правилам: рубрика 1С в списке groups, слово из keywords
    в названии или рубрике товара, товар в списке products. Товар из excluded не подходит.
    """

    name = models.CharField("название", max_length=120, unique=True)
    # Основы слов через запятую: «начинк, глазур». По ним система подбирает товары
    # и подсказывает индустрию клиента по полю «деятельность».
    keywords = models.TextField("слова", blank=True)
    groups = models.JSONField("рубрики 1С", default=list, blank=True)
    products = models.JSONField("товары вручную", default=list, blank=True)
    excluded = models.JSONField("товары убраны", default=list, blank=True)
    related = models.ManyToManyField("self", blank=True, symmetrical=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    archived_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "индустрия"
        verbose_name_plural = "индустрии"

    def __str__(self):
        return self.name


class PriceList(models.Model):
    """Шаблон прайса: как собрать прайс. Цены система берёт из 1С в момент сборки."""

    title = models.CharField("название", max_length=160)
    # Состав прайса: индустрии, рубрики, товары, типы цен, колонки. Проверяет service.clean_spec.
    spec = models.JSONField(default=dict)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    archived_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["title", "id"]
        verbose_name = "шаблон прайса"
        verbose_name_plural = "шаблоны прайса"

    def __str__(self):
        return self.title


class Sending(models.Model):
    """1 отправка прайса клиенту: что ушло, кому, кто отправил и когда.

    Файл отправки хранится отдельно от сообщения: история показывает тот прайс,
    который получил клиент, даже после правки шаблона и смены цен.
    """

    class Format(models.TextChoices):
        PDF = "pdf", "PDF"
        XLSX = "xlsx", "Excel"

    price_list = models.ForeignKey(
        PriceList, null=True, blank=True, on_delete=models.SET_NULL, related_name="sendings"
    )
    title = models.CharField(max_length=160)
    spec = models.JSONField(default=dict)
    rows = models.PositiveIntegerField()
    price_date = models.DateField(null=True, blank=True)
    fmt = models.CharField(max_length=4, choices=Format.choices)
    client = models.ForeignKey(
        "clients.Client", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    client_name = models.CharField(max_length=255, blank=True)
    # Номера диалога и сообщения в модуле channels. Состояние сообщения даёт его service.
    dialog_id = models.BigIntegerField(null=True, blank=True)
    message_id = models.BigIntegerField(null=True, blank=True, db_index=True)
    # Файл на диске: MEDIA_ROOT/pricelists/…
    path = models.CharField(max_length=255)
    name = models.CharField(max_length=255)
    size = models.PositiveIntegerField()
    sent_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    sent_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-sent_at", "-id"]
        verbose_name = "отправка прайса"
        verbose_name_plural = "отправки прайса"

    def __str__(self):
        return f"{self.title} → {self.client_name}"


class RubricHint(models.Model):
    """Подсказка модели ИИ: каким индустриям подходит рубрика 1С. Решает человек.

    Принятая подсказка добавляет рубрику в индустрии. Решённую рубрику новый подбор не трогает.
    """

    class State(models.TextChoices):
        NEW = "new", "ждёт решения"
        ACCEPTED = "accepted", "принята"
        DECLINED = "declined", "отклонена"

    group = models.CharField("рубрика 1С", max_length=255, unique=True)
    industries = models.JSONField(default=list)
    why = models.CharField(max_length=300, blank=True)
    state = models.CharField(max_length=10, choices=State.choices, default=State.NEW)
    made_at = models.DateTimeField(auto_now_add=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["group"]
        verbose_name = "подсказка по рубрике"
        verbose_name_plural = "подсказки по рубрикам"

    def __str__(self):
        return self.group


class HintRun(models.Model):
    """Последний подбор рубрик моделью ИИ: 1 строка. Экран показывает время и ошибку."""

    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    error = models.CharField(max_length=60, blank=True)
    made = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name = "подбор рубрик"
        verbose_name_plural = "подбор рубрик"

    def __str__(self):
        return f"подбор {self.started_at}"


class TechCard(models.Model):
    """Техкарта клиента (S61, D-107): изделие клиента из наших товаров. Система считает
    себестоимость изделия по ценам 1С, доход клиента и его закуп у нас в месяц. Оценка: цифры
    вводит человек, который знает рынок."""

    industry = models.ForeignKey(
        Industry, null=True, blank=True, on_delete=models.SET_NULL, related_name="cards"
    )
    name = models.CharField("изделие", max_length=120)
    # Цена изделия клиента за 1 единицу, выпуск в день и прочие расходы в % от цены.
    sale_price = models.DecimalField(max_digits=12, decimal_places=2)
    units_per_day = models.DecimalField(max_digits=10, decimal_places=2)
    other_share = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    # Рецепт пишут на замес, а не на 1 булочку: на сколько изделий расход в lines и extra_cost.
    batch = models.PositiveIntegerField("рецепт на сколько изделий", default=1)
    # Сырьё не из наших товаров на весь рецепт, ₸.
    extra_cost = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    # Тип цен 1С для расчёта. Пусто — первый активный тип.
    price_type_id = models.IntegerField(null=True, blank=True)
    # [{"product_id": 5, "qty": "0.120"}]: наш товар и расход на весь рецепт в единице товара.
    lines = models.JSONField(default=list)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    updated_at = models.DateTimeField(auto_now=True)
    archived_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["name", "id"]
        verbose_name = "техкарта клиента"
        verbose_name_plural = "техкарты клиента"

    def __str__(self):
        return self.name
