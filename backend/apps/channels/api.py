"""Маршруты раздела «Сообщения»: номера, диалоги, сообщения и вебхук шлюза."""

from datetime import datetime, timedelta
from typing import Literal

from django.http import FileResponse, HttpResponse
from django.utils import timezone
from ninja import Field, File, Form, Query, Router, Schema
from ninja.files import UploadedFile
from ninja.security import HttpBearer

from apps.accounts.permissions import (
    has_action,
    not_in_view,
    require_action,
    require_section,
)
from apps.library import service as library
from apps.library.api import FilePage, file_out
from config import files, net
from config.errors import ApiProblem

from . import gateway, openers, service
from .models import Channel

router = Router(tags=["chat"])
HELD = timedelta(minutes=1)
# Эти типы браузер показывает на странице. Остальные файлы он только скачивает.
INLINE = {"image/jpeg", "image/png", "image/webp", "image/gif", "video/mp4", "video/webm",
          "audio/mp4", "audio/mpeg", "audio/ogg", "audio/aac", "audio/wav"}  # fmt: skip


class HookAuth(HttpBearer):
    """Вход шлюза по ключу вебхука, а не по сессии человека."""

    def authenticate(self, request, token):
        return gateway.hook_key_is_good(token)


class PersonOut(Schema):
    id: int
    name: str
    role: str
    works: bool = True  # отключён или сменил роль: диалоги номера он больше не ведёт


class ChannelOut(Schema):
    id: int
    kind: str
    title: str
    phone: str
    state: str
    mode: str
    lead_rule: str
    owner_id: int | None
    members: list[PersonOut]
    dialogs: int
    gap_seconds: int
    typing_on: bool
    typing_cps: int
    typing_max: int
    # Рассылки номера (D-062): 2 лимита в день, пауза, часы и дни. В переписке лимитов нет.
    mailing_new_limit: int
    mailing_known_limit: int
    mailing_pause_from: int
    mailing_pause_to: int
    hours_from: str
    hours_to: str
    send_days: str
    # Пауза по сигналу риска от WhatsApp.
    paused: bool
    pause_reason: str
    # История чатов: None — ещё не шла; 0–100 — ход загрузки; history_done_at — конец.
    history_progress: int | None
    history_count: int
    history_done_at: datetime | None
    # Почтовый ящик (S25): адрес и серверы. Пароль система не отдаёт: только «задан».
    mail_address: str
    imap_host: str
    imap_port: int
    smtp_host: str
    smtp_port: int
    mail_login: str
    mail_password_set: bool
    link_error: str
    lost_at: datetime | None = None
    ig_username: str
    # Сколько раз номер написал первым: сегодня и за 7 дней (S76).
    first_today: int
    first_week: int
    # Метка номера (S68): 1–4 — точка cat-1…4, 0 — «Другие». Одна у всех сотрудников.
    label: int = 0


class AlertOut(Schema):
    channel_id: int
    title: str
    reason: str
    paused_at: datetime


class LostOut(Schema):
    channel_id: int
    title: str
    kind: str
    lost_at: datetime


class BlindOut(Schema):
    owner: str
    title: str
    clients: int


class AlertsOut(Schema):
    items: list[AlertOut]
    lost: list[LostOut]
    blind: list[BlindOut]  # кто не видит переписку с клиентами своих сделок


class PauseIn(Schema):
    paused: bool
    reason: str = Field("", max_length=20)


class ChannelsOut(Schema):
    items: list[ChannelOut]
    people: list[PersonOut]
    rules: list[str]


class ChannelIn(Schema):
    title: str = Field(max_length=200)
    # Вид канала: номер WhatsApp или почтовый ящик (S25).
    kind: str = Field("whatsapp", max_length=20)
    owner_id: int | None = None
    member_ids: list[int] = []
    lead_rule: str | None = None
    # Почтовый ящик (S25). Пароль система пишет шифром и никому не отдаёт.
    mail_address: str | None = Field(None, max_length=254)
    imap_host: str | None = Field(None, max_length=253)
    imap_port: int | None = None
    smtp_host: str | None = Field(None, max_length=253)
    smtp_port: int | None = None
    mail_login: str | None = Field(None, max_length=254)
    mail_password: str | None = Field(None, max_length=200)


