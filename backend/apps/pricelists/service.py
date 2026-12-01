"""Раздел «Прайс» (S34, D-069): сборка прайса из каталога 1С под индустрию и отправка клиенту.

Порядок сборки:
1. Индустрии прайса и, по выбору, смежные индустрии.
2. Товары, которые подходят хотя бы 1 индустрии: рубрика 1С, слово в названии, товар вручную.
3. Фильтр по рубрикам, товары «добавить» и «убрать» этого прайса.
4. Цены выбранных типов из 1С. Товар без цены прайс по выбору скрывает.
Цены система не меняет. Скидку прайса задаёт РОП или директор (limits.md, пункт 6).
"""

import hashlib
import re
import uuid
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.accounts.permissions import has_action
from apps.agent import service as agent
from apps.audit.service import record
from apps.catalog import service as catalog
from apps.channels import service as channels
from apps.clients import service as clients
from apps.jobs import service as jobs
from config.errors import ApiProblem
from config.text import number_text

from . import render
from .models import HintRun, Industry, PriceList, RubricHint, Sending

COLUMNS = ("code", "article", "pack", "unit", "period")
SORTS = ("group", "name")
FORMATS = ("pdf", "xlsx")
MAX_TITLE = 160
MAX_NOTE = 500
MAX_CAPTION = 1000
MAX_INDUSTRIES = 20
MAX_GROUPS = 300
MAX_PRICE_TYPES = 3
MAX_ADDED = 500
MAX_REMOVED = 3000
MAX_KEYWORDS = 2000
MAX_DISCOUNT = Decimal("50")
CENT = Decimal("0.01")
# Почему товар в прайсе: рубрика 1С, слово индустрии, товар индустрии, товар добавлен в прайс,
# прайс без индустрий — весь каталог.
REASONS = ("rubric", "word", "product", "added", "all")
DEFAULT_SPEC = {
    "industries": [],
    "with_related": True,
    "groups": [],
    "added": [],
    "removed": [],
    "price_types": [],
    "columns": ["pack", "unit"],
    "hide_empty": True,
    "sort": "group",
    "note": "",
    "discount": "0",
}


# ---------- Слова индустрии ----------


def stems(text: str) -> list[str]:
    """Слова индустрии: части через запятую в нижнем регистре, без знаков."""
    return [key for key in (catalog.name_key(part) for part in str(text).split(",")) if key]


def matches(words: list[str], key: str) -> bool:
    """Слово без пробела — начало любого слова текста. Слово с пробелом — часть текста целиком."""
    if not key:
        return False
    parts = key.split()
    padded = f" {key} "
    return any(
        f" {word}" in padded if " " in word else any(part.startswith(word) for part in parts)
        for word in words
    )


def _industry_rule(industry: Industry) -> dict:
    return {
        "id": industry.pk,
        "name": industry.name,
        "words": stems(industry.keywords),
        "groups": set(industry.groups),
        "products": set(industry.products),
        "excluded": set(industry.excluded),
    }


def fit(rule: dict, product: dict) -> str | None:
    """Почему товар подходит индустрии, или None."""
    if product["id"] in rule["excluded"]:
        return None
    if product["id"] in rule["products"]:
        return "product"
    if product["group"] in rule["groups"]:
        return "rubric"
    group_key = catalog.name_key(product["group"])
    if matches(rule["words"], product["name_key"]) or matches(rule["words"], group_key):
        return "word"
    return None


def suggest_industries(text: str) -> list[int]:
    """Индустрии по тексту о клиенте: «деятельность» и название. Для подсказки на экране."""
    key = catalog.name_key(text)
    found = []
    for industry in Industry.objects.filter(archived_at=None):
        if matches(stems(industry.keywords), key):
            found.append(industry.pk)
    return found


# ---------- Состав прайса ----------


def _ids(value, limit: int, code: str) -> list[int]:
    if not isinstance(value, list) or any(
        not isinstance(item, int) or isinstance(item, bool) for item in value
    ):
        raise ApiProblem(422, "bad_spec")
    unique = list(dict.fromkeys(value))
    if len(unique) > limit:
        raise ApiProblem(422, code)
    return unique


def _discount(value) -> Decimal:
    try:
        number = Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        raise ApiProblem(422, "bad_discount") from None
    if not number.is_finite() or number < 0 or number > MAX_DISCOUNT:
        raise ApiProblem(422, "bad_discount")
    return number


