"""Раздел «Сайт» (W05, D-143–D-146): черновик, предпросмотр, публикация с версиями, фото,
агент сайта и заявки с сайта.

Правка — всегда черновик. На сайт содержание идёт только по кнопке человека «Опубликовать».
Агент сайта меняет только черновик и не меняет цены: деньги подтверждает человек.
"""

import copy
import hashlib
import io
import json
import re
import secrets
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from PIL import Image, ImageOps, UnidentifiedImageError

from apps.accounts.permissions import has_action
from apps.agent import service as agent
from apps.audit.service import named, record
from apps.catalog import service as catalog
from apps.clients import service as clients
from apps.clients.models import Client
from apps.deals import service as deals
from apps.jobs import service as jobs
from apps.printing import service as printing
from apps.vault import service as vault
from config import files, net
from config.edits import need_seen
from config.errors import ApiProblem

from . import content, worker
from .models import Ask, Lead, Photo, Site, Version

# Чем журнал действий называет записи модуля (D-238).
named(Lead, "name", seen="site")

LEADS_JOB = "website.leads"
LEADS_EVERY = 120
AGENT_KIND = "site"
VERSIONS_SHOWN = 20
ASKS_SHOWN = 10
LEADS_SHOWN = 30
ASK_MAX = 1000
NOTE_MAX = 200
# Фото товара: большая и малая копия для сайта, малая копия для экрана CRM.
PHOTO_SIZES = {"l": (960, 1200), "s": (480, 600)}
THUMB_SIZE = (160, 200)
PHOTO_FORMATS = {"JPEG", "PNG", "WEBP"}
MAX_PIXELS = 40_000_000
# Обычный JPG с телефона (48–50 мегапикселей) читается сразу уменьшенным. JPG в несколько проходов
# декодер держит в памяти целиком, поэтому для него предел общий, MAX_PIXELS.
MAX_PHONE_PIXELS = 60_000_000
# Файл с телефона весит 4–12 МБ. Система сама уменьшает его: предел сайта (photo_bytes) — для
# готовых копий, а не для того, что выбрал сотрудник (T62).
MAX_PHOTO = 16 * 1024 * 1024
# Адрес сайта: https. http — только для проверки на своём компьютере.
SITE_URL = re.compile(
    r"^(https://[a-z0-9.-]+\.[a-z]{2,}|http://(localhost|127\.0\.0\.1)(:\d{2,5})?)/?$", re.I
)
# Ошибки обмена, которые человек исправляет настройкой: 409. Остальные — 502.
SETUP_CODES = {"site_url_missing", "site_key_missing"}


def get_site(*, lock: bool = False) -> Site:
    rows = Site.objects.select_for_update() if lock else Site.objects
    site = rows.filter(pk=1).first()
    if site is None:
        Site.objects.get_or_create(pk=1)
        site = rows.get(pk=1)
    return site


def _draft(site: Site) -> tuple[dict, list[dict]]:
    return content.check(site.draft or content.defaults())


def _person(user) -> str:
    return (user.get_full_name() or user.email) if user else ""


def schema() -> dict:
    """Поля формы для экрана. Подписи полей лежат в web/src/strings.ts."""
    pick = ("key", "max", "kind")
    return {
        "layouts": content.LAYOUTS,
        "contacts": [{key: field[key] for key in pick} for field in content.SCHEMA["contacts"]],
        "company": [{key: field[key] for key in pick} for field in content.SCHEMA["company"]],
        "texts": [
            {key: field[key] for key in ("key", "max", "format", "layouts")}
            for field in content.SCHEMA["texts"]
        ],
        "materials": list(content.SCHEMA["materials"]),
        "flows": list(content.SCHEMA["flows"]),
        "scenes": list(content.SCHEMA["scenes"]),
        "limits": content.LIMITS,
        "product_text": {key: limit for key, (limit, _) in content.PRODUCT_TEXT.items()},
        "cat_text": {key: limit for key, (limit, _) in content.CAT_TEXT.items()},
        "task_text": {key: limit for key, (limit, _) in content.TASK_TEXT.items()},
        "group_name": content.GROUP_NAME,
    }


