from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("catalog", "0008_product_first_seen")]

    operations = [
        migrations.AddField(
            model_name="pricetype",
            name="with_vat",
            field=models.BooleanField(default=True),
        ),
    ]
