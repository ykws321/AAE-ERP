"""Уведомление на устройство: клиент написал, а CRM закрыта (T67, D-314).

Человек включает его сам, на каждом устройстве отдельно. Уведомление говорит «Новое сообщение» —
без имени и текста клиента.
"""

import logging
from datetime import datetime, timedelta

from django.utils import timezone

from apps.accounts import service as accounts
from apps.accounts.permissions import has_action
from apps.audit.service import record
from apps.jobs import service as jobs
from config.errors import ApiProblem

from . import webpush
from .models import Device

log = logging.getLogger(__name__)

CLIENT = "alerts.client"
HOURS = (8, 20)  # ночью телефон сотрудника молчит: о ночных сообщениях скажет «Мой день»
# Диалог открыт — сообщение прочитают за эти секунды, и звать никого не надо.
PAUSE = timedelta(seconds=20)
# 5 клиентов написали разом — телефон звонит 1 раз: уведомление всё равно без имени.
QUIET = timedelta(minutes=1)
# Человек работает в CRM — число в меню он видит сам. Ушёл, не прочитав, — телефон позовёт.
WORKING = timedelta(minutes=2)
GIVE_UP = timedelta(minutes=10)
FORGOTTEN = timedelta(days=7)  # с устройства неделю не заходили: оно в столе или уже чужое
MAX_DEVICES = 10


def _can(user) -> bool:
    return user.is_active and has_action(user, "chat.work")  # без раздела «Сообщения» — нет


def turn_on(user, login, endpoint: str, *, request=None) -> None:
    """Устройство ждёт уведомлений. Повтор обновляет вход: браузер шлёт адрес при каждом открытии
    CRM. Устройство перешло к другому сотруднику — адрес переходит к нему."""
    if len(endpoint) > 1000 or not webpush.is_ours(endpoint):
        raise ApiProblem(422, "bad_push_address")
    known = Device.objects.filter(endpoint=endpoint, user=user).exists()
    Device.objects.update_or_create(endpoint=endpoint, defaults={"user": user, "login": login})
    extra = Device.objects.filter(user=user).order_by("-login_id", "-pk")[MAX_DEVICES:]
    Device.objects.filter(pk__in=[row.pk for row in extra]).delete()
    if not known:
        record("alerts.on", actor=user, request=request, data={"device": login.device})


def turn_off(user, login, endpoint: str, *, request=None) -> None:
    gone, _ = Device.objects.filter(user=user, endpoint=endpoint).delete()
    if gone:
        record("alerts.off", actor=user, request=request, data={"device": login.device})


def check(user, endpoint: str) -> None:
    """«Проверить»: уведомление приходит на это устройство сразу."""
    device = Device.objects.filter(user=user, endpoint=endpoint).first()
    if device is None:
        raise ApiProblem(404, "not_found")
    if not _push(device):
        raise ApiProblem(502, "push_down")


def _push(device: Device) -> bool:
    try:
        webpush.send(device.endpoint)
    except webpush.PushError as problem:
        if problem.gone:
            device.delete()
        else:
            log.warning("Уведомление не ушло: служба браузера не ответила")
        return False
    Device.objects.filter(pk=device.pk).update(sent_at=timezone.now())
    return True


def client_wrote(dialog_id: int) -> None:
    """Клиент написал. Повтор сообщения в том же диалоге второго задания не ставит."""
    if not Device.objects.exists():
        return
    now = timezone.now()
    data = {"dialog": dialog_id, "till": (now + GIVE_UP).isoformat()}
    jobs.enqueue(CLIENT, data, key=f"alert:{dialog_id}", run_at=now + PAUSE)


@jobs.handler(CLIENT, attempts=1)
def _tell(data: dict) -> None:
    """Зовёт тех, кому отвечать. Опоздавшее уведомление бесполезно: повтора нет."""
    from apps.channels import service as channels  # переписка зовёт уведомления: импорт при вызове

    now = timezone.now()
    if not HOURS[0] <= timezone.localtime(now).hour < HOURS[1]:
        return
    rows = Device.objects.filter(
        user__in=channels.listeners(data["dialog"]),
        login__ended_at=None,
        login__active_at__gt=now - FORGOTTEN,
    )
    devices = [row for row in rows.select_related("user") if _can(row.user)]
    here = accounts.working({row.user_id for row in devices}, since=now - WORKING)
    away = [row for row in devices if row.user_id not in here]
    if devices and not away and now + WORKING < datetime.fromisoformat(data["till"]):
        raise jobs.Later(now + WORKING)
    for device in away:
        if device.sent_at is None or now - device.sent_at >= QUIET:
            _push(device)