def _version_out(row: Version) -> dict:
    return {"id": row.pk, "number": row.number, "note": row.note, "at": row.created_at,
            "by": _person(row.created_by)}  # fmt: skip


def state(user) -> dict:
    site = get_site()
    draft, problems = _draft(site)
    published = site.published
    return {
        "url": site.url,
        "key_set": bool(vault.get("site_key")),
        "price_type_id": site.price_type_id,
        "price_types": [{"id": row.pk, "name": row.label} for row in catalog.price_types(vat=True)],
        "foreign_types": catalog.foreign_types(),
        "bare_types": catalog.bare_types(),
        "draft": draft,
        "problems": problems,
        "unpublished": content.changed_parts(published.content, draft) if published else [],
        "prices_moved": _prices_moved(site),
        "draft_at": site.draft_at,
        "draft_by": _person(site.draft_by),
        "draft_by_agent": site.draft_by_agent,
        "version": _version_out(published) if published else None,
        "versions": [
            _version_out(row)
            for row in Version.objects.select_related("created_by")[:VERSIONS_SHOWN]
        ],  # fmt: skip
        "pushed_at": site.pushed_at,
        "push_error": site.push_error,
        "leads_at": site.leads_at,
        "leads_error": _leads_error(site),
        "can_publish": has_action(user, "site.publish"),
        "can_settings": has_action(user, "site.settings"),
        "photos": list(Photo.objects.values_list("sha", flat=True)),
        "crm": _links(draft, site),
        "schema": schema(),
    }


def waiting() -> int:
    """Сколько разделов сайта изменено и ждёт публикации: экрану дня того, кто публикует."""
    site = Site.objects.filter(pk=1).select_related("published").first()
    if site is None or not site.draft:
        return 0
    now = site.published.content if site.published else content.check(content.defaults())[0]
    parts = set(content.changed_parts(now, _draft(site)[0]))
    if _prices_moved(site):
        parts.add("products")
    return len(parts)


def _store(site: Site, draft: dict, user, *, by_agent: bool) -> None:
    site.draft = draft
    site.draft_at = timezone.now()
    site.draft_by = user
    site.draft_by_agent = by_agent
    site.save(update_fields=["draft", "draft_at", "draft_by", "draft_by_agent"])


def save_draft(user, raw, *, request=None) -> dict:
    """Черновик целиком из формы. Ошибки полей не мешают сохранить: они видны на экране."""
    if not isinstance(raw, dict):
        raise ApiProblem(422, "bad_request")
    with transaction.atomic():
        site = get_site(lock=True)
        need_seen(request, site.draft_at)
        old, _ = _draft(site)
        draft, problems = content.check(raw)
        _store(site, draft, user, by_agent=False)
    parts = content.changed_parts(old, draft)
    record("site.draft_saved", actor=user, request=request,
           data={"parts": parts, "problems": len(problems)})  # fmt: skip
    return state(user)


def _ready(site: Site) -> dict:
    draft, problems = _draft(site)
    if problems:
        raise ApiProblem(422, "site_invalid")
    return draft


# Сколько единиц меры в 1 кг: цену за грамм и за тонну сайт тоже показывает за кг.
IN_KG = {"кг": 1, "г": 1000, "т": Decimal("0.001")}


def _price_per_kg(product, site: Site) -> tuple[Decimal | None, Decimal | None]:
    """Цена за кг для сайта и цена 1С за её единицу (D-264).

    Сайт показывает цену за кг и сам умножает её на вес тары. У 1С цена стоит за свою единицу:
    «23 000 за шт» ушло бы на сайт как «23 000 за кг». Вес единицы неясен — цены за кг нет.
    """
    price, _ = catalog.price_of(product, site.price_type_id, vat=True)
    divisor, unit = catalog.measure(product)
    in_kg = IN_KG.get(unit.strip().lower().rstrip("."))
    if price is None or in_kg is None:
        return None, price
    return (price / divisor * in_kg).quantize(Decimal("0.01"), ROUND_HALF_UP), price


