from django.apps import AppConfig
from django.db.models.signals import post_migrate


def _fill(sender, plan=(), **kwargs):
    """После миграций строка сайта уже в базе: чтение экрана её не создаёт (S96)."""
    if any(backwards for _, backwards in plan):
        return  # откат: таблиц уже может не быть
    from . import service

    service.get_site()


class WebsiteConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.website"
    verbose_name = "Сайт"

    def ready(self):
        post_migrate.connect(_fill, sender=self)
