from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("onec", "0009_reprint"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="writetask",
            name="onec_writetask_one_alive",
        ),
        migrations.AddField(
            model_name="writetask",
            name="doc",
            field=models.CharField(
                choices=[("sale", "накладная"), ("bill", "счёт на оплату")],
                default="sale",
                max_length=4,
            ),
        ),
        migrations.AddConstraint(
            model_name="writetask",
            constraint=models.UniqueConstraint(
                condition=models.Q(("doc", "sale"), ("status__in", ["queued", "taken", "done"])),
                fields=("order_id", "base"),
                name="onec_writetask_one_alive",
            ),
        ),
        migrations.AddConstraint(
            model_name="writetask",
            constraint=models.UniqueConstraint(
                condition=models.Q(("doc", "bill"), ("status__in", ["queued", "taken"])),
                fields=("order_id", "base"),
                name="onec_writetask_one_bill",
            ),
        ),
    ]
