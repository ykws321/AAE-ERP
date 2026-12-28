"""API версии 1. Каждый модуль системы добавляет сюда свой роутер."""

from django.conf import settings
from django.db import connection
from django.db.utils import DatabaseError
from ninja import NinjaAPI, Schema, Status
from ninja.errors import AuthenticationError, ValidationError
from ninja.parser import Parser
from ninja.security import django_auth

from apps.accounts.permissions import actions_of, menu_of, totp_required, totp_setup_needed
from apps.alerts.api import router as alerts_router
from config.errors import ApiProblem
from config.text import storable


class CleanParser(Parser):
    """Знаки, которые база не хранит, не доходят до модулей: 1 правило на весь API (T62)."""

    def parse_body(self, request):
        return storable(super().parse_body(request))

    def parse_querydict(self, data, list_fields, request):
        return storable(super().parse_querydict(data, list_fields, request))


api = NinjaAPI(
    title="AlmatyAgroExport CRM API",
    version="0.1.0",
    auth=django_auth,
    parser=CleanParser(),
    docs_url="/docs" if settings.DEBUG else None,
)


# 1 формат ошибки для всего API: {"error": "<код>"}. Веб-приложение читает только код.
@api.exception_handler(ApiProblem)
def on_problem(request, exc):
    return api.create_response(request, {"error": exc.code}, status=exc.status)


@api.exception_handler(AuthenticationError)
def on_unauthorized(request, exc):
    return api.create_response(request, {"error": "unauthorized"}, status=401)


@api.exception_handler(ValidationError)
def on_invalid(request, exc):
    # Длинный текст — частая причина: человек вставил переписку в заметку. Её называем (T62).
    long = any(item.get("type") == "string_too_long" for item in exc.errors)
    return api.create_response(
        request, {"error": "too_long" if long else "bad_request"}, status=422
    )


class HealthOut(Schema):
    status: str


class MeOut(Schema):
    id: int
    email: str
    first_name: str
    last_name: str
    role: str
    menu: list[str]
    actions: list[str]
    second_factor: bool
    second_factor_required: bool
    second_factor_setup: bool
    viewed: bool
    guide: dict[str, str]


@api.get("/health", auth=None, response={200: HealthOut, 503: HealthOut})
def health(request):
    """Проверка: система работает и видит базу данных."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except DatabaseError:
        return Status(503, {"status": "database_unavailable"})
    return Status(200, {"status": "ok"})


@api.get("/me", response=MeOut)
def me(request):
    """Текущий пользователь, его роль и разделы меню."""
    return me_payload(request.user)


def me_payload(user) -> dict:
    return {
        # По нему вкладка узнаёт, что в браузере вошёл другой человек (T62).
        "id": user.pk,
        "email": user.email,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "role": user.role,
        # Права роли с поправками руководителя (T37, D-172).
        "menu": menu_of(user),
        "actions": actions_of(user),
        "second_factor": user.totp_on is not None,
        "second_factor_required": totp_required(user),
        # Роль обязана входить с кодом, а код не настроен: экран настройки до работы.
        "second_factor_setup": totp_setup_needed(user),
        # Экран смотрит руководитель (S96): только чтение, сверху полоса «Вы смотрите экран …».
        "viewed": getattr(user, "viewed", False),
        # Обучение на экране (T103): какие главы человек прошёл и где остановился.
        "guide": user.guide,
    }


# Роутеры модулей. Импорт стоит в конце файла: модули сами импортируют config.api.
from apps.accounts.api import account as account_router  # noqa: E402
from apps.accounts.api import logins as logins_router  # noqa: E402
from apps.accounts.api import rights as rights_router  # noqa: E402
from apps.accounts.api import users as users_router  # noqa: E402
from apps.agent.api import router as agent_router  # noqa: E402
from apps.audit.api import router as audit_router  # noqa: E402
from apps.backups.api import router as backups_router  # noqa: E402
from apps.campaigns.api import router as campaigns_router  # noqa: E402
from apps.catalog.api import router as catalog_router  # noqa: E402
from apps.channels.api import console as voice_router  # noqa: E402
from apps.channels.api import router as chat_router  # noqa: E402
from apps.claims.api import router as claims_router  # noqa: E402
from apps.clients.api import router as clients_router  # noqa: E402
from apps.deals.api import router as deals_router  # noqa: E402
from apps.demand.api import router as demand_router  # noqa: E402
from apps.faults.api import account as faults_account  # noqa: E402
from apps.faults.api import console as faults_console  # noqa: E402
from apps.jobs.api import router as jobs_router  # noqa: E402
from apps.library.api import router as library_router  # noqa: E402
from apps.onec.api import console_router as onec_console_router  # noqa: E402
from apps.onec.api import router as onec_router  # noqa: E402
from apps.onec.api import screen_router as onec_screen_router  # noqa: E402
from apps.orders.api import router as orders_router  # noqa: E402
from apps.payments.api import router as payments_router  # noqa: E402
from apps.plans.api import router as plans_router  # noqa: E402
from apps.pricelists.api import router as prices_router  # noqa: E402
from apps.prospects.api import router as prospects_router  # noqa: E402
from apps.reports.api import router as reports_router  # noqa: E402
from apps.samples.api import router as samples_router  # noqa: E402
from apps.stock.api import router as stock_router  # noqa: E402
from apps.summary.api import router as summary_router  # noqa: E402
from apps.telegram.api import account as telegram_account  # noqa: E402
from apps.telegram.api import console as telegram_console  # noqa: E402
from apps.today.api import router as today_router  # noqa: E402
from apps.vault.api import router as console_router  # noqa: E402
from apps.website.api import router as website_router  # noqa: E402

api.add_router("/account", account_router)
api.add_router("/users", users_router)
api.add_router("/rights", rights_router)
api.add_router("/audit", audit_router)
api.add_router("/stock", stock_router)
api.add_router("/samples", samples_router)
api.add_router("/claims", claims_router)
api.add_router("/plans", plans_router)
api.add_router("/telegram", telegram_console)
api.add_router("/account/telegram", telegram_account)
api.add_router("/account", faults_account)
api.add_router("/summary", summary_router)
api.add_router("/alerts", alerts_router)
api.add_router("/today", today_router)
api.add_router("/reports", reports_router)
api.add_router("/campaigns", campaigns_router)
api.add_router("/clients", clients_router)
api.add_router("/prospects", prospects_router)
api.add_router("/demand", demand_router)
api.add_router("/site", website_router)
api.add_router("/deals", deals_router)
api.add_router("/chat", chat_router)
api.add_router("/console", console_router)
api.add_router("/console", jobs_router)
api.add_router("/console", faults_console)
api.add_router("/console", backups_router)
api.add_router("/console", onec_console_router)
api.add_router("/console", logins_router)
api.add_router("/console", voice_router)
api.add_router("/agent", agent_router)
api.add_router("/products", catalog_router)
api.add_router("/library", library_router)
api.add_router("/prices", prices_router)
api.add_router("/orders", orders_router)
api.add_router("/payments", payments_router)
api.add_router("/onec", onec_router)
api.add_router("/exchange", onec_screen_router)