class ChannelPatch(Schema):
    title: str | None = Field(None, max_length=200)
    owner_id: int | None = None
    member_ids: list[int] | None = None
    # Сотрудники, которых видела форма: сервер меняет только разницу с ними (D-351).
    members_was: list[int] | None = None
    lead_rule: str | None = None
    mode: str | None = None
    gap_seconds: int | None = None
    typing_on: bool | None = None
    typing_cps: int | None = None
    typing_max: int | None = None
    mailing_new_limit: int | None = None
    mailing_known_limit: int | None = None
    mailing_pause_from: int | None = None
    mailing_pause_to: int | None = None
    hours_from: str | None = Field(None, max_length=8)
    hours_to: str | None = Field(None, max_length=8)
    send_days: str | None = Field(None, max_length=7)
    # Почтовый ящик (S25). Пароль система пишет шифром и никому не отдаёт.
    mail_address: str | None = Field(None, max_length=254)
    imap_host: str | None = Field(None, max_length=253)
    imap_port: int | None = None
    smtp_host: str | None = Field(None, max_length=253)
    smtp_port: int | None = None
    mail_login: str | None = Field(None, max_length=254)
    mail_password: str | None = Field(None, max_length=200)


class DialogOut(Schema):
    id: int
    channel_id: int
    channel: str
    # Вид канала: у ящика почты нет голосовых, реакций и правки (S25).
    channel_kind: str
    # Адрес отправителя письма. У диалога WhatsApp пусто: его адрес — телефон.
    address: str
    title: str
    phone: str
    client_id: int | None
    client: str
    # Подпись телефона в карточке: «Айгуль, бухгалтер». Имя в WhatsApp человек пишет сам (T62).
    contact: str = ""
    is_personal: bool
    # Служебный диалог: утренняя сводка сотруднику (D-100). Агента, лида и черновиков нет.
    is_staff: bool
    # Диалог ведёт человек: агент не отвечает.
    human_only: bool
    unread: int
    last_at: datetime | None
    last_text: str
    # Вид последнего сообщения: строка списка называет его, когда текста нет.
    last_kind: str
    # Лид: диалог без карточки клиента или клиент с открытой сделкой лида (S70).
    lead: bool = False
    # Сообщение человека или агента не ушло: failed или unsure (T62). Считает список.
    stuck: str = ""


class DialogsOut(Schema):
    items: list[DialogOut]
    total: int
    # Диалоги с непрочитанными сообщениями по всем видимым номерам: число представления.
    waiting: int


class UnreadOut(Schema):
    dialogs: int


class MediaOut(Schema):
    url: str
    mime: str
    name: str
    size: int


class QuoteOut(Schema):
    """Короткий вид сообщения: цитата ответа, закреплённое и избранное."""

    id: int
    direction: str
    kind: str
    text: str
    author: str
    sent_at: datetime
    deleted: str


class ContactCardOut(Schema):
    name: str
    phone: str
    company: str


class MessageOut(Schema):
    id: int
    direction: str
    origin: str
    kind: str
    # Тема письма (S25). У сообщения WhatsApp пусто.
    subject: str
    text: str
    status: str
    author: str
    sent_at: datetime
    media: MediaOut | None
    media_error: bool
    transcript: str
    transcript_error: str = ""
    transcribing: bool
    # Сообщение из системы: причина ошибки и время, не раньше которого оно уйдёт из очереди.
    fail: str
    due_at: datetime | None
    # Сообщение ждёт в очереди номера дольше минуты: лента называет время.
    held: bool
    # Звонок собеседника: итог и признак видеозвонка. У сообщения итог пуст.
    call_state: str
    call_video: bool
    # Действия S29: цитата ответа, реакции {"client": "👍", "company": "❤️"}, правка,
    # удаление у всех (client или company), закрепление, избранное человека, пересылка.
    quote: QuoteOut | None
    reactions: dict[str, str]
    edited: bool
    original_text: str
    deleted: str
    pinned: bool
    starred: bool
    forwarded: bool
    # Сообщение вида «контакт»: карточки контактов. У других сообщений список пуст.
    contacts: list[ContactCardOut]
    # Файл из базы файлов (S30): номер файла базы.
    library_id: int | None