def clean_spec(raw, *, user, base: dict | None = None) -> dict:
    """Проверенный состав прайса. Одна проверка для просмотра, файла, шаблона и отправки.

    base — состав шаблона, из которого собран прайс. Человек без права на скидку
    шлёт скидку шаблона как есть: скидку утвердил тот, кто сохранил шаблон.
    """
    if not isinstance(raw, dict):
        raise ApiProblem(422, "bad_spec")
    spec = {**DEFAULT_SPEC, **{key: raw[key] for key in DEFAULT_SPEC if key in raw}}
    industries = _ids(spec["industries"], MAX_INDUSTRIES, "too_many_industries")
    live = set(
        Industry.objects.filter(pk__in=industries, archived_at=None).values_list("pk", flat=True)
    )
    if set(industries) - live:
        raise ApiProblem(422, "industry_not_found")
    groups = spec["groups"]
    if not isinstance(groups, list) or any(
        not isinstance(name, str) or len(name) > 255 for name in groups
    ):
        raise ApiProblem(422, "bad_spec")
    groups = list(dict.fromkeys(groups))
    if len(groups) > MAX_GROUPS:
        raise ApiProblem(422, "bad_spec")
    added = _ids(spec["added"], MAX_ADDED, "too_many_price_products")
    removed = _ids(spec["removed"], MAX_REMOVED, "too_many_price_products")
    if set(added) - catalog.known_ids(added):
        raise ApiProblem(422, "product_not_found")
    price_types = _ids(spec["price_types"], MAX_PRICE_TYPES, "too_many_price_types")
    known_types = {item.pk for item in catalog.price_types()}
    if not price_types:
        raise ApiProblem(422, "price_type_required")
    if set(price_types) - known_types:
        raise ApiProblem(422, "price_type_not_found")
    columns = spec["columns"]
    if not isinstance(columns, list) or set(columns) - set(COLUMNS):
        raise ApiProblem(422, "bad_spec")
    if spec["sort"] not in SORTS or not isinstance(spec["with_related"], bool):
        raise ApiProblem(422, "bad_spec")
    if not isinstance(spec["hide_empty"], bool) or not isinstance(spec["note"], str):
        raise ApiProblem(422, "bad_spec")
    note = spec["note"].strip()
    if len(note) > MAX_NOTE:
        raise ApiProblem(422, "too_long")
    discount = _discount(spec["discount"])
    if discount and not has_action(user, "prices.discount"):
        allowed = _discount((base or {}).get("discount", "0"))
        if discount != allowed:
            raise ApiProblem(403, "discount_forbidden")
    return {
        "industries": industries,
        "with_related": spec["with_related"],
        "groups": groups,
        "added": added,
        "removed": [pk for pk in removed if pk not in added],
        "price_types": price_types,
        "columns": [name for name in COLUMNS if name in columns],
        "hide_empty": spec["hide_empty"],
        "sort": spec["sort"],
        "note": note,
        "discount": str(discount),
    }


def _chosen_industries(spec: dict) -> list[Industry]:
    rows = Industry.objects.filter(pk__in=spec["industries"], archived_at=None)
    chosen = {industry.pk: industry for industry in rows.prefetch_related("related")}
    if spec["with_related"]:
        for industry in list(chosen.values()):
            for near in industry.related.all():
                if near.archived_at is None:
                    chosen.setdefault(near.pk, near)
    return sorted(chosen.values(), key=lambda industry: industry.name)


def _price(value: Decimal, discount: Decimal) -> Decimal:
    if not discount:
        return value
    return (value * (Decimal(100) - discount) / Decimal(100)).quantize(CENT, ROUND_HALF_UP)


