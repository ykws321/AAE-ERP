from importlib import import_module

from django.apps import AppConfig, apps


class JobsConfig(AppConfig):
    name = "apps.jobs"
    label = "jobs"
    verbose_name = "Фоновые задания"

    def ready(self):
        """Загружает service.py каждого модуля: там декоратор handler объявляет обработчики.

        Служба worker не читает маршруты API. Без этой загрузки она не знает обработчики.
        """
        for config in apps.get_app_configs():
            if not config.name.startswith("apps."):
                continue
            name = f"{config.name}.service"
            try:
                import_module(name)
            except ModuleNotFoundError as problem:
                if problem.name != name:  # файла service.py нет: это не ошибка
                    raise