class ComposeOut(Schema):
    """Подсказка для поля ввода: человек пишет первым? Тогда запрет: «стоп» или пауза номера."""

    opener: bool
    blocked: str


class FeedOut(Schema):
    dialog: DialogOut
    can_send: bool
    can_transcribe: bool
    # Собеседник просил не писать ему первым.
    stopped: bool
    compose: ComposeOut
    items: list[MessageOut]
    # Закреплённые сообщения диалога и избранное человека: новые сверху.
    pinned: list[QuoteOut]
    starred: list[QuoteOut]


class DoneOut(Schema):
    done: bool


class DialogFilter(Schema):
    channel_id: int | None = None
    q: str = Field("", max_length=100)
    kind: Literal["", "clients", "leads", "stuck", "waiting"] = ""
    offset: int = Field(0, ge=0)
    limit: int = Field(service.PAGE, ge=1, le=500)


class TextIn(Schema):
    text: str = Field(max_length=20000)


class SendIn(TextIn):
    # Ответ на сообщение этого диалога: цитата над ответом.
    reply_to: int | None = None


class PersonalIn(Schema):
    personal: bool


class StopIn(Schema):
    stopped: bool


class ReachIn(Schema):
    """Сообщение клиенту из карточки: клиент, его контакт и номер компании для нового контакта."""

    client_id: int
    contact_id: int | None = None
    channel_id: int | None = None


class ReachOut(Schema):
    dialog_id: int
    created: bool


class HookOut(Schema):
    done: list[str]


def _name(user) -> str:
    if user is None:
        return ""
    return " ".join(part for part in (user.first_name, user.last_name) if part) or user.email


def _person(user) -> dict:
    works = user.is_active and has_action(user, "chat.work")
    return {"id": user.pk, "name": _name(user), "role": user.role, "works": works}


def _channel(channel: Channel, counts: dict | None = None, marks: dict | None = None) -> dict:
    # Список считает 1 запросом на все номера; 1 номер считает сам (S76).
    counts = (counts or service.first_counts([channel.pk])).get(channel.pk, {})
    marks = service.labels() if marks is None else marks
    return {
        "id": channel.pk,
        "kind": channel.kind,
        "title": channel.title,
        "phone": channel.phone,
        "state": channel.state,
        "mode": channel.mode,
        "lead_rule": channel.lead_rule,
        "owner_id": channel.owner_id,
        "members": [_person(row.user) for row in channel.members.all()],
        "dialogs": channel.dialogs.count(),
        "gap_seconds": channel.gap_seconds,
        "typing_on": channel.typing_on,
        "typing_cps": channel.typing_cps,
        "typing_max": channel.typing_max,
        "mailing_new_limit": channel.mailing_new_limit,
        "mailing_known_limit": channel.mailing_known_limit,
        "mailing_pause_from": channel.mailing_pause_from,
        "mailing_pause_to": channel.mailing_pause_to,
        "hours_from": channel.hours_from.strftime("%H:%M"),
        "hours_to": channel.hours_to.strftime("%H:%M"),
        "send_days": channel.send_days,
        "paused": channel.paused_at is not None,
        "pause_reason": channel.pause_reason,
        "history_progress": channel.history_progress,
        "history_count": channel.history_count,
        "history_done_at": channel.history_done_at,
        "mail_address": channel.mail_address,
        "imap_host": channel.imap_host,
        "imap_port": channel.imap_port,
        "smtp_host": channel.smtp_host,
        "smtp_port": channel.smtp_port,
        "mail_login": channel.mail_login,
        "mail_password_set": bool(channel.mail_secret),
        "link_error": channel.link_error,
        "lost_at": service.lost_since(channel),
        "ig_username": channel.ig_username,
        "first_today": counts.get("today", 0),
        "first_week": counts.get("week", 0),
        "label": marks.get(channel.pk, 0),
    }


