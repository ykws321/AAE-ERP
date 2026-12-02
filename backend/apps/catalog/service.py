"""Товары и цены: сборка из сырого слоя 1С и поиск. Другие модули зовут только этот файл."""

import re
from collections import defaultdict
from collections.abc import Callable, Iterable
from datetime import date
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Count, Exists, Max, OuterRef, Q
from django.utils import timezone

from apps.audit.service import record
from config.errors import ApiProblem

from .models import Price, PriceType, Product

EMPTY_REF = "00000000-0000-0000-0000-000000000000"
UNITS = "Catalog_КлассификаторЕдиницИзмерения"
CURRENCIES = "Catalog_Валюты"
PRICE_TYPES = "Catalog_ТипыЦенНоменклатуры"
PRODUCTS = "Catalog_Номенклатура"
PRICES = "InformationRegister_ЦеныНоменклатуры"
PRODUCT_FIELDS = [
    "code", "name", "name_key", "article", "unit", "group_name", "is_service", "pack_size",
    "pack_unit", "is_active",
]  # fmt: skip
PACK = re.compile(r"\(\s*(\d+(?:[.,]\d+)?)\s*(кг|гр|г|л|мл|шт)\.?\s*\)\s*$", re.I)
# Вес или объём в любом месте названия (T16): «Глазурь 25 кг», «мешок 25 кг», «6х1кг».
# Единица — отдельное слово; «г/л» — концентрация, не фасовка.
WEIGHT = re.compile(r"(\d+(?:[.,]\d+)?)\s*(кг|kg|гр|г|мл|л)\.?(?!\w)(?!\s*/)", re.I)


def name_key(name: str) -> str:
    lowered = name.lower().replace("ё", "е")
    return " ".join(re.sub(r"[^0-9a-zа-яәғқңөұүһі]+", " ", lowered).split())


def parse_pack(name: str) -> tuple[Decimal | None, str]:
    """Фасовка из названия: «Глазурь (25кг)» даёт 25 и «кг».

    Скобка в конце названия — фасовка, в том числе в штуках. Иначе фасовка — последний вес
    или объём в названии: «Глазурь белая 25 кг», «Сахар (25кг) новый», «Мак ведро 5 кг».
    """
    match = PACK.search(name) or next(reversed(list(WEIGHT.finditer(name))), None)
    if not match:
        return None, ""
    try:
        size = Decimal(match.group(1).replace(",", "."))
    except InvalidOperation:
        return None, ""
    if size <= 0:
        return None, ""
    unit = match.group(2).lower()
    return size, {"гр": "г", "kg": "кг"}.get(unit, unit)


