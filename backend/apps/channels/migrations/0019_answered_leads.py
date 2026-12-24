"""Лиды, которым уже ответили, уходят с этапа «Новый лид» (D-259).

Раньше ответ в чате не менял сделку: CRM держала задачу «Ответить клиенту» просроченной. Срок
нового этапа идёт с сегодняшнего дня: за прошлое никого не торопим. Компания писала первой —
ждём клиента ещё 3 дня (deals.service.CLIENT_DAYS).
"""

from datetime import timedelta

from django.db import migrations
from django.db.models import Q
from django.utils import timezone

DAY = 24 * 60


def move(apps, schema_editor):
    Deal = apps.get_model("deals", "Deal")
    Task = apps.get_model("deals", "Task")
    Setting = apps.get_model("deals", "Setting")
    Message = apps.get_model("channels", "Message")
    own = Setting.objects.filter(key="stage:new_client:qualify").first()
    now = timezone.now()
    due = now + timedelta(minutes=own.value if own is not None and own.value else DAY)
    patience = now + timedelta(days=3)
    for deal in Deal.objects.filter(funnel="new_client", stage="new", result="open"):
        # Рассылка и уведомления CRM — не ответ: автора у них нет.
        ours = Message.objects.filter(
            Q(origin__in=("phone", "agent")) | Q(origin="system", author__isnull=False),
            dialog__client_id=deal.client_id, dialog__is_personal=False, dialog__is_staff=False,
            direction="out", status__in=("sent", "delivered", "read"), sent_at__gt=deal.stage_at,
        ).order_by("sent_at", "id")  # fmt: skip
        reply = ours.filter(opener=False).first()
        said = reply or ours.first()
        if said is None:
            continue
        asked = Message.objects.filter(
            dialog__client_id=deal.client_id, direction="in", sent_at__gt=said.sent_at
        )
        if reply is None and asked.exists():
            continue  # клиент ответил на первое сообщение и ждёт нас
        by = None if said.origin == "agent" else said.author_id or deal.owner_id
        Task.objects.filter(deal=deal, state="open", kind="new").update(
            state="done", done_at=said.sent_at, done_by=by
        )
        if reply is None:
            # Компания написала первой: задача сделана, контакта ещё нет.
            Deal.objects.filter(pk=deal.pk).update(client_turn=True, due_at=patience)
            continue
        Task.objects.create(deal=deal, assignee_id=deal.owner_id, kind="qualify", due_at=due)
        Deal.objects.filter(pk=deal.pk).update(stage="qualify", stage_at=said.sent_at, due_at=due)


class Migration(migrations.Migration):
    dependencies = [("channels", "0018_message_number"), ("deals", "0006_deal_client_turn")]

    operations = [migrations.RunPython(move, migrations.RunPython.noop)]