def _dialog(dialog, leads: set[int] | None = None) -> dict:
    # Список считает лидов 1 запросом на страницу; 1 диалог считает сам.
    leads = service.lead_dialogs([dialog]) if leads is None else leads
    return {
        "lead": dialog.pk in leads,
        "id": dialog.pk,
        "channel_id": dialog.channel_id,
        "channel": dialog.channel.title,
        "channel_kind": dialog.channel.kind,
        "address": dialog.chat_id if dialog.channel.kind == Channel.Kind.EMAIL else "",
        "title": dialog.title,
        "phone": dialog.phone,
        "client_id": dialog.client_id,
        "client": dialog.client.name if dialog.client else "",
        "contact": service.contact_label(dialog),
        "is_personal": dialog.is_personal,
        "is_staff": dialog.is_staff,
        "human_only": dialog.human_only,
        "unread": dialog.unread,
        "last_at": dialog.last_at,
        "last_text": dialog.last_text,
        "last_kind": dialog.last_kind,
    }


def _quote(message) -> dict:
    # У голосового нет текста: цитата берёт расшифровку.
    return {
        "id": message.pk,
        "direction": message.direction,
        "kind": message.kind,
        "text": service.plain_text(message)[:160],
        "author": _name(message.author),
        "sent_at": message.sent_at,
        "deleted": message.deleted,
    }


def _message(message, busy=(), starred=()) -> dict:
    due = message.due_at if message.status == "queued" else None
    media = None
    if message.media_path:
        media = {
            "url": f"/api/v1/chat/media/{message.pk}",
            "mime": message.media_mime,
            "name": message.media_name,
            "size": message.media_size,
        }
    return {
        "id": message.pk,
        "direction": message.direction,
        "origin": message.origin,
        "kind": message.kind,
        "subject": message.subject,
        "text": message.text,
        "status": message.status,
        "author": _name(message.author),
        "sent_at": message.sent_at,
        "media": media,
        "media_error": message.media_error,
        "transcript": message.transcript,
        "transcript_error": message.transcript_error,
        "transcribing": message.pk in busy,
        "fail": message.fail_code,
        "due_at": due,
        "held": due is not None and due > timezone.now() + HELD,
        "call_state": message.call_state,
        "call_video": message.call_video,
        "quote": _quote(message.reply_to) if message.reply_to_id and message.reply_to else None,
        "reactions": {side: str(emoji) for side, emoji in (message.reactions or {}).items()},
        "edited": message.edited_at is not None,
        "original_text": message.original_text,
        "deleted": message.deleted,
        "pinned": message.pinned_at is not None,
        "starred": message.pk in starred,
        "forwarded": message.forwarded,
        "contacts": [
            {key: str(row.get(key) or "") for key in ("name", "phone", "company")}
            for row in (message.card or {}).get("contacts") or []
            if isinstance(row, dict)
        ],
        "library_id": message.library_file_id,
    }


def _one(request, message) -> dict:
    """Ответ действия: сообщение с отметкой избранного этого человека и очереди расшифровки."""
    return _message(message, starred=service.starred_ids(request.user, [message]),
                    busy=service.transcribing([message]))  # fmt: skip


@router.get("/channels", response=ChannelsOut)
@require_section("chat")
@require_action("chat.work")
def channels(request):
    """Номера, которые видит человек. Список сотрудников нужен только тому, кто ведёт номера."""
    people = service.staff() if has_action(request.user, "chat.numbers") else []
    rows = list(service.visible_channels(request.user))
    counts = service.first_counts([row.pk for row in rows])
    marks = service.labels()
    return {
        "items": [_channel(row, counts, marks) for row in rows],
        "people": [_person(user) for user in people],
        "rules": Channel.LeadRule.values,
    }


@router.post("/channels", response=ChannelOut)
@require_section("chat")
@require_action("chat.numbers")
def create_channel(request, body: ChannelIn):
    channel = service.create_channel(body.dict(), actor=request.user, request=request)
    return _channel(service.get_channel(request.user, channel.pk))


