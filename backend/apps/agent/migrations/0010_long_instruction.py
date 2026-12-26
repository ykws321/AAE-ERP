from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("agent", "0009_price_type")]

    operations = [
        migrations.AlterField(
            model_name="draft",
            name="instruction",
            field=models.CharField("правка менеджера", max_length=3000, blank=True),
        ),
    ]
