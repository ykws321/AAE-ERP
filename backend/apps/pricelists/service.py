"""Раздел «Прайс» (S34, D-069): сборка прайса из каталога 1С под индустрию и отправка клиенту.

Порядок сборки:
1. Индустрии прайса и, по выбору, смежные индустрии.
2. Товары, которые подходят хотя бы 1 индустрии: рубрика 1С, слово в названии, товар вручную.
3. Фильтр по рубрикам, товары «добавить» и «убрать» этого прайса.
4. Цены выбранных типов из 1С. Товар без цены прайс по выбору скрывает; товар, добавленный
   вручную, остаётся со словами «по запросу» (D-345).
Цены система не меняет. Скидку прайса задаёт РОП или директор (limits.md, пункт 6).
"""

import hashlib
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

from django.db import transaction
from django.utils import timezone

from apps.accounts.permissions import has_action
from apps.agent import service as agent
from apps.audit.service import named, record
from apps.catalog import service as catalog
from apps.channels import service as channels
from apps.clients import service as clients
from apps.jobs import service as jobs
from apps.orders import service as orders
from apps.printing import service as printing
from config import files
from config.edits import need_seen
from config.errors import ApiProblem
from config.text import alphabet, cents, number_text
from config.undo import need_undo

from . import render
from .models import HintRun, Industry, PriceList, RubricHint, Sending, TechCard

# Чем журнал действий называет записи модуля (D-238).
named(PriceList, "title", seen="prices")
named(Industry, "name", seen="prices")
named(Sending, "client__name", seen="prices", rows=lambda user: _sendings(user))
named(TechCard, "name", seen="prices")

COLUMNS = ("code", "article", "pack", "unit", "period")
SORTS = ("group", "name")
FORMATS = ("pdf", "xlsx")
MAX_TITLE = 160
MAX_NOTE = 500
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


def hits(words: list[str], key: str) -> list[str]:
    """Какие слова индустрии есть в тексте. Слово без пробела — начало любого слова текста.
    Слово с пробелом — часть текста целиком."""
    parts = key.split()
    padded = f" {key} "
    return [
        word
        for word in words
        if (f" {word}" in padded if " " in word else any(part.startswith(word) for part in parts))
    ]


def matches(words: list[str], key: str) -> bool:
    return bool(hits(words, key))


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
    except InvalidOperation, ValueError:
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
    known_types = {item.pk for item in catalog.price_types(foreign=True)}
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
    return sorted(chosen.values(), key=lambda industry: alphabet(industry.name))


def _price(value: Decimal, discount: Decimal) -> Decimal:
    if not discount:
        return value
    return (value * (Decimal(100) - discount) / Decimal(100)).quantize(CENT, ROUND_HALF_UP)


def _same_currency(one: str, other: str) -> bool:
    return one == other or (one in catalog.TENGE and other in catalog.TENGE)