@router.post("/channels/{channel_id}", response=ChannelOut)
@require_section("chat")
@require_action("chat.numbers")
def update_channel(request, channel_id: int, body: ChannelPatch):
    """Правка номера. В запросе только те поля, которые человек меняет."""
    service.get_channel(request.user, channel_id)
    changes = body.dict(exclude_unset=True)
    service.update_channel(channel_id, changes, actor=request.user, request=request)
    return _channel(service.get_channel(request.user, channel_id))


@router.post("/channels/{channel_id}/connect", response=ChannelOut)
@require_section("chat")
@require_action("chat.numbers")
def connect(request, channel_id: int):
    channel = service.get_channel(request.user, channel_id)
    return _channel(service.connect(channel, actor=request.user, request=request))


@router.post("/channels/{channel_id}/refresh", response=ChannelOut)
@require_section("chat")
@require_action("chat.numbers")
def refresh(request, channel_id: int):
    return _channel(service.refresh(service.get_channel(request.user, channel_id)))


@router.get("/channels/{channel_id}/qr")
@require_section("chat")
@require_action("chat.numbers")
@not_in_view
def qr(request, channel_id: int):
    """Картинка QR-кода. Экран просит её заново, пока номер ждёт вход."""
    picture = service.qr(service.get_channel(request.user, channel_id))
    response = HttpResponse(picture, content_type="image/png")
    response["Cache-Control"] = "no-store"
    return response


@router.post("/channels/{channel_id}/logout", response=ChannelOut)
@require_section("chat")
@require_action("chat.numbers")
def logout(request, channel_id: int):
    channel = service.get_channel(request.user, channel_id)
    return _channel(service.disconnect(channel, actor=request.user, request=request))


@router.post("/channels/{channel_id}/pause", response=ChannelOut)
@require_section("chat")
@require_action("chat.numbers")
def pause(request, channel_id: int, body: PauseIn):
    """Пауза номера: он не пишет первым. Ставит руководитель, снимает владелец платформы."""
    channel = service.set_pause(request.user, channel_id, body.paused, body.reason, request=request)
    return _channel(channel)


@router.get("/alerts", response=AlertsOut)
@require_section("chat")
@require_action("chat.numbers")
def alerts(request):
    """Номера без связи и на паузе по сигналу риска: строки экрана «Мой день». У номера 1 строка:
    без связи он не только не пишет первым, но и не получает сообщений."""
    rows = service.alerts(request.user)
    return {
        "items": [
            {
                "channel_id": row.pk,
                "title": row.title,
                "reason": row.pause_reason,
                "paused_at": row.paused_at,
            }
            for row in rows
            if service.lost_since(row) is None
        ],
        "lost": [
            {"channel_id": row.pk, "title": row.title, "kind": row.kind, "lost_at": row.lost_at}
            for row in rows
            if service.lost_since(row)
        ],
        "blind": service.blind(request.user),
    }


@router.get("/dialogs", response=DialogsOut)
@require_section("chat")
@require_action("chat.work")
def dialogs(request, filters: Query[DialogFilter]):
    rows, total = service.dialogs(
        request.user,
        channel_id=filters.channel_id,
        query=filters.q,
        kind=filters.kind,
        offset=filters.offset,
        limit=filters.limit,
    )
    leads = service.lead_dialogs(rows)
    stuck = service.stuck_states(rows)
    items = [_dialog(row, leads) | {"stuck": stuck.get(row.pk, "")} for row in rows]
    return {"items": items, "total": total,
            "waiting": service.waiting_dialogs(request.user)}  # fmt: skip


@router.get("/unread", response=UnreadOut)
@require_section("chat")
@require_action("chat.work")
def unread(request):
    """Число у «Сообщений» в меню (T66): то же, что у «Диалогов» в разделе."""
    return {"dialogs": service.waiting_dialogs(request.user)}


class NumberOut(Schema):
    id: int
    title: str


class RecipientOut(Schema):
    id: int
    phone: str
    name: str
    is_primary: bool
    numbers: list[NumberOut] = []  # с человеком ещё не писали: с какого номера начать


