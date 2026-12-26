from django.core.management.base import BaseCommand

from apps.backups import service


class Command(BaseCommand):
    help = "Первый запуск после восстановления из копии: рассылки стоят, номера идут с запасом."

    def handle(self, *args, **options):
        held = service.after_restore()
        if held is None:
            self.stdout.write("Базу из копии не восстанавливали.")
            return
        self.stdout.write(f"База из копии {held['copy']}. Рассылки включает человек: {held}")
