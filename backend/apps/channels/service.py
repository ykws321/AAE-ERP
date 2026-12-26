"""Каналы общения: номера, диалоги, сообщения. Другие модули зовут только этот файл."""

import hashlib
import io
import mimetypes
import re
import time
import unicodedata
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

import segno
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection, transaction
from django.db.models import Exists, F, Max, OuterRef, Q, Subquery
from django.dispatch import Signal
from django.utils import timezone

from apps.accounts.permissions import has_action
from apps.alerts import service as push
from apps.audit.service import named, record
from apps.clients import service as clients
from apps.deals import service as deals
from apps.jobs import service as jobs
from apps.vault import service as vault
from config import files
from config.edits import merged
from config.errors import ApiProblem
from config.text import all_words, either, one_line, phone_like, storable

from . import gateway, instagram, mail, openers, transcribe
from .models import Channel, Dialog, Member, Message, Stop, VoicePolicy

# Чем журнал действий называет записи модуля (D-238).
named(Channel, "title", seen="chat", rows=lambda user: visible_channels(user))
named(
    Dialog,
    "client__name",
    instead=("title", "phone"),
    seen="chat",
    rows=lambda user: visible_dialogs(user),
)
named(
    Message,
    "dialog__client__name",
    instead=("dialog__title", "dialog__phone"),
    seen="chat",
    rows=lambda user: Message.objects.filter(dialog__in=visible_dialogs(user)),
)

User = get_user_model()
# Новое сообщение собеседника в системе. Агент общения слушает его через свой service.py.
message_received = Signal()
# История чатов номера загружена. Агент общения изучает её (вкладка «Агенты и скиллы»).
history_loaded = Signal()
# Человек ответил клиенту: агент молчит в этом диалоге столько часов.
HUMAN_QUIET = timedelta(hours=12)
PAGE = 50
MAX_CAPTION = 1000  # подпись к файлу из заказа и к прайсу
MAX_TEXT = 4000
# Фоновое задание: расшифровка голосового сразу после его прихода.
TRANSCRIBE = "channels.transcribe"
BUSY_PAUSE = 20  # секунд до повтора, когда служба расшифровки занята другим сообщением
# Фоновое задание: отправка сообщения из системы. Полоса заданий — код номера.
SEND = "channels.send"
# Номер сообщения режется по месту в базе: по короткому своё сообщение не узнать, и оно встало
# бы в диалог второй раз (T62).
NUMBER_MAX = Message._meta.get_field("remote_id").max_length
OFFLINE_PAUSE = 30  # секунд до повтора, когда номер не подключён
# Сообщение ждёт подключения номера не дольше этого времени. Потом — «ошибка».
OFFLINE_PATIENCE = timedelta(minutes=10)
# Перед ответом система отмечает прочитанными не больше стольких сообщений собеседника.
SEEN_BATCH = 50
# Фоновое задание: раз в 5 минут система читает состояние номеров из шлюза.
STATE = "channels.state"
# Почтовый ящик (S25): чтение «Входящих» раз в 2 минуты.
MAIL = "channels.mail"
MAIL_EVERY = 120
# Instagram компании (S71, D-123): система сама спрашивает Meta о новых сообщениях.
INSTAGRAM = "channels.instagram"
INSTAGRAM_EVERY = 60
# Беседы, изменённые за эти секунды до места чтения, система читает снова: дубль она не пишет.
INSTAGRAM_OVERLAP = 120
MAIL_FIELDS = ("mail_address", "imap_host", "imap_port", "smtp_host", "smtp_port", "mail_login")
# Номер есть в шлюзе: система держит его вебхук в порядке.
IN_GATEWAY = (Channel.State.QR, Channel.State.WORKING)
LOST_AFTER = timedelta(minutes=10)  # 2 чтения состояния подряд: дольше номер сам не вернётся
# Код канала = приставка вида + номер записи. Код номера WhatsApp — имя сессии в шлюзе.
CODE_PREFIX = {
    Channel.Kind.WHATSAPP: "wa",
    Channel.Kind.EMAIL: "mail",
    Channel.Kind.INSTAGRAM: "ig",
}
DIALOG_LOCK = 7304  # номер замка базы на время записи нового диалога номера
# Итог звонка идёт только вверх: «идёт» → «завершён» → точный итог. Точный итог не меняется.
CALL_RANK = {
    Message.CallState.RINGING: 0,
    Message.CallState.ENDED: 1,
    Message.CallState.MISSED: 2,
    Message.CallState.ANSWERED: 2,
    Message.CallState.DECLINED: 2,
}
# Телефон из карточки клиента: «+77011234567». Из него система строит имя собеседника в WhatsApp.
CARD_PHONE = re.compile(r"\+(\d{10,15})")
# Паузу по этим причинам ставит человек. Остальные причины ставит система.
HAND_PAUSES = (Channel.Pause.COMPLAINT, Channel.Pause.MANUAL)
# Границы темпа номера: от и до.
TEMPO = {
    "gap_seconds": (5, 600),
    "typing_cps": (2, 20),
    "typing_max": (0, 25),
}
# Номер сообщения, которое ещё не ушло в WhatsApp: настоящий номер шлюз даёт после отправки.
LOCAL = "local-"
# Действия с сообщением (S29). Сроки как в WhatsApp: правка 15 минут, удаление у всех 2 дня.
EDIT_WINDOW = timedelta(minutes=15)
DELETE_WINDOW = timedelta(days=2)
MAX_PINS = 3  # закреплённых сообщений в диалоге: 4-е снимает самое старое
MAX_EMOJI = 16
MAX_FORWARD_MESSAGES = 20
MAX_FORWARD_DIALOGS = 5
MAX_STARRED = 50  # избранных сообщений в ответе ленты
MEDIA_KINDS = ("image", "video", "voice", "audio", "file")
MAX_CARD = 120  # имя и компания в карточке контакта

