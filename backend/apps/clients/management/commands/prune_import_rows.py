"""Удаляет строки загрузок клиентов старше 30 дней сразу, не дожидаясь задания (T17)."""

from django.core.management.base import BaseCommand

from apps.clients import service


class Command(BaseCommand):
    help = "Удаляет строки загрузок клиентов старше 30 дней. Загрузки и клиенты остаются."

    def handle(self, *args, **options):
        done = service.prune_import_rows()
        self.stdout.write(f"Загрузок: {done['batches']}. Строк удалено: {done['rows']}.")
