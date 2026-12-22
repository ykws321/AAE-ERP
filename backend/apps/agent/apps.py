from django.apps import AppConfig
from django.db.models.signals import post_migrate


def _fill(sender, plan=(), **kwargs):
    """После миграций: настройка агента и скиллы из файлов уже в базе. Чтение экрана их не создаёт:
    просмотр чужого экрана (S96) идёт без права записи."""
    if any(backwards for _, backwards in plan):
        return  # откат: таблиц уже может не быть
    from . import runner, skillset

    runner.get_policy()
    skillset.seed()


class AgentConfig(AppConfig):
    name = "apps.agent"
    label = "agent"
    verbose_name = "Агент общения"

    def ready(self):
        post_migrate.connect(_fill, sender=self)
