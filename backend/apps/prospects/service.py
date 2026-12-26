"""Поиск компаний (S78, D-139): критерии с историей, файл 2ГИС, оценка, дубли, первое касание.

Источник — файл компаний (выгрузка 2ГИС или CSV). Компания из файла получает оценку по
текущей версии критериев. Компания, которая уже есть в базе, в первое касание не идёт.
Первое касание — 1 сообщение с номера WhatsApp в лимит «новые номера в день». Тому, кто
не ответил на первое сообщение компании, система второй раз не пишет (D-129).
"""

import math
from decimal import ROUND_HALF_UP, Decimal

from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.utils import timezone

from apps.accounts.permissions import has_action
from apps.audit.service import named, record
from apps.channels import service as channels
from apps.clients import service as clients
from apps.deals import service as deals
from apps.orders import service as orders
from config.errors import ApiProblem
from config.text import all_words, either, one_line, phone_like

from . import source
from .models import Criteria, CriteriaVersion, Prospect

# Чем журнал действий называет записи модуля (D-238).
named(Criteria, "name", seen="clients")
named(Prospect, "name", seen="clients")

PAGE = 50
MAX_TOUCH = 50  # компаний в 1 нажатии «Написать первым»
MAX_TEXT = 1000
SITE_MAX = 200  # адрес сайта в карточке клиента: длинный не режем, обрезанный не откроется
NAME_MARK = "{название}"
REASONS = ("city", "rubric", "rating", "reviews", "followers", "branches", "no_whatsapp")


def _need(user, action: str) -> None:
    if not has_action(user, action):
        raise ApiProblem(403, "forbidden")


def _words(text: str) -> list[str]:
    parts = (" ".join(item.split()) for item in str(text or "").split(","))
    return [part for part in parts if part]


def _whole(text: str, limit: int) -> str:
    """Текст критериев целиком. Срезанный список городов молча сужал поиск (D-352)."""
    if len(text) > limit:
        raise ApiProblem(422, "too_long")
    return text


# ---------- Критерии ----------


def _clean_version(data: dict) -> dict:
    cities, rubrics = _words(data.get("cities")), _words(data.get("rubrics"))
    clean = {"cities": _whole(", ".join(cities), 500), "rubrics": _whole(", ".join(rubrics), 500),
             "need_whatsapp": bool(data.get("need_whatsapp", True)),
             "note": _whole(" ".join(str(data.get("note") or "").split()), 300)}  # fmt: skip
    rating = data.get("min_rating")
    if rating in (None, ""):
        clean["min_rating"] = None
    else:
        try:
            clean["min_rating"] = Decimal(str(rating)).quantize(Decimal("0.1"), ROUND_HALF_UP)
        except ArithmeticError:
            raise ApiProblem(422, "bad_criteria") from None
        if not Decimal(0) <= clean["min_rating"] <= Decimal(5):
            raise ApiProblem(422, "bad_criteria")
    for name, top in (("min_reviews", 100000), ("min_followers", 100000000)):
        value = data.get(name) or 0
        if not isinstance(value, int) or not 0 <= value <= top:
            raise ApiProblem(422, "bad_criteria")
        clean[name] = value
    branches = data.get("max_branches")
    if branches not in (None, "") and (not isinstance(branches, int) or not 1 <= branches <= 1000):
        raise ApiProblem(422, "bad_criteria")
    clean["max_branches"] = branches or None
    return clean


def save_criteria(user, data: dict, criteria_id: int | None = None, *, request=None) -> Criteria:
    """Новые критерии или новая версия. Нетронутые найденные компании оцениваются заново."""
    _need(user, "prospects.manage")
    name = " ".join(str(data.get("name") or "").split())[:120]
    if not name:
        raise ApiProblem(422, "criteria_name_required")
    clean = _clean_version(data)
    with transaction.atomic():
        if criteria_id is None:
            criteria = Criteria.objects.create(name=name, created_by=user)
        else:
            criteria = Criteria.objects.select_for_update().filter(pk=criteria_id).first()
            if criteria is None:
                raise ApiProblem(404, "not_found")
            criteria.name = name
        last = criteria.versions.order_by("-number").values_list("number", flat=True).first()
        version = CriteriaVersion.objects.create(criteria=criteria, number=(last or 0) + 1,
                                                 created_by=user, **clean)  # fmt: skip
        criteria.current = version
        criteria.save(update_fields=["name", "current"])
        _rescore(criteria, version)
    record("prospects.criteria_saved", actor=user, request=request, obj=criteria,
           data={"version": version.number})  # fmt: skip
    return criteria


