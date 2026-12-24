"""Запись в журнал действий. Каждый модуль пишет в журнал только через record()."""

import ipaddress

from django.conf import settings
from django.db.models import CharField, Max, Q
from django.db.models.functions import Cast

from apps.accounts.permissions import sections_of

from .models import AuditLog

# Имя — подпись в строке журнала: урок агента и задача бывают длиной в абзац.
NAME_LENGTH = 120
# Чем назвать запись модуля: «clients.client» → модель, поля имени, запасное поле, разделитель,
# кому видно имя.
KINDS: dict[str, tuple] = {}
USER = settings.AUTH_USER_MODEL.lower()
# Имя без тайны: сотрудник и товар.
EVERYONE = None


def named(model, *fields: str, seen, rows=None, instead: tuple = (), sep: str = " · ") -> None:
    """Модуль говорит журналу, как назвать свою запись словами (D-238).

    «Клиент № 114» человеку ничего не говорит: номеров клиентов на экранах нет.
    instead — чем назвать запись без имени, по порядку: имя собеседника, потом его телефон.
    Выражение вместо поля даёт код, который знает экран: поиск его не смотрит.
    seen — кому видна сама запись: EVERYONE или разделы, хватает 1 из них.
    rows — функция (человек) → записи, которые он видит в своём разделе. Пусто — видит все.
    Журнал не показывает имя того, что человеку закрыто: там остаётся номер."""
    seen = {seen} if isinstance(seen, str) else seen and set(seen)
    KINDS[model._meta.label_lower] = (model, fields, instead, sep, (seen, rows))


def _seen(kind: str, user):
    """Записи вида, которые видит user. Раздела нет — пусто, даже если запись его собственная."""
    model, *_, (seen, rows) = KINDS[kind]
    if seen is not EVERYONE and not seen & sections_of(user):
        return model._base_manager.none()
    return rows(user) if rows else model._base_manager.all()


def names(kind: str, ids, user) -> dict[int, str]:
    """Имена записей 1 вида: 1 запрос на список. Вида или имени нет — номера в ответе нет."""
    if kind not in KINDS or not ids:
        return {}
    _, fields, instead, sep, _ = KINDS[kind]
    found = {}
    rows = _seen(kind, user).filter(pk__in=ids).values_list("pk", *fields, *instead)
    for pk, *values in rows:
        own, spare = values[: len(fields)], values[len(fields) :]
        name = sep.join(filter(None, own)) or next(filter(None, spare), "")
        if name:
            found[pk] = name if len(name) <= NAME_LENGTH else name[: NAME_LENGTH - 1] + "…"
    return found


def matching(text: str, user) -> Q:
    """Записи журнала о том, чьё имя содержит все слова text, и действия такого сотрудника."""
    rows = Q()
    for kind, (_, fields, instead, _, _) in KINDS.items():
        texts = [field for field in (*fields, *instead) if isinstance(field, str)]
        match = Q()
        for word in text.split():
            one = Q()
            for field in texts:
                one |= Q(**{f"{field}__folded": word})
            match &= one
        found = _seen(kind, user).filter(match)
        keys = found.annotate(audit_key=Cast("pk", CharField())).values("audit_key")
        rows |= Q(object_type=kind, object_id__in=keys)
        if kind == USER:
            rows |= Q(actor__in=found.values("pk"))
    return rows


def client_ip(request) -> str | None:
    """Адрес клиента. Заголовку X-Forwarded-For система верит только за Caddy."""
    if request is None:
        return None
    raw = request.META.get("REMOTE_ADDR", "")
    if settings.TRUST_PROXY_HEADERS:
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
        if forwarded:
            raw = forwarded.split(",")[0]
    try:
        return str(ipaddress.ip_address(raw.strip()))
    except ValueError:
        return None


def record(action: str, *, actor=None, request=None, obj=None, data: dict | None = None):
    """Добавляет 1 запись. Не передавайте в data пароли, ключи и токены."""
    later = getattr(actor, "view_log", None)
    if later is not None:
        # Просмотр чужого экрана (S96): база закрыта на запись. Строку запишет viewing.respond()
        # после запроса — от имени того, кто смотрит.
        later.append({"action": action, "obj": obj, "data": data or {}})
        return None
    if actor is not None and not getattr(actor, "is_authenticated", False):
        actor = None
    return AuditLog.objects.create(
        action=action,
        actor=actor,
        actor_email=getattr(actor, "email", "") or "",
        object_type=obj._meta.label_lower if obj is not None else "",
        object_id=str(obj.pk) if obj is not None else "",
        data=data or {},
        ip=client_ip(request),
    )


def events(actions, since) -> list[dict]:
    """Записи журнала с нужными кодами после since: код, сотрудник, адрес, время, данные."""
    rows = AuditLog.objects.filter(action__in=list(actions), created_at__gt=since).order_by("id")
    return list(rows.values("action", "actor_email", "ip", "created_at", "data"))


def marked(actions, model, ids, key: str) -> set[int]:
    """Номера объектов, у которых в журнале есть запись с 1 из кодов actions и отметкой key."""
    rows = AuditLog.objects.filter(
        action__in=list(actions),
        object_type=model._meta.label_lower,
        object_id__in=[str(pk) for pk in ids],
        data__has_key=key,
    )
    return {int(pk) for pk in rows.values_list("object_id", flat=True)}


def last_at(model, ids, rules):
    """Время последней записи об объектах ids. rules — (код, данные, которые в записи есть)."""
    fit = Q(pk__in=[])
    for action, data in rules:
        fit |= Q(action=action, data__contains=data)
    rows = AuditLog.objects.filter(
        fit, object_type=model._meta.label_lower, object_id__in=[str(pk) for pk in ids]
    )
    return rows.aggregate(last=Max("created_at"))["last"]


def history(obj, limit: int = 100) -> list[AuditLog]:
    """Записи журнала об 1 объекте: новые сверху."""
    rows = AuditLog.objects.filter(object_type=obj._meta.label_lower, object_id=str(obj.pk))
    return list(rows.select_related("actor").order_by("-id")[:limit])
