from datetime import time

from django.conf import settings
from django.db import models

from apps.clients.models import Client


class Channel(models.Model):
    """Номер или аккаунт компании в канале общения. Код номера равен имени сессии шлюза.

    Номер бывает личным (1 сотрудник) и общим (несколько сотрудников): см. Member.
    """

    class Kind(models.TextChoices):
        WHATSAPP = "whatsapp", "WhatsApp"
        INSTAGRAM = "instagram", "Instagram"
        EMAIL = "email", "почта"

    class State(models.TextChoices):
        NEW = "new", "не запущен"
        STARTING = "starting", "запускается"
        QR = "qr", "ждёт QR-код"
        WORKING = "working", "подключён"
        FAILED = "failed", "разрыв"
        STOPPED = "stopped", "остановлен"

    class Mode(models.TextChoices):
        # «Зеркало»: система только читает. Отправку включает владелец платформы.
        MIRROR = "mirror", "зеркало"
        SEND = "send", "чтение и отправка"

    class Pause(models.TextChoices):
        # Сигнал риска от WhatsApp: номер на паузе не пишет первым. Ответы клиентам идут.
        REACHOUT = "reachout_limit", "WhatsApp ограничил новые чаты (ошибка 463)"
        DEVICE = "device_removed", "устройство отключено от номера"
        BLOCKED = "blocked", "WhatsApp закрыл доступ номеру"
        COMPLAINT = "complaint", "жалоба клиента"
        MANUAL = "manual", "пауза вручную"

    class LeadRule(models.TextChoices):
        # Кто получает новый лид этого номера.
        OWNER = "owner", "ответственный за номер"
        TURN = "turn", "сотрудники номера по очереди"
        MANUAL = "manual", "назначает руководитель"

    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.WHATSAPP)
    code = models.SlugField("код номера", max_length=40, unique=True)
    title = models.CharField("название", max_length=80)
    phone = models.CharField("номер", max_length=20, blank=True)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="ответственный за номер",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    lead_rule = models.CharField(
        "кто получает новый лид", max_length=10, choices=LeadRule.choices, default=LeadRule.MANUAL
    )
    state = models.CharField(max_length=10, choices=State.choices, default=State.NEW)
    mode = models.CharField(max_length=10, choices=Mode.choices, default=Mode.MIRROR)
    state_at = models.DateTimeField(null=True, blank=True)
    # Темп номера (вкладка «Подключение WhatsApp», таблица «Темп номера»).
    # Интервал между 2 сообщениями из системы. Интервал короче 5 секунд — признак автоматики.
    gap_seconds = models.PositiveSmallIntegerField("интервал очереди, секунд", default=15)
    # Перед отправкой собеседник видит «печатает…». Время зависит от длины текста.
    typing_on = models.BooleanField("показывать «печатает…»", default=True)
    typing_cps = models.PositiveSmallIntegerField("скорость набора, знаков в секунду", default=5)
    typing_max = models.PositiveSmallIntegerField("набор не дольше, секунд", default=25)
    # Очередь номера: когда уйдёт следующее сообщение и когда ушло последнее.
    next_send_at = models.DateTimeField(null=True, blank=True)
    last_sent_at = models.DateTimeField(null=True, blank=True)
    # Рассылки номера (D-062). В переписке лимитов нет: эти границы применяет раздел «Кампании».
    # Новые номера: компания им ещё не писала. Известные: с ними уже есть переписка.
    mailing_new_limit = models.PositiveSmallIntegerField(
        "рассылка: новых номеров в день", default=20
    )
    mailing_known_limit = models.PositiveSmallIntegerField(
        "рассылка: номеров с перепиской в день", default=50
    )
    mailing_pause_from = models.PositiveSmallIntegerField("пауза рассылки от, минут", default=2)
    mailing_pause_to = models.PositiveSmallIntegerField("пауза рассылки до, минут", default=5)
    hours_from = models.TimeField("часы рассылки: с", default=time(10, 0))
    hours_to = models.TimeField("часы рассылки: до", default=time(18, 0))
    # Дни рассылки: цифры дней недели, 1 — понедельник.
    send_days = models.CharField("дни рассылки", max_length=7, default="12345")
    # История чатов при входе по QR-коду: ход в процентах, число новых сообщений, конец загрузки.
    history_progress = models.PositiveSmallIntegerField(null=True, blank=True)
    history_count = models.PositiveIntegerField(default=0)
    history_done_at = models.DateTimeField(null=True, blank=True)
    # Первое подключение номера к шлюзу.
    linked_at = models.DateTimeField(null=True, blank=True)
    # Связи нет с этого времени, и отключил номер не человек (T62): сообщения клиентов не приходят.
    lost_at = models.DateTimeField(null=True, blank=True)
    # Почтовый ящик (S25): адрес, серверы, вход. Пароль хранит хранилище ключей в виде шифра.
    mail_address = models.CharField("адрес ящика", max_length=254, blank=True)
    imap_host = models.CharField("сервер IMAP", max_length=253, blank=True)
    imap_port = models.PositiveIntegerField("порт IMAP", default=993)
    smtp_host = models.CharField("сервер SMTP", max_length=253, blank=True)
    smtp_port = models.PositiveIntegerField("порт SMTP", default=465)
    mail_login = models.CharField("вход в ящик", max_length=254, blank=True)
    mail_secret = models.TextField("пароль ящика, шифр", blank=True)
    # Место чтения «Входящих»: письма с UID больше mail_uid система ещё не читала.
    mail_uid = models.PositiveBigIntegerField(default=0)
    mail_uidvalidity = models.PositiveBigIntegerField(default=0)
    # Последняя ошибка ящика или Instagram: код для экрана «Номера и ящики».
    link_error = models.CharField(max_length=40, blank=True)
    # Instagram компании (S71, D-123): страница Facebook, аккаунт и место чтения.
    # Сообщения бесед, изменённых после ig_read_at, система ещё не читала.
    ig_page_id = models.CharField("страница Facebook", max_length=40, blank=True)
    ig_account_id = models.CharField("аккаунт Instagram", max_length=40, blank=True)
    ig_username = models.CharField("имя в Instagram", max_length=80, blank=True)
    ig_read_at = models.DateTimeField(null=True, blank=True)
    # Пауза номера по сигналу риска. Ставит система или руководитель, снимает владелец платформы.
    paused_at = models.DateTimeField(null=True, blank=True)
    pause_reason = models.CharField(max_length=20, choices=Pause.choices, blank=True)
    paused_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # Когда сняли последнюю паузу номера.
    resumed_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "номер канала"
        verbose_name_plural = "номера каналов"
        ordering = ["title", "id"]

    def __str__(self):
        return self.title