def _rescore(criteria: Criteria, version: CriteriaVersion) -> None:
    for row in criteria.prospects.filter(state=Prospect.State.NEW):
        row.score, row.fit, row.reasons = evaluate(_facts(row), version)
        row.version = version
        row.save(update_fields=["score", "fit", "reasons", "version"])


def criteria_list() -> list[Criteria]:
    return list(Criteria.objects.select_related("current").order_by("id"))


def get_criteria(criteria_id: int) -> Criteria:
    found = Criteria.objects.select_related("current").filter(pk=criteria_id).first()
    if found is None:
        raise ApiProblem(404, "not_found")
    return found


# ---------- Оценка ----------


def _facts(row: Prospect) -> dict:
    return {"name": row.name, "city": row.city, "rubric": row.rubric, "phone": row.phone,
            "whatsapp": row.whatsapp, "rating": row.rating, "reviews": row.reviews,
            "followers": row.followers, "branches": row.branches}  # fmt: skip


def _part(value: int | None, top: int) -> float:
    """Доля от 0 до 1 по логарифму: 10 отзывов и 500 отзывов различаются, 500 и 600 — почти нет."""
    if not value:
        return 0.0
    return min(1.0, math.log10(value + 1) / math.log10(top + 1))


def evaluate(row: dict, version: CriteriaVersion) -> tuple[int, bool, list[str]]:
    """Оценка 0–100, проходит ли компания критерии и почему нет.

    Рейтинг — 40, отзывы — 30 (500 и больше — полностью), подписчики — 20 (10 000 и больше),
    WhatsApp — 10 (только телефон — 5). Пустое поле файла не проверяется, кроме WhatsApp.
    """
    reasons = []
    cities = [clients.city_name(city) for city in _words(version.cities)]
    place = clients.city_name(row["city"])
    if cities and (not place or place not in cities):
        reasons.append("city")
    rubrics = [word.casefold() for word in _words(version.rubrics)]
    where = f"{row['rubric']} {row['name']}".casefold()
    if rubrics and not any(word in where for word in rubrics):
        reasons.append("rubric")
    if version.min_rating is not None and (row["rating"] is None
                                           or row["rating"] < version.min_rating):  # fmt: skip
        reasons.append("rating")
    if version.min_reviews and (row["reviews"] or 0) < version.min_reviews:
        reasons.append("reviews")
    if version.min_followers and row["followers"] is not None:
        if row["followers"] < version.min_followers:
            reasons.append("followers")
    if version.max_branches and row["branches"] and row["branches"] > version.max_branches:
        reasons.append("branches")
    if version.need_whatsapp and not row["whatsapp"]:
        reasons.append("no_whatsapp")
    rating = float(row["rating"] or 0) / 5
    contact = 10 if row["whatsapp"] else 5 if row["phone"] else 0
    score = 40 * rating + 30 * _part(row["reviews"], 500) + 20 * _part(row["followers"], 10000)
    return round(score + contact), not reasons, reasons


# ---------- Файл компаний ----------


def import_file(user, criteria_id: int, name: str, data: bytes, *, city: str = "",
                request=None) -> dict:  # fmt: skip
    """Компании из файла: новые, повторы файла, уже в базе. Оценка — по текущей версии критериев.

    city — город файла, если в файле нет колонки «Город» (выгрузка 2ГИС — 1 файл на город).
    """
    _need(user, "prospects.manage")
    criteria = get_criteria(criteria_id)
    try:
        rows = source.read(name, data)
    except source.FileError as problem:
        raise ApiProblem(422, problem.code) from None
    city = " ".join(str(city or "").split())[:80]
    counts = {"rows": len(rows), "added": 0, "again": 0, "in_base": 0, "fit": 0}
    for row in rows:
        row["city"] = clients.city_name(row["city"] or city)[:80]
        row["phone"] = clients.phone_of(row["phone"], row["city"])
        row["whatsapp"] = clients.phone_of(row["whatsapp"], row["city"])
        key = clients.name_key(row["name"])
        ref = row.pop("link") or row["whatsapp"] or row["phone"] or f"{key}|{row['city']}"
        score, fit, reasons = evaluate(row, criteria.current)
        known = clients.known_client([row["phone"], row["whatsapp"]], row["email"], key,
                                     row["city"])  # fmt: skip
        try:
            with transaction.atomic():
                Prospect.objects.create(
                    criteria=criteria, version=criteria.current, name_key=key[:200],
                    source="file", source_ref=ref[:300], score=score, fit=fit, reasons=reasons,
                    state=Prospect.State.IN_BASE if known else Prospect.State.NEW,
                    client=known, **row,
                )  # fmt: skip
        except IntegrityError:
            counts["again"] += 1  # эта компания уже есть в критериях: строка не дублируется
            continue
        counts["added"] += 1
        counts["in_base"] += bool(known)
        counts["fit"] += fit and not known
    record("prospects.imported", actor=user, request=request, obj=criteria,
           data={"file": name[:120], **counts})  # fmt: skip
    return counts