def build(spec: dict) -> dict:
    """Строки прайса по проверенному составу. Цены — последние цены 1С выбранных типов."""
    industries = _chosen_industries(spec)
    rules = [_industry_rule(industry) for industry in industries]
    types = {item.pk: item for item in catalog.price_types()}
    price_types = [types[pk] for pk in spec["price_types"] if pk in types]
    discount = Decimal(spec["discount"])
    groups = set(spec["groups"])
    added = set(spec["added"])
    removed = set(spec["removed"])
    items = []
    hidden = 0
    newest = None
    for product in catalog.price_products():
        if product["id"] in removed:
            continue
        reasons = {}
        for rule in rules:
            why = fit(rule, product)
            if why:
                reasons[rule["name"]] = why
        if product["id"] in added:
            why = "added"
        elif not rules:
            why = "all"
        elif reasons:
            why = sorted(reasons.values(), key=REASONS.index)[0]
        else:
            continue
        if why != "added" and groups and product["group"] not in groups:
            continue
        prices = []
        for kind in price_types:
            row = product["prices"].get(kind.pk)
            prices.append(None if row is None else _price(row["value"], discount))
            if row is not None and (newest is None or row["period"] > newest):
                newest = row["period"]
        if spec["hide_empty"] and all(value is None for value in prices):
            hidden += 1
            continue
        items.append(
            {
                "id": product["id"],
                "code": product["code"],
                "name": product["name"],
                "article": product["article"],
                "unit": product["unit"],
                "pack": render.pack_text(product["pack_size"], product["pack_unit"]),
                "group": product["group"],
                "prices": prices,
                "period": max(
                    (
                        product["prices"][kind.pk]["period"]
                        for kind in price_types
                        if kind.pk in product["prices"]
                    ),
                    default=None,
                ),  # fmt: skip
                "why": why,
                "industries": sorted(reasons),
            }
        )
    if spec["sort"] == "name":
        items.sort(key=lambda item: (catalog.name_key(item["name"]), item["id"]))
    else:
        items.sort(
            key=lambda item: (item["group"] == "", item["group"], catalog.name_key(item["name"]))
        )
    return {
        "items": items,
        "total": len(items),
        "hidden": hidden,
        "price_date": newest,
        "price_types": [
            {"id": kind.pk, "name": kind.name, "currency": kind.currency} for kind in price_types
        ],
        "industries": [industry.name for industry in industries],
        "discount": spec["discount"],
    }


def setup(user) -> dict:
    """Всё для экрана сборки: индустрии, рубрики 1С с числом товаров, типы цен, права."""
    products = catalog.price_products()
    counts: dict[str, int] = {}
    for product in products:
        counts[product["group"]] = counts.get(product["group"], 0) + 1
    rows = Industry.objects.filter(archived_at=None).prefetch_related("related")
    titles = {product["id"]: product["name"] for product in products}
    named: dict[int, str] = {}
    industries = []
    for industry in rows:
        rule = _industry_rule(industry)
        industries.append(
            {
                "id": industry.pk,
                "name": industry.name,
                "keywords": industry.keywords,
                "groups": industry.groups,
                "products": industry.products,
                "excluded": industry.excluded,
                "related": sorted(
                    near.pk for near in industry.related.all() if near.archived_at is None
                ),  # fmt: skip
                "count": sum(1 for product in products if fit(rule, product)),
            }
        )
        for pk in [*industry.products, *industry.excluded]:
            if pk in titles:
                named[pk] = titles[pk]
    return {
        "industries": industries,
        "groups": [{"name": name, "count": count} for name, count in sorted(counts.items())],
        "price_types": [
            {"id": kind.pk, "name": kind.name, "currency": kind.currency}
            for kind in catalog.price_types()
        ],
        "names": named,
        "synced_at": catalog.synced_at(),
        "can_edit": has_action(user, "prices.edit"),
        "can_send": has_action(user, "prices.send"),
        "can_discount": has_action(user, "prices.discount"),
        "can_history": has_action(user, "prices.history"),
    }


def find_products(query: str) -> list[dict]:
    """Товары для кнопки «Добавить товар»: поиск по названию, коду и артикулу."""
    rows, _ = catalog.search_products(query, limit=20)
    return [
        {"id": row.pk, "code": row.code, "name": row.name, "group": row.group_name} for row in rows
    ]


def find_clients(query: str) -> list[dict]:
    """Клиенты для отправки прайса с подсказкой индустрии по полю «деятельность»."""
    rows, _ = clients.search_clients(query, limit=8)
    return [
        {
            "id": row.pk,
            "name": row.name,
            "city": row.city,
            "activity": row.activity,
            "industries": suggest_industries(f"{row.activity} {row.name}"),
        }
        for row in rows
    ]


# ---------- Файл прайса ----------