def _outgoing(draft: dict, site: Site) -> dict:
    """Содержание для сайта. Товар со связью с 1С берёт цену CRM выбранного типа цен."""
    out = copy.deepcopy(draft)
    ids = {row["crm"] for row in out["products"] if row.get("crm")}
    if not ids or not site.price_type_id:
        return out
    found = catalog.order_products(ids)
    for row in out["products"]:
        product = found.get(row.get("crm"))
        if product is None:
            continue
        price, _ = _price_per_kg(product, site)
        if price is not None:
            row["price"] = int(price) if price == int(price) else float(price)
    return out


def _prices(sent: dict) -> dict:
    return {row["id"]: row.get("price") for row in sent["products"]}


def _prices_moved(site: Site) -> list[dict]:
    """Товары, цена которых в 1С изменилась после публикации: на сайте стоит прежняя (T62).

    Черновик от этого не меняется, и CRM писала бы, что на сайте всё свежее."""
    version = site.published
    if version is None or version.prices is None:
        return []
    now = _outgoing(version.content, site)
    return [
        {"name": row["name"], "site": version.prices.get(row["id"]), "now": row.get("price")}
        for row in now["products"]
        if version.prices.get(row["id"]) != row.get("price")
    ]


def _push(site: Site, method: str, path: str, **kwargs) -> dict:
    """Запрос к сайту. Итог обмена пишется в раздел: время или код ошибки."""
    try:
        answer = worker.call(site.url, method, path, **kwargs)
    except worker.SiteError as problem:
        Site.objects.filter(pk=site.pk).update(push_error=problem.code)
        raise ApiProblem(409 if problem.code in SETUP_CODES else 502, problem.code) from None
    Site.objects.filter(pk=site.pk).update(pushed_at=timezone.now(), push_error="")
    return answer


def preview(user, *, request=None) -> dict:
    """Черновик на сайт по ссылке предпросмотра. Главная страница сайта не меняется."""
    site = get_site()
    draft = _ready(site)
    token = secrets.token_urlsafe(24)
    _push(site, "POST", "/api/crm/draft", body={"content": _outgoing(draft, site), "token": token})
    record("site.previewed", actor=user, request=request)
    link = f"{site.url.rstrip('/')}/preview?k={token}"
    return {layout: f"{link}&layout={layout}" for layout in content.LAYOUTS}


def publish(user, note: str = "", *, request=None) -> dict:
    """Черновик на сайт. Каждая публикация — новая версия: к ней можно вернуться."""
    note = " ".join(str(note or "").split())[:NOTE_MAX]
    site = get_site()
    need_seen(request, site.draft_at)  # на сайт уходит тот черновик, который человек видит
    draft = _ready(site)
    number = (Version.objects.aggregate(top=Max("number"))["top"] or 0) + 1
    # Сначала сайт, затем версия: сайт не принял — версии нет, итог обмена виден в разделе.
    sent = _outgoing(draft, site)
    _push(site, "POST", "/api/crm/publish", body={"content": sent, "version": number})
    try:
        with transaction.atomic():
            version = Version.objects.create(number=number, content=draft, note=note,
                                             prices=_prices(sent), created_by=user)  # fmt: skip
            Site.objects.filter(pk=site.pk).update(published=version)
    except IntegrityError:
        raise ApiProblem(409, "changed_elsewhere") from None  # 2 публикации в одну секунду
    record("site.published", actor=user, request=request, obj=version,
           data={"number": number, "layout": draft["layout"]})  # fmt: skip
    return state(user)


def restore(user, version_id: int, *, request=None) -> dict:
    """Откат: версия идёт в черновик. На сайт её снова выпускает кнопка «Опубликовать»."""
    version = Version.objects.filter(pk=version_id).first()
    if version is None:
        raise ApiProblem(404, "not_found")
    with transaction.atomic():
        site = get_site(lock=True)
        draft, _ = content.check(version.content)
        _store(site, draft, user, by_agent=False)
    record("site.restored", actor=user, request=request, obj=version,
           data={"number": version.number})  # fmt: skip
    return state(user)


