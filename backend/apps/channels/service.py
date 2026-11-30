"""Каналы общения: номера, диалоги, сообщения. Другие модули зовут только этот файл."""

import hashlib
import io
import mimetypes
import re
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import segno
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from apps.accounts.permissions import has_action
from apps.audit.service import record
from apps.clients import service as clients
from apps.deals import service as deals
from apps.jobs import service as jobs
from apps.vault import service as vault
from config.errors import ApiProblem

from . import gateway, transcribe
from .models import Channel, Dialog, Member, Message, VoicePolicy

User = get_user_model()
PAGE = 50
MAX_TEXT = 4000
# Фоновое задание: расшифровка голосового сразу после его прихода.
TRANSCRIBE = "channels.transcribe"
BUSY_PAUSE = 20  # секунд до повтора, когда служба расшифровки занята другим сообщением
MAX_UPLOAD = 16 * 1024 * 1024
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


# --- Номера ---------------------------------------------------------------------


def visible_channels(user):
    """Номера, которые видит человек: все или те, где он сотрудник номера."""
    rows = Channel.objects.select_related("owner").prefetch_related("members__user")
    return rows if has_action(user, "chat.all") else rows.filter(members__user=user)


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


def _set_state(channel: Channel, state: str) -> bool:
    if channel.state == state:
        return False
    channel.state, channel.state_at = state, timezone.now()
    channel.save(update_fields=["state", "state_at"])
    return True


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
    with transaction.atomic():
        channel = Channel(title=title, owner=owner, lead_rule=rule, created_by=actor,
                          code=f"new-{uuid.uuid4().hex[:16]}")  # fmt: skip
        _check_rule(channel, members)
        channel.save()
        # Код номера = имя номера в шлюзе. База не выдаёт 1 id дважды: коды не повторяются.
        channel.code = f"wa{channel.pk}"
        channel.save(update_fields=["code"])
        _set_members(channel, members)
    record("chat.channel_created", actor=actor, request=request, obj=channel,
           data={"code": channel.code, "owner": owner.pk if owner else None,
                 "members": [user.pk for user in members], "lead_rule": rule})  # fmt: skip
    return channel


def update_channel(channel_id: int, changes: dict, *, actor, request=None) -> Channel:
    """Название, сотрудники, ответственный, правило лидов. Режим меняет владелец платформы."""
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
        members = _people(changes["member_ids"]) if "member_ids" in changes else before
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
        if done:
            _check_rule(channel, members)
            channel.save()
            _set_members(channel, members)
    if done:
        record("chat.channel_changed", actor=actor, request=request, obj=channel, data=done)
    return channel


def connect(channel: Channel, *, actor, request=None) -> Channel:
    """Запускает сессию номера в шлюзе. После этого шлюз отдаёт QR-код."""
    try:
        state = gateway.start(channel.code)
    except gateway.GatewayError:
        raise ApiProblem(502, "gateway_down") from None
    _set_state(channel, state)
    record("chat.channel_started", actor=actor, request=request, obj=channel, data={"state": state})
    return channel


def refresh(channel: Channel) -> Channel:
    """Читает состояние номера из шлюза. Подключённый номер получает свой телефон."""
    try:
        state = gateway.state(channel.code)
        if state == Channel.State.WORKING and not channel.phone:
            phone = gateway.me(channel.code)
            if phone:
                channel.phone = phone
                channel.save(update_fields=["phone"])
    except gateway.GatewayError:
        raise ApiProblem(502, "gateway_down") from None
    _set_state(channel, state)
    return channel


def qr(channel: Channel) -> bytes:
    """Картинка QR-кода для входа номера. Номер уже подключён или не запущен — ошибка."""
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
    try:
        gateway.logout(channel.code)
    except gateway.GatewayError:
        raise ApiProblem(502, "gateway_down") from None
    _set_state(channel, Channel.State.STOPPED)
    record("chat.channel_stopped", actor=actor, request=request, obj=channel)
    return channel


