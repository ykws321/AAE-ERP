"""Сайт компании (W05, D-144): черновик содержания, версии публикаций, заявки, правки агента."""

from django.conf import settings
from django.db import models

from apps.clients.models import Client
from apps.deals.models import Deal


class Site(models.Model):
    """1 запись. Черновик правит человек или агент сайта. На сайт идёт только публикация."""

    url = models.CharField("адрес сайта", max_length=200, blank=True)
    # Тип цен CRM для товаров сайта со связью с товаром 1С. Пусто — цены из содержания.
    price_type_id = models.PositiveIntegerField(null=True, blank=True)
    draft = models.JSONField(default=dict, blank=True)
    draft_at = models.DateTimeField(null=True, blank=True)
    draft_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # Правка агента: последняя запись журнала агента, которая изменила черновик.
    draft_by_agent = models.BooleanField(default=False)
    published = models.ForeignKey(
        "Version", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # Последний обмен с сайтом: публикация, предпросмотр, фото. Код ошибки или пусто.
    pushed_at = models.DateTimeField(null=True, blank=True)
    push_error = models.CharField(max_length=60, blank=True)
    leads_at = models.DateTimeField(null=True, blank=True)
    leads_error = models.CharField(max_length=60, blank=True)

    class Meta:
        verbose_name = "сайт"
        verbose_name_plural = "сайт"

    def __str__(self):
        return self.url or "сайт"


class Version(models.Model):
    """Опубликованное содержание. Откат копирует версию в черновик: публикует снова человек."""

    number = models.PositiveIntegerField(unique=True)
    content = models.JSONField()
    # Цены, которые ушли на сайт: товар сайта → цена (T62). Цена 1С меняется, а на сайте стоит
    # эта. None — версия вышла раньше, чем CRM стала их запоминать.
    prices = models.JSONField(null=True, blank=True)
    note = models.CharField(max_length=200, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "версия сайта"
        verbose_name_plural = "версии сайта"
        ordering = ["-number"]

    def __str__(self):
        return f"версия {self.number}"


class Ask(models.Model):
    """Команда агенту сайта и её итог. Агент меняет только черновик."""

    class State(models.TextChoices):
        APPLIED = "applied", "черновик изменён"
        EMPTY = "empty", "правок нет"
        REFUSED = "refused", "правка не прошла проверку"

    text = models.TextField()
    say = models.CharField(max_length=600, blank=True)
    changes = models.JSONField(default=list, blank=True)
    state = models.CharField(max_length=10, choices=State.choices)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "команда агенту сайта"
        verbose_name_plural = "команды агенту сайта"
        ordering = ["-id"]

    def __str__(self):
        return self.text[:60]


class Photo(models.Model):
    """Фото товара, отправленное на сайт. CRM хранит малую копию для экрана раздела:
    политика веб-приложения не пускает картинки с адреса сайта."""

    sha = models.CharField(max_length=32, unique=True)
    thumb = models.BinaryField()
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "фото сайта"
        verbose_name_plural = "фото сайта"

    def __str__(self):
        return self.sha


class Lead(models.Model):
    """Заявка с сайта. key — номер заявки на сайте: повтор опроса не даёт копию."""

    key = models.CharField(max_length=80, unique=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    name = models.CharField(max_length=80, blank=True)
    phone = models.CharField(max_length=40)
    company = models.CharField(max_length=120, blank=True)
    comment = models.TextField(blank=True)
    items = models.JSONField(default=list, blank=True)
    layout = models.CharField(max_length=20, blank=True)
    client = models.ForeignKey(Client, null=True, blank=True, on_delete=models.SET_NULL)
    deal = models.ForeignKey(Deal, null=True, blank=True, on_delete=models.SET_NULL)
    # Номер не разобран: заявка без карточки. Менеджер видит её в разделе «Сайт».
    problem = models.CharField(max_length=40, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "заявка с сайта"
        verbose_name_plural = "заявки с сайта"
        ordering = ["-id"]

    def __str__(self):
        return self.key
