from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("onec", "0008_act_seen"),
    ]

    operations = [
        migrations.AddField(
            model_name="writetask",
            name="old_files",
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddField(
            model_name="writetask",
            name="reprint_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