def _lead_owner(channel: Channel):
    """Кто получает новый лид номера. Правило «по очереди» берёт того, кто ждал дольше всех."""
    takers = {person.pk for person in deals.people()}
    if channel.lead_rule == Channel.LeadRule.OWNER:
        return channel.owner if channel.owner_id in takers else None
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
    except (TypeError, ValueError, OverflowError, OSError):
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


def _link_client(dialog: Dialog, channel: Channel, name: str):
    """Связывает диалог с клиентом. Нового собеседника система делает лидом."""
    if not dialog.phone:
        return
    try:
        client = clients.find_by_phone(dialog.phone)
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


def handle(body: dict) -> list[str]:
    """1 запрос шлюза. Повтор запроса ничего не меняет. Отдаёт итог по каждому событию."""
    code, events = gateway.parse(body)
    channel = Channel.objects.filter(code=code).first() if code else None
    if channel is None:
        return ["unknown_channel"]
    done = []
    for event in events:
        if event["type"] == "state":
            if event["phone"] and event["phone"] != channel.phone:
                channel.phone = event["phone"]
                channel.save(update_fields=["phone"])
            if _set_state(channel, event["state"]):
                record("chat.channel_state", obj=channel, data={"state": event["state"]})
            done.append("state")
        elif event["type"] == "ack":
            Message.objects.filter(
                dialog__channel=channel,
                remote_id=event["remote_id"],
                direction=Message.Direction.OUT,
            ).update(status=event["status"])
            done.append("ack")
        else:
            done.append(_store(channel, event))
    return done


def _store(channel: Channel, event: dict) -> str:
    chat_id, remote_id, from_me = event["chat_id"], event["remote_id"], event["from_me"]
    known = Dialog.objects.filter(channel=channel, chat_id=chat_id).first()
    if known is not None and known.is_personal:
        return "personal"  # система не хранит текст и вложения личного диалога
    if known is not None and known.messages.filter(remote_id=remote_id).exists():
        return "duplicate"
    name = " ".join(event["name"].split())[:120]
    media = {}
    # Файл система забирает до блокировки диалога: шлюз отвечает долго.
    if event["media"]:
        media = _save_media(channel, event["media"], voice=event["kind"] == "voice")
    sent_at, text = _moment(event["sent_at"]), event["text"][:MAX_TEXT]
    with transaction.atomic():
        dialog, _ = Dialog.objects.select_for_update().get_or_create(
            channel=channel,
            chat_id=chat_id,
            defaults={"phone": event["phone"], "title": name},
        )
        verdict = ""
        if dialog.is_personal:
            verdict = "personal"
        elif dialog.messages.filter(remote_id=remote_id).exists():
            verdict = "duplicate"
        else:
            if dialog.client_id is None:
                _link_client(dialog, channel, name)
            if name and not dialog.title:
                dialog.title = name
            message = Message.objects.create(
                dialog=dialog,
                remote_id=remote_id,
                direction=Message.Direction.OUT if from_me else Message.Direction.IN,
                origin=Message.Origin.PHONE if from_me else Message.Origin.CLIENT,
                kind=event["kind"],
                text=text,
                status=Message.Status.SENT if from_me else Message.Status.RECEIVED,
                sent_at=sent_at,
                **media,
            )
            if dialog.last_at is None or sent_at >= dialog.last_at:
                dialog.last_at, dialog.last_text = sent_at, text[:160]
            # Ответ с телефона значит: сотрудник прочитал диалог.
            dialog.unread = 0 if from_me else dialog.unread + 1
            dialog.save()
    if verdict:
        _drop_file(media.get("media_path", ""))
        return verdict
    _ask_transcript(message)
    return "stored"


# --- Диалоги и сообщения ---------------------------------------------------------


