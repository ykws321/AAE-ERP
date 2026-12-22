from django.apps import AppConfig


class DemandConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.demand"
    verbose_name = "Спрос: лист ожидания и упущенный спрос"

    def ready(self):
        from . import hints  # noqa: F401  обработчики заданий «пары» и «вопросы» (S80)