@router.get("/recipients", response=list[RecipientOut])
@require_section("chat")
@require_action("chat.work")
def recipients(request, client_id: int):
    """Люди клиента, которым можно отправить файл. Окно отправки называет получателя."""
    return service.recipients(request.user, client_id)


@router.post("/dialogs", response=ReachOut)
@require_section("chat")
@require_action("chat.work")
def reach(request, body: ReachIn):
    """Диалог с клиентом из карточки: старый диалог или новый контакт на номере сотрудника."""
    dialog, created = service.reach(
        request.user,
        body.client_id,
        contact_id=body.contact_id,
        channel_id=body.channel_id,
        request=request,
    )
    return {"dialog_id": dialog.pk, "created": created}


@router.get("/dialogs/{dialog_id}/messages", response=FeedOut)
@require_section("chat")
@require_action("chat.work")
def feed(request, dialog_id: int, before: int | None = None):
    dialog, rows = service.messages(request.user, dialog_id, before=before)
    busy = service.transcribing(rows)
    pinned, starred = service.marked(request.user, dialog)
    mine = service.starred_ids(request.user, rows)
    return {
        "dialog": _dialog(dialog),
        "can_send": service.can_send(dialog),
        "can_transcribe": service.transcribe.is_on(),
        "stopped": openers.stopped(dialog),
        "compose": openers.state(dialog, timezone.now()),
        "items": [_message(row, busy, mine) for row in rows],
        "pinned": [_quote(row) for row in pinned],
        "starred": [_quote(row) for row in starred],
    }


@router.post("/dialogs/{dialog_id}/read", response=DialogOut)
@require_section("chat")
@require_action("chat.work")
def read(request, dialog_id: int):
    return _dialog(service.mark_read(request.user, dialog_id))


@router.post("/dialogs/{dialog_id}/personal", response=DialogOut)
@require_section("chat")
@require_action("chat.work")
def personal(request, dialog_id: int, body: PersonalIn):
    return _dialog(service.set_personal(request.user, dialog_id, body.personal, request=request))


class HumanIn(Schema):
    human: bool


@router.post("/dialogs/{dialog_id}/human", response=DialogOut)
@require_section("chat")
@require_action("chat.work")
def human(request, dialog_id: int, body: HumanIn):
    """Метка «ведёт человек»: агент не отвечает в диалоге."""
    return _dialog(service.set_human(request.user, dialog_id, body.human, request=request))


@router.post("/dialogs/{dialog_id}/stop", response=DoneOut)
@require_section("chat")
@require_action("chat.work")
def stop(request, dialog_id: int, body: StopIn):
    """Клиент просил не писать ему первым. Отметку ставит сотрудник, снимает руководитель."""
    service.set_stop(request.user, dialog_id, body.stopped, request=request)
    return {"done": True}


@router.post("/dialogs/{dialog_id}/send", response=MessageOut)
@require_section("chat")
@require_action("chat.work")
def send(request, dialog_id: int, body: SendIn):
    """Сообщение идёт в очередь номера. Ответ: сообщение в состоянии «в очереди»."""
    sent = service.send(request.user, dialog_id, body.text, reply_to=body.reply_to,
                        request=request)  # fmt: skip
    return _message(sent)


@router.post("/dialogs/{dialog_id}/send-file", response=MessageOut)
@require_section("chat")
@require_action("chat.work")
def send_file(request, dialog_id: int, file: File[UploadedFile], caption: Form[str] = "",
              reply_to: Form[int | None] = None):  # fmt: skip
    """Файл из системы. Сервер читает не больше предела: большой файл получает отказ."""
    data = file.read(service.MAX_UPLOAD + 1)
    sent = service.send_file(request.user, dialog_id, name=file.name or "", data=data,
                             caption=caption, reply_to=reply_to, request=request)  # fmt: skip
    return _message(sent)


