"""Сообщение первым: компания пишет клиенту, который не ждёт ответа и давно не писал.

Проект продукта называет его «личное сообщение»: вкладка «Подключение WhatsApp», 9 правил
и таблица «Темп номера». Экран говорит «сообщение первым»: слово «личный» занято меткой
диалога. Ответ клиенту идёт без этих границ.
"""

from datetime import datetime, time, timedelta

from django.db.models import Exists, OuterRef
from django.utils import timezone

from config.errors import ApiProblem

from .models import Channel, Dialog, Message, Stop

# Клиент написал — компания отвечает. Окно ответа открыто 24 часа после первого ответа.
REPLY_WINDOW = timedelta(hours=24)
# Новый номер первые 10 дней только отвечает.
WARM_UP = timedelta(days=10)
# 3 дня подряд с сообщениями первым, потом 1 день без них.
RUN_DAYS = 3
# Клиент не ответил: следующее сообщение первым — не раньше чем через 30 дней.
REPEAT = timedelta(days=30)
# 1 текст не идёт 2 клиентам: система сравнивает тексты за 30 дней.
SAME_TEXT = timedelta(days=30)
# Лимит в день: руководитель ставит до 20, владелец платформы — до 30.
LIMIT_HEAD, LIMIT_TOP = 20, 30
PAUSE_MINUTES = (1, 60)
MAX_HOURS = timedelta(hours=8)
DAYS = "1234567"
# Слово отказа: собеседник пишет его — компания больше не пишет ему первой.
STOP_WORDS = ("стоп", "stop")
# Доля ответов на сообщения первым за 7 дней. Цель 50%, ниже 30% — пауза номера.
# Сообщение младше 24 часов в счёт не идёт: клиент ещё не успел ответить.
SHARE_DAYS, SHARE_AGE = timedelta(days=7), timedelta(hours=24)
SHARE_GOAL, SHARE_LOW = 50, 30
# Меньше 10 сообщений — мало данных: доля ничего не говорит.
SHARE_MIN = 10


def is_opener(dialog: Dialog, now: datetime) -> bool:
    """Компания пишет первой? Нет, пока клиент ждёт ответа и 24 часа после первого ответа."""
    last_in = (
        dialog.messages.filter(direction=Message.Direction.IN).order_by("-sent_at", "-id").first()
    )
    if last_in is None:
        return True
    answer = (
        dialog.messages.filter(direction=Message.Direction.OUT, sent_at__gt=last_in.sent_at)
        .exclude(status=Message.Status.FAILED)
        .order_by("sent_at", "id")
        .first()
    )
    return answer is not None and now >= answer.sent_at + REPLY_WINDOW


def _at(day, clock: time) -> datetime:
    return timezone.make_aware(datetime.combine(day, clock))


def into_hours(channel: Channel, moment: datetime) -> datetime:
    """Ближайшее время в часах отправки номера: само время или начало следующих часов."""
    today = timezone.localtime(moment).date()
    for shift in range(8):
        day = today + timedelta(days=shift)
        if str(day.isoweekday()) not in channel.send_days:
            continue
        opens = _at(day, channel.hours_from)
        if moment < opens:
            return opens
        if moment < _at(day, channel.hours_to):
            return moment
    raise ValueError("У номера нет дней отправки")


def _sent(channel: Channel, skip=None):
    """Сообщения первым этого номера, которые ушли или уйдут."""
    return (
        Message.objects.filter(dialog__channel=channel, opener=True)
        .exclude(status=Message.Status.FAILED)
        .exclude(pk=skip)
    )


def slot(channel: Channel, now: datetime, pause: timedelta, skip=None) -> datetime:
    """Первое свободное время номера для сообщения первым: часы отправки и пауза от соседних.

    Счёт идёт от сообщений, которые ушли или уйдут. Отмена сообщения освобождает его время.
    """
    start = into_hours(channel, now)
    taken = _sent(channel, skip).filter(due_at__gt=now - pause).order_by("due_at")
    for due in taken.values_list("due_at", flat=True):
        if due - start >= pause:
            break  # до следующего сообщения пауза помещается
        start = into_hours(channel, due + pause)
    return start


def count_on(channel: Channel, day, skip=None) -> int:
    """Сколько сообщений первым номер отправил или отправит в этот день."""
    start = _at(day, time.min)
    return (
        _sent(channel, skip).filter(due_at__gte=start, due_at__lt=start + timedelta(days=1)).count()
    )


def warm_until(channel: Channel, now: datetime) -> datetime | None:
    """Конец прогрева номера. Пусто: прогрев прошёл или номер ещё не подключали."""
    if channel.linked_at is None or now >= channel.linked_at + WARM_UP:
        return None
    return channel.linked_at + WARM_UP


def number_block(channel: Channel, start: datetime, skip=None) -> str:
    """Почему номер не пишет первым в это время. Пусто — номер может писать."""
    if channel.paused_at is not None:
        return "number_paused"
    if channel.linked_at is None or warm_until(channel, start) is not None:
        return "number_warming"
    day = timezone.localtime(start).date()
    if all(count_on(channel, day - timedelta(days=back)) for back in range(1, RUN_DAYS + 1)):
        return "rest_day"
    if count_on(channel, day, skip) >= channel.opener_limit:
        return "day_limit"
    return ""