def dialogs(user, *, channel_id: int | None = None, query: str = "", offset: int = 0):
    rows = Dialog.objects.filter(channel__in=visible_channels(user)).select_related(
        "channel", "client"
    )
    if channel_id:
        rows = rows.filter(channel_id=channel_id)
    text = " ".join(query.split())
    if text:
        digits = "".join(ch for ch in text if ch.isdigit())
        found = Q(title__icontains=text) | Q(client__name__icontains=text)
        if len(digits) >= 3:
            found |= Q(phone__contains=digits)
        rows = rows.filter(found)
    total = rows.count()
    page = rows.order_by(F("last_at").desc(nulls_last=True), "-id")[offset : offset + PAGE]
    return list(page), total


def get_dialog(user, dialog_id: int, *, lock=False) -> Dialog:
    rows = Dialog.objects.filter(channel__in=visible_channels(user)).select_related(
        "channel", "client"
    )
    if lock:
        rows = rows.select_for_update(of=("self",))
    dialog = rows.filter(pk=dialog_id).first()
    if dialog is None:
        raise ApiProblem(404, "not_found")
    return dialog


def messages(user, dialog_id: int, *, before: int | None = None) -> tuple[Dialog, list[Message]]:
    """Последние сообщения диалога: старые сверху. before — id, раньше которого читать."""
    dialog = get_dialog(user, dialog_id)
    rows = dialog.messages.select_related("author")
    if before:
        rows = rows.filter(id__lt=before)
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


def _write_transcript(message: Message, path: Path, *, actor=None, request=None) -> Message:
    """Берёт текст у службы и пишет его в сообщение. Отказ службы: TranscribeError."""
    # Служба заданий (actor нет) не держит экран: служба расшифровки даёт ей больше времени.
    text, seconds, provider = transcribe.to_text(path.read_bytes(), patient=actor is None)
    if not text:
        raise transcribe.TranscribeError("empty")
    message.transcript = text[:MAX_TEXT]
    message.save(update_fields=["transcript"])
    # Журнал хранит длину звука и способ. Текст расшифровки в журнал не идёт.
    data = {"message": message.pk, "seconds": seconds, "auto": actor is None, "provider": provider}
    record("chat.voice_transcribed", actor=actor, request=request, obj=message.dialog, data=data)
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
        transcribe.policy()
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


def transcribe_message(user, message_id: int, *, request=None) -> Message:
    """Текст голосового сообщения по кнопке. Готовый текст система не считает второй раз."""
    path, message = media_file(user, message_id)
    if message.kind not in VOICE_KINDS:
        raise ApiProblem(422, "not_voice")
    if message.transcript:
        return message
    try:
        return _write_transcript(message, path, actor=user, request=request)
    except transcribe.TranscribeError as problem:
        raise ApiProblem(*VOICE_PROBLEMS.get(problem.kind, VOICE_PROBLEMS["down"])) from None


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
    try:
        _write_transcript(message, path)
    except transcribe.TranscribeError as problem:
        if problem.kind == "busy":
            raise jobs.Later(timezone.now() + timedelta(seconds=BUSY_PAUSE)) from None
        code = VOICE_PROBLEMS[problem.kind][1]
        if problem.kind == "down":
            raise jobs.Retry(code) from None  # служба не отвечает: повтор с паузой
        raise jobs.Failed(code) from None


def history(dialog: Dialog, limit: int = 20) -> list[Message]:
    """Последние сообщения диалога для агента: старые сверху."""
    return list(dialog.messages.order_by("-sent_at", "-id")[:limit])[::-1]


def awaiting(dialog: Dialog) -> Message | None:
    """Сообщение клиента, которое ждёт ответа: последнее в диалоге и входящее. Иначе None."""
    last = dialog.messages.order_by("-sent_at", "-id").first()
    return last if last is not None and last.direction == Message.Direction.IN else None


def reply_after(message: Message) -> Message | None:
    """Первый ответ компании после этого сообщения клиента."""
    return (
        message.dialog.messages.filter(
            direction=Message.Direction.OUT, sent_at__gte=message.sent_at
        )
        .order_by("sent_at", "id")
        .first()
    )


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