def set_settings(user, data: dict, *, request=None) -> dict:
    url = str(data.get("url") or "").strip().rstrip("/")
    if url and not SITE_URL.match(url):
        raise ApiProblem(422, "site_url_bad")
    price_type_id = data.get("price_type_id")
    if price_type_id is not None and catalog.get_price_type(price_type_id, vat=True) is None:
        raise ApiProblem(404, "price_type_not_found")
    with transaction.atomic():
        site = get_site(lock=True)
        site.url, site.price_type_id = url, price_type_id
        site.save(update_fields=["url", "price_type_id"])
    record("site.settings_saved", actor=user, request=request,
           data={"url": url, "price_type_id": price_type_id})  # fmt: skip
    return state(user)


def _goods(product, site: Site) -> dict:
    """Товар 1С для формы сайта: цена за кг и цена 1С за её единицу. Цены за кг нет — на сайт
    пойдёт цена из формы."""
    price, own = _price_per_kg(product, site)
    size = product.pack_size
    return {"id": product.pk, "name": product.name, "unit": product.unit,
            "pack_size": str(size) if size else None, "pack_unit": product.pack_unit,
            "price": str(price) if price is not None else None,
            "own": str(own) if own is not None else None}  # fmt: skip


def _links(draft: dict, site: Site) -> dict[int, dict]:
    """Товары 1С, с которыми связаны товары сайта: форма показывала только их номер (T62)."""
    ids = {row["crm"] for row in draft["products"] if row.get("crm")}
    if not ids:
        return {}
    return {pk: _goods(row, site) for pk, row in catalog.order_products(ids).items()}


def catalog_search(query: str) -> list[dict]:
    """Товары 1С для связи с товаром сайта: цена сайта идёт из выбранного типа цен CRM."""
    site = get_site()
    rows, _ = catalog.search_products(query[:80], limit=20)
    return [_goods(product, site) for product in rows]


# --- Фото товара -----------------------------------------------------------------


def _webp(image: Image.Image, size: tuple[int, int], quality: int) -> bytes:
    out = io.BytesIO()
    ImageOps.fit(image, size, method=Image.Resampling.LANCZOS).save(out, "WEBP", quality=quality)
    return out.getvalue()


# Метки JPG с длиной, которые стоят до точек: таблицы, интервал, данные программ, заметка.
JPEG_TABLES = {0xC4, 0xDB, 0xDD, 0xFE, *range(0xE0, 0xF0)}


def _one_pass(data: bytes) -> bool:
    """JPG пишет все цвета за 1 проход: декодер читает его по строкам и сразу уменьшает.

    Остальные виды он держит в памяти целиком. Смотрим строение файла, как сам декодер; что
    непонятно — не 1 проход.
    """
    at, colors = 2, 0
    while data[at : at + 1] == b"\xff" and at + 10 <= len(data):
        kind, size = data[at + 1], int.from_bytes(data[at + 2 : at + 4])
        if kind == 0xDA:  # начало точек: сколько цветов в первом проходе
            return colors > 0 and data[at + 4] == colors
        if kind in (0xC0, 0xC1):
            colors = data[at + 9]
        elif kind not in JPEG_TABLES:
            return False
        at += 2 + size
    return False


