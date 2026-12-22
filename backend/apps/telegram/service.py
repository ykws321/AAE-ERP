"""Утренняя сводка в Telegram (S55, D-098). Переключатель компании выключен: пока он выключен,
система не обращается к Telegram и не шлёт сообщений."""

import hashlib
import secrets
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Role
from apps.accounts.permissions import sections_of
from apps.audit.service import record
from apps.jobs import service as jobs
from apps.reports import service as reports
from apps.summary import service as summary
from apps.vault import service as vault
from config.errors import ApiProblem

from . import bot
from .models import Link, Switch

TOKEN = "telegram_bot_token"
# Сводку получают руководители: РОП, директор, владелец платформы.
ROLES = (Role.SALES_HEAD, Role.DIRECTOR, Role.PLATFORM_OWNER)
CODE_MINUTES = 15
POLL = "telegram.updates"
SEND = "telegram.morning"
# Тексты сообщений бота. Это не текст экрана: сообщение уходит в Telegram.
TEXTS = {
    "linked": "CRM AlmatyAgroExport: Telegram привязан. Утренняя сводка придёт в 8:00.",
    "stopped": "CRM AlmatyAgroExport: сводка выключена. Привязать снова можно в профиле CRM.",
    "unknown": "Ссылка устарела. Откройте профиль CRM и привяжите Telegram снова.",
}


def _switch() -> Switch:
    return Switch.objects.order_by("id").first() or Switch()


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def is_on() -> bool:
    return _switch().on


def state() -> dict:
    """Состояние для консоли: включено ли, задан ли токен, имя бота и привязанные чаты с их
    наборами чисел. Значение токена и номер чата не идут."""
    switch = _switch()
    links = Link.objects.select_related("user").exclude(chat_id="").order_by("user__email")
    return {
        "on": switch.on,
        "token_set": bool(vault.get(TOKEN)),
        "bot_name": switch.bot_name,
        "links": [{"id": link.pk, "name": link.user.get_full_name() or link.user.email,
                   "morning": link.morning, "metrics": link.metrics} for link in links],
    }  # fmt: skip


def set_metrics(user, link_id: int, metrics, *, request=None) -> dict:
    """Владелец платформы выбирает, какие числа сводки получает этот чат."""
    metrics = summary.clean_metrics(metrics)
    if not Link.objects.filter(pk=link_id).exclude(chat_id="").update(metrics=metrics):
        raise ApiProblem(404, "not_found")
    record("telegram.metrics", actor=user, request=request,
           data={"link": link_id, "metrics": metrics})  # fmt: skip
    return state()


def set_on(user, on: bool, *, request=None) -> dict:
    """Владелец платформы включает или выключает сводку компании."""
    with transaction.atomic():
        switch = Switch.objects.select_for_update().order_by("id").first() or Switch()
        if on and not vault.get(TOKEN):
            raise ApiProblem(409, "telegram_no_token")
        switch.on, switch.updated_by = on, user
        switch.save()
    record("telegram.switched", actor=user, request=request, data={"on": on})
    return state()


def _allowed(user) -> bool:
    """Сводка — числа отчётов: роль руководителя и раздел «Отчёты» (S97)."""
    return user.role in ROLES and "reports" in sections_of(user)


def own(user) -> dict:
    """Профиль: можно ли привязать Telegram и что привязано."""
    link = Link.objects.filter(user=user).first()
    return {
        "on": is_on(),
        "allowed": _allowed(user),
        "linked": bool(link and link.chat_id),
        "morning": link.morning if link else True,
    }


def _need(user) -> None:
    if not _allowed(user):
        raise ApiProblem(403, "forbidden")
    if not is_on():
        raise ApiProblem(409, "telegram_off")


def _bot_name(token: str) -> str:
    switch = _switch()
    if not switch.bot_name:
        try:
            switch.bot_name = str((bot.call(token, "getMe") or {}).get("username") or "")
        except bot.BotError:
            raise ApiProblem(502, "telegram_down") from None
        if not switch.bot_name:
            raise ApiProblem(502, "telegram_down")
        switch.save(update_fields=["bot_name", "updated_at"])
    return switch.bot_name


