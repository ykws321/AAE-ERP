"""Утренняя сводка (S56, D-100): числа за вчера в 8:00, у каждого получателя свой набор чисел.

WhatsApp: до 5 сотрудников с учётной записью CRM. Номер получателя вводит владелец платформы.
Сводка уходит с номера компании через обычную очередь номера: темп номера, «стоп» и пауза
номера действуют. Переключатель компании выключен: пока он выключен, сводки нет.
Telegram (S55, D-098) берёт текст сводки отсюда."""

from datetime import time, timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.accounts import service as accounts
from apps.audit.service import named, record
from apps.channels import service as channels
from apps.clients import service as clients
from apps.jobs import service as jobs
from apps.printing import service as printing
from apps.reports import service as reports
from config.errors import ApiProblem

from .models import METRICS, Recipient, Switch

# Чем журнал действий называет записи модуля (D-238).
named(
    Recipient,
    "user__first_name",
    "user__last_name",
    instead=("user__email",),
    sep=" ",
    seen="console",
)

MORNING = time(8, 0)
MAX_RECIPIENTS = 5
SEND = "summary.whatsapp"
WEEKDAYS = ("понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье")


def _money(value) -> str:
    return printing.money(value, "KZT")


def _share(value) -> str:
    """45.30 → «45,3», 50.0 → «50»."""
    return f"{value:.1f}".removesuffix(".0").replace(".", ",")


def _plan_line(numbers: dict) -> str:
    if numbers["plan_sum"] is None:
        return "План месяца: не задан"
    head = "План месяца" if numbers["plan_status"] == "approved" else "План месяца (не утверждён)"
    return (f"{head}: {_share(numbers['plan_completion'])}\u00a0% — "
            f"{_money(numbers['plan_fact'])} из {_money(numbers['plan_sum'])}")  # fmt: skip


# Строки сообщения по ключам каталога. Это не текст экрана: сообщение уходит в мессенджер.
LINES = {
    "shipped": lambda n: f"Отгружено: {_money(n['shipped_sum'])}, заказов: {n['shipped_orders']}",
    "paid": lambda n: f"Оплачено: {_money(n['paid_sum'])}, заказов: {n['paid_orders']}",
    "leads": lambda n: f"Новые лиды: {n['leads']}",
    "new_clients": lambda n: f"Новые клиенты: {n['new_clients']}",
    "dialogs": lambda n: f"Новые обращения: {n['dialogs']}",
    "overdue": lambda n: f"Просрочено долга на утро: {_money(n['overdue'])}",
    "plan": _plan_line,
}


def clean_metrics(value) -> list[str]:
    """Набор чисел получателя: ключи каталога в порядке каталога. Пусто или чужой ключ — ошибка."""
    if not isinstance(value, list) or not all(isinstance(key, str) for key in value):
        raise ApiProblem(422, "bad_metrics")
    keys = set(value)
    if not keys or not keys <= set(METRICS):
        raise ApiProblem(422, "bad_metrics")
    return [key for key in METRICS if key in keys]


FOOT = "Подробно — «Отчёты» в CRM."


def _head(day) -> str:
    return f"Сводка за {day:%d.%m.%Y}, {WEEKDAYS[day.weekday()]}"


def text(day, metrics, numbers: dict | None = None) -> str:
    """Текст сводки за день: строки выбранных чисел в порядке каталога."""
    numbers = reports.morning(day) if numbers is None else numbers
    rows = [LINES[key](numbers) for key in METRICS if key in metrics]
    return "\n".join([_head(day), *rows, FOOT])


def _sample() -> dict:
    """Сводка за вчера по частям: владелец видит, что придёт людям, до включения (T62)."""
    day = timezone.localdate() - timedelta(days=1)
    numbers = reports.morning(day)
    return {
        "head": _head(day),
        "foot": FOOT,
        "lines": {key: LINES[key](numbers) for key in METRICS},
    }


def _switch() -> Switch:
    return Switch.objects.order_by("id").first() or Switch()


def _locked_switch() -> Switch:
    """Строка переключателя под замком: 2 запроса не добавят 6-го получателя."""
    Switch.objects.get_or_create(pk=1)
    return Switch.objects.select_for_update().get(pk=1)


def _row(row: Recipient, states: dict) -> dict:
    return {
        "id": row.pk,
        "user_id": row.user_id,
        "name": row.user.get_full_name() or row.user.email,
        "active": row.user.is_active,
        "phone": row.phone,
        "metrics": row.metrics,
        "sent_on": row.sent_on,
        "status": states.get(row.message_id, "") if row.message_id else "",
        "error": row.error,
    }