def build(spec: dict) -> dict:
    """Строки прайса по проверенному составу. Цены — последние цены 1С выбранных типов."""
    industries = _chosen_industries(spec)
    rules = [_industry_rule(industry) for industry in industries]
    types = {item.pk: item for item in catalog.price_types(foreign=True)}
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
            # Знак валюты в прайсе — у типа цен. Цена в другой валюте под ним была бы неверной.
            if row is not None and not _same_currency(row["currency"], kind.currency):
                row = None
            prices.append(None if row is None else _price(row["value"], discount))
            if row is not None and (newest is None or row["period"] > newest):
                newest = row["period"]
        # Добавленный вручную остаётся: человек нажал «Добавить», а товара в прайсе не было (D-345).
        if spec["hide_empty"] and why != "added" and all(value is None for value in prices):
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
        items.sort(key=lambda item: (alphabet(catalog.name_key(item["name"])), item["id"]))
    else:
        items.sort(
            key=lambda item: (
                item["group"] == "",
                alphabet(item["group"]),
                alphabet(catalog.name_key(item["name"])),
            )
        )
    return {
        "items": items,
        "total": len(items),
        "hidden": hidden,
        "price_date": newest,
        "price_types": [
            {"id": kind.pk, "name": kind.label, "currency": kind.currency} for kind in price_types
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
    named: set[int] = set()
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
                # Рубрику переименовали в 1С, товар сняли с продажи: индустрия молча теряла
                # товары (T62, D-234).
                "gone_groups": [name for name in industry.groups if name not in counts],
                "gone_products": [pk for pk in industry.products if pk not in titles],
                "updated_at": industry.updated_at,
            }
        )
        named.update([*industry.products, *industry.excluded])
    return {
        "industries": industries,
        "groups": [
            {"name": name, "count": count}
            for name, count in sorted(counts.items(), key=lambda row: alphabet(row[0]))
        ],
        "price_types": [
            {"id": kind.pk, "name": kind.label, "currency": kind.currency}
            for kind in catalog.price_types(foreign=True)
        ],
        "foreign_types": catalog.foreign_types(),
        "names": catalog.product_names(named),
        "synced_at": catalog.synced_at(),
        "can_edit": has_action(user, "prices.edit"),
        "can_send": has_action(user, "prices.send"),
        "can_discount": has_action(user, "prices.discount"),
        "can_history": has_action(user, "prices.history"),
    }


def find_products(query: str) -> list[dict]:
    """Товары для кнопки «Добавить товар»: поиск по названию, коду и артикулу. Единица расхода
    (measure) — для строки техкарты."""
    rows, _ = catalog.search_products(query, limit=catalog.PICK_ROWS)
    return [
        {
            "id": row.pk,
            "code": row.code,
            "name": row.name,
            "group": row.group_name,
            "measure": catalog.measure(row)[1],
        }
        for row in rows
    ]


def find_clients(query: str) -> list[dict]:
    """Клиенты для отправки прайса с подсказкой индустрии по полю «деятельность»."""
    rows, _ = clients.search_clients(query, limit=clients.PICK_ROWS)
    kinds = orders.price_types_of([row.pk for row in rows])
    return [
        {
            "id": row.pk,
            "name": row.name,
            "city": row.city,
            "activity": row.activity,
            "industries": suggest_industries(f"{row.activity} {row.name}"),
            "price_type": kinds.get(row.pk),
        }
        for row in rows
    ]


def dialog_price_type(user, dialog_id: int) -> dict | None:
    """Тип цен из условий клиента этого диалога (D-345). Условий нет — пусто."""
    client_id = channels.get_dialog(user, dialog_id).client_id
    return orders.price_types_of([client_id]).get(client_id) if client_id else None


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
    return f"{printing.safe_name(title, 'Прайс')} {when:%d.%m.%Y}.{fmt}"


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


def gone_products(row: PriceList) -> list[int]:
    """Товары, добавленные в шаблон вручную, которые в прайс больше не попадают."""
    added = row.spec.get("added") or []
    live = catalog.price_ids(added) if added else set()
    return [pk for pk in added if pk not in live]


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
        need_seen(request, row.updated_at)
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
            need_seen(request, row.updated_at)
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


def join_products(moves: dict[int, int]) -> None:
    """Прежний код товара в шаблонах, индустриях и техкартах меняется на главный:
    {прежний: главный} (T62). Иначе убранный из прайса товар вернулся бы под другим кодом."""

    def follow(ids: list) -> list:
        return list(dict.fromkeys(moves.get(pk, pk) for pk in ids))

    # Товар стоял в обоих списках под разными кодами: главнее то же, что при сохранении формы.
    for row in Industry.objects.all():
        excluded = follow(row.excluded)
        products = [pk for pk in follow(row.products) if pk not in excluded]
        if (products, excluded) != (row.products, row.excluded):
            Industry.objects.filter(pk=row.pk).update(products=products, excluded=excluded)
    for row in PriceList.objects.all():
        added = follow(row.spec.get("added") or [])
        removed = [pk for pk in follow(row.spec.get("removed") or []) if pk not in added]
        spec = {**row.spec, "added": added, "removed": removed}
        if spec != {"added": [], "removed": [], **row.spec}:
            PriceList.objects.filter(pk=row.pk).update(spec=spec)
    for row in TechCard.objects.all():
        lines = [{**line, "product_id": moves.get(line["product_id"], line["product_id"])}
                 for line in row.lines]  # fmt: skip
        if lines != row.lines:
            TechCard.objects.filter(pk=row.pk).update(lines=lines)