def is_stop(text: str) -> bool:
    """Всё сообщение — слово отказа. Регистр, пробелы и знаки не важны."""
    return "".join(sign for sign in text.casefold() if sign.isalnum()) in STOP_WORDS


def contact(dialog: Dialog) -> str:
    """Собеседник для записи отказа: телефон, а без телефона — имя в канале."""
    return dialog.phone or dialog.chat_id


def stopped(dialog: Dialog) -> bool:
    """Собеседник просил не писать ему первым."""
    return Stop.objects.filter(contact=contact(dialog)).exists()


def late_block(dialog: Dialog) -> str:
    """Причина не отправлять сообщение первым, которая появилась, пока оно ждало своё время."""
    if dialog.channel.paused_at is not None:
        return "number_paused"
    if stopped(dialog):
        return "client_stopped"
    return ""


def reply_share(channel: Channel, now: datetime) -> tuple[int, int]:
    """Сообщения первым за 7 дней и сколько из них получили ответ клиента.

    После снятия паузы счёт идёт заново: иначе номер встал бы на паузу снова в тот же час.
    """
    start = max(now - SHARE_DAYS, channel.resumed_at or now - SHARE_DAYS)
    sent = Message.objects.filter(
        dialog__channel=channel,
        opener=True,
        status__in=Message.GONE,
        due_at__gte=start,
        due_at__lte=now - SHARE_AGE,
    )
    answer = Message.objects.filter(
        dialog=OuterRef("dialog"), direction=Message.Direction.IN, sent_at__gt=OuterRef("sent_at")
    )
    return sent.count(), sent.filter(Exists(answer)).count()


def share_percent(channel: Channel, now: datetime) -> int | None:
    """Доля ответов в процентах. Пусто: сообщений меньше 10, доля ничего не говорит."""
    total, answered = reply_share(channel, now)
    return None if total < SHARE_MIN else answered * 100 // total


def dialog_block(dialog: Dialog, now: datetime, skip=None) -> str:
    """Клиент просил не писать. Второе сообщение первым идёт после ответа или через 30 дней."""
    if stopped(dialog):
        return "client_stopped"
    last = (
        dialog.messages.filter(opener=True)
        .exclude(status=Message.Status.FAILED)
        .exclude(pk=skip)
        .order_by("-sent_at", "-id")
        .first()
    )
    if last is None or now >= last.sent_at + REPEAT:
        return ""
    if dialog.messages.filter(direction=Message.Direction.IN, sent_at__gt=last.sent_at).exists():
        return ""
    return "no_answer_yet"


def _plain(text: str) -> str:
    return " ".join(text.casefold().split())


def same_text(dialog: Dialog, text: str, now: datetime) -> bool:
    """Такой текст уже ушёл первым другому клиенту за 30 дней."""
    plain = _plain(text)
    if not plain:
        return False
    texts = (
        Message.objects.filter(opener=True, sent_at__gt=now - SAME_TEXT)
        .exclude(dialog=dialog)
        .exclude(status=Message.Status.FAILED)
        .values_list("text", flat=True)
    )
    return any(_plain(other) == plain for other in texts.iterator())


def check(dialog: Dialog, text: str, now: datetime, pause: timedelta, skip=None) -> datetime:
    """Сообщение первым проходит правила или получает отказ с причиной. Отдаёт время отправки."""
    start = slot(dialog.channel, now, pause, skip)
    code = dialog_block(dialog, now, skip) or number_block(dialog.channel, start, skip)
    if not code and same_text(dialog, text, now):
        code = "same_text"
    if code:
        raise ApiProblem(409, code)
    return start


def state(dialog: Dialog, now: datetime) -> dict:
    """Подсказка для поля ввода: пишет ли человек первым, можно ли и когда сообщение уйдёт."""
    channel = dialog.channel
    if not is_opener(dialog, now):
        return {
            "opener": False,
            "blocked": "",
            "at": None,
            "left": 0,
            "limit": channel.opener_limit,
        }
    # Подсказка называет самое раннее время: пауза «от».
    start = slot(channel, now, timedelta(minutes=channel.opener_pause_from))
    left = channel.opener_limit - count_on(channel, timezone.localtime(start).date())
    return {
        "opener": True,
        "blocked": dialog_block(dialog, now) or number_block(channel, start),
        "at": start if start > now else None,
        "left": max(left, 0),
        "limit": channel.opener_limit,
    }


def _clock(text: str) -> time:
    return datetime.strptime(text, "%H:%M").time()


def parse_hours(channel: Channel, start: str | None, end: str | None) -> tuple[time, time]:
    """Часы отправки из текста «10:00». Пустое значение — час номера. Не больше 8 часов в день."""
    try:
        opens = _clock(start) if start else channel.hours_from
        closes = _clock(end) if end else channel.hours_to
    except ValueError:
        raise ApiProblem(422, "bad_hours") from None
    day = timezone.localdate()
    span = datetime.combine(day, closes) - datetime.combine(day, opens)
    if not timedelta(0) < span <= MAX_HOURS:
        raise ApiProblem(422, "bad_hours")
    return opens, closes


def parse_days(value: str) -> str:
    """Дни отправки: цифры дней недели без повторов, 1 — понедельник."""
    days = "".join(sorted(set(str(value))))
    if not days or set(days) - set(DAYS):
        raise ApiProblem(422, "bad_days")
    return days
