"""Клиенты, контакты и загрузки из файлов."""

from django.conf import settings
from django.db import models


class Client(models.Model):
    class Status(models.TextChoices):
        UNKNOWN = "", "нет статуса"
        IN_PROGRESS = "in_progress", "в обработке"
        WAITING = "waiting", "ожидаем ответа"
        ACTIVE = "active", "работаем"
        REFUSED = "refused", "отказ"

    name = models.CharField("название", max_length=255)
    # Ключ названия: нижний регистр, без кавычек и без слов «ТОО», «ИП». Нужен для поиска.
    name_key = models.CharField(max_length=255, db_index=True)
    city = models.CharField("город", max_length=120, blank=True, db_index=True)
    activity = models.CharField("деятельность", max_length=255, blank=True)
    status = models.CharField(
        "статус", max_length=20, choices=Status.choices, blank=True, db_index=True
    )
    status_text = models.CharField("статус из файла", max_length=80, blank=True)
    contact_person = models.CharField("контактное лицо", max_length=255, blank=True)
    bin = models.CharField("БИН или ИИН", max_length=12, blank=True, db_index=True)
    address = models.CharField("адрес", max_length=255, blank=True)
    email = models.CharField("почта", max_length=120, blank=True)
    site = models.CharField("сайт", max_length=200, blank=True)
    note = models.TextField("заметка", blank=True)
    manager_name = models.CharField("исполнитель из файла", max_length=120, blank=True)
    last_contact_on = models.DateField("последний контакт", null=True, blank=True)
    next_contact_on = models.DateField("следующий контакт", null=True, blank=True)
    next_step = models.CharField("задача", max_length=255, blank=True)
    task_status = models.CharField("статус задачи", max_length=80, blank=True)
    # Отпечаток строки файла без телефона и БИН. По нему повторная загрузка узнаёт клиента.
    source_key = models.CharField(max_length=32, blank=True, db_index=True)
    # Номер компании, на который пишет клиент. Клиент привязан к номеру, а не к менеджеру.
    channel_number = models.CharField("номер компании", max_length=20, blank=True)
    onec_ref = models.CharField("ссылка 1С", max_length=36, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name_key", "id"]
        verbose_name = "клиент"
        verbose_name_plural = "клиенты"

    def __str__(self):
        return self.name


class Contact(models.Model):
    class Kind(models.TextChoices):
        MOBILE = "mobile", "мобильный"
        LANDLINE = "landline", "городской"

    client = models.ForeignKey(Client, on_delete=models.CASCADE, related_name="contacts")
    name = models.CharField("подпись", max_length=120, blank=True)
    # Телефон в виде +77011234567.
    phone = models.CharField("телефон", max_length=20, db_index=True)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.MOBILE)
    is_primary = models.BooleanField(default=False)

    class Meta:
        ordering = ["-is_primary", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["client", "phone"], name="clients_contact_client_phone_uniq"
            )
        ]
        verbose_name = "контакт"
        verbose_name_plural = "контакты"

    def __str__(self):
        return self.phone


class ImportBatch(models.Model):
    class Status(models.TextChoices):
        PREVIEW = "preview", "проверка"
        COMMITTED = "committed", "загружено"

    file_name = models.CharField(max_length=255)
    sheets = models.JSONField(default=list)  # имя листа, число строк, найден ли заголовок
    columns = models.JSONField(default=list)
    mapping = models.JSONField(default=dict)
    options = models.JSONField(default=dict)  # city_from_sheet: город из имени листа
    stats = models.JSONField(default=dict)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PREVIEW)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)
    committed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-id"]
        verbose_name = "загрузка клиентов"
        verbose_name_plural = "загрузки клиентов"

    def __str__(self):
        return f"{self.file_name} ({self.get_status_display()})"


class ImportRow(models.Model):
    batch = models.ForeignKey(ImportBatch, on_delete=models.CASCADE, related_name="rows")
    position = models.PositiveIntegerField()  # место строки в загрузке, с 0
    sheet = models.CharField(max_length=120, blank=True)
    number = models.PositiveIntegerField()  # номер строки в листе, с 1
    raw = models.JSONField(default=list)
    parsed = models.JSONField(default=dict)
    action = models.CharField(max_length=20, blank=True)
    matched_by = models.CharField(max_length=20, blank=True)
    target = models.CharField(max_length=40, blank=True)
    problems = models.JSONField(default=list)
    client = models.ForeignKey(Client, null=True, blank=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["batch", "position"], name="clients_importrow_uniq")
        ]

    def __str__(self):
        return f"{self.sheet} строка {self.number}".strip()