# ---------- Отправка и история ----------


def send(user, *, raw_spec, title, fmt, client_id: int | None = None,
         dialog_id: int | None = None, caption: str = "", list_id: int | None = None,
         contact_id: int | None = None, channel_id: int | None = None,
         request=None) -> Sending:  # fmt: skip
    """Прайс клиенту: файл уходит в диалог через очередь номера, история хранит копию файла.

    Получатель — диалог или клиент. Для клиента система берёт его диалог
    или начинает контакт из карточки по правилам модуля channels (D-051).
    """
    template = get_list(list_id) if list_id else None
    spec = clean_spec(raw_spec, user=user, base=template.spec if template else None)
    title = _title(title)
    fmt = _format(fmt)
    caption = channels.caption_text(caption)
    if dialog_id is None and client_id is None:
        raise ApiProblem(422, "recipient_required")
    doc, data, name = make_file(user, spec=spec, title=title, fmt=fmt)
    if dialog_id is None:
        dialog, _ = channels.reach(user, client_id, contact_id=contact_id, channel_id=channel_id,
                                   request=request)  # fmt: skip
    else:
        dialog = channels.get_dialog(user, dialog_id)
    # Путь в базе — с «/» на любой системе (config.files).
    path = files.save("pricelists", f"price.{fmt}", data)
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
        files.remove(path)
        raise
    record("prices.sent", actor=user, request=request, obj=row,
           data={"rows": row.rows, "format": fmt, "dialog": dialog.pk,
                 "digest": hashlib.sha256(data).hexdigest()[:16]})  # fmt: skip
    return row


def _sendings(user):
    rows = Sending.objects.all()
    return rows if has_action(user, "prices.history") else rows.none()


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
    path = files.path_of(row.path)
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


def reopen_hint(user, *, group: str, request=None) -> dict:
    """«Вернуть» отклонённую подсказку (D-237). Принятую рубрику убирают в самой индустрии."""
    with transaction.atomic():
        hint = RubricHint.objects.select_for_update().filter(group=group).first()
        if hint is None:
            raise ApiProblem(404, "not_found")
        if hint.state != RubricHint.State.DECLINED:
            raise ApiProblem(409, "undo_gone")
        need_undo(user, hint.decided_by_id, hint.decided_at)
        hint.state, hint.decided_by, hint.decided_at = RubricHint.State.NEW, None, None
        hint.save(update_fields=["state", "decided_by", "decided_at"])
    record("prices.hint_reopened", actor=user, request=request, data={"group": group})
    return hints_view()


def _segment(rules: list[tuple[str, str, list[str]]], text) -> str:
    """Индустрия текста. Первой идёт та, что названа целиком, затем — у кого совпало больше букв,
    затем — чьё слово стоит в её списке раньше: «кондитер» есть и у производства, и у домашних."""
    key = catalog.name_key(str(text or ""))
    best, segment = None, ""
    for name, own, words in rules:
        found = hits(words, key)
        if key and own == key:
            return name
        if found:
            rank = (sum(len(word) for word in found), -words.index(found[0]))
            if best is None or rank > best:
                best, segment = rank, name
    return segment


