"""База файлов CRM (S30): фото товара, документы о качестве, прайсы, сканы."""

from django.conf import settings
from django.db import models


class LibraryFile(models.Model):
    class Kind(models.TextChoices):
        PHOTO = "photo", "фото товара"
        QUALITY = "quality", "документ о качестве"
        PRICE = "price", "прайс"
        SCAN = "scan", "скан"
        OTHER = "other", "другое"

    title = models.CharField("название", max_length=160)
    kind = models.CharField(max_length=10, choices=Kind.choices)
    note = models.CharField("заметка", max_length=500, blank=True)
    # Срок документа о качестве. Истёк — агент файл не предлагает, экран ставит метку.
    valid_until = models.DateField(null=True, blank=True)
    products = models.ManyToManyField("catalog.Product", blank=True, related_name="+")
    # Файл на диске: MEDIA_ROOT/library/…, имя — хеш содержимого.
    path = models.CharField(max_length=255)
    name = models.CharField("имя файла", max_length=255)
    mime = models.CharField(max_length=120)
    size = models.PositiveIntegerField()
    digest = models.CharField(max_length=64, db_index=True)
    # Сколько раз файл ушёл клиентам: частый файл агент видит выше.
    sent = models.PositiveIntegerField(default=0)
    # Текст файла для поиска и выдержек агента (S74). Пустое состояние — текст ещё не читали.
    text = models.TextField(blank=True)
    text_state = models.CharField(max_length=12, blank=True, db_index=True)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    # Файл в архиве: его не видят окно сообщений и агент. Отправленные копии остаются в диалогах.
    archived_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "файл базы"
        verbose_name_plural = "файлы базы"

    def __str__(self):
        return self.title
