from django.core.management.base import BaseCommand, CommandError

from apps.onec import service
from apps.onec.models import ConnectorToken


class Command(BaseCommand):
    help = "Создаёт ключ коннектора 1С и печатает его 1 раз. Положите ключ в CRM_TOKEN коннектора."

    def add_arguments(self, parser):
        parser.add_argument("name", help="Имя коннектора, например office-pc")

    def handle(self, *args, name, **options):
        if ConnectorToken.objects.filter(name=name).exists():
            raise CommandError("Коннектор с таким именем уже есть.")
        self.stdout.write(service.issue_token(name))
