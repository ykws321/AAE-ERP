"""Сделки воронки «Рекламация», созданные до раздела «Претензии», получают пустую претензию.

Раздел «Претензии» ведёт эти сделки дальше: данные менеджер дописывает на этапе «Принята».
"""

from django.db import migrations


def fill(apps, schema_editor):
    Deal = apps.get_model("deals", "Deal")
    Claim = apps.get_model("claims", "Claim")
    for deal in Deal.objects.filter(funnel="complaint", claim__isnull=True):
        Claim.objects.create(deal=deal, created_by_id=deal.created_by_id)


class Migration(migrations.Migration):
    dependencies = [("claims", "0001_initial"), ("deals", "0003_claims_per_client")]

    operations = [migrations.RunPython(fill, migrations.RunPython.noop)]