def client_segments(rows) -> dict[int, str]:
    """Сегмент клиента (S60): индустрия, чьи слова есть в его деятельности, а без неё — в названии.
    Нет такой индустрии — пустая строка."""
    live = Industry.objects.filter(archived_at=None).order_by("name")
    rules = [(row.name, catalog.name_key(row.name), stems(row.keywords)) for row in live]
    return {
        row["id"]: _segment(rules, row.get("activity")) or _segment(rules, row.get("name"))
        for row in rows
    }


def industry_names() -> list[str]:
    """Индустрии для подсказки в поле «Деятельность»: имя из списка всегда даёт свой сегмент."""
    return list(Industry.objects.filter(archived_at=None).order_by("name")
                .values_list("name", flat=True))  # fmt: skip


# ---------- Экономика клиента: техкарты (S61, D-107) ----------

# Средняя длина месяца в днях: панель «Рынок» и техкарты считают месяц одинаково.
MONTH_DAYS = Decimal("30.4")
MAX_CARD_LINES = 30
MAX_CARD_NAME = 120
MAX_CARD_MONEY = Decimal("100000000")
MAX_CARD_UNITS = Decimal("1000000")
MAX_BATCH = 100_000  # изделий в 1 рецепте
QTY = Decimal("0.001")
# Расход в рецепте — до 1 мг: специй на булочку идёт 0,4 г. До граммов CRM округляла молча, и
# 1,4 г в себестоимости стали 1 г (T62, круг 116).
RECIPE_QTY = Decimal("0.000001")


def _card_number(
    value, *, high: Decimal, positive: bool, step: Decimal = CENT, money: bool = False
) -> Decimal:
    try:
        number = Decimal(str(value).replace(",", ".").replace(" ", ""))
    except InvalidOperation, ValueError:
        raise ApiProblem(422, "bad_card_number") from None
    if not number.is_finite() or number < 0 or number > high or (positive and number == 0):
        raise ApiProblem(422, "bad_card_number")
    if money and not cents(number):
        raise ApiProblem(422, "bad_card_number")
    number = number.quantize(step, rounding=ROUND_HALF_UP)
    if positive and number == 0:
        raise ApiProblem(422, "bad_card_number")
    return number


def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def clean_card(data: dict) -> dict:
    """Проверка техкарты: название, цена изделия, выпуск в день, прочие расходы, на сколько изделий
    рецепт, сырьё не от нас, тип цен 1С, индустрия и строки наших товаров с расходом на рецепт."""
    name = " ".join(str(data.get("name") or "").split())
    if not name:
        raise ApiProblem(422, "card_name_required")
    if len(name) > MAX_CARD_NAME:
        raise ApiProblem(422, "too_long")
    clean = {
        "name": name,
        "sale_price": _card_number(
            data.get("sale_price"), high=MAX_CARD_MONEY, positive=True, money=True
        ),
        "units_per_day": _card_number(
            data.get("units_per_day"), high=MAX_CARD_UNITS, positive=True
        ),
        "other_share": _card_number(
            data.get("other_share") or 0, high=Decimal(100), positive=False
        ),
        "extra_cost": _card_number(
            data.get("extra_cost") or 0, high=MAX_CARD_MONEY, positive=False, money=True
        ),
    }
    batch = data.get("batch", 1)
    if not _whole(batch) or not 1 <= batch <= MAX_BATCH:
        raise ApiProblem(422, "bad_card_number")
    clean["batch"] = batch
    price_type_id = data.get("price_type_id")
    if price_type_id is not None:
        if not _whole(price_type_id) or catalog.get_price_type(price_type_id) is None:
            raise ApiProblem(422, "price_type_not_found")
    clean["price_type_id"] = price_type_id
    industry_id = data.get("industry_id")
    if industry_id is not None:
        if not _whole(industry_id):
            raise ApiProblem(422, "industry_not_found")
        if not Industry.objects.filter(pk=industry_id, archived_at=None).exists():
            raise ApiProblem(422, "industry_not_found")
    clean["industry_id"] = industry_id
    raw = data.get("lines") or []
    if not isinstance(raw, list) or not raw:
        raise ApiProblem(422, "card_lines_required")
    if len(raw) > MAX_CARD_LINES:
        raise ApiProblem(422, "too_many_card_lines")
    lines = []
    for item in raw:
        if not isinstance(item, dict) or not _whole(item.get("product_id")):
            raise ApiProblem(422, "bad_card_number")
        qty = _card_number(item.get("qty"), high=MAX_CARD_UNITS, positive=True, step=RECIPE_QTY)
        lines.append({"product_id": item["product_id"], "qty": f"{qty.normalize():f}",
                      "unit": str(item.get("unit") or "")[:20]})  # fmt: skip
    ids = [line["product_id"] for line in lines]
    if len(set(ids)) != len(ids):
        raise ApiProblem(422, "card_line_twice")
    # Товар не в продаже (архив, копия, услуга) не даёт цену: такую строку не принимаем.
    products = catalog.order_products(ids)
    if set(ids) - set(products):
        raise ApiProblem(422, "product_not_found")
    for line in lines:
        # Мера, в которой человек вводил расход: окно прислало её, иначе — нынешняя.
        line["unit"] = line["unit"] or catalog.measure(products[line["product_id"]])[1]
    clean["lines"] = lines
    return clean


