from django.db import migrations, models


def keep_approved(apps, schema_editor):
    """Планы, которые директор уже утвердил: их цели — утверждённые."""
    for plan in apps.get_model("plans", "Plan").objects.filter(status="approved"):
        plan.approved_lines = [
            {"owner_id": line.owner_id, "group": line.group, "metric": line.metric,
             "target": str(line.target)}
            for line in plan.lines.all()
        ]  # fmt: skip
        plan.save(update_fields=["approved_lines"])


class Migration(migrations.Migration):

    dependencies = [
        ("plans", "0002_bonus_grids"),
    ]

    operations = [
        migrations.AddField(
            model_name="plan",
            name="approved_lines",
            field=models.JSONField(blank=True, null=True, verbose_name="утверждённые цели"),
        ),
        migrations.RunPython(keep_approved, migrations.RunPython.noop),
    ]