def state() -> dict:
    """Состояние для консоли: переключатель, номер компании, получатели и их наборы чисел."""
    switch = _switch()
    rows = list(Recipient.objects.select_related("user"))
    states = channels.message_states([row.message_id for row in rows])
    return {
        "on": switch.on,
        "channel_id": switch.channel_id,
        "channels": channels.staff_channels(),
        "people": accounts.staff(),
        "metrics": list(METRICS),
        "max": MAX_RECIPIENTS,
        "recipients": [_row(row, states) for row in rows],
        "sample": _sample(),
    }


def configure(user, *, on: bool, channel_id: int | None, request=None) -> dict:
    """Владелец платформы включает сводку в WhatsApp и выбирает номер компании."""
    allowed = {row["id"] for row in channels.staff_channels()}
    if channel_id is not None and channel_id not in allowed:
        raise ApiProblem(422, "bad_channel")
    with transaction.atomic():
        switch = _locked_switch()
        if on and channel_id is None:
            raise ApiProblem(409, "summary_no_channel")
        if on and not Recipient.objects.exists():
            raise ApiProblem(409, "summary_no_recipients")
        switch.on, switch.channel_id, switch.updated_by = on, channel_id, user
        switch.save()
    record("summary.configured", actor=user, request=request,
           data={"on": on, "channel": channel_id})  # fmt: skip
    return state()


def add_recipient(user, *, user_id: int, phone: str, metrics, request=None) -> dict:
    """Новый получатель: сотрудник, его номер WhatsApp и набор чисел. Не больше 5."""
    if not accounts.is_staff_member(user_id):
        raise ApiProblem(422, "bad_person")
    phone = clients.mobile_number(phone)
    if clients.find_by_phone(phone) is not None:
        raise ApiProblem(409, "phone_is_client")  # номер клиента: сводка идёт только сотруднику
    metrics = clean_metrics(metrics)
    with transaction.atomic():
        _locked_switch()
        if Recipient.objects.count() >= MAX_RECIPIENTS:
            raise ApiProblem(409, "summary_full")
        if Recipient.objects.filter(phone=phone).exists():
            raise ApiProblem(409, "summary_phone_taken")
        row = Recipient.objects.create(user_id=user_id, phone=phone, metrics=metrics)
    record("summary.recipient_added", actor=user, request=request,
           data={"recipient": row.pk, "user": user_id})  # fmt: skip
    return state()


def set_metrics(user, recipient_id: int, metrics, *, request=None) -> dict:
    metrics = clean_metrics(metrics)
    if not Recipient.objects.filter(pk=recipient_id).update(metrics=metrics):
        raise ApiProblem(404, "not_found")
    record("summary.recipient_changed", actor=user, request=request,
           data={"recipient": recipient_id, "metrics": metrics})  # fmt: skip
    return state()


def remove_recipient(user, recipient_id: int, *, request=None) -> dict:
    deleted, _ = Recipient.objects.filter(pk=recipient_id).delete()
    if not deleted:
        raise ApiProblem(404, "not_found")
    record("summary.recipient_removed", actor=user, request=request,
           data={"recipient": recipient_id})  # fmt: skip
    return state()


def troubles() -> list[dict]:
    """Беда для экрана дня владельца (T62): сводка включена, а человеку сегодня не ушла."""
    if not _switch().on:
        return []
    failed = Q(sent_on=timezone.localdate(), message__status="failed")
    rows = Recipient.objects.filter(user__is_active=True).filter(~Q(error="") | failed)
    return [{"kind": "summary", "free": None, "at": None}] if rows.exists() else []


@jobs.handler(SEND, every=300)
def morning(payload: dict | None = None) -> None:
    """Сводка за вчера в 8:00 каждому получателю, 1 раз в день. Отказ номера пишется в строку
    получателя: консоль его покажет, следующий проход повторит попытку."""
    switch = _switch()
    now = timezone.localtime()
    if not switch.on or switch.channel_id is None or now.time() < MORNING:
        return
    today = now.date()
    day = today - timedelta(days=1)
    numbers = None
    for row in Recipient.objects.select_related("user").exclude(sent_on=today):
        if not row.user.is_active:
            continue
        numbers = reports.morning(day) if numbers is None else numbers
        name = row.user.get_full_name() or row.user.email
        try:
            message_id = channels.send_staff(switch.channel_id, row.phone, name,
                                             text(day, row.metrics, numbers))  # fmt: skip
        except ApiProblem as problem:
            if row.error != problem.code:
                row.error = problem.code
                row.save(update_fields=["error"])
            continue
        row.sent_on, row.message_id, row.error = today, message_id, ""
        row.save(update_fields=["sent_on", "message", "error"])