class Member(models.Model):
    """Сотрудник номера: видит диалоги номера и отвечает в них.

    У номера может быть много сотрудников (общий номер). Сотрудник может работать
    с несколькими номерами.
    """

    channel = models.ForeignKey(Channel, on_delete=models.CASCADE, related_name="members")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="channel_members"
    )
    # Когда сотрудник получил последний лид этого номера. Нужно правилу «по очереди».
    lead_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "сотрудник номера"
        verbose_name_plural = "сотрудники номеров"
        constraints = [
            models.UniqueConstraint(fields=["channel", "user"], name="channels_member_uniq")
        ]

    def __str__(self):
        return f"{self.channel_id}:{self.user_id}"


class Dialog(models.Model):
    """Переписка 1 номера компании с 1 собеседником."""

    channel = models.ForeignKey(Channel, on_delete=models.CASCADE, related_name="dialogs")
    # Адрес собеседника: адрес WhatsApp или почта (до 254 знаков, S25).
    chat_id = models.CharField("собеседник в канале", max_length=254)
    title = models.CharField("имя собеседника", max_length=120, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    client = models.ForeignKey(
        Client, null=True, blank=True, on_delete=models.SET_NULL, related_name="dialogs"
    )
    # Личный диалог сотрудника: система не хранит его текст.
    is_personal = models.BooleanField(default=False)
    # Диалог ведёт человек: агент не отвечает. Метку ставит агент при передаче или сотрудник.
    human_only = models.BooleanField(default=False)
    # Служебный диалог: утренняя сводка сотруднику (S56, D-100). Нет карточки, лида и агента,
    # отчёты его не считают.
    is_staff = models.BooleanField(default=False)
    unread = models.PositiveIntegerField(default=0)
    last_at = models.DateTimeField(null=True, blank=True, db_index=True)
    last_text = models.CharField(max_length=160, blank=True)
    # Вид последнего сообщения: строка списка называет его, когда текста нет.
    last_kind = models.CharField(max_length=10, default="text")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "диалог"
        verbose_name_plural = "диалоги"
        constraints = [
            models.UniqueConstraint(fields=["channel", "chat_id"], name="channels_dialog_uniq")
        ]
        indexes = [
            # Поиск диалога по телефону: скрытый адрес WhatsApp и адрес с телефоном — 1 человек.
            models.Index(fields=["channel", "phone"], name="channels_dialog_phone")
        ]

    def __str__(self):
        return self.title or self.chat_id


class Message(models.Model):
    class Direction(models.TextChoices):
        IN = "in", "входящее"
        OUT = "out", "исходящее"

    class Origin(models.TextChoices):
        CLIENT = "client", "собеседник"
        PHONE = "phone", "сотрудник с телефона"
        SYSTEM = "system", "сотрудник из системы"
        AGENT = "agent", "агент"

    class Kind(models.TextChoices):
        TEXT = "text", "текст"
        IMAGE = "image", "фото"
        VIDEO = "video", "видео"
        VOICE = "voice", "голосовое"
        AUDIO = "audio", "аудио"
        FILE = "file", "файл"
        CALL = "call", "звонок"
        CONTACT = "contact", "контакт"
        OTHER = "other", "другое"

    class CallState(models.TextChoices):
        RINGING = "ringing", "идёт"
        # Звонок кончился без ответа и без отказа. С телефона могли ответить: система не знает.
        ENDED = "ended", "завершён"
        MISSED = "missed", "пропущен"
        ANSWERED = "answered", "принят"
        DECLINED = "declined", "отклонён"

    class Status(models.TextChoices):
        RECEIVED = "received", "получено"
        # Сообщение из системы ждёт своей очереди: номер держит паузу между сообщениями.
        QUEUED = "queued", "в очереди"
        PENDING = "pending", "отправляется"
        SENT = "sent", "отправлено"
        DELIVERED = "delivered", "доставлено"
        READ = "read", "прочитано"
        FAILED = "failed", "ошибка"
        # Шлюз не ответил: сообщение могло уйти. Система не шлёт его второй раз сама.
        UNSURE = "unsure", "не подтверждено"

    # Сообщение ушло собеседнику: шлюз подтвердил отправку.
    GONE = (Status.SENT, Status.DELIVERED, Status.READ)

    dialog = models.ForeignKey(Dialog, on_delete=models.CASCADE, related_name="messages")
    # Номер Instagram — около 160 знаков, у вложения письма и Instagram ещё «#номер» (T62).
    remote_id = models.CharField("номер сообщения в канале", max_length=255)
    direction = models.CharField(max_length=3, choices=Direction.choices)
    origin = models.CharField(max_length=10, choices=Origin.choices)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.TEXT)
    # Тема письма (S25). У сообщения WhatsApp темы нет.
    subject = models.CharField(max_length=255, blank=True)
    text = models.TextField(blank=True)
    # Сообщение CRM клиенту о его заказе или товаре: не реклама. Не ушло — об этом надо знать (T62).
    notice = models.BooleanField(default=False)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.RECEIVED)
    # Причина состояния «ошибка»: код для экрана.
    fail_code = models.CharField(max_length=40, blank=True)
    # Компания написала первой. Такое сообщение не уходит клиенту со «стоп» и с номера на паузе.
    opener = models.BooleanField("сообщение первым", default=False)
    # Сообщение из истории чатов: пришло при входе номера, а не в момент отправки.
    history = models.BooleanField(default=False)
    # Сообщение из системы уйдёт не раньше этого времени.
    due_at = models.DateTimeField(null=True, blank=True)
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    sent_at = models.DateTimeField(db_index=True)
    # Вложение лежит в папке MEDIA_ROOT. Путь внутри папки, тип, имя файла и размер.
    media_path = models.CharField(max_length=255, blank=True)
    media_mime = models.CharField(max_length=120, blank=True)
    media_name = models.CharField(max_length=255, blank=True)
    media_size = models.PositiveIntegerField(default=0)
    media_error = models.BooleanField(default=False)
    transcript = models.TextField("расшифровка голосового", blank=True)
    # Отказ службы расшифровки (T30): код ошибки задания; текст готов или новая попытка — пусто.
    transcript_error = models.CharField(max_length=40, blank=True)
    # Звонок собеседника: итог и признак видеозвонка. У сообщения итог пуст.
    call_state = models.CharField(max_length=10, choices=CallState.choices, blank=True)
    call_video = models.BooleanField(default=False)
    # Ответ на сообщение: цитата сверху пузыря (S29).
    reply_to = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # Реакции: собеседник и компания ставят по 1 реакции, как в WhatsApp.
    reactions = models.JSONField(default=dict, blank=True)
    # Правка текста: система хранит первый текст. Правку видит лента.
    original_text = models.TextField(blank=True)
    edited_at = models.DateTimeField(null=True, blank=True)
    # Удаление у всех: client — удалил собеседник, company — удалила компания. Текст остаётся в
    # системе: история переписки не теряется (limits.md, пункт 1).
    deleted = models.CharField(max_length=10, blank=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    # Закреплено: отметка диалога для всех сотрудников. Избранное: у каждого сотрудника своё.
    # Обе отметки система не шлёт в WhatsApp.
    pinned_at = models.DateTimeField(null=True, blank=True)
    pinned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    starred_by = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name="+")
    # Пересланное сообщение: метка «Переслано» в ленте.
    forwarded = models.BooleanField(default=False)
    # Карточка контакта: имя, телефон и компания. Есть только у сообщения вида «контакт».
    card = models.JSONField(default=dict, blank=True)
    # Файл из базы файлов (S30): номер файла базы. Агент учится, какой файл шлют менеджеры.
    library_file_id = models.PositiveIntegerField(null=True, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "сообщение"
        verbose_name_plural = "сообщения"
        ordering = ["sent_at", "id"]
        constraints = [
            # Повтор вебхука не создаёт копию сообщения.
            models.UniqueConstraint(fields=["dialog", "remote_id"], name="channels_message_uniq")
        ]
        indexes = [
            # Сообщения, которые не ушли (T62): их единицы, а экран дня ищет их каждую минуту.
            models.Index(
                fields=["dialog"],
                condition=models.Q(status__in=["failed", "unsure"]),
                name="channels_message_stuck",
            )
        ]

    def __str__(self):
        return self.remote_id


class Stop(models.Model):
    """Собеседник попросил не писать ему первым: слово «стоп» или просьба сотруднику.

    Запись действует на всех номерах компании. Ответы на его сообщения идут как обычно.
    """

    # Телефон собеседника. У диалога без телефона — его имя в канале.
    contact = models.CharField("собеседник", max_length=254, unique=True)
    dialog = models.ForeignKey(
        Dialog, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # Пусто: слово «стоп» написал сам собеседник.
    by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "отказ от сообщений первым"
        verbose_name_plural = "отказы от сообщений первым"

    def __str__(self):
        return self.contact


class VoicePolicy(models.Model):
    """Настройка расшифровки голосовых. В таблице 1 строка: её меняет владелец платформы."""

    class Provider(models.TextChoices):
        OWN = "own", "своя служба"
        ELEVENLABS = "elevenlabs", "ElevenLabs"

    # Своя служба: звук не уходит с сервера. ElevenLabs: звук уходит на серверы ElevenLabs.
    provider = models.CharField(
        "способ", max_length=20, choices=Provider.choices, default=Provider.OWN
    )
    # Система расшифровывает голосовое сразу после прихода. Иначе — только по кнопке.
    auto = models.BooleanField("расшифровка сразу", default=True)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        verbose_name = "настройка расшифровки"
        verbose_name_plural = "настройка расшифровки"

    def __str__(self):
        return "настройка расшифровки"