def _card_type(card: TechCard):
    """Тип цен 1С техкарты. Тип выключен или не выбран — первый активный тип."""
    chosen = catalog.get_price_type(card.price_type_id)
    if chosen is not None:
        return chosen
    types = catalog.price_types()
    return types[0] if types else None


def card_economics(card: TechCard, products: dict, kind) -> dict:
    """Экономика изделия клиента. Себестоимость 1 изделия = (Σ расход × цена 1С + сырьё не от
    нас) ÷ изделий в рецепте. Маржа = цена − себестоимость − прочие расходы. Месяц = выпуск в
    день × 30,4. Строка без цены 1С в себестоимость не входит и помечена: итог тогда неполный."""
    per_month = card.units_per_day * MONTH_DAYS
    extra = (Decimal(card.extra_cost) / card.batch).quantize(CENT, ROUND_HALF_UP)
    cost = extra
    ours = Decimal(0)
    missing = 0
    lines = []
    for line in card.lines:
        recipe = Decimal(line["qty"])
        qty = recipe / card.batch
        product = products.get(line["product_id"])
        price, (divisor, unit) = None, (Decimal(1), "")
        if product is not None:
            divisor, unit = catalog.measure(product)
            if kind is not None:
                price, _ = catalog.price_of(product, kind.pk)
        # 1С сменила единицу или фасовка стала известна: «0,02 шт» не равно «0,02 кг» (T62).
        was = line.get("unit") or ""
        moved = product is not None and catalog.other_unit(was, unit)
        price = None if price is None or moved else price / divisor
        line_cost = None if price is None else (qty * price).quantize(CENT, ROUND_HALF_UP)
        month_sum = None
        if line_cost is None:
            missing += 1
        else:
            cost += line_cost
            month_sum = (qty * price * per_month).quantize(CENT, ROUND_HALF_UP)
            ours += month_sum
        lines.append(
            {
                "product_id": line["product_id"],
                "name": product.name if product is not None else "",
                # Товара больше нет в каталоге: карту с такой строкой не сохранить (clean_card).
                "gone": product is None,
                "unit": was if moved else unit,
                "unit_now": unit if moved else None,
                "qty": recipe,
                "unit_qty": qty.quantize(RECIPE_QTY, ROUND_HALF_UP),
                "price": None if price is None else price.quantize(CENT, ROUND_HALF_UP),
                "cost": line_cost,
                "month_qty": (qty * per_month).quantize(QTY, ROUND_HALF_UP),
                "month_sum": month_sum,
            }
        )
    other = (card.sale_price * card.other_share / 100).quantize(CENT, ROUND_HALF_UP)
    margin = card.sale_price - cost - other
    return {
        "price_type": None if kind is None else kind.label,
        "lines": lines,
        "missing": missing,
        "unit_cost": cost,
        "unit_extra": extra,
        "unit_other": other,
        "unit_margin": margin,
        "margin_share": (margin * 100 / card.sale_price).quantize(Decimal("0.1"), ROUND_HALF_UP),
        "month_units": per_month.quantize(QTY, ROUND_HALF_UP),
        "month_revenue": (card.sale_price * per_month).quantize(CENT, ROUND_HALF_UP),
        "month_profit": (margin * per_month).quantize(CENT, ROUND_HALF_UP),
        "month_ours": ours,
    }


