from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("deals", "0005_claim_steps_of_others")]

    operations = [
        migrations.AddField(
            model_name="deal",
            name="client_turn",
            field=models.BooleanField(default=False, verbose_name="ход за клиентом"),
        )
    ]
