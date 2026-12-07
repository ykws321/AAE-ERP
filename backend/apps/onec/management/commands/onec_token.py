from django.core.management.base import BaseCommand, CommandError

from apps.onec import service
from apps.onec.models import ConnectorToken
from config.bases import Base


class Command(BaseCommand):
    help = "Создаёт ключ коннектора 1С и печатает его 1 раз. Положите ключ в CRM_TOKEN коннектора."

    def add_arguments(self, parser):
        parser.add_argument("name", help="Имя коннектора, например office-pc")
        parser.add_argument(
            "--base", choices=Base.values, default=Base.MAIN,
            help="База 1С коннектора: main — официальная, second — вторая (D-169)",
        )  # fmt: skip

    def handle(self, *args, name, base, **options):
        if ConnectorToken.objects.filter(name=name).exists():
            raise CommandError("Коннектор с таким именем уже есть.")
        self.stdout.write(service.issue_token(name, base))
