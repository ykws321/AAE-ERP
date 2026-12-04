# Задача закупа ведёт закуп, не бухгалтерия (S65, D-147): «Заказали у поставщика».

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("orders", "0003_purchase"),
    ]

    operations = [
        migrations.RenameField(
            model_name="line", old_name="purchase_done_at", new_name="purchase_ordered_at"
        ),
        migrations.RenameField(
            model_name="line", old_name="purchase_done_by", new_name="purchase_ordered_by"
        ),
    ]