@router.post("/dialogs/{dialog_id}/send-voice", response=MessageOut)
@require_section("chat")
@require_action("chat.work")
def send_voice(request, dialog_id: int, file: File[UploadedFile],
               reply_to: Form[int | None] = None):  # fmt: skip
    """Голосовое из системы. Сервер читает не больше предела: длинная запись получает отказ."""
    data = file.read(service.MAX_VOICE + 1)
    sent = service.send_voice(request.user, dialog_id, data=data, reply_to=reply_to,
                              request=request)  # fmt: skip
    return _message(sent)


class ContactIn(Schema):
    name: str = Field(max_length=200)
    phone: str = Field(max_length=40)
    company: str = Field("", max_length=200)


@router.post("/dialogs/{dialog_id}/send-contact", response=MessageOut)
@require_section("chat")
@require_action("chat.work")
def send_contact(request, dialog_id: int, body: ContactIn):
    """Карточка контакта: имя и мобильный телефон. Встаёт в очередь номера."""
    sent = service.send_contact(request.user, dialog_id, name=body.name, phone=body.phone,
                                company=body.company, request=request)  # fmt: skip
    return _message(sent)


class LibrarySendIn(Schema):
    file_id: int
    caption: str = Field("", max_length=20000)
    reply_to: int | None = None


@router.get("/library", response=FilePage)
@require_section("chat")
@require_action("chat.work")
def library_files(request, q: str = "", kind: str = "", offset: int = 0):
    """База файлов для окна сообщений: только файлы не из архива."""
    rows, total = library.search(q, kind, offset=max(offset, 0))
    return {"total": total, "items": [file_out(row) for row in rows]}


@router.get("/library/{file_id}/file")
@require_section("chat")
@require_action("chat.work")
def library_file(request, file_id: int):
    """Просмотр файла базы в окне выбора. Архивный файл окно сообщений не открывает."""
    item, _ = library.for_send(file_id)
    return files.answer(library.file_path(item), item.name, item.mime, view=True,
                        kinds=files.VIEW | INLINE)  # fmt: skip


@router.post("/dialogs/{dialog_id}/send-library", response=MessageOut)
@require_section("chat")
@require_action("chat.work")
def send_library(request, dialog_id: int, body: LibrarySendIn):
    """Файл из базы: копия файла идёт в диалог через очередь номера."""
    item, data = library.for_send(body.file_id)
    sent = service.send_file(request.user, dialog_id, name=item.name, data=data,
                             caption=body.caption, reply_to=body.reply_to, library_id=item.pk,
                             request=request)  # fmt: skip
    library.note_sent(item.pk)
    return _message(sent)


@router.post("/messages/{message_id}/cancel", response=DoneOut)
@require_section("chat")
@require_action("chat.work")
def cancel_message(request, message_id: int):
    """Убирает сообщение, которое не ушло: из очереди, с ошибкой или без подтверждения."""
    service.cancel_message(request.user, message_id, request=request)
    return {"done": True}


@router.post("/messages/{message_id}/retry", response=MessageOut)
@require_section("chat")
@require_action("chat.work")
def retry_message(request, message_id: int):
    """Ставит в очередь снова сообщение с ошибкой или без подтверждения."""
    return _one(request, service.retry_message(request.user, message_id, request=request))


class ReactIn(Schema):
    # Пустая строка снимает реакцию компании.
    emoji: str = Field("", max_length=32)


class OnIn(Schema):
    on: bool


class ForwardIn(Schema):
    messages: list[int] = Field(max_length=service.MAX_FORWARD_MESSAGES)
    dialogs: list[int] = Field(max_length=service.MAX_FORWARD_DIALOGS)


class ForwardOut(Schema):
    dialog: int
    sent: int
    error: str


@router.post("/messages/{message_id}/react", response=MessageOut)
@require_section("chat")
@require_action("chat.work")
def react(request, message_id: int, body: ReactIn):
    """Реакция компании. Она уходит в WhatsApp сразу, без очереди номера."""
    return _one(request, service.react(request.user, message_id, body.emoji, request=request))


