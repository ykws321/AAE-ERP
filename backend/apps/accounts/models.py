from django.contrib.auth.base_user import BaseUserManager
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone


class Role(models.TextChoices):
    """12 ролей людей и роль агента. Источник: вкладка «Роли и экраны».

    «Менеджер по закупу» (S65, D-147): закуп ведут РОП и менеджеры по закупу, не бухгалтер."""

    MANAGER = "manager", "Менеджер"
    TEAM_LEAD = "team_lead", "Руководитель группы"
    SALES_HEAD = "sales_head", "РОП"
    DIRECTOR = "director", "Директор"
    MARKETER = "marketer", "Маркетолог"
    TECHNOLOGIST = "technologist", "Технолог"
    ACCOUNTANT = "accountant", "Бухгалтер"
    STOREKEEPER = "storekeeper", "Кладовщик"
    CATALOG_KEEPER = "catalog_keeper", "Ответственный за справочник"
    PURCHASER = "purchaser", "Менеджер по закупу"
    # Касса (T32, D-168): отмечает оплату отгрузок — наличные и Kaspi.
    CASHIER = "cashier", "Кассир"
    PLATFORM_OWNER = "platform_owner", "Владелец платформы"
    AGENT = "agent", "Агент"


def normalize_email(email: str) -> str:
    """Почта хранится строчными буквами. Вход не зависит от регистра."""
    return (email or "").strip().lower()


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create(self, email, password, **extra):
        email = normalize_email(email)
        if not email:
            raise ValueError("email is required")
        user = self.model(email=email, **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra):
        extra.setdefault("is_staff", False)
        extra.setdefault("is_superuser", False)
        return self._create(email, password, **extra)

    def create_superuser(self, email, password=None, **extra):
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        extra.setdefault("role", Role.PLATFORM_OWNER)
        return self._create(email, password, **extra)

    def get_by_natural_key(self, email):
        return self.get(email=normalize_email(email))


class User(AbstractUser):
    """Сотрудник. Входит по почте и паролю. Имеет 1 роль."""

    username = None
    email = models.EmailField("почта", unique=True)
    role = models.CharField("роль", max_length=32, choices=Role.choices, default=Role.MANAGER)
    # Второй фактор (T12): ключ приложения кодов в зашифрованном виде (vault.seal).
    totp_token = models.TextField(blank=True)
    totp_pending = models.TextField(blank=True)  # ключ настройки до первого верного кода
    totp_on = models.DateTimeField(null=True, blank=True)
    totp_step = models.BigIntegerField(default=0)  # шаг последнего кода: код не идёт 2 раза
    # Обучение на экране (T103, D-381): глава → «done», «skipped» или шаг, на котором человек встал.
    guide = models.JSONField(default=dict, blank=True)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []

    objects = UserManager()

    class Meta:
        verbose_name = "сотрудник"
        verbose_name_plural = "сотрудники"
        constraints = [
            models.UniqueConstraint(Lower("email"), name="accounts_user_email_lower_uniq"),
        ]

    def __str__(self):
        return self.email

    def save(self, *args, **kwargs):
        self.email = normalize_email(self.email)
        super().save(*args, **kwargs)


class RoleGrant(models.Model):
    """Право роли вместо умолчания из кода (T37, D-172): раздел или действие включено либо
    выключено. Строки нет — действует умолчание roles.py. Меняют владелец платформы, директор
    и РОП (service.set_grant); каждое изменение идёт в журнал действий."""

    class Kind(models.TextChoices):
        SECTION = "section", "раздел"
        ACTION = "action", "действие"

    role = models.CharField(max_length=32, choices=Role.choices)
    kind = models.CharField(max_length=8, choices=Kind.choices)
    code = models.CharField(max_length=64)
    allowed = models.BooleanField()
    changed_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    changed_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["role", "kind", "code"], name="accounts_rolegrant_uniq"
            ),
        ]

    def __str__(self):
        return f"{self.role} {self.kind} {self.code} {self.allowed}"


class SectionOff(models.Model):
    """Раздел, убранный у 1 человека (S97). Роль задаёт максимум: строка только убирает раздел
    и никогда не добавляет. Меняет владелец платформы (service.set_person_section)."""

    user = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="sections_off")
    code = models.CharField(max_length=64)
    changed_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    changed_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "code"], name="accounts_sectionoff_uniq"),
        ]

    def __str__(self):
        return f"{self.user_id} {self.code}"


class ViewAs(models.Model):
    """Просмотр экрана сотрудника (S96): кто, чей, когда. Сотрудник видит это в профиле."""

    viewer = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    target = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    started_at = models.DateTimeField()
    ended_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "просмотр экрана"
        verbose_name_plural = "просмотры экрана"
        ordering = ["-id"]

    def __str__(self):
        return f"{self.viewer_id}:{self.target_id}"


class LoginSession(models.Model):
    """Вход сотрудника на 1 устройстве (S95, D-195). Номер строки лежит в сессии браузера.

    active_at — последнее действие человека, а не обновление экрана: по нему экран закрывается.
    locked_at — блокировка уже записана в журнал. ended_at — вход закрыт: с этого устройства
    нужен новый вход."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="logins")
    device = models.CharField(max_length=80, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    active_at = models.DateTimeField()
    locked_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    # Идёт просмотр экрана сотрудника (S96). Пусто — человек работает под собой.
    view = models.ForeignKey(
        ViewAs, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        verbose_name = "вход сотрудника"
        verbose_name_plural = "входы сотрудников"
        ordering = ["-id"]

    def __str__(self):
        return f"{self.user_id}:{self.device}"


class OnceKey(models.Model):
    """Ключ записи: повтор после обрыва связи не делает её второй раз (T62, D-334).

    Строка есть — запись сделана: сервер ответил успехом.
    answer — ответ первого нажатия для повтора, не дольше суток (accounts/once.py)."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    key = models.CharField(max_length=36)
    answer = models.TextField(blank=True)
    at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        verbose_name = "ключ записи"
        verbose_name_plural = "ключи записей"
        constraints = [models.UniqueConstraint(fields=["user", "key"], name="once_key_of_user")]

    def __str__(self):
        return f"{self.user_id}:{self.key}"