@transaction.atomic
def rebuild(payloads: Callable[[str], Iterable[dict]]) -> dict:
    """Строит товары, типы цен и цены из сырого слоя. Повтор даёт тот же результат.

    payloads(имя сущности) отдаёт записи 1С. Товар, которого нет в записях, становится
    неактивным. Система не удаляет товар: на него ссылаются заказы.
    """
    now = timezone.now()
    units = {item["Ref_Key"]: item.get("Description", "") for item in payloads(UNITS)}
    currencies = {item["Ref_Key"]: item.get("Description", "") for item in payloads(CURRENCIES)}

    types = {row.onec_ref: row for row in PriceType.objects.all()}
    live_types = set()
    for item in payloads(PRICE_TYPES):
        row = types.get(item["Ref_Key"]) or PriceType(onec_ref=item["Ref_Key"])
        row.name = item.get("Description", "")[:120]
        row.currency = currencies.get(item.get("ВалютаЦены_Key", ""), "")[:10]
        row.is_active = not item.get("DeletionMark", False)
        row.save()
        types[row.onec_ref] = row
        live_types.add(row.onec_ref)
    PriceType.objects.exclude(onec_ref__in=live_types).update(is_active=False)

    items = list(payloads(PRODUCTS))
    groups = {
        item["Ref_Key"]: item.get("Description", "") for item in items if item.get("IsFolder")
    }
    products = {row.onec_ref: row for row in Product.objects.all()}
    fresh, changed, live = [], [], set()
    for item in items:
        if item.get("IsFolder"):
            continue
        name = " ".join(item.get("Description", "").split())
        size, pack_unit = parse_pack(name)
        values = {
            "code": item.get("Code", "").strip()[:20],
            "name": name[:255],
            "name_key": name_key(name)[:255],
            "article": item.get("Артикул", "").strip()[:80],
            "unit": units.get(item.get("БазоваяЕдиницаИзмерения_Key", ""), "")[:20],
            "group_name": groups.get(item.get("Parent_Key", ""), "")[:255],
            "is_service": bool(item.get("Услуга", False)),
            "pack_size": size,
            "pack_unit": pack_unit,
            "is_active": not item.get("DeletionMark", False),
        }
        live.add(item["Ref_Key"])
        row = products.get(item["Ref_Key"])
        if row is None:
            row = Product(onec_ref=item["Ref_Key"], synced_at=now, **values)
            products[row.onec_ref] = row
            fresh.append(row)
        elif any(getattr(row, name) != value for name, value in values.items()):
            for field_name, value in values.items():
                setattr(row, field_name, value)
            row.synced_at = now
            changed.append(row)
    Product.objects.bulk_create(fresh, batch_size=500)
    if changed:
        Product.objects.bulk_update(changed, ["synced_at", *PRODUCT_FIELDS], batch_size=500)
    hidden = (
        Product.objects.exclude(onec_ref__in=live)
        .filter(is_active=True)
        .update(is_active=False, synced_at=now)
    )

    # Срез последних цен: 1 цена на товар и тип цен. При споре берём позднюю дату.
    latest: dict[tuple[int, int], tuple[date, Decimal, str]] = {}
    for item in payloads(PRICES):
        product = products.get(item.get("Номенклатура_Key", ""))
        price_type = types.get(item.get("ТипЦен_Key", ""))
        if product is None or price_type is None or item.get("Active") is False:
            continue
        period = date.fromisoformat(str(item.get("Period", ""))[:10])
        key = (product.id, price_type.id)
        if key not in latest or period > latest[key][0]:
            currency = currencies.get(item.get("Валюта_Key", ""), "") or price_type.currency
            latest[key] = (period, Decimal(str(item.get("Цена", 0))), currency[:10])
    known = {(row.product_id, row.price_type_id): row for row in Price.objects.all()}
    new_prices, moved = [], []
    for key, (period, value, currency) in latest.items():
        row = known.pop(key, None)
        if row is None:
            new_prices.append(
                Price(
                    product_id=key[0],
                    price_type_id=key[1],
                    value=value,
                    currency=currency,
                    period=period,
                )
            )
        elif (row.value, row.currency, row.period) != (value, currency, period):
            row.value, row.currency, row.period = value, currency, period
            moved.append(row)
    Price.objects.bulk_create(new_prices, batch_size=500)
    Price.objects.bulk_update(moved, ["value", "currency", "period"], batch_size=500)
    Price.objects.filter(id__in=[row.id for row in known.values()]).delete()
    groups = group_duplicates()
    return {
        **groups,
        "products": len(live),
        "products_new": len(fresh),
        "products_changed": len(changed),
        "products_hidden": hidden,
        "price_types": len(live_types),
        "prices": len(latest),
    }


def group_duplicates() -> dict:
    """Одинаковое название и единица — 1 товар. 1 запись главная, другие записи — её копии.

    Главная запись: выбор человека; иначе запись с ценой; иначе запись с меньшим кодом.
    Система ничего не удаляет и не пишет в 1С. Лишний код убирают в 1С.
    """
    rows = list(Product.objects.filter(is_active=True, is_service=False).order_by("code", "id"))
    priced = set(Price.objects.values_list("product_id", flat=True))
    groups = defaultdict(list)
    for row in rows:
        groups[(row.name_key, row.unit)].append(row)
    changed, with_copies, copies = [], 0, 0
    for items in groups.values():
        main = (
            next((item for item in items if item.main_fixed), None)
            or next((item for item in items if item.id in priced), None)
            or items[0]
        )
        with_copies += len(items) > 1
        copies += len(items) - 1
        for item in items:
            target = None if item is main else main.id
            fixed = item.main_fixed and item is main
            if (item.duplicate_of_id, item.main_fixed) != (target, fixed):
                item.duplicate_of_id, item.main_fixed = target, fixed
                changed.append(item)
    Product.objects.bulk_update(changed, ["duplicate_of", "main_fixed"], batch_size=500)
    # Неактивный товар и услуга в группы не входят.
    Product.objects.filter(Q(is_active=False) | Q(is_service=True)).exclude(
        duplicate_of=None, main_fixed=False
    ).update(duplicate_of=None, main_fixed=False)
    return {"duplicate_groups": with_copies, "duplicate_copies": copies}