# ---------- Список и решения ----------


def _like(text: str) -> Q:
    """Компания по названию, городу, рубрике и адресу."""
    found = clients.named(text) | Q(city__folded=text) | Q(city=clients.city_name(text) or None)
    return found | all_words("rubric", text) | all_words("address", text)


def listing(criteria_id: int, *, state: str = "", fit: str = "", q: str = "",
            offset: int = 0) -> tuple[list[Prospect], int]:  # fmt: skip
    rows = Prospect.objects.filter(criteria_id=criteria_id).select_related(
        "version", "client", "channel", "touched_by"
    )
    if state:
        rows = rows.filter(state=state)
    if fit == "yes":
        rows = rows.filter(fit=True)
    elif fit == "no":
        rows = rows.filter(fit=False)
    text = one_line(q)
    if text:
        found = either(text, _like)
        # «@sweet.life» на карточке — имя в Instagram, в базе оно без знака «@».
        if handle := text.lstrip("@"):
            found |= Q(instagram__icontains=handle)
        for field in ("phone", "whatsapp"):
            phone = phone_like(field, text)
            found = found if phone is None else found | phone
        rows = rows.filter(found)
    total = rows.count()
    return list(rows.order_by("-fit", "-score", "id")[offset : offset + PAGE]), total


def reject(user, prospect_id: int, *, request=None) -> Prospect:
    """«Не подходит»: компания уходит из первого касания, оценка остаётся для истории."""
    _need(user, "prospects.manage")
    row = Prospect.objects.filter(pk=prospect_id, state=Prospect.State.NEW).first()
    if row is None:
        raise ApiProblem(409, "prospect_state")
    row.state = Prospect.State.REJECTED
    row.save(update_fields=["state"])
    record("prospects.rejected", actor=user, request=request, obj=row)
    return row


def restore(user, prospect_id: int, *, request=None) -> Prospect:
    """«Вернуть»: компания снова в списке для первого касания (T62, круг 77)."""
    _need(user, "prospects.manage")
    row = Prospect.objects.filter(pk=prospect_id, state=Prospect.State.REJECTED).first()
    if row is None:
        raise ApiProblem(409, "prospect_state")
    row.state = Prospect.State.NEW
    row.save(update_fields=["state"])
    record("prospects.restored", actor=user, request=request, obj=row)
    return row


def touch_channels(user) -> list[dict]:
    """Номера WhatsApp для первого касания: свои номера сотрудника, лимит и остаток на сегодня."""
    mine = set(channels.visible_channels(user).values_list("pk", flat=True))
    today = timezone.localdate()
    out = []
    for row in channels.mailing_channels():
        if row["kind"] != "whatsapp" or row["id"] not in mine:
            continue
        used = Prospect.objects.filter(channel_id=row["id"], touched_at__date=today).count()
        out.append({"id": row["id"], "title": row["title"], "limit": row["new_limit"],
                    "used": used})  # fmt: skip
    return out


def _card(row: Prospect) -> dict:
    """Карточка клиента из найденной компании: всё, что источник о ней знает. Рубрика стояла только
    в заметке, и клиент оставался без сегмента, а адрес и сайт терялись (T62, круг 115)."""
    note = "Поиск компаний" + (f". Instagram: {row.instagram}" if row.instagram else "")
    return {"name": row.name, "city": row.city, "email": row.email, "note": note,
            "activity": row.rubric[:255], "address": row.address[:255],
            "site": row.site if len(row.site) <= SITE_MAX else ""}  # fmt: skip