def _title(value) -> str:
    title = " ".join(str(value or "").split())
    if not title:
        raise ApiProblem(422, "price_title_required")
    if len(title) > MAX_TITLE:
        raise ApiProblem(422, "too_long")
    return title


def _format(value) -> str:
    if value not in FORMATS:
        raise ApiProblem(422, "bad_format")
    return value


def file_name(title: str, when: date, fmt: str) -> str:
    """Имя файла для клиента: «Прайс для пекарен 01.12.2026.pdf». Знаки пути убраны."""
    clean = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", title)
    clean = " ".join(clean.split())[:120] or "Прайс"
    return f"{clean} {when:%d.%m.%Y}.{fmt}"


def make_file(user, *, spec: dict, title: str, fmt: str) -> tuple[dict, bytes, str]:
    """Собранный прайс, байты файла и имя файла."""
    doc = build(spec)
    if not doc["total"]:
        raise ApiProblem(422, "price_list_empty")
    today = timezone.localdate()
    data = render.make(
        fmt,
        {
            **doc,
            "title": title,
            "note": spec["note"],
            "columns": spec["columns"],
            "sort": spec["sort"],
            "made_on": today,
            "manager": user.get_full_name() or "",
        },
    )
    return doc, data, file_name(title, today, fmt)


def download(user, *, raw_spec, title, fmt, list_id: int | None = None, request=None):
    """Файл прайса для скачивания. Журнал хранит число строк и формат, не цены."""
    base = get_list(list_id).spec if list_id else None
    spec = clean_spec(raw_spec, user=user, base=base)
    doc, data, name = make_file(user, spec=spec, title=_title(title), fmt=_format(fmt))
    record("prices.downloaded", actor=user, request=request,
           data={"rows": doc["total"], "format": fmt, "list": list_id})  # fmt: skip
    return data, name


# ---------- Шаблоны прайса ----------


def lists(user) -> list[PriceList]:
    return list(PriceList.objects.filter(archived_at=None).select_related("created_by"))


def get_list(list_id: int) -> PriceList:
    row = PriceList.objects.filter(pk=list_id, archived_at=None).first()
    if row is None:
        raise ApiProblem(404, "not_found")
    return row


def _may_change(user, row: PriceList):
    if row.created_by_id != user.pk and not has_action(user, "prices.edit"):
        raise ApiProblem(403, "forbidden")


def save_list(user, *, title, raw_spec, list_id: int | None = None, request=None) -> PriceList:
    """Новый шаблон или правка шаблона. Чужой шаблон правит только право prices.edit."""
    title = _title(title)
    if list_id is None:
        spec = clean_spec(raw_spec, user=user)
        row = PriceList.objects.create(title=title, spec=spec, created_by=user, updated_by=user)
        record("prices.list_created", actor=user, request=request, obj=row)
        return row
    with transaction.atomic():
        row = PriceList.objects.select_for_update().filter(pk=list_id, archived_at=None).first()
        if row is None:
            raise ApiProblem(404, "not_found")
        _may_change(user, row)
        spec = clean_spec(raw_spec, user=user, base=row.spec)
        row.title, row.spec, row.updated_by = title, spec, user
        row.save(update_fields=["title", "spec", "updated_by", "updated_at"])
    record("prices.list_changed", actor=user, request=request, obj=row)
    return row


def archive_list(user, list_id: int, *, request=None) -> PriceList:
    row = get_list(list_id)
    _may_change(user, row)
    row.archived_at = timezone.now()
    row.save(update_fields=["archived_at"])
    record("prices.list_archived", actor=user, request=request, obj=row)
    return row


# ---------- Индустрии ----------


