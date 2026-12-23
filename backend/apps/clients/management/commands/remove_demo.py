"""Убирает демо-данные показа перед запуском (T70): клиентов «Демо: …», номер demo и всё, что на
них держится, — заказы, сделки, образцы, претензии, оплаты, переписку демо-номера.

Без ключа только считает. С ключом --apply удаляет в 1 транзакции: не удалилось хоть что-то —
не удаляется ничего. Перед --apply нужна свежая копия базы: docs/runbook.md, часть 54."""

from collections import defaultdict

from django.apps import apps
from django.core.management.base import BaseCommand, CommandError
from django.db import models, transaction
from django.db.models import ProtectedError

CLIENTS = "Демо: "
CHANNEL = "demo"
PEOPLE = "@demo.local"
HOLDS = (models.CASCADE, models.PROTECT, models.RESTRICT)


def dependants(roots: dict) -> dict:
    """Все записи, которые без корней не живут: {модель: номера}. Связи берутся из моделей, а не
    из списка: новый раздел CRM попадает сюда сам."""
    found: dict = defaultdict(set)
    queue = [(model, set(pks)) for model, pks in roots.items() if pks]
    for model, pks in queue:
        found[model] |= pks
    while queue:
        model, pks = queue.pop()
        for link in model._meta.get_fields(include_hidden=True):
            if not (link.auto_created and not link.concrete) or link.many_to_many:
                continue
            if link.on_delete not in HOLDS:
                continue
            child = link.related_model
            rows = child._base_manager.filter(**{f"{link.field.name}__in": pks})
            fresh = set(rows.values_list("pk", flat=True)) - found[child]
            if fresh:
                found[child] |= fresh
                queue.append((child, fresh))
    return {model: pks for model, pks in found.items() if pks}


def remove(found: dict) -> None:
    """Сначала записи, на которых ничего не держится. Порядок находит сам цикл."""
    left = dict(found)
    while left:
        before = len(left)
        for model in list(left):
            try:
                with transaction.atomic():
                    model._base_manager.filter(pk__in=left[model]).delete()
            except ProtectedError:
                continue
            del left[model]
        if len(left) == before:
            names = ", ".join(str(model._meta.verbose_name_plural) for model in left)
            raise CommandError(f"Не удаляется: {names}. Ничего не изменено.")


class Command(BaseCommand):
    help = "Считает и убирает демо-данные показа. Реальные клиенты и переписка остаются."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="удалить, а не только посчитать")

    @transaction.atomic
    def handle(self, *args, **options):
        client, channel = apps.get_model("clients.Client"), apps.get_model("channels.Channel")
        user, plan = apps.get_model("accounts.User"), apps.get_model("plans.Plan")
        goal = apps.get_model("plans.Line")
        people = user.objects.filter(email__endswith=PEOPLE)
        roots = {
            client: client.objects.filter(name__startswith=CLIENTS),
            channel: channel.objects.filter(code=CHANNEL),
            goal: goal.objects.filter(owner__in=people),
        }
        roots = {model: set(rows.values_list("pk", flat=True)) for model, rows in roots.items()}
        found = dependants(roots)
        for model, own in ((client, roots[client]), (user, set())):
            if found.get(model, set()) - own:
                raise CommandError(
                    f"С демо связаны настоящие записи: {model._meta.verbose_name_plural}."
                )
        for model, pks in sorted(found.items(), key=lambda item: -len(item[1])):
            total = model._base_manager.count()
            self.stdout.write(f"{model._meta.verbose_name_plural}: {len(pks)} из {total}")
        active = people.filter(is_active=True).count()
        self.stdout.write(f"Демо-сотрудников отключить: {active}")
        if not options["apply"]:
            self.stdout.write("Ничего не изменено. Удалить: --apply, сначала копия базы.")
            return
        months = set(goal.objects.filter(pk__in=roots[goal]).values_list("plan_id", flat=True))
        remove(found)
        plan.objects.filter(pk__in=months, lines__isnull=True).delete()
        people.update(is_active=False)
        self.stdout.write(f"Готово. Клиентов осталось: {client.objects.count()}.")