def _segment_counts() -> dict[str, int]:
    """Число клиентов в каждом сегменте рынка (S60). Клиенты без сегмента — под пустым именем:
    у индустрии имя не пустое, такой счёт техкарта не читает."""
    counts: dict[str, int] = {}
    for name in client_segments(clients.market_rows()).values():
        counts[name] = counts.get(name, 0) + 1
    return counts


def card_view(card: TechCard, products: dict, kind, counts: dict[str, int]) -> dict:
    """Техкарта для экрана: поля, экономика и ёмкость сегмента. Ёмкость = клиенты индустрии
    × закуп у нас одного такого клиента в месяц."""
    economics = card_economics(card, products, kind)
    industry = card.industry if card.industry and card.industry.archived_at is None else None
    clients_count = counts.get(industry.name, 0) if industry else 0
    return {
        "id": card.pk,
        "name": card.name,
        "industry_id": industry.pk if industry else None,
        "industry": industry.name if industry else "",
        "sale_price": card.sale_price,
        "units_per_day": card.units_per_day,
        "other_share": card.other_share,
        "batch": card.batch,
        "extra_cost": card.extra_cost,
        "price_type_id": card.price_type_id,
        "updated_at": card.updated_at,
        "clients": clients_count,
        "segment_month": economics["month_ours"] * clients_count,
        **economics,
    }


def cards() -> list[dict]:
    """Действующие техкарты с экономикой. Цены и сегменты читает 1 раз на весь список."""
    rows = list(TechCard.objects.filter(archived_at=None).select_related("industry"))
    ids = {line["product_id"] for row in rows for line in row.lines}
    products = catalog.order_products(ids)
    counts = _segment_counts() if rows else {}
    # Товар снят с продажи: цены у него нет, а имя строка показывает.
    gone = catalog.product_names(ids - products.keys())
    out = []
    for row in rows:
        view = card_view(row, products, _card_type(row), counts)
        for line in view["lines"]:
            line["name"] = line["name"] or gone.get(line["product_id"], "")
        out.append(view)
    return out


def save_card(user, data: dict, *, card_id: int | None = None, request=None) -> TechCard:
    with transaction.atomic():
        if card_id is None:
            row = TechCard()
        else:
            row = TechCard.objects.select_for_update().filter(pk=card_id, archived_at=None).first()
            if row is None:
                raise ApiProblem(404, "not_found")
            need_seen(request, row.updated_at)
        clean = clean_card(data)
        for name, value in clean.items():
            setattr(row, name, value)
        row.updated_by = user
        row.save()
    action = "prices.card_created" if card_id is None else "prices.card_changed"
    record(action, actor=user, request=request, obj=row)
    return row


def archive_card(user, card_id: int, *, request=None) -> TechCard:
    row = TechCard.objects.filter(pk=card_id, archived_at=None).first()
    if row is None:
        raise ApiProblem(404, "not_found")
    row.archived_at = timezone.now()
    row.save(update_fields=["archived_at"])
    record("prices.card_archived", actor=user, request=request, obj=row)
    return row