def _clean_industry(data: dict, own_id: int | None) -> dict:
    name = " ".join(str(data.get("name") or "").split())
    if not name:
        raise ApiProblem(422, "industry_name_required")
    if len(name) > 120:
        raise ApiProblem(422, "too_long")
    clash = Industry.objects.filter(name__iexact=name).exclude(pk=own_id)
    if clash.exists():
        raise ApiProblem(409, "industry_exists")
    keywords = ", ".join(stems(str(data.get("keywords") or "")))
    if len(keywords) > MAX_KEYWORDS:
        raise ApiProblem(422, "too_long")
    groups = data.get("groups") or []
    if not isinstance(groups, list) or any(not isinstance(item, str) for item in groups):
        raise ApiProblem(422, "bad_spec")
    groups = sorted(set(groups))
    if len(groups) > MAX_GROUPS:
        raise ApiProblem(422, "bad_spec")
    products = _ids(data.get("products") or [], MAX_ADDED, "too_many_price_products")
    excluded = _ids(data.get("excluded") or [], MAX_REMOVED, "too_many_price_products")
    if set(products + excluded) - catalog.known_ids(products + excluded):
        raise ApiProblem(422, "product_not_found")
    related = _ids(data.get("related") or [], MAX_INDUSTRIES, "too_many_industries")
    related = [pk for pk in related if pk != own_id]
    live = set(
        Industry.objects.filter(pk__in=related, archived_at=None).values_list("pk", flat=True)
    )
    if set(related) - live:
        raise ApiProblem(422, "industry_not_found")
    return {
        "name": name,
        "keywords": keywords,
        "groups": groups,
        "products": sorted(set(products) - set(excluded)),
        "excluded": sorted(set(excluded)),
        "related": related,
    }


def save_industry(user, data: dict, *, industry_id: int | None = None, request=None) -> Industry:
    with transaction.atomic():
        if industry_id is None:
            row = Industry(updated_by=user)
        else:
            row = Industry.objects.select_for_update().filter(pk=industry_id).first()
            if row is None or row.archived_at is not None:
                raise ApiProblem(404, "not_found")
        clean = _clean_industry(data, industry_id)
        related = clean.pop("related")
        for name, value in clean.items():
            setattr(row, name, value)
        row.updated_by = user
        row.save()
        row.related.set(related)
    action = "prices.industry_created" if industry_id is None else "prices.industry_changed"
    record(action, actor=user, request=request, obj=row)
    return row


def archive_industry(user, industry_id: int, *, request=None) -> Industry:
    row = Industry.objects.filter(pk=industry_id, archived_at=None).first()
    if row is None:
        raise ApiProblem(404, "not_found")
    row.archived_at = timezone.now()
    row.save(update_fields=["archived_at"])
    row.related.clear()
    record("prices.industry_archived", actor=user, request=request, obj=row)
    return row


# ---------- Отправка и история ----------


def _store(data: bytes, fmt: str) -> str:
    now = timezone.now()
    relative = Path("pricelists") / f"{now:%Y}" / f"{now:%m}" / f"{uuid.uuid4().hex}.{fmt}"
    target = Path(settings.MEDIA_ROOT) / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return str(relative)


def send(user, *, raw_spec, title, fmt, client_id: int | None = None,
         dialog_id: int | None = None, caption: str = "", list_id: int | None = None,
         request=None) -> Sending:  # fmt: skip
    """Прайс клиенту: файл уходит в диалог через очередь номера, история хранит копию файла.

    Получатель — диалог или клиент. Для клиента система берёт его диалог
    или начинает контакт из карточки по правилам модуля channels (D-051).
    """
    template = get_list(list_id) if list_id else None
    spec = clean_spec(raw_spec, user=user, base=template.spec if template else None)
    title = _title(title)
    fmt = _format(fmt)
    caption = str(caption or "").strip()
    if len(caption) > MAX_CAPTION:
        raise ApiProblem(422, "too_long")
    if dialog_id is None and client_id is None:
        raise ApiProblem(422, "recipient_required")
    doc, data, name = make_file(user, spec=spec, title=title, fmt=fmt)
    if dialog_id is None:
        dialog, _ = channels.reach(user, client_id, request=request)
    else:
        dialog = channels.get_dialog(user, dialog_id)
    path = _store(data, fmt)
    try:
        with transaction.atomic():
            message = channels.send_file(
                user, dialog.pk, name=name, data=data, caption=caption, request=request
            )
            client = clients.get_client(dialog.client_id) if dialog.client_id else None
            row = Sending.objects.create(
                price_list=template,
                title=title,
                spec=spec,
                rows=doc["total"],
                price_date=doc["price_date"],
                fmt=fmt,
                client=client,
                client_name=client.name if client else dialog.title,
                dialog_id=dialog.pk,
                message_id=message.pk,
                path=path,
                name=name,
                size=len(data),
                sent_by=user,
            )
    except Exception:
        (Path(settings.MEDIA_ROOT) / path).unlink(missing_ok=True)
        raise
    record("prices.sent", actor=user, request=request, obj=row,
           data={"rows": row.rows, "format": fmt, "dialog": dialog.pk,
                 "digest": hashlib.sha256(data).hexdigest()[:16]})  # fmt: skip
    return row


