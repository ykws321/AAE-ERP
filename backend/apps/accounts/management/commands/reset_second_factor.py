"""Сброс второго фактора с сервера: владелец платформы потерял телефон или сменили SECRET_KEY.

Запуск: uv run python manage.py reset_second_factor почта@компании.kz
Сотрудник войдёт по паролю и настроит код заново. Журнал пишет «Второй фактор сброшен».
"""

from django.core.management.base import BaseCommand, CommandError

from apps.accounts import service, sessions
from apps.accounts.models import User, normalize_email
from apps.audit.service import record


class Command(BaseCommand):
    help = "Сбросить второй фактор сотрудника: он настроит код заново при входе."

    def add_arguments(self, parser):
        parser.add_argument("email")

    def handle(self, *args, email, **options):
        user = User.objects.filter(email__iexact=normalize_email(email)).first()
        if user is None:
            raise CommandError("Сотрудника с этой почтой нет.")
        service.drop_totp(user)
        sessions.end(user)  # на потерянном телефоне CRM могла остаться открытой (S95)
        record("access.totp_reset", obj=user, data={"by": "server", "email": user.email})
        self.stdout.write(f"Второй фактор сброшен: {user.email}")
