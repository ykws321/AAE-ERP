from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("accounts", "0009_once_key")]

    operations = [
        migrations.AddField(
            model_name="user",
            name="guide",
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