def history(user, *, client_id: int | None = None, mine: bool = False,
            limit: int = 50, offset: int = 0) -> tuple[list[dict], int]:  # fmt: skip
    """Отправки прайса, новые первыми, с состоянием сообщения: доставлено, прочитано."""
    rows = Sending.objects.select_related("sent_by", "price_list")
    if client_id is not None:
        rows = rows.filter(client_id=client_id)
    if mine:
        rows = rows.filter(sent_by=user)
    total = rows.count()
    page = list(rows[offset : offset + limit])
    states = channels.message_states([row.message_id for row in page])
    return [_sending_out(row, states) for row in page], total


def sending_view(row: Sending) -> dict:
    """1 отправка для ответа маршрута «Отправить»."""
    return _sending_out(row, channels.message_states([row.message_id]))


def _sending_out(row: Sending, states: dict[int, str]) -> dict:
    return {
        "id": row.pk,
        "title": row.title,
        "list_id": row.price_list_id,
        "rows": row.rows,
        "price_date": row.price_date,
        "format": row.fmt,
        "client_id": row.client_id,
        "client_name": row.client_name,
        "dialog_id": row.dialog_id,
        "state": states.get(row.message_id, "gone"),
        "sent_by": (row.sent_by.get_full_name() or row.sent_by.email) if row.sent_by else "",
        "sent_at": row.sent_at,
        "size": row.size,
        "discount": row.spec.get("discount", "0"),
    }


def sending_file(sending_id: int) -> tuple[Path, str, str]:
    row = Sending.objects.filter(pk=sending_id).first()
    if row is None:
        raise ApiProblem(404, "not_found")
    path = Path(settings.MEDIA_ROOT) / row.path
    if not path.is_file():
        raise ApiProblem(404, "no_file")
    return path, row.name, render.MIME[row.fmt]


# ---------- Подсказка ИИ по рубрикам ----------

HINTS_JOB = "pricelists.hints"
HINT_BATCH = 40
HINT_SAMPLES = 8
HINTS_SYSTEM = (
    "Ты помогаешь отделу продаж оптовой компании пищевых ингредиентов. "
    "Для каждой рубрики каталога выбери индустрии клиентов из списка, которым подходят "
    "товары рубрики. Бери номера индустрий только из списка. Рубрика не подходит никому — "
    "пустой список. Ответ — только JSON: "
    '{"rubrics": [{"n": номер рубрики, "industries": [номера индустрий], '
    '"why": "1 короткая фраза"}]}'
)


def _hint_rows() -> tuple[list[tuple[str, list[str]]], list[Industry]]:
    """Рубрики без решения и до 8 названий товаров каждой. Индустрии — живые."""
    decided = set(
        RubricHint.objects.exclude(state=RubricHint.State.NEW).values_list("group", flat=True)
    )
    samples: dict[str, list[str]] = {}
    for product in catalog.price_products():
        group = product["group"]
        if not group or group in decided:
            continue
        names = samples.setdefault(group, [])
        if len(names) < HINT_SAMPLES:
            names.append(product["name"])
    return sorted(samples.items()), list(Industry.objects.filter(archived_at=None))