def touch(user, ids: list[int], channel_id: int, text: str, *, request=None) -> dict:
    """Первое касание: карточка лида, сделка «Новый клиент» и 1 сообщение в очередь номера.

    Компания идёт, только если подходит критериям, не в базе и не получала сообщение.
    Лимит номера «новые номера в день» считает и прошлые нажатия этого дня.
    """
    _need(user, "prospects.touch")
    text = str(text or "").strip()
    if not text:
        raise ApiProblem(422, "text_required")
    if len(text) > MAX_TEXT:
        raise ApiProblem(422, "too_long")
    picked = sorted({int(pk) for pk in ids or []})[:MAX_TOUCH]
    number = next((row for row in touch_channels(user) if row["id"] == channel_id), None)
    if number is None:
        raise ApiProblem(422, "bad_channel")
    left = max(0, number["limit"] - number["used"])
    result = {"sent": 0, "skipped": {}}

    def skip(reason: str) -> None:
        result["skipped"][reason] = result["skipped"].get(reason, 0) + 1

    for row in Prospect.objects.filter(pk__in=picked).order_by("-score", "id"):
        if row.state != Prospect.State.NEW or not row.fit:
            skip("not_ready")
            continue
        if not left:
            skip("new_limit")
            continue
        try:
            mobile = clients.mobile_number(row.whatsapp or row.phone)
            with transaction.atomic():
                client = clients.create_client(
                    {**_card(row), "contacts": [{"phone": mobile}]},
                    actor=user, request=request,
                )  # fmt: skip
                deals.open_lead(client, owner=user, source="search")
                dialog_id, _ = channels.send_first(
                    channel_id, mobile, title=row.name, client_id=client.pk, actor=user,
                    text=text.replace(NAME_MARK, row.name),
                )  # fmt: skip
        except ApiProblem as problem:
            skip(problem.code)  # телефон чужой карточки, «стоп», второе касание, пауза номера
            continue
        Prospect.objects.filter(pk=row.pk).update(
            state=Prospect.State.SENT, client=client, channel_id=channel_id, dialog_id=dialog_id,
            touched_by=user, touched_at=timezone.now(),
        )  # fmt: skip
        result["sent"] += 1
        left -= 1
    record("prospects.touched", actor=user, request=request,
           data={"channel": channel_id, **result})  # fmt: skip
    return result


# ---------- Аналитика «критерий → клиент» ----------


def _after_touch(sent) -> tuple[set[int], set[int]]:
    """Кто ответил (диалоги) и кто заказал (клиенты) после касания.

    sent — тройки (диалог, клиент, время касания)."""
    if not sent:
        return set(), set()
    answered = channels.replied_after([(dialog, moment) for dialog, _, moment in sent])
    # Карточку создаёт первое касание: заказ клиента не может быть раньше касания.
    first = min(moment for _, _, moment in sent)
    ids = [client for _, client, _ in sent]
    return answered, {row[0] for row in orders.orders_between(ids, first, timezone.now())}


def outcomes(rows) -> dict[int, str]:
    """Чем кончилось первое касание: «ordered», «answered» или «silent» (T62, круг 77)."""
    sent = [row for row in rows if row.dialog_id]
    answered, bought = _after_touch(
        [(row.dialog_id, row.client_id, row.touched_at) for row in sent]
    )
    return {row.pk: "ordered" if row.client_id in bought
            else "answered" if row.dialog_id in answered else "silent" for row in sent}  # fmt: skip


def analytics(criteria_id: int) -> list[dict]:
    """По каждой версии критериев: найдено, подходит, в базе, первое касание, ответ, заказ."""
    criteria = get_criteria(criteria_id)
    out = []
    for version in criteria.versions.order_by("-number"):
        rows = Prospect.objects.filter(version=version)
        counts = rows.aggregate(
            found=Count("id"), fit=Count("id", filter=Q(fit=True)),
            in_base=Count("id", filter=Q(state=Prospect.State.IN_BASE)),
        )  # fmt: skip
        sent = list(rows.filter(state=Prospect.State.SENT, dialog__isnull=False)
                    .values_list("dialog_id", "client_id", "touched_at"))  # fmt: skip
        answered, bought = _after_touch(sent)
        out.append({"version": version.number, "created_at": version.created_at,
                    "rules": version_rules(version), **counts, "sent": len(sent),
                    "answered": len(answered), "ordered": len(bought)})  # fmt: skip
    return out


def version_rules(version: CriteriaVersion) -> dict:
    return {
        "cities": version.cities,
        "rubrics": version.rubrics,
        "min_rating": float(version.min_rating) if version.min_rating is not None else None,
        "min_reviews": version.min_reviews,
        "min_followers": version.min_followers,
        "max_branches": version.max_branches,
        "need_whatsapp": version.need_whatsapp,
        "note": version.note,
    }