def upload_photo(user, data: bytes, *, request=None) -> dict:
    """Фото товара на сайт: обрезка под карточку 4:5, 2 размера webp. Ответ — путь фото."""
    if not data:
        raise ApiProblem(422, "file_required")
    if len(data) > MAX_PHOTO:
        raise ApiProblem(422, "photo_too_large")
    if files.is_heic("", data):
        raise ApiProblem(422, "photo_heic")
    try:
        image = Image.open(io.BytesIO(data))
        if image.format not in PHOTO_FORMATS:
            raise ApiProblem(422, "photo_bad")
        # Предел сверяется с исходным размером, до чтения точек: после draft размер уже меньше.
        phone = image.format == "JPEG" and _one_pass(data)
        if image.width * image.height > (MAX_PHONE_PIXELS if phone else MAX_PIXELS):
            raise ApiProblem(422, "photo_too_large")
        # Сторона с запасом: фото с телефона бывает повёрнуто.
        image.draft("RGB", (max(PHOTO_SIZES["l"]),) * 2)
        # Узкую длинную картинку draft не уменьшает: она останется большой.
        if image.width * image.height > MAX_PIXELS:
            raise ApiProblem(422, "photo_too_large")
        image = ImageOps.exif_transpose(image).convert("RGB")
    except Image.DecompressionBombError:
        raise ApiProblem(422, "photo_too_large") from None
    except UnidentifiedImageError, OSError, ValueError:
        raise ApiProblem(422, "photo_bad") from None
    sha = hashlib.sha256(data).hexdigest()[:32]
    site = get_site()
    for size, box in PHOTO_SIZES.items():
        _push(site, "PUT", f"/api/crm/media/{sha}-{size}.webp", data=_webp(image, box, 82),
              content_type="image/webp")  # fmt: skip
    Photo.objects.update_or_create(sha=sha, defaults={"thumb": _webp(image, THUMB_SIZE, 75),
                                                      "created_by": user})  # fmt: skip
    record("site.photo_uploaded", actor=user, request=request, data={"photo": sha})
    return {"photo": f"/m/{sha}"}


def thumb(sha: str) -> bytes:
    found = Photo.objects.filter(sha=sha[:32]).values_list("thumb", flat=True).first()
    if found is None:
        raise ApiProblem(404, "not_found")
    return bytes(found)


# --- Агент сайта -------------------------------------------------------------------

AGENT_SYSTEM = """Ты агент сайта компании AlmatyAgroExport (сырьё для пекарен, кондитерских,
мясных цехов). Человек пишет команду: что поменять на сайте. Ты меняешь только черновик.
Опубликует черновик человек.

Ответь только JSON без пояснений вокруг:
{"say": "1-2 предложения человеку: что ты изменил или почему не изменил",
 "changes": [ ... ]}

Виды правок:
{"set": ["layout"], "value": "palette" или "task"}
{"set": ["contacts", "<ключ>"], "value": "<текст>"}
{"set": ["company", "<ключ>"], "value": "<текст>"}
{"set": ["texts", "<ключ>"], "value": "<текст>"}
{"set": ["products" | "cats" | "tasks", "<id>", "<поле>"], "value": <значение>}
{"set": ["hits"], "value": ["<id товара>", ...]}
{"add": "products" | "cats" | "tasks", "value": {<все поля записи>}}
{"remove": "products" | "cats" | "tasks", "id": "<id>"}

Правила:
- Меняй только то, что просит команда. Остальное не трогай.
- Цены товаров (поле price) и связь с 1С (поле crm) не меняй: цены подтверждает человек.
  Если команда просит цену, ответь в say, что цену меняет человек в форме товара.
- Пиши по-русски, коротко, без восклицаний и без обещаний, которых нет в команде.
- Не придумывай факты о компании: адрес, телефон, сроки, сертификаты. Бери их только из команды.
- Держи длину поля в пределе max из описания полей.
- id новой записи: латиница в нижнем регистре, цифры, дефис.
- Нечего менять или команда не про сайт — пустой список changes и причина в say."""

LISTS = ("products", "cats", "tasks")
LOCKED_FIELDS = {"price", "crm"}