def _open_for_reply(user, dialog_id: int) -> Dialog:
    """Диалог, в который сотрудник может ответить из системы. Иначе ошибка с причиной."""
    dialog = get_dialog(user, dialog_id)
    if dialog.is_personal:
        raise ApiProblem(409, "personal_dialog")
    if dialog.channel.mode != Channel.Mode.SEND:
        raise ApiProblem(409, "mirror_mode")
    if dialog.channel.state != Channel.State.WORKING:
        raise ApiProblem(409, "channel_offline")
    return dialog


def send(user, dialog_id: int, text: str, *, request=None) -> Message:
    """Ответ из системы. Номер в режиме «зеркало» только читает."""
    text = str(text or "").strip()
    if not text:
        raise ApiProblem(422, "text_required")
    if len(text) > MAX_TEXT:
        raise ApiProblem(422, "too_long")
    dialog = _open_for_reply(user, dialog_id)
    try:
        remote_id = gateway.send_text(dialog.channel.code, dialog.chat_id, text)
    except gateway.GatewayError:
        raise ApiProblem(502, "gateway_down") from None
    now = timezone.now()
    message, _ = Message.objects.get_or_create(
        dialog=dialog,
        remote_id=remote_id,
        defaults={
            "direction": Message.Direction.OUT,
            "origin": Message.Origin.SYSTEM,
            "text": text,
            "status": Message.Status.SENT,
            "author": user,
            "sent_at": now,
        },
    )
    # Вебхук мог прийти раньше ответа шлюза: тогда сообщение уже есть как «с телефона».
    if message.origin != Message.Origin.SYSTEM:
        message.origin, message.author = Message.Origin.SYSTEM, user
        message.save(update_fields=["origin", "author"])
    Dialog.objects.filter(pk=dialog.pk).update(last_at=now, last_text=text[:160], unread=0)
    # Журнал хранит факт отправки без текста: текст лежит в ленте диалога.
    record("chat.message_sent", actor=user, request=request, obj=dialog,
           data={"message": message.pk})  # fmt: skip
    return message


def send_file(user, dialog_id: int, *, name: str, data: bytes, caption: str = "",
              request=None) -> Message:  # fmt: skip
    """Файл из системы: фото, документ, видео или аудио. Вид файла система берёт по расширению."""
    caption = str(caption or "").strip()
    if len(caption) > MAX_TEXT:
        raise ApiProblem(422, "too_long")
    name = Path(str(name or "")).name[:255]
    mime = UPLOADS.get(Path(name).suffix.lower())
    if mime is None:
        raise ApiProblem(422, "attachment_type")
    if not data:
        raise ApiProblem(422, "file_required")
    if len(data) > MAX_UPLOAD:
        raise ApiProblem(422, "file_too_big")
    dialog = _open_for_reply(user, dialog_id)
    kind = mime.split("/")[0] if mime.split("/")[0] in ("image", "video", "audio") else "file"
    try:
        remote_id = gateway.send_media(dialog.channel.code, dialog.chat_id, kind=kind, mime=mime,
                                       name=name, data=data, caption=caption)  # fmt: skip
    except gateway.GatewayError:
        raise ApiProblem(502, "gateway_down") from None
    now = timezone.now()
    stored = _store_file(dialog.channel, data, mime, name)
    message, _ = Message.objects.update_or_create(
        dialog=dialog,
        remote_id=remote_id,
        defaults={
            "direction": Message.Direction.OUT,
            "origin": Message.Origin.SYSTEM,
            "kind": kind,
            "text": caption,
            "status": Message.Status.SENT,
            "author": user,
            "sent_at": now,
            **stored,
        },
    )
    Dialog.objects.filter(pk=dialog.pk).update(last_at=now, last_text=caption[:160], unread=0)
    # Журнал хранит вид и размер файла. Имя файла и подпись в журнал не идут.
    record("chat.file_sent", actor=user, request=request, obj=dialog,
           data={"message": message.pk, "kind": kind, "size": len(data)})  # fmt: skip
    return message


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