def start_link(user, *, request=None) -> dict:
    """Ссылка на бота с кодом привязки. Код живёт 15 минут и работает 1 раз."""
    _need(user)
    name = _bot_name(vault.get(TOKEN))
    code = secrets.token_urlsafe(12)
    until = timezone.now() + timedelta(minutes=CODE_MINUTES)
    Link.objects.update_or_create(user=user, defaults={"code_hash": _hash(code),
                                                       "code_until": until})  # fmt: skip
    record("telegram.link_started", actor=user, request=request)
    return {"url": f"https://t.me/{name}?start={code}", "until": until}


def unlink(user, *, request=None) -> dict:
    Link.objects.filter(user=user).update(chat_id="", code_hash="", code_until=None)
    record("telegram.unlinked", actor=user, request=request)
    return own(user)


def set_morning(user, on: bool, *, request=None) -> dict:
    Link.objects.update_or_create(user=user, defaults={"morning": on})
    record("telegram.morning", actor=user, request=request, data={"on": on})
    return own(user)


def _send(token: str, chat: str, text: str) -> None:
    bot.call(token, "sendMessage", {"chat_id": chat, "text": text})


def _on_update(token: str, update: dict) -> None:
    """Сообщение боту: «/start код» привязывает чат, «/stop» отвязывает. Только личный чат."""
    message = update.get("message") or {}
    chat = message.get("chat") or {}
    text = str(message.get("text") or "").strip()
    if chat.get("type") != "private" or not text.startswith("/"):
        return
    chat_id = str(chat.get("id"))
    if text.startswith("/start "):
        code = text.removeprefix("/start ").strip()
        link = Link.objects.filter(code_hash=_hash(code), code_until__gte=timezone.now()).first()
        if link is None:
            _send(token, chat_id, TEXTS["unknown"])
            return
        Link.objects.filter(chat_id=chat_id).exclude(pk=link.pk).update(chat_id="")
        link.chat_id, link.code_hash, link.code_until = chat_id, "", None
        link.linked_at = timezone.now()
        link.save()
        record("telegram.linked", actor=link.user)
        _send(token, chat_id, TEXTS["linked"])
    elif text == "/stop":
        for link in Link.objects.filter(chat_id=chat_id):
            link.chat_id = ""
            link.save(update_fields=["chat_id"])
            record("telegram.unlinked", actor=link.user)
        _send(token, chat_id, TEXTS["stopped"])


@jobs.handler(POLL, every=60)
def poll(payload: dict | None = None) -> None:
    """Сообщения боту. Переключатель выключен или токена нет — к Telegram не идём."""
    switch = _switch()
    token = vault.get(TOKEN)
    if not switch.on or not token:
        return
    try:
        updates = bot.call(token, "getUpdates", {"offset": switch.offset, "timeout": 0}) or []
    except bot.BotError as problem:
        raise jobs.Retry(f"telegram_{problem.kind}") from None
    for update in updates:
        try:
            _on_update(token, update)
        except bot.BotError:
            pass  # ответ бота не ушёл: привязка уже записана, повтор не нужен
        switch.offset = max(switch.offset, int(update.get("update_id", 0)) + 1)
    if updates:
        switch.save(update_fields=["offset", "updated_at"])


@jobs.handler(SEND, every=300)
def morning(payload: dict | None = None) -> None:
    """Сводка за вчера в 8:00 тем, кто привязал Telegram. 1 сводка в день каждому, со своим
    набором чисел. Числа считаются 1 раз на проход."""
    token = vault.get(TOKEN)
    now = timezone.localtime()
    if not is_on() or not token or now.time() < summary.MORNING:
        return
    today = now.date()
    day = today - timedelta(days=1)
    links = Link.objects.select_related("user").exclude(chat_id="").filter(morning=True)
    numbers = None
    for link in links.exclude(sent_on=today).order_by("pk"):  # порядок рассылки — постоянный
        if not link.user.is_active or not _allowed(link.user):
            continue
        numbers = reports.morning(day) if numbers is None else numbers
        try:
            _send(token, link.chat_id, summary.text(day, link.metrics, numbers))
        except bot.BotError as problem:
            if problem.kind == "blocked":  # человек закрыл бота: чат больше не наш
                link.chat_id = ""
                link.save(update_fields=["chat_id"])
                continue
            raise jobs.Retry(f"telegram_{problem.kind}") from None
        link.sent_on = today
        link.save(update_fields=["sent_on"])
