from django.apps import AppConfig
from django.core.signals import got_request_exception


class FaultsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.faults"
    verbose_name = "Сбои CRM"

    def ready(self):
        from .service import on_server_error

        got_request_exception.connect(on_server_error, dispatch_uid="faults")
