from datetime import time

from django.conf import settings
from django.db import models

from apps.channels.models import Channel, Dialog, Message
from apps.clients.models import Client


class Policy(models.Model):
    """Настройка агента общения. В таблице 1 строка: её меняет владелец платформы в консоли."""

    drafts_on = models.BooleanField("черновики включены", default=False)
    # Как агент называет себя, решает компания (limits.md, пункт 4).
    intro = models.CharField("представление", max_length=200, blank=True)
    model = models.CharField("модель ИИ", max_length=60, default="claude-sonnet-5-5")
    # Уровень усилия модели (S72). Для чата документация Claude советует medium или low.
    # Пусто — уровень модели по умолчанию.
    effort = models.CharField("уровень усилия", max_length=10, default="medium", blank=True)
    daily_limit = models.PositiveIntegerField("запросов к модели в день", default=200)
    # Кнопка «Стоп»: все запуски агента стоят, пока владелец платформы не снимет остановку.
    stopped_at = models.DateTimeField(null=True, blank=True)
    stopped_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # Рабочее время компании: агент ждёт ответ менеджера и пишет сроки передачи.
    work_from = models.TimeField(default=time(9, 0))
    work_to = models.TimeField(default=time(18, 0))
    work_days = models.CharField(max_length=7, default="12345")
    # Первый ответ в рабочее время: агент ждёт менеджера столько минут.
    wait_minutes = models.PositiveSmallIntegerField(default=3)
    # Текст клиенту при передаче диалога человеку в режиме «сам». Его задаёт компания.
    handoff_text = models.CharField(
        max_length=300,
        default=("Спасибо! Передаю ваш вопрос менеджеру. Он ответит вам в рабочее время."),
    )
    # Агент называет цену из каталога. Совет проекта: после 4 недель черновиков без ошибок.
    prices_on = models.BooleanField("агент называет цены", default=False)
    # Тип цен для клиента без своих условий. Пусто — цену такому клиенту назовёт менеджер (D-347).
    price_type_id = models.PositiveIntegerField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        verbose_name = "настройка агента"
        verbose_name_plural = "настройка агента"

    def __str__(self):
        return "настройка агента"


class Draft(models.Model):
    """Черновик ответа агента на сообщение клиента. Клиенту его отправляет только человек."""

    class Status(models.TextChoices):
        READY = "ready", "готов"
        HANDOFF = "handoff", "агент передал диалог человеку"
        USED = "used", "сотрудник ответил"
        DROPPED = "dropped", "убран"

    dialog = models.ForeignKey(Dialog, on_delete=models.CASCADE, related_name="drafts")
    # Сообщение клиента, на которое отвечает черновик. Система стёрла сообщение — стёрт и черновик.
    message = models.ForeignKey(Message, on_delete=models.CASCADE, related_name="drafts")
    status = models.CharField(max_length=10, choices=Status.choices)
    reason = models.CharField("причина передачи", max_length=20, blank=True)
    text = models.TextField(blank=True)
    note = models.CharField("сводка для менеджера", max_length=500, blank=True)
    # Правку говорят голосом до 3 минут: это до 2 700 знаков (D-355).
    instruction = models.CharField("правка менеджера", max_length=3000, blank=True)
    # Ответ, который сотрудник отправил на самом деле. Нужен для обучения агента.
    final_text = models.TextField(blank=True)
    # Файлы базы, которые агент предлагает приложить: [{"id": 12, "title": "Прайс"}] (S30).
    files = models.JSONField(default=list, blank=True)
    edited = models.BooleanField(default=False)
    asked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    model = models.CharField(max_length=60, blank=True)
    tokens_in = models.PositiveIntegerField(default=0)
    tokens_out = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "черновик агента"
        verbose_name_plural = "черновики агента"
        ordering = ["-id"]

    def __str__(self):
        return f"{self.dialog_id}:{self.status}"


