"""Когда компания не пишет первой: слово «стоп» собеседника и пауза номера.

Лимитов в переписке нет (D-062): сотрудник и агент пишут клиенту из системы когда угодно.
Компания не пишет первой только в 2 случаях: собеседник просил «стоп» или номер на паузе,
потому что WhatsApp закрыл ему сообщения. Ответ клиенту идёт всегда.

Лимиты, пауза и часы ниже — настройки рассылок номера. Их применяет раздел «Кампании».
"""

from datetime import datetime, time, timedelta

from django.utils import timezone

from config.errors import ApiProblem

from .models import Channel, Dialog, Message, Stop

# Клиент написал — компания отвечает. Окно ответа открыто 24 часа после первого ответа.
REPLY_WINDOW = timedelta(hours=24)
# Рассылка на новые номера (компания им ещё не писала): руководитель ставит до 20,
# владелец платформы — до 30 в день.
NEW_HEAD, NEW_TOP = 20, 30
# Рассылка по номерам, с которыми уже есть переписка: до 500 в день.
KNOWN_TOP = 500
# Пауза между сообщениями рассылки, минут. Часы рассылки — не дольше 8 часов в день.
PAUSE_MINUTES = (1, 60)
MAX_HOURS = timedelta(hours=8)
DAYS = "1234567"
# Слово отказа: собеседник пишет его — компания больше не пишет ему первой.
STOP_WORDS = ("стоп", "stop")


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


def is_stop(text: str, *, letter: bool = False) -> bool:
    """Всё сообщение — слово отказа. Регистр, пробелы и знаки не важны.

    letter: письмо. Под ответом почтовая программа ставит подпись: отказ — первая строка (S75).
    """

    def bare(part: str) -> str:
        return "".join(sign for sign in part.casefold() if sign.isalnum())

    if bare(text) in STOP_WORDS:
        return True
    first = next((line for line in text.splitlines() if line.strip()), "")
    return letter and bare(first) in STOP_WORDS


def contact(dialog: Dialog) -> str:
    """Собеседник для записи отказа: телефон, а без телефона — адрес в канале (почта)."""
    return dialog.phone or dialog.chat_id


def stopped(dialog: Dialog) -> bool:
    """Собеседник просил не писать ему первым."""
    return Stop.objects.filter(contact=contact(dialog)).exists()


def first_block(dialog: Dialog) -> str:
    """Почему компания не пишет первой этому собеседнику. Пусто — пишет.

    Причина проверяется 2 раза: при записи сообщения и перед отправкой из очереди.
    """
    if stopped(dialog):
        return "client_stopped"
    if dialog.channel.paused_at is not None:
        return "number_paused"
    return ""


def state(dialog: Dialog, now: datetime) -> dict:
    """Подсказка для поля ввода: пишет ли человек первым и есть ли запрет."""
    opener = is_opener(dialog, now)
    return {"opener": opener, "blocked": first_block(dialog) if opener else ""}


def _clock(text: str) -> time:
    return datetime.strptime(text, "%H:%M").time()


def parse_hours(channel: Channel, start: str | None, end: str | None) -> tuple[time, time]:
    """Часы рассылки из текста «10:00». Пустое значение — час номера. Не больше 8 часов в день."""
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
    """Дни рассылки: цифры дней недели без повторов, 1 — понедельник."""
    days = "".join(sorted(set(str(value))))
    if not days or set(days) - set(DAYS):
        raise ApiProblem(422, "bad_days")
    return days