def _field_guide() -> str:
    lines = ["Контакты: " + ", ".join(f"{f['key']} ({f['label']}, max {f['max']})"
                                      for f in content.SCHEMA["contacts"])]  # fmt: skip
    lines.append("Компания: " + ", ".join(f"{f['key']} ({f['label']}, max {f['max']})"
                                          for f in content.SCHEMA["company"]))  # fmt: skip
    lines.append("Тексты страниц:")
    for field in content.SCHEMA["texts"]:
        lines.append(f"- {field['key']}: {field['label']}; max {field['max']}; "
                     f"макеты {', '.join(field['layouts'])}")  # fmt: skip
    lines.append("Поля товара: id, cat (id группы), name, short, note, pack, kg (число), "
                 "price (не менять), hex (#rrggbb), mat (" + ", ".join(content.SCHEMA["materials"])
                 + "), photo, hidden (true/false)")  # fmt: skip
    lines.append("Поля группы (cats): id, name, band (id товара для полосы), flow ("
                 + ", ".join(content.SCHEMA["flows"]) + ")")  # fmt: skip
    lines.append("Поля подборки (tasks): id, title, short, cap, what, base, hex, scene ("
                 + ", ".join(key or '""' for key in content.SCHEMA["scenes"])
                 + "), groups: [{name, ids: [id товара]}]")  # fmt: skip
    return "\n".join(lines)


def _find(rows: list, item_id) -> dict | None:
    return next((row for row in rows if row.get("id") == item_id), None)


def _apply(draft: dict, change) -> dict | None:
    """1 правка модели на копии черновика. Ответ — {path, old, new} или None: правка не подходит."""
    if not isinstance(change, dict):
        return None
    value = change.get("value")
    if "add" in change:
        part = change["add"]
        if part not in LISTS or not isinstance(value, dict) or not value.get("id"):
            return None
        if _find(draft[part], value["id"]) is not None or LOCKED_FIELDS & set(value):
            return None
        draft[part].append(value)
        return {"path": f"{part}.{value['id']}", "old": None, "new": value}
    if "remove" in change:
        part, item_id = change["remove"], change.get("id")
        row = _find(draft.get(part, []), item_id) if part in LISTS else None
        if row is None:
            return None
        draft[part].remove(row)
        return {"path": f"{part}.{item_id}", "old": row, "new": None}
    path = change.get("set")
    if not isinstance(path, list) or not path or not all(isinstance(one, str) for one in path):
        return None
    if path == ["layout"] or path == ["hits"]:
        old, draft[path[0]] = draft[path[0]], value
        return {"path": path[0], "old": old, "new": value}
    if len(path) == 2 and path[0] in ("contacts", "company", "texts"):
        if path[1] not in draft[path[0]] or not isinstance(value, str):
            return None
        old, draft[path[0]][path[1]] = draft[path[0]][path[1]], value
        return {"path": ".".join(path), "old": old, "new": value}
    if len(path) == 3 and path[0] in LISTS and path[2] not in LOCKED_FIELDS | {"id"}:
        row = _find(draft[path[0]], path[1])
        if row is None or path[2] not in row:
            return None
        old, row[path[2]] = row[path[2]], value
        return {"path": ".".join(path), "old": old, "new": value}
    return None


def ask(user, text: str, *, request=None) -> dict:
    """Команда агенту сайта. Правка, которая не прошла проверку, в черновик не идёт."""
    text = " ".join(str(text or "").split())[:ASK_MAX]
    if not text:
        raise ApiProblem(422, "text_required")
    site = get_site()
    draft, before = _draft(site)
    prompt = (f"# Поля\n{_field_guide()}\n\n# Черновик\n"
              f"{json.dumps(draft, ensure_ascii=False)}\n\n# Команда\n{text}")  # fmt: skip
    answer = agent.ask_text(AGENT_KIND, AGENT_SYSTEM, prompt, max_tokens=3000)
    data = net.embedded(answer) or {}
    say = " ".join(str(data.get("say") or "").split())[:600]
    changed = copy.deepcopy(draft)
    changes = data.get("changes") if isinstance(data.get("changes"), list) else []
    made = [one for one in (_apply(changed, change) for change in changes[:40]) if one]
    checked, problems = content.check(changed)
    known = {(row["path"], row["code"]) for row in before}
    fresh = [row for row in problems if (row["path"], row["code"]) not in known]
    if not made:
        state_ = Ask.State.EMPTY
    elif fresh:
        state_ = Ask.State.REFUSED
    else:
        state_ = Ask.State.APPLIED
    with transaction.atomic():
        if state_ == Ask.State.APPLIED:
            locked = get_site(lock=True)
            _store(locked, checked, user, by_agent=True)
        row = Ask.objects.create(text=text, say=say, changes=made, state=state_, created_by=user)
    record("site.agent_asked", actor=user, request=request, obj=row,
           data={"state": state_, "changes": len(made)})  # fmt: skip
    return {"ask": _ask_out(row), "problems": fresh, "state": state(user)}