def list_groups(*, limit: int = 50, offset: int = 0) -> tuple[list[Product], int, int]:
    """Главные записи, у которых есть копии. Отдаёт страницу, число групп и число копий."""
    mains = (
        Product.objects.filter(is_active=True, duplicate_of=None)
        .annotate(copy_count=Count("copies"))
        .filter(copy_count__gt=0)
        .order_by("name_key", "id")
    )
    total = mains.count()
    copies = Product.objects.filter(is_active=True).exclude(duplicate_of=None).count()
    page = list(mains.prefetch_related("copies__prices", "prices")[offset : offset + limit])
    return page, total, copies


@transaction.atomic
def set_main(product_id: int, *, actor=None, request=None) -> Product:
    """Человек выбирает главную запись группы. Выбор остаётся после обмена с 1С."""
    product = Product.objects.select_for_update().filter(pk=product_id, is_active=True).first()
    if product is None:
        raise ApiProblem(404, "not_found")
    group = Product.objects.select_for_update().filter(
        is_active=True, is_service=False, name_key=product.name_key, unit=product.unit
    )
    group.exclude(pk=product.pk).update(main_fixed=False)
    product.main_fixed = True
    product.save(update_fields=["main_fixed"])
    group_duplicates()
    record("catalog.main_set", actor=actor, request=request, obj=product,
           data={"code": product.code, "name": product.name})  # fmt: skip
    product.refresh_from_db()
    return product


def search_products(
    query: str = "", *, limit: int = 50, offset: int = 0
) -> tuple[list[Product], int]:
    """Активные товары по названию, коду или артикулу. Копии в список не входят.

    Поиск по коду копии находит главную запись её группы.
    """
    rows = Product.objects.filter(is_active=True, is_service=False, duplicate_of=None)
    text = " ".join(query.split())
    if text:
        condition = (
            Q(code__icontains=text) | Q(article__icontains=text) | Q(copies__code__icontains=text)
        )
        words = name_key(text).split()
        if words:
            by_name = Q()
            for word in words:
                by_name &= Q(name_key__contains=word)
            condition |= by_name
        rows = rows.filter(condition).distinct()
    total = rows.count()
    page = list(rows.prefetch_related("prices__price_type", "copies")[offset : offset + limit])
    return page, total


def match_products(text: str, *, limit: int = 6, prices: bool = False) -> list[dict]:
    """Товары для ответа агента по словам сообщения клиента. Больше совпавших слов — выше.

    Слово короче 4 букв система не ищет: «мне», «для». prices: в ответе цены по типам цен.
    """
    words = [word for word in name_key(text).split() if len(word) >= 4][:12]
    if not words:
        return []
    stems = {word[:-2] if len(word) > 6 else word for word in words}  # «глазурь» и «глазури»
    rows = Product.objects.filter(is_active=True, is_service=False, duplicate_of=None)
    found = {}
    for stem in stems:
        for product in rows.filter(name_key__contains=stem)[:50]:
            found.setdefault(product.pk, [product, 0])[1] += 1
    best = sorted(found.values(), key=lambda pair: (-pair[1], pair[0].name_key))[:limit]
    result = []
    for product, _ in best:
        card = {"товар": product.name, "единица": product.unit}
        if product.pack_size:
            card["фасовка"] = f"{product.pack_size.normalize():f} {product.pack_unit}".strip()
        if prices:
            card["цены"] = {
                row.price_type.name: float(row.value)
                # Поздняя цена типа идёт последней и остаётся в словаре.
                for row in product.prices.select_related("price_type").order_by("period", "id")
                if row.price_type.is_active
            }
        result.append(card)
    return result


