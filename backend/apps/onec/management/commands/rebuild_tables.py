from django.core.management.base import BaseCommand

from apps.catalog import service as catalog
from apps.onec import service


class Command(BaseCommand):
    help = "Строит товары и цены из сырого слоя 1С заново. Команда не читает 1С."

    def handle(self, *args, **options):
        stats = service.rebuild_tables(catalog.rebuild)
        if stats is None:
            self.stdout.write("Сырой слой пуст: таблицы не изменены.")
            return
        self.stdout.write(
            f"Товаров: {stats['products']}. Товаров с лишними кодами: {stats['duplicate_groups']}."
        )