def _ask_out(row: Ask) -> dict:
    return {"id": row.pk, "text": row.text, "say": row.say, "changes": row.changes,
            "state": row.state, "at": row.created_at, "by": _person(row.created_by)}  # fmt: skip


def asks() -> list[dict]:
    return [_ask_out(row) for row in Ask.objects.select_related("created_by")[:ASKS_SHOWN]]


# --- Заявки с сайта ----------------------------------------------------------------


def _item_text(item: dict) -> str:
    """«Глазурь × 2 (мешок 25 кг)»: без тары менеджер не знал, 2 чего просит клиент (T62)."""
    size = [str(item.get("pack") or "")]
    if item.get("kg"):
        size.append(printing.pack_text(Decimal(str(item["kg"])), "кг"))
    text = f"{item.get('name', '')} × {item.get('qty', 1)}"
    tare = " ".join(filter(None, size))
    return f"{text} ({tare})" if tare else text


def _lead_note(lead: Lead) -> str:
    parts = [f"Заявка с сайта {timezone.localtime(lead.sent_at or lead.created_at):%d.%m.%Y %H:%M}"]
    if lead.problem:
        parts.append(f"Номер с ошибкой: {lead.phone}")
    if lead.name:
        parts.append(lead.name)
    if lead.company:
        parts.append(lead.company)
    if lead.items:
        parts.append("Товары: " + "; ".join(map(_item_text, lead.items)))
    if lead.comment:
        parts.append(f"Комментарий: {lead.comment}")
    return ". ".join(parts)


def _clean_items(raw) -> list[dict]:
    rows = []
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, dict):
            qty = item.get("qty")
            qty = qty if isinstance(qty, int) and 0 < qty <= 10000 else 1
            kg = item.get("kg")
            known = isinstance(kg, int | float) and not isinstance(kg, bool) and 0 < kg <= 10000
            rows.append({"id": str(item.get("id") or "")[:40],
                         "name": str(item.get("name") or "")[:120], "qty": qty,
                         "pack": str(item.get("pack") or "")[:40],
                         "kg": kg if known else None})  # fmt: skip
    return rows[:60]


def _sent_at(value):
    """Время заявки. Негодное (30 февраля, нет пояса) — None: заявка важнее её времени."""
    try:
        moment = parse_datetime(value) if isinstance(value, str) else None
    except ValueError:
        return None
    return moment if moment and timezone.is_aware(moment) else None


def _client(lead: Lead) -> Client:
    """Клиент заявки. Номер не разобран — карточка без телефона, номер стоит в заметке: заявка
    лежала в разделе «Сайт», которого отдел продаж не видит, и ей никто не звонил (D-294)."""
    names = [lead.company or lead.name or lead.phone, lead.phone]
    contacts = [{"phone": lead.phone, "name": lead.name}]
    try:
        known = clients.find_by_phone(lead.phone)
        if known is not None:
            return known
    except ApiProblem as problem:
        lead.problem = problem.code
        contacts = []
        names = [lead.company or lead.name or f"Заявка с сайта: {lead.phone}", "Заявка с сайта"]
    try:
        return clients.create_client({"name": names[0], "contacts": contacts}, actor=None)
    except ApiProblem:
        return clients.create_client({"name": names[1], "contacts": contacts}, actor=None)


