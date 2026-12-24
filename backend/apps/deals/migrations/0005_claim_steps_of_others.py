"""Снимает с менеджеров открытые задачи чужих шагов претензии: проверка, решение, исполнение.

Их делают технолог и склад, РОП и бухгалтерия в разделе «Претензии» (D-257).
"""

from django.db import migrations
from django.utils import timezone


def lift(apps, schema_editor):
    Task = apps.get_model("deals", "Task")
    Task.objects.filter(
        deal__funnel="complaint", kind__in=("check", "decision", "execution"), state="open"
    ).update(state="cancelled", done_at=timezone.now())


class Migration(migrations.Migration):
    dependencies = [("deals", "0004_rhythm_handed")]

    operations = [migrations.RunPython(lift, migrations.RunPython.noop)]