class Skill(models.Model):
    """Скилл агента в базе (S73). Текст живёт в версиях; агент берёт рабочую версию.

    Скиллы из папки skills система заносит в базу версией 1 при первом чтении. Свой скилл
    создаёт владелец платформы или РОП. Новая версия работает только после пробы на 20 диалогах.
    """

    class Part(models.TextChoices):
        CROSS = "cross", "сквозной"
        TASK = "task", "задачи"
        OWN = "own", "свой"

    code = models.CharField(max_length=40, unique=True)
    title = models.CharField(max_length=120)
    part = models.CharField(max_length=10, choices=Part.choices)
    active = models.ForeignKey(
        "SkillVersion", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "скилл агента"
        verbose_name_plural = "скиллы агента"
        ordering = ["id"]

    def __str__(self):
        return self.code


class SkillVersion(models.Model):
    """Текст скилла. Правка не меняет старую версию: она даёт новую с номером на 1 больше."""

    skill = models.ForeignKey(Skill, on_delete=models.CASCADE, related_name="versions")
    number = models.PositiveSmallIntegerField()
    text = models.TextField()
    note = models.CharField("что изменено", max_length=300, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    # Когда версия стала рабочей впервые. Такую версию можно вернуть без новой пробы.
    activated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "версия скилла"
        verbose_name_plural = "версии скиллов"
        ordering = ["skill_id", "-number"]
        constraints = [
            models.UniqueConstraint(fields=["skill", "number"], name="skill_version_number")
        ]

    def __str__(self):
        return f"{self.skill_id}:v{self.number}"


class Launch(models.Model):
    """Карточка запуска: скилл задач, функция агента и условия, с которыми он работает."""

    class Function(models.TextChoices):
        LEARN = "learn", "обучение"
        DRAFT = "draft", "черновики"
        AUTO = "auto", "сам"

    class Circle(models.TextChoices):
        NEW_LEADS = "new_leads", "новые лиды"
        LEADS = "leads", "лиды"
        CLIENTS = "clients", "клиенты"
        ALL = "all", "все"

    class State(models.TextChoices):
        # Запуск владельца платформы работает сразу после сохранения (решение D-060).
        ON = "on", "работает"
        PAUSED = "paused", "на паузе"
        OFF = "off", "выключен"

    class Hours(models.TextChoices):
        ALWAYS = "always", "круглые сутки"
        WORK = "work", "рабочее время"
        OFF_HOURS = "off_hours", "нерабочее время"

    # Имя агента для экрана (S73). Пусто — экран пишет скилл и функцию.
    name = models.CharField(max_length=80, blank=True)
    skill = models.CharField(max_length=20)
    # Свои скиллы агента (S73): их рабочие версии идут в каждый ответ запуска.
    skills = models.ManyToManyField(Skill, blank=True, related_name="launches")
    # Проба версии скилла (S73): запуск «обучение» на 20 диалогов с этой версией вместо рабочей.
    probe = models.ForeignKey(
        SkillVersion, null=True, blank=True, on_delete=models.CASCADE, related_name="probes"
    )
    function = models.CharField(max_length=10, choices=Function.choices)
    circle = models.CharField(max_length=10, choices=Circle.choices, default=Circle.ALL)
    # Пустой список: все номера.
    channels = models.ManyToManyField(Channel, blank=True, related_name="+")
    hours = models.CharField(max_length=10, choices=Hours.choices, default=Hours.ALWAYS)
    # Сообщений агента в 1 диалоге до передачи менеджеру. Пусто — без предела.
    max_messages = models.PositiveSmallIntegerField(null=True, blank=True)
    # Диалогов, после которых запуск встаёт на паузу и ждёт разбора. Пусто — без паузы.
    volume = models.PositiveIntegerField(null=True, blank=True)
    daily_dialogs = models.PositiveIntegerField(default=30)
    # Как агент называет себя в этом запуске. Пусто — поле «Представление» настройки агента.
    intro = models.CharField(max_length=200, blank=True)
    # Модель и уровень усилия запуска (S72). Пусто — как в настройке агента.
    model = models.CharField(max_length=60, blank=True)
    effort = models.CharField(max_length=10, blank=True)
    stop_on_complaint = models.BooleanField(default=True)
    state = models.CharField(max_length=10, choices=State.choices, default=State.ON)
    reason = models.CharField("причина паузы", max_length=30, blank=True)
    # Когда запуск встал на паузу и диалог, из-за которого: жалоба, критичная ошибка (T62).
    paused_at = models.DateTimeField(null=True, blank=True)
    pause_dialog = models.ForeignKey(
        Dialog, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    started_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "карточка запуска"
        verbose_name_plural = "карточки запуска"
        ordering = ["id"]

    def __str__(self):
        return f"{self.skill}:{self.function}:{self.circle}"


class Run(models.Model):
    """1 ответ агента по запуску: в стол, черновиком или клиенту. Журнал агента и обучение."""

    class Status(models.TextChoices):
        SHADOW = "shadow", "ответ в стол"
        DRAFT = "draft", "черновик менеджеру"
        SENT = "sent", "агент ответил клиенту"
        HANDOFF = "handoff", "передал человеку"
        BLOCKED = "blocked", "контролёр остановил"
        FAILED = "failed", "ошибка модели"

    class Review(models.TextChoices):
        MATCH = "match", "совпадает по смыслу"
        DIFFERS = "differs", "отличается"
        CRITICAL = "critical", "критичная ошибка"

    launch = models.ForeignKey(Launch, null=True, on_delete=models.SET_NULL, related_name="runs")
    skill = models.CharField(max_length=20)
    # Версия скилла, которую пробовал ответ (S73). Пусто — рабочие версии.
    probe = models.ForeignKey(
        SkillVersion, null=True, blank=True, on_delete=models.SET_NULL, related_name="runs"
    )
    function = models.CharField(max_length=10)
    dialog = models.ForeignKey(Dialog, on_delete=models.CASCADE, related_name="agent_runs")
    # Сообщение клиента, на которое отвечал агент.
    message = models.ForeignKey(Message, on_delete=models.CASCADE, related_name="agent_runs")
    status = models.CharField(max_length=10, choices=Status.choices)
    reason = models.CharField(max_length=30, blank=True)
    text = models.TextField(blank=True)
    note = models.CharField("сводка для менеджера", max_length=500, blank=True)
    draft = models.ForeignKey(
        "Draft", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    sent = models.ForeignKey(
        Message, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # Ответ человека на то же сообщение клиента: с ним система сравнивает ответ в стол.
    human_text = models.TextField(blank=True)
    # Файлы базы, которые агент приложил или предложил: [{"id": 12, "title": "Прайс"}] (S30).
    files = models.JSONField(default=list, blank=True)
    review = models.CharField(max_length=10, choices=Review.choices, blank=True)
    review_note = models.CharField(max_length=300, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    model = models.CharField(max_length=60, blank=True)
    tokens_in = models.PositiveIntegerField(default=0)
    tokens_out = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "ответ агента"
        verbose_name_plural = "ответы агента"
        ordering = ["-id"]

    def __str__(self):
        return f"{self.skill}:{self.status}"


class Lesson(models.Model):
    """Урок агента: 1 правило для скилла. Агент учитывает урок в следующих ответах (D-063).

    Урок из разбора: модель делает его из комментария РОП. Урок из истории: модель делает его
    из ответов менеджеров. Урок ниже правил компании: правило скилла и контролёр работают при
    любом уроке. Урок о деньгах, документах и «я человек» и урок из истории ждут владельца
    платформы. Владелец платформы правит, выключает и включает уроки.
    """

    class Source(models.TextChoices):
        REVIEW = "review", "разбор РОП"
        HISTORY = "history", "история чатов"

    class State(models.TextChoices):
        WAIT = "wait", "модель готовит урок"
        HELD = "held", "ждёт владельца платформы"
        ON = "on", "работает"
        OFF = "off", "выключен"
        EMPTY = "empty", "в комментарии нет урока"

    class Topic(models.TextChoices):
        MONEY = "money", "деньги"
        DOCUMENTS = "documents", "документы"
        IDENTITY = "identity", "агент — человек"
        HISTORY = "history", "урок из истории"

    source = models.CharField(max_length=10, choices=Source.choices, default=Source.REVIEW)
    run = models.OneToOneField(
        Run, null=True, blank=True, on_delete=models.SET_NULL, related_name="lesson"
    )
    # Пусто: урок для всех скиллов.
    skill = models.CharField(max_length=20, blank=True)
    # Слова клиента и ответ агента в момент разбора. Телефон и почта скрыты.
    situation = models.TextField(blank=True)
    answer = models.TextField(blank=True)
    review = models.CharField(max_length=10, choices=Run.Review.choices, blank=True)
    comment = models.CharField("комментарий РОП", max_length=300, blank=True)
    text = models.CharField("урок", max_length=300, blank=True)
    state = models.CharField(max_length=10, choices=State.choices, default=State.WAIT)
    # Почему урок ждёт владельца: тема урока.
    topic = models.CharField(max_length=10, choices=Topic.choices, blank=True)
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # Владелец платформы правил текст урока: модель его больше не трогает.
    edited = models.BooleanField(default=False)
    switched_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    switched_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "урок агента"
        verbose_name_plural = "уроки агента"
        ordering = ["-id"]
        indexes = [models.Index(fields=["state", "skill"], name="agent_lesson_state")]

    def __str__(self):
        return f"{self.skill or 'все'}: {self.text[:40]}"


class Example(models.Model):
    """Пример ответа менеджера: слова клиента и ответ человека компании в 1 диалоге.

    Пример берётся из переписки номера: из истории чатов и из новых сообщений. Ответ агента
    примером не бывает. Личный диалог агент не изучает. Телефон и почта в тексте скрыты.
    """

    class Source(models.TextChoices):
        CHAT = "chat", "ответ человека"
        DRAFT = "draft", "правленый черновик"

    source = models.CharField(max_length=10, choices=Source.choices, default=Source.CHAT)
    dialog = models.ForeignKey(Dialog, on_delete=models.CASCADE, related_name="+")
    channel = models.ForeignKey(Channel, on_delete=models.CASCADE, related_name="+")
    # Последнее сообщение клиента перед ответом и первое сообщение ответа.
    message = models.ForeignKey(Message, on_delete=models.CASCADE, related_name="+")
    reply = models.OneToOneField(Message, on_delete=models.CASCADE, related_name="+")
    situation = models.TextField()
    answer = models.TextField(blank=True)
    # Черновик агента, который менеджер исправил перед отправкой.
    agent_text = models.TextField(blank=True)
    # Файлы ответа: вид и имя файла.
    files = models.JSONField(default=list, blank=True)
    # Клиент написал после ответа: разговор пошёл дальше.
    worked = models.BooleanField(default=False)
    # Основы слов клиента через пробел: по ним система ищет похожий случай.
    words = models.TextField(blank=True)
    sent_at = models.DateTimeField(db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "пример ответа"
        verbose_name_plural = "примеры ответов"
        ordering = ["-sent_at", "-id"]

    def __str__(self):
        return f"{self.source}:{self.reply_id}"


class Study(models.Model):
    """Изучение переписки 1 номера: агент проходит все диалоги и берёт примеры ответов."""

    class State(models.TextChoices):
        RUN = "run", "агент изучает чаты"
        DONE = "done", "чаты изучены"

    class Digest(models.TextChoices):
        NONE = "", "нет"
        WAIT = "wait", "модель делает выводы"
        DONE = "done", "выводы готовы"
        NO_KEY = "no_key", "ключ модели ИИ не задан"
        FAILED = "failed", "модель не ответила"

    channel = models.OneToOneField(Channel, on_delete=models.CASCADE, related_name="+")
    state = models.CharField(max_length=10, choices=State.choices, default=State.RUN)
    total = models.PositiveIntegerField(default=0)
    done = models.PositiveIntegerField(default=0)
    examples = models.PositiveIntegerField(default=0)
    # Последний изученный диалог: изучение идёт частями по номеру диалога.
    cursor = models.PositiveBigIntegerField(default=0)
    # Последнее сообщение номера, которое агент уже видел. Новые сообщения агент изучает сам.
    seen = models.PositiveBigIntegerField(default=0)
    digest = models.CharField(max_length=10, choices=Digest.choices, blank=True)
    summary = models.TextField("выводы по истории", blank=True)
    started_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "изучение переписки"
        verbose_name_plural = "изучение переписки"

    def __str__(self):
        return f"{self.channel_id}:{self.state}"


class LearnCall(models.Model):
    """Запрос к модели ИИ для обучения: урок из комментария или выводы по истории."""

    kind = models.CharField(max_length=10)
    model = models.CharField(max_length=60)
    tokens_in = models.PositiveIntegerField(default=0)
    tokens_out = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "запрос обучения"
        verbose_name_plural = "запросы обучения"

    def __str__(self):
        return f"{self.kind}:{self.tokens_out}"


class Profile(models.Model):
    """ИИ-профиль клиента: факты из переписки с источником (D-064).

    Модель собирает факты, менеджер их подтверждает, правит и убирает. Подтверждённый и
    убранный факт модель не трогает.
    """

    class State(models.TextChoices):
        WAIT = "wait", "ИИ собирает профиль"
        READY = "ready", "профиль готов"
        NO_DATA = "no_data", "нет переписки"
        NO_KEY = "no_key", "ключ модели ИИ не задан"
        FAILED = "failed", "модель не ответила"

    client = models.OneToOneField(Client, on_delete=models.CASCADE, related_name="+")
    state = models.CharField(max_length=10, choices=State.choices, default=State.WAIT)
    # Есть новые сообщения: профиль надо собрать заново.
    stale = models.BooleanField(default=True, db_index=True)
    # Последнее сообщение клиента, которое видела модель, и число сообщений в сборке.
    seen = models.PositiveBigIntegerField(default=0)
    messages = models.PositiveIntegerField(default=0)
    built_at = models.DateTimeField(null=True, blank=True)
    asked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "профиль клиента"
        verbose_name_plural = "профили клиентов"

    def __str__(self):
        return f"{self.client_id}:{self.state}"


class Fact(models.Model):
    """1 факт профиля: поле, значение и сообщения-источники."""

    class Field(models.TextChoices):
        NEEDS = "needs", "что берёт"
        VOLUME = "volume", "объём и частота"
        STYLE = "style", "стиль общения"
        FORMAT = "format", "как отправлять"
        DOCUMENTS = "documents", "документы"
        HOURS = "hours", "когда отвечает"
        CONTACTS = "contacts", "с кем говорить"
        DELIVERY = "delivery", "доставка"
        LANGUAGE = "language", "язык"

    class State(models.TextChoices):
        NEW = "new", "предложил ИИ"
        CONFIRMED = "confirmed", "подтвердил менеджер"
        REMOVED = "removed", "убран"

    profile = models.ForeignKey(Profile, on_delete=models.CASCADE, related_name="facts")
    field = models.CharField(max_length=10, choices=Field.choices)
    value = models.CharField(max_length=300)
    state = models.CharField(max_length=10, choices=State.choices, default=State.NEW)
    # Источники: номер сообщения, время и номер компании. Пусто — факт написал менеджер.
    sources = models.JSONField(default=list, blank=True)
    by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    changed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "факт профиля"
        verbose_name_plural = "факты профиля"
        ordering = ["id"]

    def __str__(self):
        return f"{self.field}: {self.value[:40]}"
