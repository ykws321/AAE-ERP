"""Настройки системы.

Все значения, которые зависят от среды, приходят из переменных среды (файл .env).
"""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def env_list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in env(name, default).split(",") if item.strip()]


def env_bool(name: str, default: bool) -> bool:
    value = env(name)
    if not value:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


# 3 среды: dev — разработка, test — проверка на копии 1С, prod — работа.
APP_ENV = env("APP_ENV", "dev")
if APP_ENV not in {"dev", "test", "prod"}:
    raise ImproperlyConfigured("APP_ENV must be dev, test or prod")

DEBUG = APP_ENV == "dev"

SECRET_KEY = env("SECRET_KEY")
if not SECRET_KEY:
    if APP_ENV != "dev":
        raise ImproperlyConfigured("SECRET_KEY is required when APP_ENV is test or prod")
    SECRET_KEY = "dev-only-key-not-for-test-or-prod"

DB_PASSWORD = env("DB_PASSWORD")
if not DB_PASSWORD:
    if APP_ENV != "dev":
        raise ImproperlyConfigured("DB_PASSWORD is required when APP_ENV is test or prod")
    DB_PASSWORD = "aae"

ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "localhost,127.0.0.1")
# В среде dev веб-приложение работает на другом порту, чем сервер.
# Браузер шлёт заголовок Origin с этим портом, и Django должен ему верить.
# Порт 5173 — npm run dev, порт 4173 — npm run preview.
DEV_ORIGINS = (
    "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173,http://127.0.0.1:4173"
)
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS", DEV_ORIGINS if APP_ENV == "dev" else "")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "apps.accounts",
    "apps.audit",
    "apps.clients",
    "apps.catalog",
    "apps.onec",
    "apps.deals",
    "apps.channels",
    "apps.vault",
    "apps.library",
    "apps.backups",
    "apps.pricelists",
    "apps.printing",
    "apps.orders",
    "apps.campaigns",
    "apps.samples",
    "apps.claims",
    "apps.prospects",
    "apps.demand",
    "apps.plans",
    "apps.telegram",
    "apps.alerts",
    "apps.summary",
    "apps.reports",
    "apps.ledger",
    "apps.payments",
    "apps.agent",
    "apps.jobs",
    "apps.faults",
    "apps.website",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Закрытый и заблокированный вход данных не получает (S95).
    "apps.accounts.sessions.SessionGuard",
    # Большое тело без входа не читается: иначе оно держит место сервера (T62, D-241).
    "config.bodies.BigBodyGuard",
    # Повтор записи после обрыва связи не делает её второй раз (T62, D-334).
    "apps.accounts.once.OnceGuard",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

# В средах test и prod статические файлы отдаёт WhiteNoise.
# В среде dev их отдаёт сервер разработки Django.
if APP_ENV != "dev":
    MIDDLEWARE.insert(1, "whitenoise.middleware.WhiteNoiseMiddleware")

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("DB_NAME", "aae_crm"),
        "USER": env("DB_USER", "aae"),
        "PASSWORD": DB_PASSWORD,
        "HOST": env("DB_HOST", "localhost"),
        "PORT": env("DB_PORT", "5432"),
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Вход
AUTH_USER_MODEL = "accounts.User"

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 10},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Защита входа: число неверных попыток для пары «почта и адрес» и окно в минутах.
# Код первого запуска. В среде prod экран первого запуска закрыт без этого кода.
SETUP_CODE = env("SETUP_CODE")

# Свой шлюз WhatsApp (Evolution API) живёт в соседнем контейнере. Ключи лежат в файле .env.
GATEWAY_URL = env("GATEWAY_URL")
GATEWAY_KEY = env("GATEWAY_KEY")
GATEWAY_HOOK_KEY = env("GATEWAY_HOOK_KEY")
GATEWAY_HOOK_URL = env("GATEWAY_HOOK_URL", "http://backend:8000/api/v1/chat/hook")
# Служба расшифровки голосовых: контейнер transcriber. Пустой адрес или ключ: служба выключена.
TRANSCRIBER_URL = env("TRANSCRIBER_URL")
TRANSCRIBER_KEY = env("TRANSCRIBER_KEY")
# Адрес службы модели ИИ: Claude API, метод Messages. Ключ лежит в хранилище ключей.
AI_URL = env("AI_URL", "https://api.anthropic.com/v1/messages")
# Meta Graph API для Instagram (S71, D-123): сервер сам спрашивает о новых сообщениях.
# Токен страницы и секрет приложения лежат в хранилище ключей.
META_URL = env("META_URL", "https://graph.facebook.com/v24.0")
# Bot API Telegram (S55). Сводка выключена, пока владелец платформы её не включит (D-098).
TELEGRAM_URL = env("TELEGRAM_URL", "https://api.telegram.org")
# Расшифровка голосовых службой ElevenLabs. Ключ лежит в хранилище ключей: elevenlabs_key.
ELEVENLABS_URL = env("ELEVENLABS_URL", "https://api.elevenlabs.io/v1/speech-to-text")
# Вложения сообщений. Папка лежит вне репозитория.
MEDIA_ROOT = BASE_DIR / env("MEDIA_DIR", "media")
# Папка резервных копий: служба backup пишет копии, сервер читает их состояние (D-068).
# Пустое значение: консоль показывает, что копии не настроены.
BACKUP_DIR = env("BACKUP_DIR")
# Имя CRM в домене компании (T59): сервер следит за сроком его сертификата (D-246).
CRM_NAME = env("CRM_NAME")

LOGIN_FAILURE_LIMIT = 5
LOGIN_FAILURE_WINDOW_MINUTES = 15
# Общий лимит на почту со всех адресов (T08): подбор пароля с разных адресов.
# Второй фактор (T12): роли, которым код при входе обязателен. Код живёт 30 секунд.
SECOND_FACTOR_ROLES = tuple(env_list("SECOND_FACTOR_ROLES", "director,platform_owner"))
SECOND_FACTOR_MINUTES = 5  # время на ввод кода после пароля
LOGIN_EMAIL_FAILURE_LIMIT = 20
LOGIN_EMAIL_WINDOW_MINUTES = 60

# Сессия (S95, D-195): 12 часов от последнего действия человека. Cookie без срока: закрыл
# приложение — вход заново. 4 часа без действий — экран блокировки.
SESSION_COOKIE_AGE = 60 * 60 * 12
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
IDLE_LOCK_MINUTES = 4 * 60
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"

# В test и prod система стоит за Caddy с HTTPS.
# COOKIE_SECURE=false нужен только для работы по HTTP в закрытой сети.
COOKIE_SECURE = env_bool("COOKIE_SECURE", APP_ENV != "dev")
SESSION_COOKIE_SECURE = COOKIE_SECURE
CSRF_COOKIE_SECURE = COOKIE_SECURE

# Заголовкам прокси система верит только за Caddy.
TRUST_PROXY_HEADERS = APP_ENV != "dev"
if TRUST_PROXY_HEADERS:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# Caddy переводит HTTP на HTTPS и ставит заголовок HSTS (ops/Caddyfile).
# Поэтому 2 проверки Django про эти настройки отключены.
SILENCED_SYSTEM_CHECKS = ["security.W004", "security.W008"]

# Язык и время
LANGUAGE_CODE = "ru"
TIME_ZONE = "Asia/Almaty"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
            if APP_ENV == "dev"
            else "whitenoise.storage.CompressedManifestStaticFilesStorage"
        )
    },
}
