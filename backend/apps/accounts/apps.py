from django.apps import AppConfig


class AccountsConfig(AppConfig):
    name = "apps.accounts"
    label = "accounts"
    verbose_name = "Сотрудники и роли"

    def ready(self):
        from . import sessions  # noqa: F401  сигнал входа пишет LoginSession (S95)