@router.post("/messages/{message_id}/edit", response=MessageOut)
@require_section("chat")
@require_action("chat.work")
def edit_message(request, message_id: int, body: TextIn):
    """Правка текста компании у собеседника: 15 минут после отправки."""
    edited = service.edit_message(request.user, message_id, body.text, request=request)
    return _one(request, edited)


@router.post("/messages/{message_id}/delete", response=MessageOut)
@require_section("chat")
@require_action("chat.work")
def delete_message(request, message_id: int):
    """Удаление у всех: собеседник не видит сообщение. В системе оно остаётся с меткой."""
    return _one(request, service.delete_for_all(request.user, message_id, request=request))


@router.post("/messages/{message_id}/pin", response=MessageOut)
@require_section("chat")
@require_action("chat.work")
def pin_message(request, message_id: int, body: OnIn):
    return _one(request, service.pin_message(request.user, message_id, body.on, request=request))


@router.post("/messages/{message_id}/star", response=MessageOut)
@require_section("chat")
@require_action("chat.work")
def star_message(request, message_id: int, body: OnIn):
    return _one(request, service.star_message(request.user, message_id, body.on, request=request))


@router.post("/messages/{message_id}/to-note", response=MessageOut)
@require_section("chat")
@require_action("chat.work")
def message_to_note(request, message_id: int):
    """Текст сообщения в заметку клиента. Маршрут проверяет и право править клиента."""
    return _one(request, service.message_to_note(request.user, message_id, request=request))


@router.post("/messages/forward", response=list[ForwardOut])
@require_section("chat")
@require_action("chat.work")
def forward(request, body: ForwardIn):
    """Пересылка сообщений в диалоги: каждое встаёт в очередь номера своего диалога."""
    return service.forward(request.user, body.messages, body.dialogs, request=request)


@router.post("/messages/{message_id}/transcribe", response=MessageOut)
@require_section("chat")
@require_action("chat.work")
def transcribe_message(request, message_id: int):
    """Расшифровка голосового сообщения. Работает служба в сети компании."""
    return _one(request, service.transcribe_message(request.user, message_id, request=request))


@router.get("/media/{message_id}")
@require_section("chat")
@require_action("chat.work")
def media(request, message_id: int, view: bool = False):
    """Файл вложения. Чужой тип файла браузер не открывает, а скачивает. view — PDF от клиента во
    вкладке: чек и реквизиты читают, а не ищут в загрузках (D-322). Его рисует просмотрщик браузера,
    а с «sandbox» он не работает."""
    path, message = service.media_file(request.user, message_id)
    if view and message.media_mime == "application/pdf":
        return files.answer(path, message.media_name or path.name, message.media_mime, view=True)
    inline = message.media_mime in INLINE
    response = FileResponse(
        path.open("rb"),
        content_type=message.media_mime if inline else "application/octet-stream",
        as_attachment=not inline,
        filename=message.media_name or path.name,
    )
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Security-Policy"] = "default-src 'none'; sandbox"
    response["Cache-Control"] = "private, max-age=3600"
    return response


@router.post("/hook", auth=HookAuth(), response=HookOut)
def hook(request):
    """События шлюза. Тело запроса несёт текст сообщений: в журнал оно не идёт."""
    try:
        body = net.parse(request.body)
    except ValueError:
        raise ApiProblem(422, "bad_request") from None
    if not isinstance(body, dict):
        raise ApiProblem(422, "bad_request")
    return {"done": service.handle(body)}


# --- Консоль платформы: способ расшифровки голосовых ----------------------------------

console = Router(tags=["console"])


class VoiceOut(Schema):
    provider: str
    auto: bool
    own_on: bool
    key_set: bool
    active: str


class VoiceIn(Schema):
    provider: str | None = Field(None, max_length=20)
    auto: bool | None = None


@console.get("/voice", response=VoiceOut)
@require_section("console")
def voice(request):
    """Способ расшифровки: что выбрано и что готово к работе."""
    return service.voice_view()


@console.post("/voice", response=VoiceOut)
@require_section("console")
@require_action("console.voice")
def set_voice(request, body: VoiceIn):
    return service.set_voice(body.dict(exclude_none=True), actor=request.user, request=request)