def price_products() -> list[dict]:
    """Активные товары для раздела «Прайс»: рубрика 1С, фасовка и цена каждого типа цен.

    Копии и услуги в прайс не входят. Цена типа: значение, валюта и дата цены из 1С.
    """
    rows = (
        Product.objects.filter(is_active=True, is_service=False, duplicate_of=None)
        .prefetch_related("prices__price_type")
        .order_by("group_name", "name_key", "id")
    )
    return [
        {
            "id": product.pk,
            "code": product.code,
            "name": product.name,
            "name_key": product.name_key,
            "article": product.article,
            "unit": product.unit,
            "group": product.group_name,
            "pack_size": product.pack_size,
            "pack_unit": product.pack_unit,
            "prices": {
                price.price_type_id: {
                    "value": price.value,
                    "currency": price.currency or price.price_type.currency,
                    "period": price.period,
                }
                for price in product.prices.all()
                if price.price_type.is_active
            },
        }
        for product in rows
    ]


def order_products(ids) -> dict[int, Product]:
    """Товары для строк заказа: активные главные записи без услуг, с ценами всех типов."""
    rows = Product.objects.filter(
        pk__in=list(ids), is_active=True, is_service=False, duplicate_of=None
    ).prefetch_related("prices__price_type")
    return {product.pk: product for product in rows}


def price_of(product: Product, price_type_id: int | None) -> tuple[Decimal | None, date | None]:
    """Цена товара для типа цен и дата цены из 1С. Нет цены или тип выключен — (None, None).

    Читает цены, которые уже загружены вместе с товаром (prefetch_related «prices»).
    """
    for price in product.prices.all():
        if price.price_type_id == price_type_id and price.price_type.is_active:
            return price.value, price.period
    return None, None


def get_price_type(price_type_id: int | None) -> PriceType | None:
    """Активный тип цен по номеру. Нет такого типа — None."""
    if price_type_id is None:
        return None
    return PriceType.objects.filter(pk=price_type_id, is_active=True).first()


def groups_of(ids) -> dict[int, str]:
    """Рубрика 1С каждого товара из списка. Нет рубрики — пустая строка."""
    rows = Product.objects.filter(pk__in=list(ids)).values_list("pk", "group_name")
    return dict(rows)


def group_names() -> list[str]:
    """Группы 1С активных товаров: выбор «белого пятна» в разделе «Кампании»."""
    rows = Product.objects.filter(is_active=True, is_service=False).exclude(group_name="")
    return sorted(set(rows.values_list("group_name", flat=True)))


def group_products(group: str) -> set[int]:
    """Товары группы 1С, копии включительно: заказ мог взять копию."""
    return set(Product.objects.filter(group_name=group).values_list("pk", flat=True))


def known_ids(ids) -> set[int]:
    """Номера товаров из списка, которые есть в базе."""
    return set(Product.objects.filter(pk__in=list(ids)).values_list("pk", flat=True))


def price_types() -> list[PriceType]:
    return list(PriceType.objects.filter(is_active=True))


def synced_at():
    """Время последнего изменения товаров из 1С. Нет товаров — None."""
    return Product.objects.aggregate(last=Max("synced_at"))["last"]


def quality() -> dict:
    """Справочник для панели «Качество данных»: активные товары, лишние коды 1С, товары без
    фасовки, без группы и без цены. Копию считает только «лишний код»: её поля не важны."""
    rows = Product.objects.filter(is_active=True, is_service=False)
    mains = rows.filter(duplicate_of=None)
    # Цена неактивного типа в прайс не идёт (price_products, price_of): товар без цены.
    priced = Price.objects.filter(product=OuterRef("pk"), price_type__is_active=True)
    return {
        "products": rows.count(),
        "extra_codes": rows.exclude(duplicate_of=None).count(),
        "no_pack": mains.filter(pack_size=None).count(),
        "no_group": mains.filter(group_name="").count(),
        "no_price": mains.exclude(Exists(priced)).count(),
    }


def ids_by_ref() -> dict[str, int]:
    """Код 1С товара → номер главной записи товара (S58): строки продаж 1С идут на 1 товар."""
    rows = Product.objects.values_list("onec_ref", "pk", "duplicate_of_id")
    return {ref: main or pk for ref, pk, main in rows}
