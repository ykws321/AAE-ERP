"""Претензии, закрытые до отметки «Клиенту сообщили», считаются отвеченными (D-257).

told_by пусто: экран не пишет, что сообщил человек. Открытые претензии с решением отметки ждут.
"""

from django.db import migrations
from django.db.models import F


def mark(apps, schema_editor):
    Claim = apps.get_model("claims", "Claim")
    rows = Claim.objects.filter(decided_at__isnull=False, told_at__isnull=True)
    done = list(rows.exclude(deal__result="open").values_list("pk", flat=True))
    Claim.objects.filter(pk__in=done).update(told_at=F("decided_at"))


class Migration(migrations.Migration):
    dependencies = [("claims", "0003_told"), ("deals", "0005_claim_steps_of_others")]

    operations = [migrations.RunPython(mark, migrations.RunPython.noop)]