def _hint_number(value) -> int | None:
    """Номер рубрики из ответа модели: 12 или «R12»."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        digits = value.strip().upper().removeprefix("R")
        number = number_text(digits)
        return int(number) if number else None
    return None


def _hint_prompt(groups: list[tuple[str, list[str]]], industries: list[Industry]) -> str:
    lines = ["# Индустрии"]
    lines += [f"{number}. {industry.name}" for number, industry in enumerate(industries, 1)]
    lines.append("")
    lines.append("# Рубрики")
    for number, (group, names) in enumerate(groups, 1):
        lines.append(f"R{number}. {group}: " + "; ".join(names))
    return "\n".join(lines)


def start_hints(user, *, request=None) -> dict:
    """Ставит подбор рубрик моделью ИИ. Подбор уже идёт — второй не ставится."""
    jobs.enqueue(HINTS_JOB, {}, key=HINTS_JOB)
    HintRun.objects.update_or_create(
        pk=1, defaults={"started_at": timezone.now(), "finished_at": None, "error": "", "made": 0}
    )
    record("prices.hints_started", actor=user, request=request)
    return hints_view()


def _hints_failed(payload: dict, code: str) -> None:
    HintRun.objects.update_or_create(
        pk=1, defaults={"finished_at": timezone.now(), "error": code[:60]}
    )


@jobs.handler(HINTS_JOB, attempts=3, failed=_hints_failed)
def _hints_job(payload: dict) -> None:
    """Модель предлагает индустрии каждой рубрике без решения. Решает человек на экране."""
    groups, industries = _hint_rows()
    made = 0
    if industries:
        for start in range(0, len(groups), HINT_BATCH):
            part = groups[start : start + HINT_BATCH]
            data = agent.ask_json("rubrics", HINTS_SYSTEM, _hint_prompt(part, industries),
                                  max_tokens=2500)  # fmt: skip
            rows = data.get("rubrics")
            for row in rows if isinstance(rows, list) else []:
                if not isinstance(row, dict):
                    continue
                number = _hint_number(row.get("n"))
                if number is None:
                    continue
                if not 1 <= number <= len(part):
                    continue
                picked = row.get("industries")
                chosen = []
                for item in picked if isinstance(picked, list) else []:
                    if isinstance(item, int) and not isinstance(item, bool):
                        if 1 <= item <= len(industries):
                            chosen.append(industries[item - 1].pk)
                why = " ".join(str(row.get("why") or "").split())[:300]
                RubricHint.objects.update_or_create(
                    group=part[number - 1][0],
                    defaults={"industries": sorted(set(chosen)), "why": why,
                              "state": RubricHint.State.NEW},
                )  # fmt: skip
                made += 1
    HintRun.objects.update_or_create(
        pk=1, defaults={"finished_at": timezone.now(), "error": "", "made": made}
    )


def hints_view() -> dict:
    """Подсказки, которые ждут решения, и состояние последнего подбора."""
    run = HintRun.objects.filter(pk=1).first()
    counts: dict[str, int] = {}
    for product in catalog.price_products():
        counts[product["group"]] = counts.get(product["group"], 0) + 1
    live = set(Industry.objects.filter(archived_at=None).values_list("pk", flat=True))
    items = [
        {
            "group": hint.group,
            "count": counts.get(hint.group, 0),
            "industries": [pk for pk in hint.industries if pk in live],
            "why": hint.why,
        }
        for hint in RubricHint.objects.filter(state=RubricHint.State.NEW)
        if hint.group in counts
    ]
    return {
        "running": bool(jobs.alive_keys([HINTS_JOB])),
        "started_at": run.started_at if run else None,
        "finished_at": run.finished_at if run else None,
        "error": run.error if run else "",
        "made": run.made if run else 0,
        "items": items,
    }


def decide_hint(user, *, group: str, accept: bool, industries=None, request=None) -> dict:
    """Решение по подсказке. «Принять» добавляет рубрику в выбранные индустрии."""
    with transaction.atomic():
        hint = (
            RubricHint.objects.select_for_update()
            .filter(group=group, state=RubricHint.State.NEW)
            .first()
        )
        if hint is None:
            raise ApiProblem(404, "not_found")
        chosen = []
        if accept:
            chosen = _ids(industries if industries is not None else hint.industries,
                          MAX_INDUSTRIES, "too_many_industries")  # fmt: skip
            if not chosen:
                raise ApiProblem(422, "industry_required")
            rows = list(Industry.objects.select_for_update().filter(pk__in=chosen,
                                                                    archived_at=None))  # fmt: skip
            if len(rows) != len(chosen):
                raise ApiProblem(422, "industry_not_found")
            for industry in rows:
                if group not in industry.groups:
                    industry.groups = sorted([*industry.groups, group])
                    industry.updated_by = user
                    industry.save(update_fields=["groups", "updated_by", "updated_at"])
        hint.state = RubricHint.State.ACCEPTED if accept else RubricHint.State.DECLINED
        hint.decided_by, hint.decided_at = user, timezone.now()
        hint.save(update_fields=["state", "decided_by", "decided_at"])
    record("prices.hint_accepted" if accept else "prices.hint_declined", actor=user,
           request=request, data={"industries": chosen})  # fmt: skip
    return hints_view()