def _take(raw: dict) -> Lead:
    lead = Lead(
        key=str(raw["id"])[:80],
        sent_at=_sent_at(raw.get("at")),
        name=str(raw.get("name") or "")[:80],
        phone=str(raw.get("phone") or "")[:40],
        company=str(raw.get("company") or "")[:120],
        comment=str(raw.get("comment") or "")[:1000],
        items=_clean_items(raw.get("items")),
        layout=str(raw.get("layout") or "")[:20],
    )
    with transaction.atomic():
        try:
            client = _client(lead)
            lead.client = client
            lead.deal = deals.open_lead(client, source="site")
        except ApiProblem as problem:
            lead.problem = problem.code
        lead.save()
        if lead.client_id:
            clients.append_note(lead.client_id, _lead_note(lead), actor=None)
    data = {"client": lead.client_id, "deal": lead.deal_id, "problem": lead.problem}
    record("site.lead_received", obj=lead, data=data)
    return lead


def take_leads() -> int:
    """Опрос сайта: новые заявки → клиент, сделка «Новый клиент», заметка. Ответ — число новых."""
    site = get_site()
    if not site.url or not vault.get("site_key"):
        return 0
    try:
        got = worker.call(site.url, "GET", "/api/crm/leads")
    except worker.SiteError as problem:
        Site.objects.filter(pk=site.pk).update(leads_error=problem.code)
        return 0
    raw_leads = got.get("leads") if isinstance(got.get("leads"), list) else []
    done, new = [], 0
    for raw in raw_leads[:50]:
        if not isinstance(raw, dict) or not raw.get("id"):
            continue
        key = str(raw["id"])[:80]
        if not Lead.objects.filter(key=key).exists():
            _take(raw)
            new += 1
        done.append(key)
    error = ""
    if done:
        try:
            worker.call(site.url, "POST", "/api/crm/leads/ack", body={"ids": done})
        except worker.SiteError as problem:
            error = problem.code  # повтор опроса не даёт копию: заявка уже есть по номеру
    Site.objects.filter(pk=site.pk).update(leads_at=timezone.now(), leads_error=error)
    return new


def poll_now() -> dict:
    """Кнопка «Забрать заявки»: новые заявки и причина, если сайт не ответил. Раньше ответом на
    отказ сайта было «Новых заявок нет» (T62)."""
    new = take_leads()
    site = get_site()
    return {"new": new, "leads": leads(), "at": site.leads_at, "error": _leads_error(site)}


def _leads_error(site: Site) -> str:
    """Почему заявки не приходят. Без адреса или ключа CRM сайт не опрашивает и отказа не пишет:
    ключ, который перестал читаться, выглядел как тихий день."""
    if not site.url:
        return "site_url_missing"
    return site.leads_error if vault.get("site_key") else "site_key_missing"


LEADS_SILENT = timedelta(minutes=30)


def troubles() -> list[dict]:
    """Беда для экрана дня (T62): заявки с сайта не приходят дольше 30 минут. Клиент оставил
    телефон и ждёт звонка, а «Заявок нет» читалось как тихий день."""
    site = Site.objects.filter(pk=1).first()
    if site is None or not site.url:
        return []
    # Сайт ещё ни разу не отвечал: беда — только отказ. Отвечал — беда любая тишина: отказ, ключ,
    # который не читается, служба заданий.
    if site.leads_at is None:
        silent = bool(site.leads_error)
    else:
        silent = site.leads_at < timezone.now() - LEADS_SILENT
    return [{"kind": "site_leads", "free": None, "at": site.leads_at}] if silent else []


@jobs.handler(LEADS_JOB, every=LEADS_EVERY)
def _leads_job(payload: dict) -> None:
    take_leads()


def leads() -> list[dict]:
    rows = Lead.objects.select_related("client", "deal")[:LEADS_SHOWN]
    return [
        {
            "id": row.pk,
            "at": row.sent_at or row.created_at,
            "name": row.name,
            "phone": row.phone,
            "company": row.company,
            "comment": row.comment,
            "items": row.items,
            "client_id": row.client_id,
            "client": row.client.name if row.client else "",
            "deal_id": row.deal_id,
            "problem": row.problem,
        }  # fmt: skip
        for row in rows
    ]