MAX_UPLOAD = 16 * 1024 * 1024
# Голосовое из системы: запись браузера. Вид записи система узнаёт по первым байтам файла.
MAX_VOICE = 5 * 1024 * 1024
VOICE_FORMATS = (
    (b"\x1a\x45\xdf\xa3", "audio/webm", "voice.webm"),  # Chrome, Edge, Firefox
    (b"OggS", "audio/ogg", "voice.ogg"),  # Firefox
)
VOICE_MP4 = ("audio/mp4", "voice.m4a")  # Safari: байты 4–8 файла — «ftyp»
# Запись браузера идёт 32 кбит/с: столько байт в секунду. По размеру система знает длину записи.
VOICE_RATE = 4000
# Файлы, которые сотрудник отправляет из системы: расширение -> тип. Другие виды система не шлёт.
UPLOADS = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".pdf": "application/pdf",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xls": "application/vnd.ms-excel",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".csv": "text/csv",
    ".txt": "text/plain",
    ".mp4": "video/mp4",
    ".mp3": "audio/mpeg",
    ".ogg": "audio/ogg",
    ".m4a": "audio/mp4",
}
# Фото система узнаёт и по первым байтам. PNG с именем .jpg годится: браузер и WhatsApp его покажут.
PHOTO_MAGIC = (b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n")


# --- Номера ---------------------------------------------------------------------


def visible_channels(user):
    """Номера, которые видит человек: все или те, где он сотрудник номера."""
    rows = Channel.objects.select_related("owner").prefetch_related("members__user")
    return rows if has_action(user, "chat.all") else rows.filter(members__user=user)


def visible_dialogs(user):
    """Диалоги номеров, которые видит человек."""
    return Dialog.objects.filter(channel__in=visible_channels(user))


def closed_chats(user, client_ids) -> dict[int, str]:
    """Клиенты, чью переписку человек не видит: его нет ни на 1 номере, где она идёт.

    Сделку отдавали менеджеру, а чат оставался у сотрудников номера: менеджер узнавал об этом
    отказом, РОП — никак (T62, круг 74). Значение — название номера с последним сообщением.
    """
    rows = Dialog.objects.filter(client__in=client_ids, is_personal=False, is_staff=False)
    seen = set(rows.filter(channel__in=visible_channels(user)).values_list("client_id", flat=True))
    rows = rows.exclude(client__in=seen).order_by(F("last_at").asc(nulls_first=True), "id")
    return dict(rows.values_list("client_id", "channel__title"))


def blind(user) -> list[dict]:
    """Кто ведёт сделки, но не видит переписку с этими клиентами: его нет на номере (T77).

    CRM просила менеджера «попросите РОП», а РОП видел это, только открыв ту самую сделку. Строка —
    1 шаг РОП: добавить сотрудника на номер. Видит её тот, кто видит все номера: в ней их имена."""
    if not has_action(user, "chat.all"):
        return []
    found = Counter(
        (person, title)
        for person, client_ids in deals.open_clients().items()
        for title in closed_chats(person, client_ids).values()
    )
    return [
        {"owner": person.get_full_name() or person.email, "title": title, "clients": count}
        for (person, title), count in found.most_common()
    ]


def get_channel(user, channel_id: int) -> Channel:
    channel = visible_channels(user).filter(pk=channel_id).first()
    if channel is None:
        raise ApiProblem(404, "not_found")
    return channel


def staff() -> list:
    """Сотрудники, которых можно поставить на номер."""
    rows = User.objects.filter(is_active=True).order_by("first_name", "last_name", "email")
    return [user for user in rows if has_action(user, "chat.work")]


def _people(ids) -> list:
    """Сотрудники по списку id. Чужой id или человек без права на диалоги — ошибка."""
    wanted = list(dict.fromkeys(ids or []))
    found = {user.pk: user for user in staff() if user.pk in wanted}
    if len(found) != len(wanted):
        raise ApiProblem(422, "bad_owner")
    return [found[pk] for pk in wanted]


def _title(value) -> str:
    title = " ".join(str(value or "").split())
    if not title:
        raise ApiProblem(422, "channel_title_required")
    if len(title) > 80:
        raise ApiProblem(422, "too_long")
    return title


def _check_rule(channel: Channel, members: list):
    """Правило лидов должно иметь получателя. Иначе лид молча останется без человека."""
    takers = {person.pk for person in deals.people()}
    if channel.lead_rule == Channel.LeadRule.OWNER and channel.owner_id not in takers:
        raise ApiProblem(422, "owner_required")
    if channel.lead_rule == Channel.LeadRule.TURN and not takers & {user.pk for user in members}:
        raise ApiProblem(422, "members_required")


def _set_members(channel: Channel, members: list):
    keep = {user.pk for user in members}
    channel.members.exclude(user_id__in=keep).delete()
    have = set(channel.members.values_list("user_id", flat=True))
    Member.objects.bulk_create(
        [Member(channel=channel, user=user) for user in members if user.pk not in have]
    )


def _lose(rows) -> None:
    """Связи с этими номерами нет. Время первой потери не сдвигается."""
    rows.filter(lost_at=None).update(lost_at=timezone.now())


def _set_state(channel: Channel, state: str) -> bool:
    """Новое состояние номера. Система помнит время первого подключения и потерю связи."""
    now, fields = timezone.now(), []
    if state == Channel.State.WORKING and channel.linked_at is None:
        channel.linked_at = now
        fields.append("linked_at")
    if state == Channel.State.WORKING:
        lost_at = None
    else:
        lost_at = channel.lost_at or (now if channel.state == Channel.State.WORKING else None)
    if lost_at != channel.lost_at:
        channel.lost_at = lost_at
        fields.append("lost_at")
    if channel.state != state:
        channel.state, channel.state_at = state, now
        fields += ["state", "state_at"]
    if fields:
        channel.save(update_fields=fields)
    return "state" in fields


def create_channel(data: dict, *, actor, request=None) -> Channel:
    """Новый номер: название, сотрудники, ответственный и правило лидов.

    Номер с ответственным отдаёт лиды ему. Номер без ответственного ждёт руководителя.
    """
    title = _title(data.get("title"))
    owner = _people([data["owner_id"]])[0] if data.get("owner_id") else None
    members = _people([*(data.get("member_ids") or []), *([owner.pk] if owner else [])])
    rule = data.get("lead_rule") or (Channel.LeadRule.OWNER if owner else Channel.LeadRule.MANUAL)
    if rule not in Channel.LeadRule.values:
        raise ApiProblem(422, "bad_rule")
    kind = data.get("kind") or Channel.Kind.WHATSAPP
    if kind not in Channel.Kind.values:
        raise ApiProblem(422, "bad_kind")
    with transaction.atomic():
        channel = Channel(title=title, owner=owner, lead_rule=rule, created_by=actor, kind=kind,
                          code=f"new-{uuid.uuid4().hex[:16]}")  # fmt: skip
        if kind == Channel.Kind.EMAIL:
            _set_mailbox(channel, data, required=True)
        _check_rule(channel, members)
        channel.save()
        # Код номера = имя номера в шлюзе. База не выдаёт 1 id дважды: коды не повторяются.
        channel.code = f"{CODE_PREFIX[kind]}{channel.pk}"
        channel.save(update_fields=["code"])
        _set_members(channel, members)
    record("chat.channel_created", actor=actor, request=request, obj=channel,
           data={"code": channel.code, "kind": kind, "owner": owner.pk if owner else None,
                 "members": [user.pk for user in members], "lead_rule": rule})  # fmt: skip
    return channel


def _set_mailbox(channel: Channel, data: dict, *, required: bool = False) -> dict:
    """Адрес, серверы и вход ящика. Пароль система хранит шифром и никому не отдаёт.

    Отдаёт изменённые поля без пароля: их пишет журнал. Смена настроек — чтение заново
    с конца «Входящих» после следующего подключения.
    """
    done = {}
    for name in MAIL_FIELDS:
        if name not in data or data[name] is None:
            continue
        value = data[name]
        if name.endswith("_port"):
            if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 65535:
                raise ApiProblem(422, "bad_mailbox")
        else:
            value = str(value).strip()[:254]
            if name == "mail_address":
                value = value.lower()
            good = mail.valid_address(value) if name == "mail_address" else (
                mail.valid_host(value) if name.endswith("_host") else bool(value)
            )  # fmt: skip
            if value and not good:
                raise ApiProblem(422, "bad_mailbox")
        if value != getattr(channel, name):
            setattr(channel, name, value)
            done[name] = value
    password = data.get("mail_password")
    if password:
        channel.mail_secret = vault.seal(str(password))
        done["mail_password"] = True  # журнал пишет факт смены, а не пароль
    if not channel.mail_login and channel.mail_address:
        channel.mail_login = channel.mail_address
    if required and not (channel.mail_address and channel.imap_host and channel.smtp_host):
        raise ApiProblem(422, "bad_mailbox")
    if done:
        channel.mail_uid = channel.mail_uidvalidity = 0
        if channel.state == Channel.State.WORKING:
            channel.state, channel.state_at = Channel.State.STOPPED, timezone.now()
    return done


def _mail_settings(channel: Channel) -> tuple[dict, str]:
    """Настройки ящика для модуля mail и пароль. Пароля нет — ящик не подключить."""
    password = vault.unseal(channel.mail_secret) if channel.mail_secret else None
    if not password:
        raise mail.MailError("mail_no_password")
    settings_ = {"address": channel.mail_address, "imap_host": channel.imap_host,
                 "imap_port": channel.imap_port, "smtp_host": channel.smtp_host,
                 "smtp_port": channel.smtp_port,
                 "login": channel.mail_login or channel.mail_address}  # fmt: skip
    return settings_, password


def _set_mailing_rules(channel: Channel, changes: dict, actor) -> dict:
    """Границы рассылок номера: 2 лимита в день, пауза, часы и дни. Отдаёт правки (D-062)."""
    done = {}
    limit = changes.get("mailing_new_limit")
    if limit is not None and limit != channel.mailing_new_limit:
        if not 1 <= limit <= openers.NEW_TOP:
            raise ApiProblem(422, "bad_mailing_limit")
        # Лимит рассылки на новые номера выше 20 ставит владелец платформы.
        if limit > openers.NEW_HEAD and not has_action(actor, "chat.limit"):
            raise ApiProblem(403, "forbidden")
        channel.mailing_new_limit = done["mailing_new_limit"] = limit
    known = changes.get("mailing_known_limit")
    if known is not None and known != channel.mailing_known_limit:
        if not 1 <= known <= openers.KNOWN_TOP:
            raise ApiProblem(422, "bad_known_limit")
        channel.mailing_known_limit = done["mailing_known_limit"] = known
    low, high = openers.PAUSE_MINUTES
    pause = [getattr(channel, name) if changes.get(name) is None else changes[name]
             for name in ("mailing_pause_from", "mailing_pause_to")]  # fmt: skip
    if pause != [channel.mailing_pause_from, channel.mailing_pause_to]:
        if not low <= pause[0] <= pause[1] <= high:
            raise ApiProblem(422, "bad_interval")
        channel.mailing_pause_from, channel.mailing_pause_to = pause
        done["mailing_pause"] = pause
    hours = openers.parse_hours(channel, changes.get("hours_from"), changes.get("hours_to"))
    if hours != (channel.hours_from, channel.hours_to):
        channel.hours_from, channel.hours_to = hours
        done["hours"] = [value.strftime("%H:%M") for value in hours]
    if changes.get("send_days") is not None:
        days = openers.parse_days(changes["send_days"])
        if days != channel.send_days:
            channel.send_days = done["send_days"] = days
    return done


def update_channel(channel_id: int, changes: dict, *, actor, request=None) -> Channel:
    """Название, сотрудники, ответственный, правило лидов, темп. Режим меняет владелец платформы."""
    with transaction.atomic():
        channel = Channel.objects.select_for_update().filter(pk=channel_id).first()
        if channel is None:
            raise ApiProblem(404, "not_found")
        done = {}
        if "title" in changes and _title(changes["title"]) != channel.title:
            channel.title = done["title"] = _title(changes["title"])
        if "owner_id" in changes:
            owner = _people([changes["owner_id"]])[0] if changes["owner_id"] else None
            if (owner.pk if owner else None) != channel.owner_id:
                channel.owner = owner
                done["owner"] = owner.pk if owner else None
        before = [row.user for row in channel.members.select_related("user").order_by("id")]
        members = before
        if "member_ids" in changes:
            sent = set(changes["member_ids"])
            keep = merged([user.pk for user in before], changes["member_ids"],
                          changes.get("members_was"))  # fmt: skip
            # Кого форма не видела, не проверяем: он мог уволиться, и правка номера не о нём.
            members = _people([pk for pk in keep if pk in sent])
            members += [user for user in before if user.pk in keep and user.pk not in sent]
        if channel.owner is not None and channel.owner.pk not in {user.pk for user in members}:
            members = [*members, channel.owner]  # ответственный всегда сотрудник номера
        if {user.pk for user in members} != {user.pk for user in before}:
            done["members"] = [user.pk for user in members]
        if "lead_rule" in changes and changes["lead_rule"] != channel.lead_rule:
            if changes["lead_rule"] not in Channel.LeadRule.values:
                raise ApiProblem(422, "bad_rule")
            channel.lead_rule = done["lead_rule"] = changes["lead_rule"]
        if "mode" in changes and changes["mode"] != channel.mode:
            if changes["mode"] not in Channel.Mode.values:
                raise ApiProblem(422, "bad_mode")
            if not has_action(actor, "chat.mode"):
                raise ApiProblem(403, "forbidden")
            channel.mode = done["mode"] = changes["mode"]
        for name, (low, high) in TEMPO.items():
            if changes.get(name) is not None and changes[name] != getattr(channel, name):
                if not low <= changes[name] <= high:
                    raise ApiProblem(422, "bad_tempo")
                setattr(channel, name, changes[name])
                done[name] = changes[name]
        typing = changes.get("typing_on")
        if typing is not None and bool(typing) != channel.typing_on:
            channel.typing_on = done["typing_on"] = bool(typing)
        done.update(_set_mailing_rules(channel, changes, actor))
        if channel.kind == Channel.Kind.EMAIL:
            done.update(_set_mailbox(channel, changes, required=True))
        if done:
            _check_rule(channel, members)
            channel.save()
            _set_members(channel, members)
    if done:
        record("chat.channel_changed", actor=actor, request=request, obj=channel, data=done)
    return channel


def _connect_mailbox(channel: Channel, *, actor, request=None) -> Channel:
    """Подключение ящика: вход в IMAP и SMTP. Старые письма система не читает: чтение идёт
    с последнего письма «Входящих» на момент подключения."""
    try:
        settings_, password = _mail_settings(channel)
        place = mail.check(settings_, password)
    except mail.MailError as problem:
        Channel.objects.filter(pk=channel.pk).update(link_error=problem.code)
        channel.link_error = problem.code
        _set_state(channel, Channel.State.FAILED)
        record("chat.channel_started", actor=actor, request=request, obj=channel,
               data={"state": channel.state, "error": problem.code})  # fmt: skip
        return channel
    channel.mail_uid, channel.mail_uidvalidity = place["uid"], place["uidvalidity"]
    channel.link_error = ""
    channel.save(update_fields=["mail_uid", "mail_uidvalidity", "link_error"])
    _set_state(channel, Channel.State.WORKING)
    record("chat.channel_started", actor=actor, request=request, obj=channel,
           data={"state": channel.state})  # fmt: skip
    return channel


def connect(channel: Channel, *, actor, request=None) -> Channel:
    """Запускает сессию номера в шлюзе. После этого шлюз отдаёт QR-код."""
    if channel.kind == Channel.Kind.EMAIL:
        return _connect_mailbox(channel, actor=actor, request=request)
    if channel.kind == Channel.Kind.INSTAGRAM:
        return _connect_instagram(channel, actor=actor, request=request)
    try:
        state = gateway.start(channel.code)
    except gateway.GatewayError:
        raise ApiProblem(502, "gateway_down") from None
    _set_state(channel, state)
    record("chat.channel_started", actor=actor, request=request, obj=channel, data={"state": state})
    return channel


def _read_state(channel: Channel) -> None:
    """Состояние номера из шлюза. Подключённый номер получает свой телефон.

    Сессию номера система здесь не запускает: она только читает.
    """
    state = gateway.state(channel.code)
    if state == Channel.State.WORKING and not channel.phone:
        phone = gateway.me(channel.code)
        if phone:
            channel.phone = phone
            channel.save(update_fields=["phone"])
    if _set_state(channel, state):
        record("chat.channel_state", obj=channel, data={"state": state})


def refresh(channel: Channel) -> Channel:
    """Кнопка «Обновить»: состояние номера из шлюза. У ящика и Instagram состояние ведёт чтение."""
    if channel.kind != Channel.Kind.WHATSAPP:
        return channel
    try:
        _read_state(channel)
    except gateway.GatewayError:
        raise ApiProblem(502, "gateway_down") from None
    return channel


@jobs.handler(STATE, every=300)
def _state_job(payload: dict) -> None:
    """Раз в 5 минут: состояние запущенных номеров. Событие шлюза могло не дойти до системы.

    Номеру в шлюзе система задаёт вебхук заново: адрес, ключ и список событий остаются верными.
    Шлюз не ответил или ответил ошибкой — задание закрыто с ошибкой: её видит консоль платформы.
    """
    started = Channel.objects.filter(kind=Channel.Kind.WHATSAPP).exclude(state=Channel.State.NEW)
    refused = False
    for channel in started.order_by("id"):
        try:
            _read_state(channel)
            if channel.state in IN_GATEWAY:
                gateway.set_hook(channel.code)
        except gateway.GatewayError as problem:
            if not problem.status:
                # Шлюз не отвечает: система не ждёт его по каждому номеру.
                _lose(started.filter(state=Channel.State.WORKING))
                raise jobs.Failed("gateway_down") from None
            refused = True
    if refused:
        raise jobs.Failed("gateway_error")  # консоль платформы покажет ошибку задания


def _mail_events(mailbox: dict) -> list[dict]:
    """1 письмо — 1 сообщение текста и по 1 сообщению на каждое вложение."""
    stamp = int(mailbox["sent_at"].timestamp())
    base = {"chat_id": mailbox["address"], "phone": "", "from_me": False, "name": mailbox["name"],
            "media": {}, "sent_at": stamp, "subject": mailbox["subject"]}  # fmt: skip
    events = []
    if mailbox["text"] or not mailbox["files"]:
        events.append({**base, "remote_id": mailbox["message_id"], "kind": "text",
                       "text": mailbox["text"]})  # fmt: skip
    for number, item in enumerate(mailbox["files"], start=1):
        events.append({**base, "remote_id": f"{mailbox['message_id']}#{number}",
                       "kind": file_kind(item["mime"]), "text": "", "file": item})  # fmt: skip
    return events


def _read_mailbox(channel: Channel) -> int:
    """1 проход по «Входящим» ящика. Место чтения система сдвигает только после записи писем."""
    settings_, password = _mail_settings(channel)
    found = storable(mail.fetch(settings_, password, after=channel.mail_uid,
                                validity=channel.mail_uidvalidity))  # fmt: skip
    stored = 0
    for mailbox in found["mails"]:
        for event in _mail_events(mailbox):
            item = event.pop("file", None)
            if item is not None:
                lost = {"media_mime": item["mime"], "media_name": item["name"], "media_error": True}
                event["stored_media"] = lost if item["lost"] else _store_file(
                    channel, item["data"], item["mime"], item["name"]
                )  # fmt: skip
            stored += _store(channel, event) == "stored"
    Channel.objects.filter(pk=channel.pk).update(
        mail_uid=found["uid"], mail_uidvalidity=found["uidvalidity"], link_error="", lost_at=None
    )
    return stored


@jobs.handler(MAIL, every=MAIL_EVERY)
def _mail_job(payload: dict) -> None:
    """Раз в 2 минуты: новые письма подключённых ящиков. Ошибка 1 ящика не держит другие."""
    failed = False
    boxes = Channel.objects.filter(kind=Channel.Kind.EMAIL, state=Channel.State.WORKING)
    for channel in boxes.order_by("id"):
        try:
            _read_mailbox(channel)
        except mail.MailError as problem:
            failed = True
            Channel.objects.filter(pk=channel.pk).update(link_error=problem.code)
            _lose(Channel.objects.filter(pk=channel.pk))
            if not problem.retry and _set_state(channel, Channel.State.FAILED):
                # Пароль сменили или ящик закрыт: чтение остановлено до нового подключения.
                record("chat.channel_state", obj=channel,
                       data={"state": channel.state, "error": problem.code})  # fmt: skip
    if failed:
        raise jobs.Failed("mail_error")  # консоль платформы покажет ошибку задания


def _instagram_link(channel: Channel) -> tuple[dict, str]:
    """Страница и токен Instagram из хранилища ключей. Токена нет — ошибка «ig_no_token»."""
    token = vault.get("meta_page_token")
    if not token:
        raise instagram.InstagramError("ig_no_token")
    secret = vault.get("meta_app_secret")
    link = instagram.account(token, secret)
    if channel.ig_account_id and link["ig_id"] != channel.ig_account_id:
        # Токен сменили на другой аккаунт: старые диалоги принадлежат прежнему аккаунту.
        raise instagram.InstagramError("ig_other_account")
    return link, secret


def _connect_instagram(channel: Channel, *, actor, request=None) -> Channel:
    """Подключение Instagram: токен из хранилища ключей, аккаунт компании у Meta.

    Старые сообщения система не читает: чтение идёт с момента подключения.
    """
    try:
        link, _ = _instagram_link(channel)
    except instagram.InstagramError as problem:
        Channel.objects.filter(pk=channel.pk).update(link_error=problem.code)
        channel.link_error = problem.code
        _set_state(channel, Channel.State.FAILED)
        record("chat.channel_started", actor=actor, request=request, obj=channel,
               data={"state": channel.state, "error": problem.code})  # fmt: skip
        return channel
    channel.ig_page_id, channel.ig_account_id = link["page_id"], link["ig_id"]
    channel.ig_username, channel.link_error = link["username"][:80], ""
    if channel.ig_read_at is None:
        channel.ig_read_at = timezone.now()
    channel.save(update_fields=["ig_page_id", "ig_account_id", "ig_username", "link_error",
                                "ig_read_at"])  # fmt: skip
    _set_state(channel, Channel.State.WORKING)
    record("chat.channel_started", actor=actor, request=request, obj=channel,
           data={"state": channel.state, "account": channel.ig_username})  # fmt: skip
    return channel


def _instagram_media(item: dict) -> dict:
    """Вложение Instagram в папку MEDIA_ROOT. Файл не скачался — сообщение с пометкой ошибки."""
    try:
        data, mime = instagram.download(item["url"])
    except instagram.InstagramError:
        return {"media_mime": item["mime"], "media_name": item["name"], "media_error": True}
    return {"stored": (data, item["mime"] or mime, item["name"] or "")}


def _instagram_events(event: dict) -> list[dict]:
    """1 сообщение Instagram — текст и по 1 сообщению на каждое вложение (как у почты)."""
    base = {"chat_id": event["chat_id"], "phone": "", "from_me": event["from_me"],
            "name": event["name"], "media": {}, "sent_at": event["sent_at"]}  # fmt: skip
    found = []
    if event["text"] or not event["files"]:
        # Публикация, ответ на историю, стикер: текста и файла Meta не отдаёт.
        found.append({**base, "remote_id": event["remote_id"],
                      "kind": "text" if event["text"] else "other",
                      "text": event["text"]})  # fmt: skip
    for number, item in enumerate(event["files"], start=1):
        found.append({**base, "remote_id": f"{event['remote_id']}#{number}",
                      "kind": file_kind(item["mime"]), "text": "", "file": item})  # fmt: skip
    return found


def _instagram_sending(channel: Channel, message: dict) -> bool:
    """Своё сообщение пришло, пока задание отправки ждёт ответ Meta с его id."""
    return Message.objects.filter(
        dialog__channel=channel,
        dialog__chat_id=message["chat_id"],
        status=Message.Status.PENDING,
        text=message["text"],
    ).exists()


def _read_instagram(channel: Channel) -> int:
    """1 проход по беседам Instagram. Место чтения система сдвигает только после записи сообщений.

    Своё сообщение из системы приходит назад с тем же id: _store его не повторяет.
    """
    link, secret = _instagram_link(channel)
    since = (channel.ig_read_at or timezone.now()).timestamp()
    found = storable(instagram.fetch(link, since=since - INSTAGRAM_OVERLAP, secret=secret))
    stored = 0
    for message in found["events"]:
        if message["from_me"] and _instagram_sending(channel, message):
            continue  # сообщение из системы ещё ждёт id от Meta: задание отправки запишет его
        for event in _instagram_events(message):
            item = event.pop("file", None)
            if item is not None:
                known = Message.objects.filter(dialog__channel=channel,
                                               remote_id=event["remote_id"]).exists()  # fmt: skip
                if known:
                    continue  # файл уже лежит: система не качает его снова
                media = _instagram_media(item)
                stored_file = media.pop("stored", None)
                event["stored_media"] = (
                    _store_file(channel, *stored_file) if stored_file else media
                )  # fmt: skip
            stored += _store(channel, event) == "stored"
    read_at = datetime.fromtimestamp(max(found["until"], since), tz=UTC)
    Channel.objects.filter(pk=channel.pk).update(ig_read_at=read_at, link_error="", lost_at=None)
    return stored


@jobs.handler(INSTAGRAM, every=INSTAGRAM_EVERY)
def _instagram_job(payload: dict) -> None:
    """Раз в минуту: новые сообщения Instagram. Ошибка 1 аккаунта не держит другие."""
    failed = False
    accounts = Channel.objects.filter(kind=Channel.Kind.INSTAGRAM, state=Channel.State.WORKING)
    for channel in accounts.order_by("id"):
        try:
            _read_instagram(channel)
        except instagram.InstagramError as problem:
            failed = True
            Channel.objects.filter(pk=channel.pk).update(link_error=problem.code)
            _lose(Channel.objects.filter(pk=channel.pk))
            if not problem.retry and _set_state(channel, Channel.State.FAILED):
                # Токен отозван или аккаунт сменился: чтение остановлено до нового подключения.
                record("chat.channel_state", obj=channel,
                       data={"state": channel.state, "error": problem.code})  # fmt: skip
    if failed:
        raise jobs.Failed("instagram_error")  # консоль платформы покажет ошибку задания


def qr(channel: Channel) -> bytes:
    """Картинка QR-кода для входа номера. Номер уже подключён или не запущен — ошибка."""
    if channel.kind == Channel.Kind.EMAIL:
        raise ApiProblem(422, "not_in_mail")
    if channel.kind == Channel.Kind.INSTAGRAM:
        raise ApiProblem(422, "not_in_instagram")
    try:
        text = gateway.qr_text(channel.code)
    except gateway.GatewayError as problem:
        if problem.status in (404, 409):
            raise ApiProblem(409, "qr_not_ready") from None
        raise ApiProblem(502, "gateway_down") from None
    picture = io.BytesIO()
    segno.make(text, error="m").save(picture, kind="png", scale=8, border=2)
    return picture.getvalue()


def disconnect(channel: Channel, *, actor, request=None) -> Channel:
    """Выход номера из шлюза. Диалоги и сообщения остаются в системе."""
    was = channel.state
    # Состояние меняем до запроса: событие шлюза о выходе не станет сигналом риска.
    _set_state(channel, Channel.State.STOPPED)
    if channel.kind == Channel.Kind.WHATSAPP:  # ящик и Instagram система просто не читает
        try:
            gateway.logout(channel.code)
        except gateway.GatewayError:
            _set_state(channel, was)
            raise ApiProblem(502, "gateway_down") from None
    # Номер отключил человек: это не потеря связи.
    Channel.objects.filter(pk=channel.pk).update(lost_at=None)
    channel.lost_at = None
    record("chat.channel_stopped", actor=actor, request=request, obj=channel)
    return channel


def pause(channel: Channel, reason: str, *, actor=None, request=None) -> bool:
    """Пауза номера по сигналу риска: номер не пишет первым. Ответы клиентам идут.

    Сессию номера система сама не перезапускает. Отдаёт True, если пауза новая.
    """
    now = timezone.now()
    new = Channel.objects.filter(pk=channel.pk, paused_at=None).update(
        paused_at=now, pause_reason=reason, paused_by=actor
    )
    if new:
        channel.paused_at, channel.pause_reason, channel.paused_by = now, reason, actor
        record("chat.channel_paused", actor=actor, request=request, obj=channel,
               data={"reason": reason})  # fmt: skip
    return bool(new)


def set_pause(user, channel_id: int, paused: bool, reason: str = "", *, request=None) -> Channel:
    """Паузу ставит руководитель: жалоба клиента или своя причина. Снимает владелец платформы."""
    channel = get_channel(user, channel_id)
    if paused:
        if reason not in HAND_PAUSES:
            raise ApiProblem(422, "bad_pause")
        pause(channel, reason, actor=user, request=request)
        return channel
    if not has_action(user, "chat.resume"):
        raise ApiProblem(403, "forbidden")
    was = channel.pause_reason
    lifted = (
        Channel.objects.filter(pk=channel.pk)
        .exclude(paused_at=None)
        .update(paused_at=None, pause_reason="", paused_by=None, resumed_at=timezone.now())
    )
    if lifted:
        record("chat.channel_resumed", actor=user, request=request, obj=channel,
               data={"reason": was})  # fmt: skip
    return get_channel(user, channel_id)


def lost_since(channel: Channel):
    """С какого времени номер без связи. Короткий обрыв не в счёт: номер переподключается сам."""
    lost = channel.lost_at
    return lost if lost and lost <= timezone.now() - LOST_AFTER else None


def alerts(user) -> list[Channel]:
    """Номера на паузе и без связи, которые видит человек: строки экрана «Мой день»."""
    rows = visible_channels(user).exclude(paused_at=None, lost_at=None)
    return [row for row in rows if row.paused_at or lost_since(row)]


def _lead_owner(channel: Channel):
    """Кто получает новый лид номера. Правило «по очереди» берёт того, кто ждал дольше всех.

    Тот, кто передал работу на время, лидов не получает: клиент ждал бы его из отпуска (D-302)."""
    takers = {person.pk for person in deals.people()}
    if channel.lead_rule == Channel.LeadRule.OWNER:
        owner = deals.cover(channel.owner)
        return owner if owner is not None and owner.pk in takers else None
    takers -= set(deals.away())
    if channel.lead_rule != Channel.LeadRule.TURN:
        return None
    row = (
        channel.members.select_for_update(of=("self",))
        .filter(user_id__in=takers)
        .select_related("user")
        .order_by(F("lead_at").asc(nulls_first=True), "id")
        .first()
    )
    if row is None:
        return None
    row.lead_at = timezone.now()
    row.save(update_fields=["lead_at"])
    return row.user


# --- События шлюза ---------------------------------------------------------------


def _moment(value) -> datetime:
    try:
        return datetime.fromtimestamp(int(value), UTC) if value else timezone.now()
    except TypeError, ValueError, OverflowError, OSError:
        return timezone.now()


def _drop_file(path: str):
    """Стирает файл вложения, если на него не ссылается ни 1 сообщение."""
    if path and not Message.objects.filter(media_path=path).exists():
        (Path(settings.MEDIA_ROOT) / path).unlink(missing_ok=True)


def _save_media(channel: Channel, media: dict, *, voice: bool) -> dict:
    """Забирает вложение из шлюза в папку MEDIA_ROOT. Ошибка не теряет само сообщение."""
    lost = {"media_mime": media["mime"][:120], "media_name": media["name"][:255],
            "media_error": True}  # fmt: skip
    if media["size"] > gateway.MAX_MEDIA_BYTES:
        return lost
    try:
        data, mime, name = gateway.download(channel.code, media["raw"], voice=voice)
    except gateway.GatewayError:
        return lost
    mime = (mime.split(";")[0].strip().lower() or media["mime"])[:120]
    return _store_file(channel, data, mime, (media["name"] or name)[:255])


def file_kind(mime: str) -> str:
    """Вид сообщения по типу файла: фото, видео, аудио или документ."""
    group = mime.split("/")[0]
    return group if group in ("image", "video", "audio") else "file"


def is_photo(data: bytes) -> bool:
    """Первые байты — JPG, PNG или WEBP."""
    return data.startswith(PHOTO_MAGIC) or (data[:4] == b"RIFF" and data[8:12] == b"WEBP")


def check_upload(name: str, data: bytes, *, images_only: bool = False) -> tuple[str, str]:
    """Файл от сотрудника: имя без пути и тип по расширению. Пустой и большой файл — ошибка.

    images_only: только фото (претензия). Не фото — ответ photo_bad, в том числе файл,
    у которого от фото только имя: на экране и у клиента он не открывается.
    """
    name = Path(str(name or "")).name[:255]
    mime = UPLOADS.get(Path(name).suffix.lower())
    if files.is_heic(name, data):
        raise ApiProblem(422, "photo_heic")
    if images_only and not (mime or "").startswith("image/"):
        raise ApiProblem(422, "photo_bad")
    if mime is None:
        raise ApiProblem(422, "attachment_type")
    if not data:
        raise ApiProblem(422, "file_required")
    if len(data) > MAX_UPLOAD:
        raise ApiProblem(422, "file_too_big")
    if mime.startswith("image/") and not is_photo(data):
        raise ApiProblem(422, "photo_bad")
    return name, mime


def _store_file(channel: Channel, data: bytes, mime: str, name: str) -> dict:
    """Кладёт файл в папку MEDIA_ROOT. Имя файла на диске — хеш его содержимого."""
    extension = mimetypes.guess_extension(mime) or Path(name).suffix or ".bin"
    if not re.fullmatch(r"\.[A-Za-z0-9]{1,8}", extension):
        extension = ".bin"
    digest = hashlib.sha256(data).hexdigest()
    relative = Path("channels") / channel.code / digest[:2] / f"{digest}{extension}"
    target = Path(settings.MEDIA_ROOT) / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        target.write_bytes(data)
    return {
        "media_path": relative.as_posix(),
        "media_mime": mime,
        "media_name": name,
        "media_size": len(data),
    }


def _link_client(dialog: Dialog, channel: Channel, name: str, *, create: bool = True):
    """Связывает диалог с клиентом. Нового собеседника система делает лидом.

    create=False: история чатов. Диалог получает только уже известного клиента (D-061).
    """
    if channel.kind == Channel.Kind.EMAIL:
        return _link_mail_client(dialog, channel, name)
    if channel.kind == Channel.Kind.INSTAGRAM:
        return _link_instagram_client(dialog, channel, name)
    if not dialog.phone or dialog.is_staff:
        return  # служебный диалог сотрудника: карточки клиента и лида нет (D-100)
    try:
        client = clients.find_by_phone(dialog.phone)
        if client is None and not create:
            return
        if client is None:
            card = {
                "name": name or dialog.phone,
                "contacts": [{"phone": dialog.phone, "name": name}],
            }
            try:
                client = clients.create_client(card, actor=None)
            except ApiProblem:
                # Имя в канале без букв: карточка получает телефон вместо имени.
                client = clients.create_client({**card, "name": dialog.phone}, actor=None)
            deals.open_lead(client, owner=_lead_owner(channel), source=channel.kind)
    except ApiProblem:
        return  # система не разобрала номер: диалог остаётся без карточки
    dialog.client = client


def _link_mail_client(dialog: Dialog, channel: Channel, name: str) -> None:
    """Письмо в ящик: клиент по почте. Новый отправитель — лид по правилу ящика (D-039)."""
    client = clients.find_by_email(dialog.chat_id)
    if client is None:
        card = {"name": name or dialog.chat_id, "email": dialog.chat_id}
        try:
            client = clients.create_client(card, actor=None)
        except ApiProblem:
            # Имя отправителя без букв: карточка получает адрес вместо имени.
            client = clients.create_client({**card, "name": dialog.chat_id}, actor=None)
        deals.open_lead(client, owner=_lead_owner(channel), source=channel.kind)
    dialog.client = client


def _link_instagram_client(dialog: Dialog, channel: Channel, name: str) -> None:
    """Новый собеседник Instagram — лид с карточкой по имени в Instagram (как у почты, D-039).

    Телефона и почты у собеседника Instagram нет: найти его старую карточку система не может.
    Менеджер объединяет карточки сам, если клиент уже есть.
    """
    handle = f"@{name}" if name else f"Instagram {dialog.chat_id[-6:]}"
    card = {"name": handle, "note": f"Instagram: {handle}"}
    try:
        client = clients.create_client(card, actor=None)
    except ApiProblem:
        return  # карточка не прошла проверку: диалог остаётся без карточки, он всё равно лид
    deals.open_lead(client, owner=_lead_owner(channel), source=channel.kind)
    dialog.client = client


def _find_dialog(channel: Channel, chat_id: str, phone: str, *, lock=False) -> Dialog | None:
    """Диалог собеседника на номере.

    WhatsApp даёт 1 человеку 2 адреса: с телефоном и скрытый (…@lid). Система ищет диалог
    по адресу, потом по телефону: у 1 человека 1 диалог на номере.
    """
    rows = Dialog.objects.filter(channel=channel)
    if lock:
        rows = rows.select_for_update()
    found = rows.filter(chat_id=chat_id).first()
    if found is None and phone:
        found = rows.filter(phone=phone).order_by("id").first()
    return found


def _open_dialog(channel: Channel, chat_id: str, phone: str, **fields) -> tuple[Dialog, bool]:
    """Диалог собеседника под блокировкой. Нового собеседника система записывает.

    Зовут внутри транзакции. Замок номера не даёт 2 событиям создать 2 диалога 1 человека.
    """
    dialog = _find_dialog(channel, chat_id, phone, lock=True)
    created = False
    if dialog is None:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", [DIALOG_LOCK, channel.pk])
        dialog = _find_dialog(channel, chat_id, phone, lock=True)
        if dialog is None:
            dialog = Dialog.objects.create(channel=channel, chat_id=chat_id, phone=phone, **fields)
            created = True
    if phone and not dialog.phone:
        # Шлюз назвал телефон скрытого адреса позже: диалог получает телефон.
        dialog.phone = phone
        dialog.save(update_fields=["phone"])
    return dialog, created


def handle(body: dict) -> list[str]:
    """1 запрос шлюза. Повтор запроса ничего не меняет. Отдаёт итог по каждому событию."""
    code, events = gateway.parse(storable(body))
    channel = Channel.objects.filter(code=code).first() if code else None
    if channel is None:
        return ["unknown_channel"]
    done = []
    for event in events:
        if event["type"] == "state":
            if event["phone"] and event["phone"] != channel.phone:
                channel.phone = event["phone"]
                channel.save(update_fields=["phone"])
            # Рабочий номер закрыт не из системы: устройство отключили или WhatsApp закрыл доступ.
            if event["closed"] and channel.state == Channel.State.WORKING:
                pause(channel, event["closed"])
            # Раз в 50 минут WhatsApp переподключает номер за 2–3 секунды, и шлюз пишет
            # «connecting». Номер от этого не отключился: менеджер видел отказ, а журнал получал
            # 74 записи в день (T62). Связи нет дольше — состояние запишет чтение раз в 5 минут.
            blink = event["state"] == Channel.State.QR and channel.state == Channel.State.WORKING
            if not blink and _set_state(channel, event["state"]):
                record("chat.channel_state", obj=channel, data={"state": event["state"]})
            done.append("state")
        elif event["type"] == "ack":
            Message.objects.filter(
                dialog__channel=channel,
                remote_id=event["remote_id"],
                direction=Message.Direction.OUT,
            ).update(status=event["status"])
            done.append("ack")
        elif event["type"] == "call":
            done.append(_store_call(channel, event))
        elif event["type"] in ("reaction", "edited", "deleted"):
            done.append(_change(channel, event))
        elif event["type"] == "history":
            stored = sum(
                1
                for one, row in zip(done, events[: len(done)], strict=True)
                if one == "stored" and row.get("history")
            )
            _history_step(channel, event, stored)
            done.append("history")
        else:
            done.append(_store(channel, event))
    return done


def _history_step(channel: Channel, event: dict, stored: int) -> None:
    """Ход загрузки истории чатов номера. Части приходят не по порядку: ход не идёт назад."""
    now = timezone.now()
    with transaction.atomic():
        row = Channel.objects.select_for_update().get(pk=channel.pk)
        row.history_progress = max(row.history_progress or 0, event["progress"])
        row.history_count += stored
        finished = row.history_done_at is None and (event["latest"] or row.history_progress >= 100)
        if finished:
            row.history_done_at, row.history_progress = now, 100
        row.save(update_fields=["history_progress", "history_count", "history_done_at"])
    channel.history_progress, channel.history_count = row.history_progress, row.history_count
    channel.history_done_at = row.history_done_at
    if finished:
        record("chat.history_loaded", obj=channel, data={"messages": row.history_count})
        history_loaded.send(sender=Channel, channel=channel)


def _store_call(channel: Channel, event: dict) -> str:
    """Шаг звонка собеседника: 1 звонок — 1 запись в ленте. На звонок система не отвечает."""
    if event["phone"] and event["phone"] == channel.phone:
        return "own"  # звонок с телефона самого номера — не звонок клиента
    state, sent_at = event["state"], _moment(event["sent_at"])
    with transaction.atomic():
        dialog, _ = _open_dialog(channel, event["chat_id"], event["phone"])
        if dialog.is_personal:
            return "personal"  # система не хранит события личного диалога
        message = dialog.messages.filter(remote_id=event["remote_id"]).first()
        if message is not None and message.kind != Message.Kind.CALL:
            return "duplicate"  # номер звонка совпал с номером сообщения: звонок система не пишет
        fresh = dialog.client_id is None
        if fresh:
            _link_client(dialog, channel, "")
        if message is not None:
            fields = []
            if CALL_RANK[state] > CALL_RANK[message.call_state]:
                message.call_state = state
                fields.append("call_state")
            if event["video"] and not message.call_video:
                message.call_video = True
                fields.append("call_video")
            message.save(update_fields=fields)
            if fresh and dialog.client_id is not None:
                # Шлюз назвал телефон звонящего на этом шаге: диалог получает карточку.
                dialog.save(update_fields=["client"])
            return "updated" if fields else "duplicate"
        Message.objects.create(
            dialog=dialog,
            remote_id=event["remote_id"],
            direction=Message.Direction.IN,
            origin=Message.Origin.CLIENT,
            kind=Message.Kind.CALL,
            status=Message.Status.RECEIVED,
            sent_at=sent_at,
            call_state=state,
            call_video=event["video"],
        )
        if dialog.last_at is None or sent_at >= dialog.last_at:
            dialog.last_at, dialog.last_text, dialog.last_kind = sent_at, "", Message.Kind.CALL
        dialog.unread += 1
        dialog.save()
    return "stored"


def _change(channel: Channel, event: dict) -> str:
    """Реакция, правка или удаление у всех от шлюза. Сообщения нет в системе — событие мимо."""
    with transaction.atomic():
        rows = Message.objects.select_for_update().filter(dialog__channel=channel)
        message = rows.filter(
            dialog__chat_id=event["chat_id"], remote_id=event["remote_id"]
        ).first()
        if message is None or message.dialog.is_personal:
            return "unknown_message"
        if event["type"] == "reaction":
            side = "company" if event["from_me"] else "client"
            reactions = dict(message.reactions)
            if event["emoji"]:
                reactions[side] = event["emoji"]
            else:
                reactions.pop(side, None)
            message.reactions = reactions
            message.save(update_fields=["reactions"])
            return "reaction"
        if event["type"] == "edited":
            text = event["text"][:MAX_TEXT]
            if not text or text == message.text:
                return "edited"
            if not message.edited_at:
                message.original_text = message.text
            message.text, message.edited_at = text, timezone.now()
            message.save(update_fields=["text", "original_text", "edited_at"])
            _retext_dialog(message)
            return "edited"
        # Удаление у всех: текст остаётся в системе, лента показывает метку.
        if not message.deleted:
            message.deleted = "company" if event["from_me"] else "client"
            message.deleted_at = timezone.now()
            message.save(update_fields=["deleted", "deleted_at"])
        return "deleted"


def _store(channel: Channel, event: dict) -> str:
    chat_id, remote_id, from_me = event["chat_id"], event["remote_id"], event["from_me"]
    known = _find_dialog(channel, chat_id, event["phone"])
    if known is not None and known.is_personal:
        return "personal"  # система не хранит текст и вложения личного диалога
    if known is not None and known.messages.filter(remote_id=remote_id).exists():
        return "duplicate"
    name = " ".join(event["name"].split())[:120]
    history = bool(event.get("history"))
    media = {}
    # Файл система забирает до блокировки диалога: шлюз отвечает долго.
    # Файлы истории система не забирает: их тысячи, агенту для обучения нужен текст.
    if event.get("stored_media"):
        media = event["stored_media"]  # файл письма уже лежит в папке MEDIA_ROOT
    elif event["media"] and not history:
        media = _save_media(channel, event["media"], voice=event["kind"] == "voice")
    sent_at, text = _moment(event["sent_at"]), event["text"][:MAX_TEXT]
    with transaction.atomic():
        dialog, _ = _open_dialog(channel, chat_id, event["phone"])
        verdict = ""
        if dialog.is_personal:
            verdict = "personal"
        elif dialog.messages.filter(remote_id=remote_id).exists():
            verdict = "duplicate"
        else:
            if dialog.client_id is None:
                _link_client(dialog, channel, name, create=not history)
            if name and not dialog.title:
                dialog.title = name
            # Сотрудник написал первым с телефона: сообщение получает метку «первым».
            # Части истории идут не по порядку: «первым» в истории система не определяет.
            opener = from_me and not history and openers.is_opener(dialog, sent_at)
            # Сообщение истории сотрудник уже видел в телефоне: отметку «прочитано» система
            # не шлёт.
            seen = Message.Status.READ if history else Message.Status.RECEIVED
            quoted = event.get("reply_to") or ""
            reply_to = dialog.messages.filter(remote_id=quoted).first() if quoted else None
            message = Message.objects.create(
                reply_to=reply_to,
                forwarded=bool(event.get("forwarded")),
                card=event.get("card") or {},
                dialog=dialog,
                remote_id=remote_id,
                direction=Message.Direction.OUT if from_me else Message.Direction.IN,
                origin=Message.Origin.PHONE if from_me else Message.Origin.CLIENT,
                kind=event["kind"],
                subject=(event.get("subject") or "")[:255],
                text=text,
                status=Message.Status.SENT if from_me else seen,
                sent_at=sent_at,
                opener=opener,
                due_at=sent_at if opener else None,
                history=history,
                **media,
            )
            if dialog.last_at is None or sent_at >= dialog.last_at:
                # Письмо без текста: строка диалога показывает его тему.
                dialog.last_at, dialog.last_text = sent_at, (text or message.subject)[:160]
                dialog.last_kind = event["kind"]
            # Ответ с телефона значит: сотрудник прочитал диалог. История не входит в непрочитанные.
            if not history:
                dialog.unread = 0 if from_me else dialog.unread + 1
            dialog.save()
    if verdict:
        _drop_file(media.get("media_path", ""))
        return verdict
    # Слово «стоп» из истории тоже запрет: клиент просил не писать ему первым.
    stopped = not from_me and openers.is_stop(text, letter=channel.kind == Channel.Kind.EMAIL)
    if stopped:
        _stop(dialog)
    if history:
        return "stored"  # агент не отвечает на историю, расшифровки нет: файл не забран
    _ask_transcript(message)
    if not from_me:
        if dialog.client_id is not None and not dialog.is_staff and not stopped:
            deals.asked(dialog.client_id, source=channel.kind, pick=lambda: _lead_owner(channel))
        message_received.send(sender=Message, message=message)
        push.client_wrote(dialog.pk)
    elif not dialog.messages.filter(status=Message.Status.PENDING).exists():
        # Иначе это копия сообщения, которое CRM отправляет в эту секунду: о нём скажет отправка.
        _answered(message)
    return "stored"


def _answered(message: Message) -> None:
    """Компания написала клиенту: сделка «Новый клиент» узнаёт об этом сама (D-259).

    Рассылка и уведомления CRM — не ответ: автора у них нет. Ответ с телефона автора не знает:
    отвечает ответственный за номер, как в отчётах (S51).
    """
    dialog, sender = message.dialog, message.author
    if message.origin == Message.Origin.SYSTEM and sender is None:
        return
    if message.origin == Message.Origin.PHONE:
        sender = dialog.channel.owner
    if dialog.client_id is not None and not dialog.is_staff:
        agent = message.origin == Message.Origin.AGENT
        deals.answered(dialog.client_id, by=sender, first=message.opener, agent=agent)


def _stop(dialog: Dialog, *, by=None, request=None) -> None:
    """Запись «не писать первым»: слово «стоп» собеседника или отметка сотрудника."""
    _, created = Stop.objects.get_or_create(
        contact=openers.contact(dialog), defaults={"dialog": dialog, "by": by}
    )
    if created:
        record("chat.client_stopped", actor=by, request=request, obj=dialog,
               data={"by": "employee" if by else "client"})  # fmt: skip
    clients.drop_consent(dialog.client_id)  # «стоп» снимает согласие на рассылку


def set_stop(user, dialog_id: int, stop: bool, *, request=None) -> Dialog:
    """Отметка «клиент просил не писать первым». Ставит сотрудник диалога, снимает руководитель."""
    dialog = get_dialog(user, dialog_id)
    if stop:
        _stop(dialog, by=user, request=request)
        return dialog
    if not has_action(user, "chat.numbers"):
        raise ApiProblem(403, "forbidden")
    gone, _ = Stop.objects.filter(contact=openers.contact(dialog)).delete()
    if gone:
        record("chat.stop_lifted", actor=user, request=request, obj=dialog)
    return dialog


# --- Диалоги и сообщения ---------------------------------------------------------


def dialogs(
    user,
    *,
    channel_id: int | None = None,
    query: str = "",
    kind: str = "",
    offset: int = 0,
    limit: int = PAGE,
):
    """Диалоги номеров сотрудника. kind: «leads» — лиды, «clients» — клиенты (S70), «waiting» —
    клиент ждёт ответа, дольше всех ждёт первый, «stuck» — сообщение не ушло: те же счёты, что на
    экране дня (T62).

    Лид — диалог без карточки клиента или клиент с открытой сделкой лида, как у агента.
    Личный и служебный диалог не лид и не клиент: фильтр их убирает.
    """
    rows = visible_dialogs(user)
    order = (F("last_at").desc(nulls_last=True), "-id")
    if channel_id:
        rows = rows.filter(channel_id=channel_id)
    if kind == "waiting":
        rows, order = _awaiting_answer(rows), ("last_sent", "id")
    elif kind == "stuck":
        rows = rows.filter(pk__in=_stuck_dialogs(user).values("pk"))
    elif kind:
        rows = rows.filter(is_personal=False, is_staff=False)
        lead = Q(client__isnull=True) | Q(client_id__in=deals.lead_client_ids())
        rows = rows.filter(lead) if kind == "leads" else rows.exclude(lead)
    text = one_line(query)
    if text:
        found = either(
            text,
            lambda said: (
                all_words("title", said) | clients.named(said, "client__") | Q(clients.signed(said))
            ),
        )
        if "@" in text:
            # Письмо в ящик: диалог ищется по адресу отправителя (S25).
            found |= Q(chat_id__icontains=text, channel__kind=Channel.Kind.EMAIL)
        phone = phone_like("phone", text, 3)
        if phone is not None:
            found |= phone
        rows = rows.filter(found)
    total = rows.count()
    page = rows.select_related("channel", "client").prefetch_related("client__contacts")
    return list(page.order_by(*order)[offset : offset + limit]), total


# Клиент ждёт ответа 2 часа: напоминание менеджеру (вкладка «Процессы и воронки», «Автоматика»).
ANSWER_NORM_MINUTES = 120


def _awaiting_answer(rows):
    """Диалоги, где последнее сообщение — от клиента: он ждёт ответа. last_sent — с какого времени.
    Личные и служебные диалоги не в счёт.

    Звонок, история чатов до входа номера и ответ, который не ушёл, не меняют ожидание.
    """
    last = (
        Message.objects.filter(dialog=OuterRef("pk"), history=False)
        .exclude(kind=Message.Kind.CALL)
        .exclude(direction=Message.Direction.OUT, status=Message.Status.FAILED)
        .order_by("-sent_at", "-id")
    )
    return (
        rows.filter(is_personal=False, is_staff=False)
        .annotate(
            last_direction=Subquery(last.values("direction")[:1]),
            last_sent=Subquery(last.values("sent_at")[:1]),
        )
        .filter(last_direction=Message.Direction.IN)
    )


def unheard(message_ids) -> set[int]:
    """Диалоги, где на сообщение клиента из списка никто не ответил и человек его не открыл."""
    reply = Message.objects.filter(
        dialog=OuterRef("dialog"), direction=Message.Direction.OUT, sent_at__gte=OuterRef("sent_at")
    ).exclude(status=Message.Status.FAILED)
    rows = Message.objects.filter(pk__in=message_ids, dialog__unread__gt=0,
                                  dialog__is_personal=False, dialog__is_staff=False)  # fmt: skip
    return set(rows.filter(~Exists(reply)).values_list("dialog_id", flat=True))


STUCK = (Message.Status.FAILED, Message.Status.UNSURE)
STUCK_DAYS = 30  # старше — уже история: клиенту ответили иначе или он ушёл


def _stuck(rows=None):
    """Сообщения человека, агента и автосообщения о заказе, которые не ушли (T62): причина
    приходит через минуты, когда диалог уже закрыт. Рекламы здесь нет: о ней говорит кампания.

    После отказа человек написал клиенту ещё раз, и сообщение ушло — он отказ видел."""
    later = Message.objects.filter(
        dialog=OuterRef("dialog"),
        direction=Message.Direction.OUT,
        status__in=Message.GONE,
        sent_at__gt=OuterRef("sent_at"),
    ).filter(Q(origin=Message.Origin.PHONE) | Q(author__isnull=False))
    return (
        (Message.objects.all() if rows is None else rows)
        .filter(status__in=STUCK, sent_at__gte=timezone.now() - timedelta(days=STUCK_DAYS))
        .filter(Q(author__isnull=False) | _by_crm())
        .exclude(Exists(later))
    )


def _by_crm() -> Q:
    """Написала CRM, а не человек: агент или автосообщение о заказе. Отвечает за них номер."""
    return Q(origin=Message.Origin.AGENT) | Q(notice=True)


def _stuck_dialogs(user):
    """Диалоги, где сообщение не ушло и повторить его — дело этого человека: он писал сам или
    отвечает за номер, с которого писала CRM. Кто видит все номера, видит и чужие отказы."""
    rows = _stuck()
    if not has_action(user, "chat.all"):
        rows = rows.filter(Q(author=user) | (_by_crm() & Q(dialog__channel__owner=user)))
    dialogs = visible_dialogs(user).filter(is_personal=False, is_staff=False)
    return dialogs.filter(pk__in=rows.values("dialog"))


def stuck_count(user) -> int:
    """В скольких диалогах сообщение не ушло: экран дня. Столько же строк у «Не отправлено»."""
    return _stuck_dialogs(user).count()


def stuck_states(rows) -> dict[int, str]:
    """Диалог → «failed» или «unsure»: метка строки в списке. 1 запрос на страницу."""
    found: dict[int, str] = {}
    # Личный диалог CRM не трогает: повторить сообщение в нём нельзя.
    ids = [row.pk for row in rows if not row.is_personal]
    marks = _stuck(Message.objects.filter(dialog__in=ids)).values_list("dialog_id", "status")
    for dialog_id, status in marks:
        if found.get(dialog_id) != Message.Status.FAILED:
            found[dialog_id] = status
    return found


def unanswered(user, *, limit: int = 5) -> dict:
    """Кто ждёт ответа, для экрана дня. late — сколько из них ждут дольше нормы. items — кто ждёт
    дольше всех. no_number — человек не видит ни 1 номера: ноль не значит «всем ответили»."""
    rows = _awaiting_answer(visible_dialogs(user).select_related("client"))
    edge = timezone.now() - timedelta(minutes=ANSWER_NORM_MINUTES)
    return {
        "count": rows.count(),
        "late": rows.filter(last_sent__lt=edge).count(),
        "norm_minutes": ANSWER_NORM_MINUTES,
        "no_number": not visible_channels(user).exists(),
        "items": [
            {
                "dialog_id": row.pk,
                "name": row.client.name if row.client else row.title or row.phone,
                "since": row.last_sent,
                "late": row.last_sent < edge,
            }  # fmt: skip
            for row in rows.order_by("last_sent", "id")[:limit]
        ],
    }


def listeners(dialog_id: int) -> list[int]:
    """Кого звать, когда клиент написал: менеджер клиента, если переписку он видит, иначе все
    сотрудники номера. За того, кто в отпуске, зовут его замену. Диалог уже прочитан, клиенту уже
    ответили, диалог личный — никого. Звонок не в счёт: он звонит на телефоне номера сам."""
    dialog = _awaiting_answer(Dialog.objects.filter(pk=dialog_id, unread__gt=0)).first()
    if dialog is None:
        return []
    staff = set(Member.objects.filter(channel=dialog.channel_id).values_list("user_id", flat=True))
    known = None
    if dialog.client is not None:
        owner = clients.crm_managers([dialog.client]).get(dialog.client_id)
        known = deals.cover(User.objects.filter(pk=owner, is_active=True).first())
    if known is not None and known.pk in staff:
        return [known.pk]
    return sorted(staff - set(deals.away()) or staff)


def waiting_dialogs(user) -> int:
    """Диалоги с непрочитанными сообщениями по всем номерам, которые видит сотрудник."""
    return visible_dialogs(user).filter(unread__gt=0).count()


def get_dialog(user, dialog_id: int, *, lock=False) -> Dialog:
    rows = visible_dialogs(user).select_related("channel", "client")
    if lock:
        rows = rows.select_for_update(of=("self",))
    dialog = rows.filter(pk=dialog_id).first()
    if dialog is None:
        raise ApiProblem(404, "not_found")
    return dialog


def messages(user, dialog_id: int, *, before: int | None = None) -> tuple[Dialog, list[Message]]:
    """Последние сообщения диалога: старые сверху. before — id сообщения, раньше которого читать.

    «Раньше» — по времени, как стоит лента: переписка с телефона и слитый диалог приходят позже
    своих сообщений, номер у старого больше, и его было не открыть (T62, круг 143)."""
    dialog = get_dialog(user, dialog_id)
    rows = dialog.messages.select_related("author", "reply_to__author")
    if before:
        edge = dialog.messages.filter(pk=before).values_list("sent_at", flat=True).first()
        rows = rows.filter(
            Q(sent_at__lt=edge) | Q(sent_at=edge, id__lt=before) if edge else Q(id__lt=before)
        )
    page = list(rows.order_by("-sent_at", "-id")[:PAGE])
    return dialog, page[::-1]


VOICE_KINDS = (Message.Kind.VOICE, Message.Kind.AUDIO)
# Отказ службы расшифровки: вид отказа → статус и код ответа API.
VOICE_PROBLEMS = {
    "off": (409, "transcriber_off"),
    "bad": (422, "voice_unreadable"),
    "long": (422, "voice_too_long"),
    "empty": (422, "voice_empty"),
    "busy": (503, "transcriber_busy"),
    "down": (502, "transcriber_down"),
    "auth": (502, "voice_key_rejected"),
}


def _write_transcript(message: Message, path: Path, *, actor=None, patient=True) -> Message:
    """Берёт текст у службы и пишет его в сообщение. Отказ службы: TranscribeError.

    patient — служба заданий: экран её не ждёт, служба расшифровки даёт больше времени (T30).
    actor — сотрудник: нажал кнопку или попросил черновик агента; нет — расшифровка сама."""
    text, seconds, provider = transcribe.to_text(path.read_bytes(), patient=patient)
    if not text:
        raise transcribe.TranscribeError("empty")
    message.transcript, message.transcript_error = text[:MAX_TEXT], ""
    message.save(update_fields=["transcript", "transcript_error"])
    # Журнал хранит длину звука и способ. Текст расшифровки в журнал не идёт.
    data = {"message": message.pk, "seconds": seconds, "auto": actor is None, "provider": provider}
    record("chat.voice_transcribed", actor=actor, obj=message.dialog, data=data)
    return message


def voice_view() -> dict:
    """Настройка расшифровки для консоли: выбранный способ и что готово к работе."""
    policy = transcribe.policy()
    return {
        "provider": policy.provider,
        "auto": policy.auto,
        "own_on": transcribe.own_is_on(),
        "key_set": bool(vault.get("elevenlabs_key")),
        "active": transcribe.provider(),
    }


def set_voice(changes: dict, *, actor, request=None) -> dict:
    """Правка настройки расшифровки. В запросе только те поля, которые человек меняет."""
    with transaction.atomic():
        VoicePolicy.objects.get_or_create(pk=1)
        policy = VoicePolicy.objects.select_for_update().get(pk=1)
        done = {}
        wanted = changes.get("provider")
        if wanted is not None and wanted != policy.provider:
            if wanted not in VoicePolicy.Provider.values:
                raise ApiProblem(422, "bad_provider")
            # Способ ElevenLabs без ключа не работает: сначала ключ в «Ключи и токены».
            if wanted == VoicePolicy.Provider.ELEVENLABS and not vault.get("elevenlabs_key"):
                raise ApiProblem(409, "voice_key_missing")
            policy.provider = done["provider"] = wanted
        if changes.get("auto") is not None and bool(changes["auto"]) != policy.auto:
            policy.auto = done["auto"] = bool(changes["auto"])
        if done:
            policy.updated_by = actor
            policy.save()
    if done:
        record("chat.voice_policy_changed", actor=actor, request=request, data=done)
    return voice_view()


def _voice(user, message_id: int) -> tuple[Path, Message]:
    """Голосовое сообщение, которое сотрудник видит: файл и сообщение. Не голосовое — 422."""
    path, message = media_file(user, message_id)
    if message.kind not in VOICE_KINDS:
        raise ApiProblem(422, "not_voice")
    return path, message


def transcribe_now(user, message_id: int, *, request=None) -> Message:
    """Текст голосового сразу: черновик агента ждёт его в том же запросе, что и ответ модели.
    Обычные границы времени службы (TIMEOUT). Готовый текст система не считает второй раз."""
    path, message = _voice(user, message_id)
    if message.transcript:
        return message
    try:
        return _write_transcript(message, path, actor=user, patient=False)
    except transcribe.TranscribeError as problem:
        raise ApiProblem(*VOICE_PROBLEMS.get(problem.kind, VOICE_PROBLEMS["down"])) from None


def transcribe_message(user, message_id: int, *, request=None) -> Message:
    """Расшифровка голосового по кнопке (T30): кнопка ставит задание и сразу отвечает — процесс
    сервера службу расшифровки не ждёт. Текст появится в ленте сам; отказ службы — причина в
    сообщении. Готовый текст система не считает второй раз."""
    _, message = _voice(user, message_id)
    if message.transcript:
        return message
    if not transcribe.is_on():
        raise ApiProblem(*VOICE_PROBLEMS["off"])
    # Служба заданий стоит: задание никто не возьмёт, экран говорит это сразу.
    if not jobs.alive():
        raise ApiProblem(503, "jobs_down")
    if message.transcript_error:
        message.transcript_error = ""
        message.save(update_fields=["transcript_error"])
    jobs.enqueue(TRANSCRIBE, {"message": message.pk, "actor": user.pk},
                 key=_transcript_key(message.pk))  # fmt: skip
    record("chat.voice_asked", actor=user, request=request, obj=message.dialog,
           data={"message": message.pk})  # fmt: skip
    return message


def speech_to_text(data: bytes) -> str:
    """Текст голосовой команды сотрудника. Звук система не хранит: он нужен только для текста."""
    if not data:
        raise ApiProblem(422, "file_required")
    if len(data) > MAX_VOICE:
        raise ApiProblem(422, "voice_too_big")
    if voice_format(data) is None:
        raise ApiProblem(422, "voice_format")
    try:
        text, _, _ = transcribe.to_text(data)
    except transcribe.TranscribeError as problem:
        raise ApiProblem(*VOICE_PROBLEMS.get(problem.kind, VOICE_PROBLEMS["down"])) from None
    text = " ".join(text.split())
    if not text:
        raise ApiProblem(422, "voice_empty")
    return text


def _transcript_key(message_id: int) -> str:
    return f"transcribe:{message_id}"


def _ask_transcript(message: Message) -> None:
    """Ставит голосовое в очередь расшифровки. Расшифровка выключена — заданий нет."""
    ready = transcribe.is_on() and transcribe.policy().auto
    if message.kind in VOICE_KINDS and message.media_path and ready:
        jobs.enqueue(TRANSCRIBE, {"message": message.pk}, key=_transcript_key(message.pk))


def transcribing(messages: list[Message]) -> set[int]:
    """Номера сообщений, расшифровка которых стоит в очереди или идёт.

    Служба заданий не работает: список пуст, экран оставляет кнопку «Расшифровать».
    """
    if not jobs.alive():
        return set()
    keys = {_transcript_key(row.pk): row.pk for row in messages}
    return {keys[key] for key in jobs.alive_keys(list(keys))}


@jobs.handler(TRANSCRIBE, attempts=3)
def _transcribe_job(payload: dict) -> None:
    """Расшифровка голосового в фоне. Занятая служба: повтор позже. Плохой звук: без повтора."""
    message = Message.objects.select_related("dialog").filter(pk=payload.get("message")).first()
    # Сообщение стёрто (личный диалог) или текст уже есть (сотрудник нажал кнопку): работы нет.
    if message is None or message.transcript or not message.media_path:
        return
    path = Path(settings.MEDIA_ROOT) / message.media_path
    if not path.is_file():
        raise jobs.Failed("no_file")
    actor = User.objects.filter(pk=payload["actor"]).first() if payload.get("actor") else None
    try:
        _write_transcript(message, path, actor=actor)
    except transcribe.TranscribeError as problem:
        if problem.kind == "busy":
            raise jobs.Later(timezone.now() + timedelta(seconds=BUSY_PAUSE)) from None
        code = VOICE_PROBLEMS[problem.kind][1]
        # Причина видна в ленте (T30): пока задание живо, лента пишет «Идёт расшифровка».
        message.transcript_error = code
        message.save(update_fields=["transcript_error"])
        if problem.kind == "down":
            raise jobs.Retry(code) from None  # служба не отвечает: повтор с паузой
        raise jobs.Failed(code) from None


def send_agent(dialog_id: int, text: str) -> Message:
    """Ответ агента клиенту в режиме «сам». Он идёт через очередь и темп номера, как ответ человека.

    Сообщение агента проходит те же правила: номер в режиме отправки, номер подключён,
    запрет «стоп» и пауза номера.
    """
    text = str(text or "").strip()[:MAX_TEXT]
    if not text:
        raise ApiProblem(422, "text_required")
    dialog = Dialog.objects.select_related("channel").get(pk=dialog_id)
    _check_open(dialog)
    with transaction.atomic():
        opener = openers.is_opener(dialog, timezone.now())
        message = _outgoing(None, dialog, text, origin=Message.Origin.AGENT, opener=opener)
        return _queue(message)


def send_agent_file(dialog_id: int, *, name: str, data: bytes, library_id: int) -> Message:
    """Файл из базы, который приложил агент в режиме «сам». Очередь и правила — как у текста."""
    mime = UPLOADS.get(Path(name).suffix.lower())
    if mime is None or not data or len(data) > MAX_UPLOAD:
        raise ApiProblem(422, "attachment_type")
    dialog = Dialog.objects.select_related("channel").get(pk=dialog_id)
    _check_open(dialog)
    kind = file_kind(mime)
    stored = _store_file(dialog.channel, data, mime, name)
    try:
        with transaction.atomic():
            opener = openers.is_opener(dialog, timezone.now())
            message = _outgoing(None, dialog, "", origin=Message.Origin.AGENT, opener=opener,
                                kind=kind, library_file_id=library_id, **stored)  # fmt: skip
            return _queue(message)
    except ApiProblem:
        _drop_file(stored["media_path"])
        raise


def channels_by_ids(ids: list[int]) -> list[Channel]:
    """Номера по списку номеров записей. Чужой номер записи не попадает в ответ."""
    return list(Channel.objects.filter(pk__in=ids))


# Дни недели строкой «12345»: общая проверка для номеров и рабочего времени агента.
parse_days = openers.parse_days


def human_replied(dialog: Dialog, since: datetime) -> bool:
    """Человек писал клиенту после этого времени: с телефона или из системы."""
    return (
        dialog.messages.filter(
            direction=Message.Direction.OUT,
            origin__in=(Message.Origin.PHONE, Message.Origin.SYSTEM),
            sent_at__gte=since,
        )
        .exclude(status=Message.Status.FAILED)
        .exists()
    )


def agent_may_answer(dialog: Dialog, now: datetime) -> str:
    """Причина, по которой агент молчит в диалоге. Пусто — агент может ответить.

    Агент молчит: диалог личный или служебный, диалог ведёт человек, клиент написал «стоп»,
    человек ответил клиенту за последние 12 часов.
    """
    if dialog.is_personal:
        return "personal"
    if dialog.is_staff:
        return "staff"
    if dialog.human_only:
        return "human_only"
    if openers.stopped(dialog):
        return "client_stopped"
    if human_replied(dialog, now - HUMAN_QUIET):
        return "human_replied"
    return ""


def hand_to_human(dialog: Dialog) -> None:
    """Агент передал диалог: дальше ведёт человек. Метку снимает сотрудник диалога."""
    if not dialog.human_only:
        Dialog.objects.filter(pk=dialog.pk).update(human_only=True)
        dialog.human_only = True
        record("chat.dialog_human", obj=dialog, data={"human": True, "by": "agent"})


def set_human(user, dialog_id: int, human: bool, *, request=None) -> Dialog:
    """Метка «ведёт человек»: агент не отвечает в диалоге. Ставит и снимает сотрудник диалога."""
    dialog = get_dialog(user, dialog_id)
    if dialog.human_only != bool(human):
        Dialog.objects.filter(pk=dialog.pk).update(human_only=bool(human))
        dialog.human_only = bool(human)
        record("chat.dialog_human", actor=user, request=request, obj=dialog,
               data={"human": dialog.human_only, "by": "employee"})  # fmt: skip
    return dialog


def drop_agent_queue() -> int:
    """Кнопка «Стоп» агента: сообщения агента, которые ещё не ушли, уходят из очереди."""
    waiting = list(
        Message.objects.filter(origin=Message.Origin.AGENT, status=Message.Status.QUEUED)
    )
    for message in waiting:
        gone, _ = Message.objects.filter(pk=message.pk, status=Message.Status.QUEUED).delete()
        if gone:
            for job in jobs.alive_jobs([_send_key(message.pk)]):
                jobs.cancel(job.pk)
    return len(waiting)


def history(dialog: Dialog, limit: int = 20) -> list[Message]:
    """Последние сообщения диалога для агента: старые сверху."""
    return list(dialog.messages.order_by("-sent_at", "-id")[:limit])[::-1]


def awaiting(dialog: Dialog) -> Message | None:
    """Сообщение клиента, которое ждёт ответа: последнее в диалоге и входящее. Иначе None.

    Звонок — не сообщение: на звонок отвечает человек.
    """
    last = dialog.messages.exclude(kind=Message.Kind.CALL).order_by("-sent_at", "-id").first()
    return last if last is not None and last.direction == Message.Direction.IN else None


# Сообщение ушло собеседнику: шлюз подтвердил отправку.
GONE = Message.GONE


# Изучение переписки агентом (D-063). Личный диалог агент не изучает: его текста нет в системе.


def study_total(channel_id: int) -> int:
    """Число диалогов номера, которые агент изучает: без личных и служебных."""
    return Dialog.objects.filter(channel_id=channel_id, is_personal=False, is_staff=False).count()


def study_dialogs(channel_id: int, after: int, limit: int) -> list[int]:
    """Номера диалогов номера после after по возрастанию: без личных и служебных диалогов."""
    rows = Dialog.objects.filter(channel_id=channel_id, is_personal=False, is_staff=False,
                                 pk__gt=after)  # fmt: skip
    return list(rows.order_by("pk").values_list("pk", flat=True)[:limit])


def study_dialog(dialog_id: int) -> tuple[Dialog | None, list[Message]]:
    """Диалог и все его сообщения по порядку. Личного или удалённого диалога нет: (None, [])."""
    dialog = Dialog.objects.select_related("client").filter(pk=dialog_id).first()
    if dialog is None or dialog.is_personal or dialog.is_staff:
        return None, []
    return dialog, list(dialog.messages.order_by("sent_at", "id"))


def failed_messages():
    """Номера сообщений, которые не ушли, — для условия в запросе другого модуля."""
    return Message.objects.filter(status=Message.Status.FAILED, deleted="").values("pk")


def message_states(ids) -> dict[int, str]:
    """Состояние сообщений по номерам: отправлено, доставлено, прочитано и другие.

    Удалённое у всех сообщение получает состояние deleted. Сообщения нет — номера нет в ответе.
    """
    rows = Message.objects.filter(pk__in=[pk for pk in ids if pk]).values_list(
        "pk", "status", "deleted"
    )
    return {pk: ("deleted" if deleted else status) for pk, status, deleted in rows}


def library_sent(client_id: int, file_ids) -> dict[int, datetime]:
    """Когда файл базы последний раз ушёл этому клиенту. Не ушёл — номера файла нет в ответе."""
    rows = Message.objects.filter(
        dialog__client_id=client_id,
        library_file_id__in=list(file_ids),
        direction=Message.Direction.OUT,
        deleted="",
    ).exclude(status=Message.Status.FAILED)
    return dict(rows.order_by().values_list("library_file_id").annotate(at=Max("sent_at")))


def last_message_id(channel_id: int) -> int:
    """Номер последнего сообщения номера. Сообщений нет: 0."""
    rows = Message.objects.filter(dialog__channel_id=channel_id)
    return rows.aggregate(top=Max("pk"))["top"] or 0


def client_messages(client_id: int, limit: int) -> list[Message]:
    """Последние сообщения клиента во всех его диалогах, кроме личных: старые сверху.

    Звонок — не сообщение: его нет в списке. У сообщения есть номер компании: dialog.channel.
    """
    rows = (
        Message.objects.select_related("dialog__channel")
        .filter(dialog__client_id=client_id, dialog__is_personal=False, dialog__is_staff=False)
        .exclude(kind=Message.Kind.CALL)
        .order_by("-sent_at", "-id")[:limit]
    )
    return list(rows)[::-1]


def last_contacts(client_ids) -> dict[int, datetime]:
    """Последняя переписка или звонок с клиентом (T62): клиент → время. Клиента без переписки нет.

    Исходящее идёт в счёт, только когда ушло. Личные и служебные диалоги не считаются."""
    rows = (
        Message.objects.filter(dialog__client_id__in=list(client_ids), dialog__is_personal=False,
                               dialog__is_staff=False)
        .filter(Q(direction=Message.Direction.IN) | Q(status__in=Message.GONE))
        .order_by().values_list("dialog__client_id").annotate(at=Max("sent_at"))
    )  # fmt: skip
    return dict(rows)


def client_texts(since: datetime) -> list[Message]:
    """Сообщения клиентов с карточкой с момента since для поиска вопросов о товаре (S80): текст
    или расшифровка голосового. Истории, личных и служебных диалогов нет."""
    rows = (
        Message.objects.filter(direction=Message.Direction.IN, history=False, sent_at__gte=since,
                               deleted="", dialog__client__isnull=False,
                               dialog__is_personal=False, dialog__is_staff=False)
        .exclude(text="", transcript="")
        .select_related("dialog")
    )  # fmt: skip
    return list(rows.order_by("id"))


def dialog_ids(user):
    """Диалоги номеров сотрудника: подзапрос для списков других модулей (S80). Нет права на
    диалоги или раздел «Сообщения» убран — пусто: чужой раздел текста клиента не покажет."""
    rows = visible_dialogs(user)
    return (rows if has_action(user, "chat.work") else rows.none()).values("pk")


def new_messages(channel_id: int, after: int, limit: int) -> tuple[list[int], int]:
    """Диалоги с сообщениями новее after: не больше limit сообщений по порядку.

    Отдаёт номера диалогов и номер последнего взятого сообщения: с него идёт следующий проход.
    """
    rows = list(
        Message.objects.filter(dialog__channel_id=channel_id, pk__gt=after)
        .order_by("pk")
        .values_list("pk", "dialog_id")[:limit]
    )
    return sorted({dialog for _, dialog in rows}), (rows[-1][0] if rows else after)


def reply_after(message: Message) -> Message | None:
    """Первый ответ компании после этого сообщения клиента."""
    return (
        message.dialog.messages.filter(
            direction=Message.Direction.OUT, sent_at__gte=message.sent_at, status__in=GONE
        )
        .order_by("sent_at", "id")
        .first()
    )


def _reach_options(user):
    """Номера сотрудника, с которых можно начать новый контакт."""
    return visible_channels(user).filter(kind=Channel.Kind.WHATSAPP, mode=Channel.Mode.SEND)


def _reach_channel(user, channel_id: int | None) -> Channel:
    """Номер для нового контакта: номер сотрудника с отправкой из системы."""
    options = _reach_options(user)
    if channel_id is not None:
        channel = options.filter(pk=channel_id).first()
        if channel is None:
            raise ApiProblem(404, "not_found")
        return channel
    found = list(options.order_by("id")[:2])
    if not found:
        raise ApiProblem(409, "no_sending_number")
    if len(found) > 1:
        raise ApiProblem(409, "choose_number")
    return found[0]


def follow_phones(client_id: int, phones: list[str]) -> int:
    """Телефон перешёл в карточку клиента: человек сменил место работы, или карточку завели руками.

    Диалог с ним стоял за прежней компанией: новая карточка писала «переписки нет», а долг
    прежней компании ушёл бы человеку, который в ней больше не работает (T62)."""
    rows = Dialog.objects.filter(phone__in=phones, is_personal=False, is_staff=False)
    return rows.exclude(client_id=client_id).update(client_id=client_id)


def _with_phone(phone: str):
    """Адрес телефона карточки в WhatsApp и диалоги с ним на всех номерах компании."""
    digits = CARD_PHONE.fullmatch(phone)
    if digits is None:
        raise ApiProblem(422, "no_mobile_phone")
    chat_id = f"{digits.group(1)}@s.whatsapp.net"
    return chat_id, Dialog.objects.filter(Q(phone=phone) | Q(chat_id=chat_id))


def caption_text(value) -> str:
    """Подпись к файлу, который CRM готовит сама: заказ, счёт, прайс, сертификат."""
    text = str(value or "").strip()
    if len(text) > MAX_CAPTION:
        raise ApiProblem(422, "too_long")
    return text


def recipients(user, client_id: int) -> list[dict]:
    """Кому из людей клиента уйдёт файл. numbers — номера на выбор: с человеком ещё не писали, а
    номеров у сотрудника 2 и больше. Без выбора reach отвечает choose_number, а выбрать было
    негде: окна отправки файла о номере не спрашивали."""
    options = [{"id": row.pk, "title": row.title} for row in _reach_options(user).order_by("id")]
    rows = []
    for person in clients.recipients(client_id):
        fresh = (len(options) > 1 and CARD_PHONE.fullmatch(person.phone)
                 and not _with_phone(person.phone)[1].exists())  # fmt: skip
        rows.append({
            "id": person.pk,
            "phone": person.phone,
            "name": person.name,
            "is_primary": person.is_primary,
            "numbers": options if fresh else [],
        })  # fmt: skip
    return rows


def contact_label(dialog: Dialog) -> str:
    """Подпись телефона собеседника в карточке клиента: «Айгуль, бухгалтер»."""
    if dialog.client is None or not dialog.phone:
        return ""
    rows = dialog.client.contacts.all()
    return next((row.name for row in rows if row.phone == dialog.phone), "")


def _on_card(rows):
    """Диалоги, куда CRM пишет клиенту сама: телефон человека стоит в карточке, адрес почты — тот
    же, что в ней. У Instagram нет ни того ни другого: он остаётся.

    second — не основной телефон: такой диалог идёт после основного, даже если писал последним."""
    old_mail = (
        Q(channel__kind=Channel.Kind.EMAIL)
        & ~Q(client__email="")
        & ~Q(chat_id__iexact=F("client__email"))
    )
    known = Q(phone="") | clients.on_card()
    return rows.filter(known).exclude(old_mail).annotate(second=clients.on_card(is_primary=False))


def reach(user, client_id: int, *, contact_id=None, channel_id=None, request=None):
    """Диалог для сообщения клиенту из карточки. Отдаёт диалог и признак «новый контакт».

    Телефон система берёт только из карточки клиента. С клиентом уже переписывались —
    сообщение идёт в тот диалог и с того номера. Иначе система создаёт новый контакт
    на номере сотрудника. Лимитов переписки нет (D-062): мешают только «стоп» и пауза номера.
    """
    client, contact = clients.mobile_contact(client_id, contact_id)
    chat_id, known = _with_phone(contact.phone)
    # Клиент пишет на 2 номера: из личного диалога и с номера «только чтение» сообщение не уйдёт
    # никогда, даже если там писали последними. Номер без связи — на время: выбор прежний.
    deaf = Q(is_personal=True) | ~Q(channel__mode=Channel.Mode.SEND)
    mine = (
        known.filter(channel__in=visible_channels(user))
        .select_related("channel", "client")
        .annotate(deaf=deaf)
        .order_by("deaf", F("last_at").desc(nulls_last=True), "-id")
        .first()
    )
    if mine is not None:
        if mine.is_personal:
            raise ApiProblem(409, "personal_dialog")
        return mine, False
    if known.exists():
        raise ApiProblem(409, "other_number")
    channel = _reach_channel(user, channel_id)
    with transaction.atomic():
        dialog, created = _open_dialog(
            channel,
            chat_id,
            contact.phone,
            title=(contact.name or client.name)[:120],
            client=client,
        )
    if created:
        # Журнал называет, кто начал контакт: первое сообщение идёт клиенту из карточки.
        record("chat.dialog_started", actor=user, request=request, obj=dialog,
               data={"client": client.pk, "channel": channel.pk})  # fmt: skip
    return dialog, created


def mark_read(user, dialog_id: int) -> Dialog:
    dialog = get_dialog(user, dialog_id)
    if dialog.unread:
        Dialog.objects.filter(pk=dialog.pk).update(unread=0)
        dialog.unread = 0
    return dialog


def set_personal(user, dialog_id: int, personal: bool, *, request=None) -> Dialog:
    """Метка «личный». Система стирает текст и вложения такого диалога и больше их не хранит."""
    with transaction.atomic():
        dialog = get_dialog(user, dialog_id, lock=True)
        if dialog.is_personal == bool(personal):
            return dialog
        dialog.is_personal = bool(personal)
        if dialog.is_personal:
            paths = set(dialog.messages.exclude(media_path="").values_list("media_path", flat=True))
            dialog.messages.all().delete()
            for path in paths:
                _drop_file(path)
            dialog.last_text, dialog.unread, dialog.client = "", 0, None
            dialog.last_kind = Message.Kind.TEXT
        dialog.save()
    record("chat.dialog_personal", actor=user, request=request, obj=dialog,
           data={"personal": dialog.is_personal})  # fmt: skip
    return dialog


def can_send(dialog: Dialog) -> bool:
    """Можно ли ответить из системы: номер подключён, режим «отправка», диалог не личный."""
    channel = dialog.channel
    return (
        not dialog.is_personal
        and channel.mode == Channel.Mode.SEND
        and channel.state == Channel.State.WORKING
    )


def _check_open(dialog: Dialog) -> None:
    """Система может писать в диалог: он не личный, номер в режиме «отправка» и подключён."""
    if dialog.is_personal:
        raise ApiProblem(409, "personal_dialog")
    if dialog.channel.mode != Channel.Mode.SEND:
        raise ApiProblem(409, "mirror_mode")
    if dialog.channel.state != Channel.State.WORKING:
        raise ApiProblem(409, "channel_offline")


def _open_for_reply(user, dialog_id: int) -> Dialog:
    """Диалог, в который сотрудник может ответить из системы. Иначе ошибка с причиной."""
    dialog = get_dialog(user, dialog_id)
    _check_open(dialog)
    return dialog


def _reply_target(dialog: Dialog, reply_to: int | None) -> Message | None:
    """Сообщение, на которое отвечает сотрудник: из этого диалога и уже в WhatsApp."""
    if not reply_to:
        return None
    target = dialog.messages.filter(pk=reply_to).first()
    if target is None:
        raise ApiProblem(404, "not_found")
    if target.kind == Message.Kind.CALL:
        raise ApiProblem(409, "cannot_reply")
    if target.remote_id.startswith(LOCAL):
        raise ApiProblem(409, "message_not_sent")
    return target


def typing_seconds(channel: Channel, text: str) -> float:
    """Сколько секунд собеседник видит «печатает…» перед сообщением с таким текстом."""
    if not channel.typing_on or not text or channel.kind == Channel.Kind.EMAIL:
        return 0.0
    return round(min(len(text) / channel.typing_cps, channel.typing_max), 1)


def show_seconds(channel: Channel, message: Message) -> float:
    """Пауза перед сообщением: «печатает…» для текста, «записывает аудио…» для голосового.

    Голосовое: пауза равна длине записи, но не больше предела номера.
    """
    if message.kind != Message.Kind.VOICE:
        return typing_seconds(channel, message.text)
    if not channel.typing_on:
        return 0.0
    return round(min(message.media_size / VOICE_RATE, channel.typing_max), 1)


def voice_format(data: bytes) -> tuple[str, str] | None:
    """Тип и имя файла записи по первым байтам. Чужой файл — None."""
    for magic, mime, name in VOICE_FORMATS:
        if data.startswith(magic):
            return mime, name
    return VOICE_MP4 if data[4:8] == b"ftyp" else None


def _enter(channel: Channel, message: Message, now: datetime) -> datetime:
    """Сообщение встаёт в очередь номера. Номер под блокировкой держит интервал."""
    start = max(now, channel.next_send_at or now)
    busy = show_seconds(channel, message) + channel.gap_seconds
    channel.next_send_at = start + timedelta(seconds=busy)
    channel.save(update_fields=["next_send_at"])
    jobs.enqueue(
        SEND, {"message": message.pk}, lane=channel.code, key=_send_key(message.pk), run_at=start
    )
    return start


def _queue(message: Message) -> Message:
    """Ставит сообщение в очередь номера. Лимитов переписки нет (D-062).

    Сообщение первым не идёт, только если собеседник просил «стоп» или номер на паузе.
    """
    now = timezone.now()
    with transaction.atomic():
        channel = Channel.objects.select_for_update().get(pk=message.dialog.channel_id)
        message.dialog.channel = channel
        code = openers.first_block(message.dialog) if message.opener else ""
        if code:
            raise ApiProblem(409, code)
        start = _enter(channel, message, now)
        message.due_at = start
        Message.objects.filter(pk=message.pk).update(due_at=start)
    return message


def _send_key(message_id: int) -> str:
    return f"send:{message_id}"


def _outgoing(user, dialog: Dialog, text: str, origin=Message.Origin.SYSTEM, **fields) -> Message:
    """Новое сообщение из системы: оно стоит в очереди и видно в ленте.

    Все исходящие идут через эту функцию: правила Instagram проверяет она.
    """
    _instagram_rules(dialog, text, fields)
    now = timezone.now()
    message = Message.objects.create(
        dialog=dialog,
        remote_id=f"{LOCAL}{uuid.uuid4().hex}",  # номер в канале сообщение получит после отправки
        direction=Message.Direction.OUT,
        origin=origin,
        text=text,
        status=Message.Status.QUEUED,
        author=user,
        sent_at=now,
        **fields,
    )
    # Ответ агента не значит, что человек прочитал диалог.
    seen = {"unread": 0} if origin == Message.Origin.SYSTEM else {}
    Dialog.objects.filter(pk=dialog.pk).update(
        last_at=now, last_text=text[:160], last_kind=fields.get("kind", Message.Kind.TEXT), **seen
    )
    return message


def _instagram_rules(dialog: Dialog, text: str, fields: dict) -> None:
    """Из системы в Instagram уходит только текст до 1000 знаков (D-123).

    Файл Meta берёт только по ссылке из интернета, а сервер компании закрыт для входа.
    """
    if dialog.channel.kind != Channel.Kind.INSTAGRAM:
        return
    if fields.get("media_path") or fields.get("kind", Message.Kind.TEXT) != Message.Kind.TEXT:
        raise ApiProblem(422, "not_in_instagram")
    if len(text) > instagram.MAX_TEXT:
        raise ApiProblem(422, "ig_too_long")


def reply_rules(dialog: Dialog) -> dict:
    """Что примет канал диалога: предел длины текста (None — нет) и можно ли файл."""
    if dialog.channel.kind == Channel.Kind.INSTAGRAM:
        return {"max_text": instagram.MAX_TEXT, "files": False}
    return {"max_text": None, "files": True}


def _post(user, dialog: Dialog, text: str, **fields) -> Message:
    """Сообщение из системы встаёт в очередь. Отказ правил не оставляет сообщение в ленте."""
    with transaction.atomic():
        opener = openers.is_opener(dialog, timezone.now())
        return _queue(_outgoing(user, dialog, text, opener=opener, **fields))


def send(user, dialog_id: int, text: str, *, reply_to: int | None = None,
         request=None) -> Message:  # fmt: skip
    """Ответ из системы: сообщение идёт в очередь номера. Номер в режиме «зеркало» только читает.

    reply_to — сообщение этого диалога: собеседник увидит его цитатой над ответом.
    """
    text = str(text or "").strip()
    if not text:
        raise ApiProblem(422, "text_required")
    if len(text) > MAX_TEXT:
        raise ApiProblem(422, "too_long")
    dialog = _open_for_reply(user, dialog_id)
    message = _post(user, dialog, text, reply_to=_reply_target(dialog, reply_to))
    # Журнал хранит факт отправки без текста: текст лежит в ленте диалога.
    record("chat.message_sent", actor=user, request=request, obj=dialog,
           data={"message": message.pk})  # fmt: skip
    return message


def send_file(user, dialog_id: int, *, name: str, data: bytes, caption: str = "",
              reply_to: int | None = None, library_id: int | None = None,
              request=None) -> Message:  # fmt: skip
    """Файл из системы: фото, документ, видео или аудио. Вид файла система берёт по расширению."""
    # Проверка файла общая: окно сообщений, база документов, документы заказа, фото претензии.
    caption = str(caption or "").strip()
    if len(caption) > MAX_TEXT:
        raise ApiProblem(422, "too_long")
    name, mime = check_upload(name, data)
    dialog = _open_for_reply(user, dialog_id)
    target = _reply_target(dialog, reply_to)
    kind = file_kind(mime)
    stored = _store_file(dialog.channel, data, mime, name)
    try:
        message = _post(user, dialog, caption, kind=kind, reply_to=target,
                        library_file_id=library_id, **stored)  # fmt: skip
    except ApiProblem:
        _drop_file(stored["media_path"])  # правила не пустили сообщение: файл не нужен
        raise
    # Журнал хранит вид и размер файла. Имя файла и подпись в журнал не идут.
    record("chat.file_sent", actor=user, request=request, obj=dialog,
           data={"message": message.pk, "kind": kind, "size": len(data),
                 **({"library": library_id} if library_id else {})})  # fmt: skip
    return message


def send_voice(user, dialog_id: int, *, data: bytes, reply_to: int | None = None,
               request=None) -> Message:  # fmt: skip
    """Голосовое из системы: запись с микрофона браузера. Шлюз переведёт её в голосовое WhatsApp.

    Голосовое проходит те же правила, что и текст: очередь номера, «стоп» и пауза номера.
    Своё голосовое система расшифровывает: текст виден в ленте.
    """
    if not data:
        raise ApiProblem(422, "file_required")
    if len(data) > MAX_VOICE:
        raise ApiProblem(422, "voice_too_big")
    found = voice_format(data)
    if found is None:
        raise ApiProblem(422, "voice_format")
    dialog = _open_for_reply(user, dialog_id)
    _messenger_only(dialog)
    target = _reply_target(dialog, reply_to)
    stored = _store_file(dialog.channel, data, *found)
    try:
        message = _post(user, dialog, "", kind=Message.Kind.VOICE, reply_to=target, **stored)
    except ApiProblem:
        _drop_file(stored["media_path"])  # правила не пустили сообщение: файл не нужен
        raise
    record("chat.voice_sent", actor=user, request=request, obj=dialog,
           data={"message": message.pk, "size": len(data)})  # fmt: skip
    _ask_transcript(message)
    return message


def send_contact(user, dialog_id: int, *, name: str, phone: str, company: str = "",
                 request=None) -> Message:  # fmt: skip
    """Карточка контакта: имя и мобильный телефон. Собеседник сохранит контакт в телефоне.

    Шлюз шлёт карточку без «печатает…» и без цитаты. Правила очереди номера те же.
    """
    name, company = " ".join(str(name or "").split()), " ".join(str(company or "").split())
    if not name:
        raise ApiProblem(422, "contact_name_required")
    if len(name) > MAX_CARD or len(company) > MAX_CARD:
        raise ApiProblem(422, "too_long")
    number = clients.mobile_number(phone)
    dialog = _open_for_reply(user, dialog_id)
    _messenger_only(dialog)
    card = {"contacts": [{"name": name, "phone": number, "company": company}]}
    message = _post(user, dialog, "", kind=Message.Kind.CONTACT, card=card)
    # Имя и телефон в журнал не идут: они лежат в сообщении.
    record("chat.contact_sent", actor=user, request=request, obj=dialog,
           data={"message": message.pk})  # fmt: skip
    return message


def said(message: Message) -> str:
    """Слова клиента: текст или расшифровка. Стикер — не слова: на него отвечает человек."""
    return "" if message.text == gateway.STICKER else message.text or message.transcript


def plain_text(message: Message) -> str:
    """Текст сообщения для заметки: текст, расшифровка или контакты строками."""
    text = (message.text or message.transcript).strip()
    if text or message.kind != Message.Kind.CONTACT:
        return text
    rows = (message.card or {}).get("contacts") or []
    return "\n".join(" ".join(filter(None, (row.get("name"), row.get("phone")))) for row in rows)


def _sendable_card(message: Message) -> bool:
    """Контакт можно переслать: в сообщении 1 контакт с телефоном."""
    rows = (message.card or {}).get("contacts") or []
    return len(rows) == 1 and bool(rows[0].get("phone"))


def _own_message(user, message_id: int, states: tuple) -> Message:
    """Сообщение из системы в диалоге, который человек видит, в одном из состояний."""
    message = (
        Message.objects.select_related("dialog__channel")
        .filter(
            pk=message_id,
            dialog__channel__in=visible_channels(user),
            origin__in=(Message.Origin.SYSTEM, Message.Origin.AGENT),
        )
        .first()
    )
    if message is None:
        raise ApiProblem(404, "not_found")
    if message.status not in states:
        raise ApiProblem(409, "message_not_waiting")
    return message


WAITING = (Message.Status.QUEUED, Message.Status.FAILED, Message.Status.UNSURE)


def cancel_message(user, message_id: int, *, request=None) -> None:
    """Убирает сообщение, которое не ушло: из очереди, с ошибкой или без подтверждения."""
    message = _own_message(user, message_id, WAITING)
    # Отправка могла начаться между чтением и отменой: тогда сообщение уже не ждёт.
    gone, _ = Message.objects.filter(pk=message.pk, status__in=WAITING).delete()
    if not gone:
        raise ApiProblem(409, "message_not_waiting")
    for job in jobs.alive_jobs([_send_key(message.pk)]):
        jobs.cancel(job.pk)
    _drop_file(message.media_path)
    record("chat.message_cancelled", actor=user, request=request, obj=message.dialog,
           data={"message": message.pk, "status": message.status})  # fmt: skip


def retry_message(user, message_id: int, *, request=None) -> Message:
    """Ставит в очередь снова сообщение с ошибкой или без подтверждения."""
    message = _own_message(user, message_id, (Message.Status.FAILED, Message.Status.UNSURE))
    _open_for_reply(user, message.dialog_id)
    was = message.status
    # «Стоп» или пауза номера могут не пустить сообщение первым: тогда оно остаётся как было.
    with transaction.atomic():
        moved = Message.objects.filter(pk=message.pk, status=was).update(
            status=Message.Status.QUEUED, fail_code="", sent_at=timezone.now()
        )
        if not moved:
            raise ApiProblem(409, "message_not_waiting")
        message.refresh_from_db()
        _queue(message)
    record("chat.message_retried", actor=user, request=request, obj=message.dialog,
           data={"message": message.pk, "status": was})  # fmt: skip
    return message


# --- Действия с сообщением (S29) --------------------------------------------------------------


def _seen_message(user, message_id: int) -> Message:
    """Сообщение в диалоге, который человек видит. Личный диалог система не трогает."""
    message = (
        Message.objects.select_related("dialog__channel", "dialog__client")
        .filter(pk=message_id, dialog__channel__in=visible_channels(user))
        .first()
    )
    if message is None:
        raise ApiProblem(404, "not_found")
    if message.dialog.is_personal:
        raise ApiProblem(409, "personal_dialog")
    return message


def _messenger_only(dialog: Dialog) -> None:
    """Реакция, правка, удаление у всех, голосовое и карточка контакта есть только в WhatsApp."""
    if dialog.channel.kind == Channel.Kind.EMAIL:
        raise ApiProblem(422, "not_in_mail")
    if dialog.channel.kind == Channel.Kind.INSTAGRAM:
        raise ApiProblem(422, "not_in_instagram")


def _in_whatsapp(message: Message) -> None:
    """Действие в WhatsApp: сообщение уже там. Звонок и сообщение из очереди — нет."""
    _messenger_only(message.dialog)
    if message.kind == Message.Kind.CALL:
        raise ApiProblem(409, "cannot_act_on_call")
    if message.remote_id.startswith(LOCAL):
        raise ApiProblem(409, "message_not_sent")


def _ask_gateway(action) -> None:
    """Действие в шлюзе прямо в запросе. Отказ шлюза — ошибка API, состояние в системе прежнее."""
    try:
        action()
    except gateway.GatewayError as problem:
        if problem.status:
            raise ApiProblem(502, "action_refused") from None
        raise ApiProblem(502, "gateway_down") from None


def _retext_dialog(message: Message) -> None:
    """Правка последнего сообщения меняет строку диалога в списке."""
    Dialog.objects.filter(pk=message.dialog_id, last_at=message.sent_at).update(
        last_text=message.text[:160]
    )


def _good_emoji(emoji: str) -> bool:
    """Реакция — эмодзи: символы, без букв и пробелов. Пустая строка снимает реакцию."""
    if not emoji:
        return True
    if len(emoji) > MAX_EMOJI:
        return False
    kinds = [unicodedata.category(char) for char in emoji]
    letters = any(kind[0] in "LZC" and kind != "Cf" for kind in kinds)
    # So — знак эмодзи, Me — рамка цифры-эмодзи (1️⃣).
    return not letters and any(kind in ("So", "Me") for kind in kinds)


def react(user, message_id: int, emoji: str, *, request=None) -> Message:
    """Реакция компании на сообщение. Реакция уходит в WhatsApp. Пустая снимает прошлую."""
    emoji = str(emoji or "").strip()
    if not _good_emoji(emoji):
        raise ApiProblem(422, "bad_reaction")
    message = _seen_message(user, message_id)
    _check_open(message.dialog)
    _in_whatsapp(message)
    dialog, out = message.dialog, message.direction == Message.Direction.OUT
    _ask_gateway(lambda: gateway.send_reaction(
        dialog.channel.code, dialog.chat_id, message.remote_id, out, emoji
    ))  # fmt: skip
    with transaction.atomic():
        # Событие шлюза о реакции могло прийти раньше ответа: система читает строку заново.
        message = Message.objects.select_for_update().get(pk=message.pk)
        reactions = dict(message.reactions)
        if emoji:
            reactions["company"] = emoji
        else:
            reactions.pop("company", None)
        message.reactions = reactions
        message.save(update_fields=["reactions"])
    record("chat.message_reacted", actor=user, request=request, obj=dialog,
           data={"message": message.pk, "reaction": emoji})  # fmt: skip
    return message


def edit_message(user, message_id: int, text: str, *, request=None) -> Message:
    """Правка текста компании у собеседника. Первый текст система хранит (limits.md, п. 1)."""
    text = str(text or "").strip()
    if not text:
        raise ApiProblem(422, "text_required")
    if len(text) > MAX_TEXT:
        raise ApiProblem(422, "too_long")
    message = _seen_message(user, message_id)
    _check_open(message.dialog)
    if message.direction != Message.Direction.OUT or message.kind != Message.Kind.TEXT:
        raise ApiProblem(409, "cannot_edit")
    if message.deleted:
        raise ApiProblem(409, "message_deleted")
    _in_whatsapp(message)
    if timezone.now() - message.sent_at > EDIT_WINDOW:
        raise ApiProblem(409, "edit_too_late")
    if text == message.text:
        return message
    dialog = message.dialog
    _ask_gateway(lambda: gateway.edit_text(
        dialog.channel.code, dialog.chat_id, message.remote_id, text
    ))  # fmt: skip
    with transaction.atomic():
        message = Message.objects.select_for_update().get(pk=message.pk)
        if message.text != text:
            if not message.edited_at:
                message.original_text = message.text
            message.text = text
        message.edited_at = message.edited_at or timezone.now()
        message.save(update_fields=["text", "original_text", "edited_at"])
    _retext_dialog(message)
    # Журнал хранит факт правки без текста: оба текста лежат в сообщении.
    record("chat.message_edited", actor=user, request=request, obj=dialog,
           data={"message": message.pk})  # fmt: skip
    return message


def delete_for_all(user, message_id: int, *, request=None) -> Message:
    """Удаление сообщения компании у собеседника. В системе текст остаётся с меткой."""
    message = _seen_message(user, message_id)
    _check_open(message.dialog)
    if message.direction != Message.Direction.OUT:
        raise ApiProblem(409, "cannot_delete")
    _in_whatsapp(message)
    if message.deleted:
        return message
    if timezone.now() - message.sent_at > DELETE_WINDOW:
        raise ApiProblem(409, "delete_too_late")
    dialog = message.dialog
    _ask_gateway(lambda: gateway.delete_for_all(
        dialog.channel.code, dialog.chat_id, message.remote_id
    ))  # fmt: skip
    with transaction.atomic():
        message = Message.objects.select_for_update().get(pk=message.pk)
        if not message.deleted:
            message.deleted, message.deleted_at = "company", timezone.now()
            message.save(update_fields=["deleted", "deleted_at"])
    record("chat.message_deleted", actor=user, request=request, obj=dialog,
           data={"message": message.pk})  # fmt: skip
    return message


def pin_message(user, message_id: int, on: bool, *, request=None) -> Message:
    """Закрепляет сообщение в диалоге для всех сотрудников. В диалоге не больше 3 закреплённых."""
    message = _seen_message(user, message_id)
    if message.kind == Message.Kind.CALL:
        raise ApiProblem(409, "cannot_act_on_call")
    with transaction.atomic():
        # Замок диалога: 2 сотрудника закрепляют разом — предел 3 держится.
        Dialog.objects.select_for_update().filter(pk=message.dialog_id).first()
        message = Message.objects.select_for_update().get(pk=message.pk)
        if on and message.pinned_at is None:
            pinned = list(
                Message.objects.filter(dialog_id=message.dialog_id, pinned_at__isnull=False)
                .order_by("pinned_at", "id")
                .values_list("pk", flat=True)
            )
            extra = pinned[: max(0, len(pinned) - MAX_PINS + 1)]
            Message.objects.filter(pk__in=extra).update(pinned_at=None, pinned_by=None)
            message.pinned_at, message.pinned_by = timezone.now(), user
        elif not on:
            message.pinned_at, message.pinned_by = None, None
        message.save(update_fields=["pinned_at", "pinned_by"])
    record("chat.message_pinned", actor=user, request=request, obj=message.dialog,
           data={"message": message.pk, "on": on})  # fmt: skip
    return message


def star_message(user, message_id: int, on: bool, *, request=None) -> Message:
    """Избранное: своя отметка сотрудника. Другие сотрудники её не видят."""
    message = _seen_message(user, message_id)
    if on:
        message.starred_by.add(user)
    else:
        message.starred_by.remove(user)
    record("chat.message_starred", actor=user, request=request, obj=message.dialog,
           data={"message": message.pk, "on": on})  # fmt: skip
    return message


def starred_ids(user, messages: list[Message]) -> set[int]:
    """Какие из этих сообщений человек отметил в избранном."""
    rows = Message.starred_by.through.objects.filter(
        user=user, message_id__in=[row.pk for row in messages]
    )
    return set(rows.values_list("message_id", flat=True))


def marked(user, dialog: Dialog) -> tuple[list[Message], list[Message]]:
    """Закреплённые сообщения диалога и избранное человека в нём: новые сверху."""
    rows = dialog.messages.select_related("author")
    pinned = list(rows.filter(pinned_at__isnull=False).order_by("-pinned_at", "-id")[:MAX_PINS])
    starred = list(rows.filter(starred_by=user).order_by("-sent_at", "-id")[:MAX_STARRED])
    return pinned, starred


def message_to_note(user, message_id: int, *, request=None) -> Message:
    """Текст сообщения идёт в конец заметки клиента с датой. Нужно право править клиента."""
    if not has_action(user, "clients.edit"):
        raise ApiProblem(403, "forbidden")
    message = _seen_message(user, message_id)
    if message.dialog.client_id is None:
        raise ApiProblem(409, "no_client")
    text = plain_text(message)
    if not text:
        raise ApiProblem(422, "text_required")
    stamp = timezone.localtime(message.sent_at).strftime("%d.%m.%Y %H:%M")
    clients.append_note(message.dialog.client_id, f"{stamp} {text}", actor=user, request=request)
    return message


def _forward_one(user, dialog: Dialog, row: Message) -> Message:
    """Копия сообщения в другой диалог. Файл система копирует: у копии своя ссылка на файл."""
    if row.kind == Message.Kind.CONTACT:
        return _post(user, dialog, "", kind=row.kind, card=row.card, forwarded=True)
    if not row.media_path:
        return _post(user, dialog, row.text, forwarded=True)
    try:
        data = (Path(settings.MEDIA_ROOT) / row.media_path).read_bytes()
    except OSError:
        raise ApiProblem(409, "no_file") from None
    stored = _store_file(dialog.channel, data, row.media_mime, row.media_name)
    try:
        return _post(user, dialog, row.text, kind=row.kind, forwarded=True,
                     transcript=row.transcript, **stored)  # fmt: skip
    except ApiProblem:
        _drop_file(stored["media_path"])  # правила не пустили сообщение: файл не нужен
        raise


def forward(user, message_ids: list, dialog_ids: list, *, request=None) -> list[dict]:
    """Пересылка сообщений в диалоги. Все проверки до первой отправки.

    Ответ по каждому диалогу: сколько сообщений встало в очередь и код отказа правил.
    """
    ids = list(dict.fromkeys(int(item) for item in message_ids))
    targets = list(dict.fromkeys(int(item) for item in dialog_ids))
    if not 0 < len(ids) <= MAX_FORWARD_MESSAGES or not 0 < len(targets) <= MAX_FORWARD_DIALOGS:
        raise ApiProblem(422, "bad_forward")
    rows = list(
        Message.objects.select_related("dialog")
        .filter(pk__in=ids, dialog__channel__in=visible_channels(user))
        .order_by("sent_at", "id")
    )
    if len(rows) != len(ids):
        raise ApiProblem(404, "not_found")
    for row in rows:
        if row.dialog.is_personal:
            raise ApiProblem(409, "personal_dialog")
        if row.deleted:
            raise ApiProblem(409, "message_deleted")
        contact = row.kind == Message.Kind.CONTACT
        empty = not row.text and not row.media_path and not contact
        lost = row.kind in MEDIA_KINDS and not row.media_path  # файл не забран из шлюза
        if row.kind == Message.Kind.CALL or empty or lost or (contact and not _sendable_card(row)):
            raise ApiProblem(409, "cannot_forward")
        if row.media_path and not (Path(settings.MEDIA_ROOT) / row.media_path).is_file():
            raise ApiProblem(409, "no_file")
    dialogs = [_open_for_reply(user, dialog_id) for dialog_id in targets]
    results = []
    for dialog in dialogs:
        sent, code = 0, ""
        for row in rows:
            try:
                _forward_one(user, dialog, row)
            except ApiProblem as problem:
                code = problem.code  # «стоп» или пауза номера: остальное в этот диалог не идёт
                break
            sent += 1
        results.append({"dialog": dialog.pk, "sent": sent, "error": code})
    record("chat.messages_forwarded", actor=user, request=request,
           data={"messages": ids, "dialogs": targets,
                 "sent": sum(item["sent"] for item in results)})  # fmt: skip
    return results


def _fail_message(message_id, code: str, *, unsure: bool = False) -> None:
    """Сообщение не ушло: «ошибка» с причиной. unsure: оно могло уйти — «не подтверждено»."""
    status = Message.Status.UNSURE if unsure else Message.Status.FAILED
    Message.objects.filter(
        pk=message_id, status__in=(Message.Status.QUEUED, Message.Status.PENDING)
    ).update(status=status, fail_code=code[:40])


def hold_after_restore() -> int:
    """База восстановлена из копии: очередь этой копии могла уйти до сбоя. Второй раз CRM её не
    шлёт, менеджер видит «не подтверждено» и решает сам (D-361)."""
    jobs.drop(SEND)
    waiting = (Message.Status.QUEUED, Message.Status.PENDING)
    return Message.objects.filter(status__in=waiting).update(
        status=Message.Status.UNSURE, fail_code="send_unsure"
    )


def _send_failed(payload: dict, code: str) -> None:
    """Очередь закрыла задание с ошибкой. Зависшая отправка могла пройти: «не подтверждено»."""
    pending = Message.objects.filter(
        pk=payload.get("message"), status=Message.Status.PENDING
    ).exists()
    _fail_message(payload.get("message"), code, unsure=pending)


def _mark_seen(dialog: Dialog) -> None:
    """Перед ответом система отмечает сообщения собеседника прочитанными.

    Собеседник видит: сообщение прочли, потом «печатает…», потом ответ. Отказ шлюза
    отправке не мешает: отметку система поставит со следующим сообщением.
    """
    rows = list(
        dialog.messages.filter(direction=Message.Direction.IN, status=Message.Status.RECEIVED)
        .exclude(kind=Message.Kind.CALL)  # у звонка нет отметки «прочитано»
        .order_by("-sent_at", "-id")
        .values_list("pk", "remote_id")[:SEEN_BATCH]
    )
    if not rows:
        return
    try:
        gateway.mark_read(dialog.channel.code, dialog.chat_id, [remote for _, remote in rows])
    except gateway.GatewayError:
        return
    Message.objects.filter(pk__in=[pk for pk, _ in rows]).update(status=Message.Status.READ)


def _send_mail(message: Message, dialog: Dialog, channel: Channel, data: bytes) -> None:
    """Письмо из очереди ящика: ответ отправителю с темой «Re:» и ссылкой на его письмо."""
    claimed = Message.objects.filter(pk=message.pk, status=Message.Status.QUEUED).update(
        status=Message.Status.PENDING
    )
    if not claimed:
        return  # сотрудник отменил сообщение в эту секунду
    asked = (
        dialog.messages.filter(direction=Message.Direction.IN)
        .exclude(remote_id__contains="#")
        .order_by("-sent_at", "-id")
        .first()
    )
    subject = message.subject or mail.reply_subject(asked.subject if asked else "")
    files = [(message.media_name, message.media_mime, data)] if message.media_path else []
    try:
        settings_, password = _mail_settings(channel)
        letter = mail.compose(settings_, title=channel.title, to=dialog.chat_id,
                              name=dialog.title, subject=subject or channel.title,
                              text=message.text, reply_to=asked.remote_id if asked else "",
                              files=files)  # fmt: skip
        remote_id = mail.send(settings_, password, letter)
    except mail.MailError as problem:
        if problem.code == "mail_unsure":
            # Связь оборвалась посреди письма: повтор дал бы клиенту 2 письма.
            return _fail_message(message.pk, "send_unsure", unsure=True)
        Message.objects.filter(pk=message.pk).update(status=Message.Status.QUEUED)
        if problem.retry:
            raise jobs.Retry(problem.code) from None
        raise jobs.Failed(problem.code) from None
    sent_at = timezone.now()
    with transaction.atomic():
        Message.objects.filter(pk=message.pk).update(
            remote_id=remote_id[:NUMBER_MAX], subject=subject or channel.title,
            status=Message.Status.SENT, sent_at=sent_at, fail_code="",
        )  # fmt: skip
        Channel.objects.filter(pk=channel.pk).update(last_sent_at=sent_at)
        Dialog.objects.filter(pk=dialog.pk, last_at__lt=sent_at).update(last_at=sent_at)
    _answered(message)


def _send_instagram(message: Message, dialog: Dialog, channel: Channel) -> None:
    """Текст в Instagram: «прочитано», «печатает…», потом сообщение (Send API Meta).

    Обрыв связи посреди запроса: сообщение могло уйти. Повтор дал бы клиенту 2 сообщения.
    """
    if message.media_path or message.kind != Message.Kind.TEXT:
        raise jobs.Failed("not_in_instagram")  # пересланный файл: в Instagram он не уйдёт
    claimed = Message.objects.filter(pk=message.pk, status=Message.Status.QUEUED).update(
        status=Message.Status.PENDING
    )
    if not claimed:
        return  # сотрудник отменил сообщение в эту секунду
    try:
        link, secret = _instagram_link(channel)
    except instagram.InstagramError as problem:
        Message.objects.filter(pk=message.pk).update(status=Message.Status.QUEUED)
        if problem.retry:
            raise jobs.Retry(problem.code) from None
        raise jobs.Failed(problem.code) from None
    wait = show_seconds(channel, message)
    try:
        instagram.action(link, dialog.chat_id, "mark_seen", secret)
        if wait:
            instagram.action(link, dialog.chat_id, "typing_on", secret)
    except instagram.InstagramError:
        pass  # отметки не обязательны: сообщение уходит без них
    if wait:
        time.sleep(wait)
    try:
        remote_id = instagram.send_text(link, dialog.chat_id, message.text, secret)
    except instagram.InstagramError as problem:
        if problem.code in ("ig_down", "ig_unsure"):
            return _fail_message(message.pk, "send_unsure", unsure=True)
        Message.objects.filter(pk=message.pk).update(status=Message.Status.QUEUED)
        if problem.retry:
            raise jobs.Retry(problem.code) from None
        raise jobs.Failed(problem.code) from None
    sent_at = timezone.now()
    with transaction.atomic():
        Message.objects.filter(pk=message.pk).update(
            remote_id=remote_id[:NUMBER_MAX],
            status=Message.Status.SENT,
            sent_at=sent_at,
            fail_code="",
        )
        Message.objects.filter(
            dialog=dialog, direction=Message.Direction.IN, status=Message.Status.RECEIVED
        ).update(status=Message.Status.READ)
        Channel.objects.filter(pk=channel.pk).update(last_sent_at=sent_at)
        Dialog.objects.filter(pk=dialog.pk, last_at__lt=sent_at).update(last_at=sent_at)
    _answered(message)


@jobs.handler(SEND, attempts=3, failed=_send_failed)
def _send_job(payload: dict) -> None:
    """Отправка 1 сообщения из очереди номера: «печатает…», потом сообщение."""
    message = (
        Message.objects.select_related("dialog__channel", "reply_to")
        .filter(pk=payload.get("message"))
        .first()
    )
    if message is None:
        return  # сообщение отменили
    if message.status == Message.Status.PENDING:
        # Прошлый запуск задания оборвался посреди отправки: сообщение могло уйти.
        return _fail_message(message.pk, "send_unsure", unsure=True)
    if message.status != Message.Status.QUEUED:
        return  # сообщение уже ушло
    dialog, channel = message.dialog, message.dialog.channel
    now = timezone.now()
    if channel.mode != Channel.Mode.SEND:
        raise jobs.Failed("mirror_mode")
    # Клиент написал «стоп» или номер встал на паузу, пока сообщение первым ждало в очереди.
    late = openers.first_block(dialog) if message.opener else ""
    if late:
        raise jobs.Failed(late)
    if channel.state != Channel.State.WORKING:
        if now - (message.due_at or message.sent_at) > OFFLINE_PATIENCE:
            raise jobs.Failed("channel_offline")
        raise jobs.Later(now + timedelta(seconds=OFFLINE_PAUSE))
    # Очередь стояла (служба не работала): интервал от прошлого сообщения держим всё равно.
    if channel.last_sent_at is not None:
        free_at = channel.last_sent_at + timedelta(seconds=channel.gap_seconds)
        if now < free_at:
            raise jobs.Later(free_at)
    data = b""
    if message.media_path:
        try:
            data = (Path(settings.MEDIA_ROOT) / message.media_path).read_bytes()
        except OSError:
            raise jobs.Failed("no_file") from None
    if channel.kind == Channel.Kind.EMAIL:
        return _send_mail(message, dialog, channel, data)
    if channel.kind == Channel.Kind.INSTAGRAM:
        return _send_instagram(message, dialog, channel)
    _mark_seen(dialog)
    claimed = Message.objects.filter(pk=message.pk, status=Message.Status.QUEUED).update(
        status=Message.Status.PENDING
    )
    if not claimed:
        return  # сотрудник отменил сообщение в эту секунду
    typing_ms = int(show_seconds(channel, message) * 1000)
    quoted, target = None, message.reply_to
    if target is not None and not target.remote_id.startswith(LOCAL):
        out = target.direction == Message.Direction.OUT
        quoted = gateway.quote(dialog.chat_id, target.remote_id, out, target.text)
    try:
        if message.kind == Message.Kind.VOICE:
            remote_id = gateway.send_voice(
                channel.code, dialog.chat_id, data, recording_ms=typing_ms, quoted=quoted
            )
        elif message.kind == Message.Kind.CONTACT:
            first = ((message.card or {}).get("contacts") or [{}])[0]
            remote_id = gateway.send_contact(
                channel.code, dialog.chat_id, first.get("name", ""), first.get("phone", ""),
                first.get("company", ""),
            )  # fmt: skip
        elif message.media_path:
            remote_id = gateway.send_media(
                channel.code, dialog.chat_id, kind=message.kind, mime=message.media_mime,
                name=message.media_name, data=data, caption=message.text, typing_ms=typing_ms,
                quoted=quoted,
            )  # fmt: skip
        else:
            remote_id = gateway.send_text(
                channel.code, dialog.chat_id, message.text, typing_ms=typing_ms, quoted=quoted
            )
    except gateway.GatewayError as problem:
        if problem.reachout:
            # WhatsApp запретил номеру новые чаты: сигнал риска. Сообщение не ушло.
            Message.objects.filter(pk=message.pk).update(status=Message.Status.QUEUED)
            pause(channel, Channel.Pause.REACHOUT)
            raise jobs.Failed("reachout_limit") from None
        if problem.unsure:
            # Запрос мог дойти: второй запрос дал бы клиенту 2 одинаковых сообщения.
            return _fail_message(message.pk, "send_unsure", unsure=True)
        Message.objects.filter(pk=message.pk).update(status=Message.Status.QUEUED)
        if problem.status:
            # Шлюз отклонил запрос: повтор не поможет.
            raise jobs.Failed("gateway_refused") from None
        # Шлюз не работает: повтор с паузой.
        raise jobs.Retry("gateway_down") from None
    sent_at = timezone.now()
    with transaction.atomic():
        # Событие шлюза об этом сообщении могло прийти раньше ответа шлюза: копию убираем.
        echo = Message.objects.filter(dialog=dialog, remote_id=remote_id).exclude(pk=message.pk)
        status = Message.Status.SENT
        copies = list(echo)
        for copy in copies:
            if copy.status in (Message.Status.DELIVERED, Message.Status.READ):
                status = copy.status
        echo.delete()
        Message.objects.filter(pk=message.pk).update(
            remote_id=remote_id, status=status, sent_at=sent_at, fail_code=""
        )
        Channel.objects.filter(pk=channel.pk).update(last_sent_at=sent_at)
        Dialog.objects.filter(pk=dialog.pk, last_at__lt=sent_at).update(last_at=sent_at)
    for copy in copies:
        _drop_file(copy.media_path)  # файл копии из шлюза больше не нужен
    _answered(message)


def media_file(user, message_id: int) -> tuple[Path, Message]:
    message = (
        Message.objects.filter(pk=message_id, dialog__channel__in=visible_channels(user))
        .exclude(media_path="")
        .first()
    )
    if message is None:
        raise ApiProblem(404, "not_found")
    root = Path(settings.MEDIA_ROOT).resolve()
    path = (root / message.media_path).resolve()
    if root not in path.parents or not path.is_file():
        raise ApiProblem(404, "not_found")
    return path, message


# ---------- Отчёты ----------


def new_dialogs(start, end) -> set[int]:
    """Новые обращения за период (S54): диалоги номеров, созданные за период.
    Служебные диалоги сводки — не обращения (D-100)."""
    rows = Dialog.objects.filter(created_at__date__gte=start, created_at__date__lte=end,
                                 is_personal=False, is_staff=False)  # fmt: skip
    return set(rows.values_list("pk", flat=True))


def report_messages(start, end) -> list[dict]:
    """Сообщения номеров за период по порядку времени: для времени первого ответа.

    Личные и служебные диалоги в отчёт не входят."""
    # Исходящее сообщение в отчёт идёт, только когда ушло: из очереди оно может не уйти.
    rows = (
        Message.objects.filter(sent_at__date__gte=start, sent_at__date__lte=end,
                               dialog__is_personal=False, dialog__is_staff=False)
        .filter(Q(direction=Message.Direction.IN) | Q(status__in=Message.GONE))
        .select_related("dialog__channel__owner", "dialog__client", "author")
        .order_by("dialog_id", "sent_at", "id")
    )  # fmt: skip
    found = []
    for row in rows:
        # Ответ с телефона номера автора не знает: отвечает ответственный за номер (S51).
        person = row.author or row.dialog.channel.owner
        found.append({
            "dialog_id": row.dialog_id,
            "channel_id": row.dialog.channel_id,
            "channel": row.dialog.channel.title,
            "client_id": row.dialog.client_id,
            "origin": row.origin,
            "direction": row.direction,
            "kind": row.kind,
            "call_state": row.call_state,
            "title": row.dialog.client.name if row.dialog.client else (
                row.dialog.title or row.dialog.phone or row.dialog.chat_id
            ),
            "sent_at": row.sent_at,
            "author_id": person.pk if person else None,
            "author": (person.get_full_name() or person.email) if person else "",
        })  # fmt: skip
    return found


# ---------- Рассылки (раздел «Кампании») ----------


# Метки номеров (S68): точка cat-1…4 у 4 первых номеров компании по порядку создания. Цвет
# держится за номером у всех сотрудников: менеджер видит не все номера, но цвет у номера тот же.
# 5-й номер и дальше — метка 0, «Другие»: 5-й цвет спутали бы с цветами состояния.
LABELS = 4


def labels() -> dict[int, int]:
    """Метка номера: {номер: 1…4}. Номера вне словаря — метка 0, «Другие»."""
    ids = Channel.objects.order_by("pk").values_list("pk", flat=True)[:LABELS]
    return {pk: index for index, pk in enumerate(ids, start=1)}


def first_counts(channel_ids) -> dict[int, dict]:
    """Сколько раз номер написал первым (S76): сегодня и за 7 дней, по местному времени.

    Считаются все сообщения первым: рассылки, автосообщения, сотрудник из системы и с телефона.
    Неотправленное («ошибка») не считается. Это риск номера: WhatsApp следит за новыми чатами.
    """
    today = timezone.localdate()
    day_start = timezone.make_aware(datetime.combine(today, datetime.min.time()))
    week_start = day_start - timedelta(days=6)
    rows = (
        Message.objects.filter(dialog__channel_id__in=list(channel_ids), opener=True,
                               direction=Message.Direction.OUT, sent_at__gte=week_start)
        .exclude(status=Message.Status.FAILED)
        .values_list("dialog__channel_id", "sent_at")
    )  # fmt: skip
    found = {pk: {"today": 0, "week": 0} for pk in channel_ids}
    for channel_id, sent_at in rows:
        found[channel_id]["week"] += 1
        found[channel_id]["today"] += sent_at >= day_start
    return found


# Каналы рассылок и автосообщений: WhatsApp и почта (S75, D-136). Instagram — нет.
MAILING_KINDS = (Channel.Kind.WHATSAPP, Channel.Kind.EMAIL)


def mailing_channels() -> list[dict]:
    """Номера и ящики для рассылки в режиме «чтение и отправка». Правила рассылки (D-062).

    Ящик почты делает рассылку с темой письма (S75, D-136). Instagram рассылку не делает:
    Meta пускает сообщение только в течение 24 часов после сообщения клиента.
    """
    rows = Channel.objects.filter(kind__in=MAILING_KINDS, mode=Channel.Mode.SEND)
    rows = rows.order_by("title", "id")
    return [
        {
            "id": row.pk,
            "title": row.title,
            "kind": row.kind,
            "known_limit": row.mailing_known_limit,
            # Новые номера в день (S78): первое касание из поиска компаний.
            "new_limit": row.mailing_new_limit,
            "pause_from": row.mailing_pause_from,
            "pause_to": row.mailing_pause_to,
            "hours_from": row.hours_from,
            "hours_to": row.hours_to,
            "days": row.send_days,
            "paused": row.paused_at is not None,
            "working": row.state == Channel.State.WORKING,
        }
        for row in rows
    ]


def mailing_dialogs(channel_id: int, client_ids) -> dict[int, int]:
    """Клиент → диалог номера для рассылки. Только клиенты, которые писали компании.

    Личный диалог, клиент без входящих сообщений и «стоп» в рассылку не идут (D-076, D-129)."""
    wrote = Message.objects.filter(dialog=OuterRef("pk"), direction=Message.Direction.IN)
    rows = (
        Dialog.objects.filter(channel_id=channel_id, client_id__in=list(client_ids),
                              is_personal=False, is_staff=False)
        .filter(Exists(wrote))
    )  # fmt: skip
    rows = _on_card(rows).order_by("client_id", "second", "-last_at", "-id")
    found = {}
    for dialog in rows.select_related("channel"):
        if dialog.client_id in found or openers.stopped(dialog):
            continue
        found[dialog.client_id] = dialog.pk
    return found


def send_mailing(dialog_id: int, text: str, *, wait_answer: bool = True, subject: str = "",
                 notice: bool = False) -> int:  # fmt: skip
    """Сообщение рассылки или автосообщение встаёт в очередь номера.

    Запрет («стоп», пауза номера) — ApiProblem. wait_answer: клиент ждёт ответа менеджера —
    сообщение ждёт (реклама). Сервисное сообщение о заказе идёт и в этом случае. notice — не
    реклама, а сообщение о заказе или товаре клиента: его отказ виден на экране дня."""
    dialog = Dialog.objects.select_related("channel").filter(pk=dialog_id).first()
    if dialog is None:
        raise ApiProblem(404, "not_found")
    if dialog.channel.mode != Channel.Mode.SEND:
        raise ApiProblem(409, "mirror_mode")
    # Клиент ждёт ответа: ответ менеджера важнее рекламы. Рассылка ждёт.
    if wait_answer and not openers.is_opener(dialog, timezone.now()):
        raise ApiProblem(409, "client_waiting")
    # Тема письма — только у ящика: у WhatsApp её нет (S75).
    mail_box = dialog.channel.kind == Channel.Kind.EMAIL
    extra = {"subject": subject[:255]} if subject and mail_box else {}
    with transaction.atomic():
        message = _queue(_outgoing(None, dialog, text, opener=True, notice=notice, **extra))
    return message.pk


# ---------- Утренняя сводка сотрудникам (S56, D-100) ----------


def staff_channels() -> list[dict]:
    """Номера WhatsApp, с которых может уйти сводка сотрудникам: режим «чтение и отправка»."""
    rows = Channel.objects.filter(kind=Channel.Kind.WHATSAPP, mode=Channel.Mode.SEND)
    return [
        {"id": row.pk, "title": row.title, "working": row.state == Channel.State.WORKING}
        for row in rows.order_by("title", "id")
    ]


def send_staff(channel_id: int, phone: str, title: str, text: str) -> int:
    """Сводка сотруднику с номера компании: служебный диалог и обычная очередь номера.

    Диалог служебный: нет карточки клиента, лида и ответа агента. «Стоп» сотрудника и пауза
    номера останавливают сводку, как любое первое сообщение. Отказ — ApiProblem, в ленте
    сообщения нет."""
    digits = CARD_PHONE.fullmatch(phone or "")
    if digits is None:
        raise ApiProblem(422, "bad_phone")
    channel = Channel.objects.filter(pk=channel_id, kind=Channel.Kind.WHATSAPP).first()
    if channel is None:
        raise ApiProblem(404, "not_found")
    with transaction.atomic():
        dialog, _ = _open_dialog(channel, f"{digits.group(1)}@s.whatsapp.net", phone,
                                 title=title[:120])  # fmt: skip
        dialog.channel = channel
        _check_open(dialog)
        if not dialog.is_staff:
            # Новый диалог или сотрудник уже писал на номер: диалог становится служебным.
            Dialog.objects.filter(pk=dialog.pk).update(is_staff=True, human_only=True)
            dialog.is_staff = dialog.human_only = True
        opener = openers.is_opener(dialog, timezone.now())
        message = _queue(_outgoing(None, dialog, text, opener=opener))
    return message.pk


def never_answered(phone: str) -> bool:
    """Компания уже писала этому телефону, а он ни разу не ответил (D-129: второго касания нет).

    Сообщение с ошибкой отправки не в счёт: оно не дошло до человека.
    """
    dialogs = Dialog.objects.filter(phone=phone)
    wrote = Message.objects.filter(dialog__in=dialogs, direction=Message.Direction.OUT).exclude(
        status=Message.Status.FAILED
    )
    answered = Message.objects.filter(dialog__in=dialogs, direction=Message.Direction.IN)
    return wrote.exists() and not answered.exists()


def send_first(channel_id: int, phone: str, *, title: str, text: str, client_id: int,
               actor=None) -> tuple[int, int]:  # fmt: skip
    """Первое касание из поиска компаний (S78): диалог с карточкой и сообщение в очередь номера.

    Тому, кто не ответил на прошлое первое сообщение компании, система второй раз не пишет
    (D-129). «Стоп» и пауза номера тоже не пускают сообщение. Отдаёт диалог и сообщение.
    """
    digits = CARD_PHONE.fullmatch(phone or "")
    if digits is None:
        raise ApiProblem(422, "bad_phone")
    channel = Channel.objects.filter(pk=channel_id, kind=Channel.Kind.WHATSAPP).first()
    if channel is None:
        raise ApiProblem(404, "not_found")
    with transaction.atomic():
        if never_answered(phone):
            raise ApiProblem(409, "no_second_touch")
        dialog, _ = _open_dialog(channel, f"{digits.group(1)}@s.whatsapp.net", phone,
                                 title=title[:120], client_id=client_id)  # fmt: skip
        dialog.channel = channel
        _check_open(dialog)
        if dialog.is_staff:
            raise ApiProblem(409, "staff_dialog")
        blocked = openers.first_block(dialog)
        if blocked:
            raise ApiProblem(409, blocked)
        message = _queue(_outgoing(actor, dialog, text, opener=True))
    return dialog.pk, message.pk


def dialog_channel(dialog_id: int) -> int | None:
    return Dialog.objects.filter(pk=dialog_id).values_list("channel_id", flat=True).first()


def client_dialog(client_id: int, channel_id: int | None = None) -> int | None:
    """Диалог для автосообщения клиенту: номер в режиме «чтение и отправка», клиент писал сам.

    У клиента несколько людей — пишем на основной телефон карточки, как и кнопки сотрудника.
    channel_id пусто — номер, где клиент писал последним. «Стоп» — диалога нет.
    Только номер или ящик рассылки: Instagram пускает сообщение лишь 24 часа после клиента."""
    wrote = Message.objects.filter(dialog=OuterRef("pk"), direction=Message.Direction.IN)
    rows = Dialog.objects.filter(client_id=client_id, is_personal=False, is_staff=False,
                                 channel__mode=Channel.Mode.SEND,
                                 channel__kind__in=MAILING_KINDS).filter(Exists(wrote))  # fmt: skip
    if channel_id is not None:
        rows = rows.filter(channel_id=channel_id)
    for dialog in _on_card(rows).order_by("second", "-last_at", "-id"):
        if not openers.stopped(dialog):
            return dialog.pk
    return None


def client_stopped(client_id: int) -> bool:
    """Клиент просил не писать ему: «стоп» стоит хотя бы у 1 его диалога."""
    rows = Dialog.objects.filter(client_id=client_id, is_personal=False, is_staff=False)
    return any(openers.stopped(row) for row in rows)


def stopped_at(client_id: int) -> datetime | None:
    """Когда клиент последний раз просил не писать ему. Не просил — None."""
    rows = Dialog.objects.filter(client_id=client_id, is_personal=False, is_staff=False)
    asked = Stop.objects.filter(contact__in={openers.contact(row) for row in rows})
    return asked.aggregate(last=Max("created_at"))["last"]


def replied_after(pairs) -> set[int]:
    """Диалоги, где клиент написал после рассылки. pairs — (диалог, время рассылки).

    1 запрос на всю кампанию: последнее входящее каждого диалога сравнивается с его рассылкой."""
    since = dict(pairs)
    if not since:
        return set()
    last = (
        Message.objects.filter(dialog_id__in=list(since), direction=Message.Direction.IN,
                               sent_at__gt=min(since.values()))
        .values("dialog_id").annotate(last=Max("sent_at")).order_by()
    )  # fmt: skip
    return {row["dialog_id"] for row in last if row["last"] > since[row["dialog_id"]]}


def stopped_since(pairs) -> set[int]:
    """Диалоги, где собеседник написал «стоп» после рассылки: отписка."""
    since = dict(pairs)
    if not since:
        return set()
    contacts = {}
    for dialog in Dialog.objects.filter(pk__in=list(since)):
        contacts.setdefault(openers.contact(dialog), []).append(dialog.pk)
    found = set()
    for contact, moment in Stop.objects.filter(contact__in=list(contacts)).values_list(
        "contact", "created_at"
    ):
        found.update(pk for pk in contacts[contact] if moment > since[pk])
    return found


def lead_dialogs(rows) -> set[int]:
    """Диалоги-лиды из списка: строка ставит метку «Лид» (S70)."""
    leads = deals.lead_ids(row.client_id for row in rows if row.client_id)
    return {
        row.pk
        for row in rows
        if not row.is_personal
        and not row.is_staff
        and (row.client_id is None or row.client_id in leads)
    }


def client_wrote_since(client_id: int, since) -> bool:
    """Клиент написал компании после since (S103): условие шага цепочки «клиент не ответил»."""
    return Message.objects.filter(dialog__client_id=client_id, direction=Message.Direction.IN,
                                  sent_at__gt=since).exists()  # fmt: skip
