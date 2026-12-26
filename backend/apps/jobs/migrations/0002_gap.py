from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("jobs", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="Gap",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("since", models.DateTimeField(verbose_name="последняя отметка до простоя")),
                (
                    "until",
                    models.DateTimeField(db_index=True, verbose_name="первая отметка после"),
                ),
            ],
            options={
                "verbose_name": "простой CRM",
                "verbose_name_plural": "простои CRM",
                "ordering": ["-until", "-id"],
            },
        ),
    ]
