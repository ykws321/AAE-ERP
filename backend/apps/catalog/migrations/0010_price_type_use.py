from django.db import migrations, models

# Как catalog.service.price_use на день миграции: дальше новый тип узнаёт обмен с 1С.
COST = ("приход", "закуп", "себестоим", "поставщ")
SALE = ("опт", "розн", "прайс", "продаж", "дилер", "клиент")


def mark(apps, schema_editor):
    for row in apps.get_model("catalog", "PriceType").objects.all():
        name = row.name.lower()
        if any(part in name for part in COST):
            row.use = "cost"
        elif any(part in name for part in SALE):
            row.use = "sale"
        row.save(update_fields=["use"])


class Migration(migrations.Migration):
    dependencies = [("catalog", "0009_price_type_with_vat")]

    operations = [
        migrations.AddField(
            model_name="pricetype",
            name="use",
            field=models.CharField(
                blank=True,
                choices=[("", "не задано"), ("sale", "для клиентов"), ("cost", "закупочный")],
                default="",
                max_length=8,
            ),
        ),
        migrations.RunPython(mark, migrations.RunPython.noop),
    ]
