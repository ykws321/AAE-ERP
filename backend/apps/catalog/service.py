"""Товары и цены: сборка из сырого слоя 1С и поиск. Другие модули зовут только этот файл."""

import difflib
import re
from collections import defaultdict
from collections.abc import Callable, Iterable
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Count, Exists, F, Max, OuterRef, Q, Sum
from django.utils import timezone

from apps.audit.service import EVERYONE, named, record
from apps.printing.service import pack_text
from config import tables
from config.bases import Base
from config.edits import merged
from config.errors import ApiProblem
from config.numbers import percent
from config.text import all_words, alphabet, either

from .models import (
    Price,
    PriceLink,
    PriceRow,
    PriceSheet,
    PriceType,
    Product,
    StockLine,
    Warehouse,
)

# Чем журнал действий называет записи модуля (D-238).
named(Product, "name", seen=EVERYONE)
named(PriceType, "name", seen=EVERYONE)
named(PriceSheet, "file_name", seen="catalog_queue")
named(PriceRow, "name", seen="catalog_queue")

EMPTY_REF = "00000000-0000-0000-0000-000000000000"
UNITS = "Catalog_КлассификаторЕдиницИзмерения"
CURRENCIES = "Catalog_Валюты"
# Валюта по коду классификатора: название в 1С бывает «KZT», «тенге» и «Доллар США».
ISO = {"398": "KZT", "643": "RUB", "840": "USD", "978": "EUR"}
TENGE = ("KZT", "")  # пусто — 1С валюту не указала
PRICE_TYPES = "Catalog_ТипыЦенНоменклатуры"
PRODUCTS = "Catalog_Номенклатура"
PRICES = "InformationRegister_ЦеныНоменклатуры"
# Назначение нового типа цен по названию в 1С. «Плановая» и другое неясное закрыто, пока
# владелец не выберет назначение в «Консоль» → «Обмен с 1С» (D-336).
COST_NAMES = ("приход", "закуп", "себестоим", "поставщ")
SALE_NAMES = ("опт", "розн", "прайс", "продаж", "дилер", "клиент")
# Склады и остатки 1С (S03, D-112): срез счетов 1310–1330, ключ «товар|склад|счёт».
WAREHOUSES = "Catalog_Склады"
STOCK = "AccountingRegister_Типовой_Остатки"
PRODUCT_FIELDS = [
    "code", "name", "name_key", "article", "unit", "group_name", "is_service", "pack_size",
    "pack_unit", "pack_from_price", "is_active",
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


def _field(item: dict, field: str) -> str:
    """Текст поля 1С. Поля, которого у записи нет, 1С шлёт словом null: у групп так пусты артикул
    и единица. 1 такое поле у товара останавливало бы весь обмен (T62)."""
    return str(item.get(field) or "").strip()


def _on_sale():
    """Товары в продаже: активные, не копии и не услуги. Их видят прайс, заказ, замены и поиск."""
    return Product.objects.filter(is_active=True, is_service=False, duplicate_of=None)


def price_use(name: str) -> str:
    """Назначение типа цен по названию. Неясно — «не задано»: клиенту такой цены нет."""
    name = name.lower()
    if any(part in name for part in COST_NAMES):
        return PriceType.Use.COST
    known = any(part in name for part in SALE_NAMES)
    return PriceType.Use.SALE if known else PriceType.Use.UNSET


@transaction.atomic
def rebuild(payloads: Callable[..., Iterable[dict]]) -> dict:
    """Строит товары, типы цен и цены из сырого слоя. Повтор даёт тот же результат.

    payloads(имя сущности) отдаёт записи 1С. Товар, которого нет в записях, становится
    неактивным. Система не удаляет товар: на него ссылаются заказы.
    """
    now = timezone.now()
    currencies = {
        item["Ref_Key"]: ISO.get(_field(item, "Code")) or _field(item, "Description")
        for item in payloads(CURRENCIES)
    }

    types = {row.onec_ref: row for row in PriceType.objects.all()}
    live_types = set()
    for item in payloads(PRICE_TYPES):
        row = types.get(item["Ref_Key"]) or PriceType(onec_ref=item["Ref_Key"])
        new, was = row.pk is None, row.name
        row.name = _field(item, "Description")[:120]
        # Валюту 1С не указала — это тенге: без кода прайс и заказ печатали сумму без «₸».
        row.currency = (currencies.get(item.get("ВалютаЦены_Key", "")) or "KZT")[:10]
        row.with_vat = item.get("ЦенаВключаетНДС") is not False  # отметки нет — не выдумываем
        row.is_active = not item.get("DeletionMark", False)
        facts = ["name", "currency", "with_vat", "is_active"]
        # Обмен закрывает тип, который назвали закупочным. Открывает его только человек, и его
        # выбор во время обмена не теряется: назначение без причины не пишем.
        use = price_use(row.name)
        if new or (row.name != was and use == PriceType.Use.COST):
            row.use = use
            facts.append("use")
        row.save(update_fields=None if new else facts)
        types[row.onec_ref] = row
        live_types.add(row.onec_ref)
    PriceType.objects.exclude(onec_ref__in=live_types).update(is_active=False)

    packs = _price_packs()
    built = {base: _rebuild_products(payloads, base, now, packs) for base in Base.values}
    # Цены и типы цен — только официальной базы: из второй базы CRM берёт товары и остатки (S69).
    products = built[Base.MAIN]["rows"]

    # Срез последних цен: 1 цена на товар и тип цен. При споре берём позднюю дату.
    latest: dict[tuple[int, int], tuple[date, Decimal, str]] = {}
    for item in payloads(PRICES):
        product = products.get(item.get("Номенклатура_Key", ""))
        price_type = types.get(item.get("ТипЦен_Key", ""))
        if product is None or price_type is None or item.get("Active") is False:
            continue
        if not item.get("Period") or item.get("Цена") in (None, ""):
            continue  # строка без даты или без цены: цены в ней нет
        period = date.fromisoformat(str(item["Period"])[:10])
        key = (product.id, price_type.id)
        if key not in latest or period > latest[key][0]:
            currency = currencies.get(item.get("Валюта_Key", ""), "") or price_type.currency
            latest[key] = (period, Decimal(str(item["Цена"])), currency[:10])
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
    stock_lines = _rebuild_stock(payloads)
    main, second = built[Base.MAIN], built[Base.SECOND]
    return {
        **groups,
        "stock_lines": stock_lines,
        "products": main["live"],
        "products_new": main["new"],
        "products_changed": main["changed"],
        "products_hidden": main["hidden"],
        "second_products": second["live"],
        "price_types": len(live_types),
        "prices": len(latest),
    }


def _rebuild_products(payloads, base: str, now, packs) -> dict:
    """Товары 1 базы 1С из сырого слоя. Товар, которого нет в записях базы, становится
    неактивным. Ответ: товары базы по ссылке 1С и счётчики."""
    units = {item["Ref_Key"]: _field(item, "Description") for item in payloads(UNITS, base)}
    items = list(payloads(PRODUCTS, base))
    groups = {
        item["Ref_Key"]: _field(item, "Description") for item in items if item.get("IsFolder")
    }
    products = {row.onec_ref: row for row in Product.objects.filter(base=base)}
    # Первая загрузка базы — не новинки: новинка — товар, который пришёл к уже загруженной базе.
    seen_at = now if products else None
    fresh, changed, live = [], [], set()
    for item in items:
        if item.get("IsFolder"):
            continue
        name = " ".join(_field(item, "Description").split())
        size, pack_unit = parse_pack(name)
        known = products.get(item["Ref_Key"])
        from_price = size is None and known is not None and known.pk in packs
        if from_price:
            size, pack_unit = packs[known.pk]
        values = {
            "code": _field(item, "Code")[:20],
            "name": name[:255],
            "name_key": name_key(name)[:255],
            "article": _field(item, "Артикул")[:80],
            "unit": units.get(item.get("БазоваяЕдиницаИзмерения_Key", ""), "")[:20],
            "group_name": groups.get(item.get("Parent_Key", ""), "")[:255],
            "is_service": bool(item.get("Услуга", False)),
            "pack_size": size,
            "pack_unit": pack_unit,
            "pack_from_price": from_price,
            "is_active": not item.get("DeletionMark", False),
        }
        live.add(item["Ref_Key"])
        row = products.get(item["Ref_Key"])
        if row is None:
            row = Product(base=base, onec_ref=item["Ref_Key"], synced_at=now,
                          first_seen_at=seen_at, **values)  # fmt: skip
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
        Product.objects.filter(base=base, is_active=True)
        .exclude(onec_ref__in=live)
        .update(is_active=False, synced_at=now)
    )
    return {
        "rows": products,
        "live": len(live),
        "new": len(fresh),
        "changed": len(changed),
        "hidden": hidden,
    }


def group_duplicates() -> dict:
    """Одинаковое название и единица — 1 товар. 1 запись главная, другие записи — её копии.

    Главная запись — из официальной базы, если она там есть (D-169): выбор человека; иначе запись
    с ценой; иначе запись с меньшим кодом. Без записи официальной базы — те же правила во второй.
    Товар второй базы с тем же названием — копия (S69), но не «лишний код»: лишний код — копия
    той же базы. Система ничего не удаляет и не пишет в 1С. Лишний код убирают в 1С.
    """
    rows = list(Product.objects.filter(is_active=True, is_service=False).order_by("code", "id"))
    priced = set(Price.objects.values_list("product_id", flat=True))
    groups = defaultdict(list)
    for row in rows:
        groups[(row.name_key, row.unit)].append(row)
    changed, with_copies, copies = [], 0, 0
    for items in groups.values():
        pool = [item for item in items if item.base == Base.MAIN] or items
        main = (
            next((item for item in pool if item.main_fixed), None)
            or next((item for item in pool if item.id in priced), None)
            or pool[0]
        )
        extra = sum(1 for item in items if item is not main and item.base == main.base)
        with_copies += extra > 0
        copies += extra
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
    _follow_mains()
    return {"duplicate_groups": with_copies, "duplicate_copies": copies}


def replaced_by(ids=None) -> dict[int, int]:
    """Запись, по которой CRM товар больше не продаёт → запись, по которой продаёт (T62).

    Копия ведёт к своей главной записи. Код, который в 1С убрали, — к живой записи с тем же
    названием и единицей: лишние коды убирают в 1С, а сам товар остаётся. Живой записи нет —
    товара нет в ответе: он снят с продажи. ids — только эти товары."""
    rows = Product.objects.filter(is_service=False).exclude(is_active=True, duplicate_of=None)
    if ids is not None:
        rows = rows.filter(pk__in=list(ids))
    rows = list(rows.values_list("pk", "duplicate_of_id", "name_key", "unit"))
    live = _on_sale().filter(name_key__in={key for _, _, key, _ in rows}).order_by("-pk")
    mains = {(key, unit): pk for pk, key, unit in live.values_list("pk", "name_key", "unit")}
    found = {pk: main or mains.get((key, unit)) for pk, main, key, unit in rows}
    return {pk: main for pk, main in found.items() if main}


# Цена и остаток принадлежат коду 1С, а не товару: они за главной записью не идут.
OF_THE_CODE = (Product, Price, StockLine)


def followers():
    """Таблицы, где записи CRM называют товар: заказы, ожидания, образцы, файлы, замены."""
    for relation in Product._meta.get_fields(include_hidden=True):
        if relation.auto_created and not relation.concrete and not relation.many_to_many:
            if relation.related_model not in OF_THE_CODE:
                yield relation.related_model, relation.field.name


def _follow_mains() -> None:
    """Главной стала другая запись 1С — записи CRM переходят на неё (T62).

    Иначе резерв, ожидание клиента и замены остаются на прежнем коде: новый заказ видит товар
    свободным, а о приходе никто не узнаёт. Повтор безвреден: переходит только то, что отстало."""
    moves = replaced_by()
    if not moves:
        return
    # Эти модули зовут справочник: импорт при вызове.
    from apps.demand import service as demand
    from apps.orders import service as orders
    from apps.pricelists import service as pricelists

    for module in (orders, demand, pricelists):
        module.join_products(moves)
    for model, name in followers():
        _follow(model, name, moves)
    _refresh_packs()  # фасовка из прайса идёт за связанной строкой


def _follow(model, name: str, moves: dict[int, int]) -> None:
    rows = model.objects.filter(**{f"{name}__in": list(moves)})
    if model._meta.auto_created:
        return _follow_links(model, name, rows, moves)
    behind = defaultdict(list)
    for pk, old in rows.values_list("pk", f"{name}_id"):
        behind[moves[old]].append(pk)
    for main, ids in behind.items():
        model.objects.filter(pk__in=ids).update(**{name: main})


def _follow_links(model, name: str, rows, moves: dict[int, int]) -> None:
    """Связь «многие ко многим»: у файла или товара уже стоит главная запись — вторая лишняя."""
    other = next(f.attname for f in model._meta.fields if f.is_relation and f.name != name)
    for row in rows:
        main, end = moves[getattr(row, f"{name}_id")], getattr(row, other)
        same = model is Product.substitutes.through and main == end  # замена самого себя
        if same or model.objects.filter(**{f"{name}_id": main, other: end}).exists():
            row.delete()
        else:
            model.objects.filter(pk=row.pk).update(**{f"{name}_id": main})


def _groups():
    """Главные записи, у которых есть копии той же базы."""
    return (
        Product.objects.filter(is_active=True, duplicate_of=None)
        .annotate(copy_count=Count("copies", filter=Q(copies__base=F("base"))))
        .filter(copy_count__gt=0)
    )


def queue_counts() -> dict:
    """Товары с лишними кодами и строки прайса, которые ждут человека."""
    return {
        "codes": _groups().count(),
        "questions": PriceRow.objects.filter(status=PriceRow.Status.QUESTION).count(),
    }


def list_groups(*, limit: int = 50, offset: int = 0) -> tuple[list[Product], int, int]:
    """Главные записи, у которых есть копии. Отдаёт страницу, число групп и число копий."""
    mains = _groups().order_by("name_key", "id")
    total = mains.count()
    copies = extra_codes(Product.objects.filter(is_active=True)).count()
    page = list(mains.prefetch_related("copies__prices", "prices")[offset : offset + limit])
    return page, total, copies


def code_stock(ids) -> dict[int, Decimal] | None:
    """Остаток 1С за каждым кодом отдельно, без сложения с копиями: по нему выбирают главный код.
    Среза остатков нет — None: «пусто» и «не знаем» — разные ответы."""
    if stock_state() == "none":
        return None
    rows = StockLine.objects.filter(product_id__in=list(ids)).values_list("product_id")
    return dict(rows.annotate(total=Sum("quantity")))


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


def extra_codes(rows):
    """Лишние коды: копии той же базы 1С, что и главная запись. Товар второй базы с тем же
    названием — не лишний код, а тот же товар в другой базе (S69)."""
    return rows.exclude(duplicate_of=None).filter(base=F("duplicate_of__base"))


def same_base_copies(product: Product) -> list[Product]:
    """Копии товара из той же базы 1С: лишние коды для экранов «Товары» и «Очередь справочника».

    Копии берутся из prefetch_related("copies"), если он был: без запросов в цикле."""
    return [copy for copy in product.copies.all() if copy.base == product.base]


# Подбор товара в заказе, прайсе и кампании: первые строки. То же число — PICK в web/src/hooks.ts.
PICK_ROWS = 20


# Чего не хватает товару: число в «Качестве данных» и отбор в «Товарах» — один и тот же список.
LACKS = ("no_pack", "no_group", "no_price", "no_quality")


def _lacking(rows, lack: str):
    if lack == "no_pack":
        return rows.filter(pack_size=None)
    if lack == "no_group":
        return rows.filter(group_name="")
    if lack == "no_quality":
        # База файлов зовёт справочник: импорт при вызове.
        from apps.library import service as library

        return rows.exclude(pk__in=library.covered())
    # В прайс идёт только цена для клиентов (PriceType.for_sale): иначе товар без цены.
    priced = Price.objects.filter(
        product=OuterRef("pk"), price_type__is_active=True, price_type__use=PriceType.Use.SALE
    )
    return rows.exclude(Exists(priced))


def titled(text: str, path: str = "") -> Q:
    """Условие «товар зовут так»: каждое слово, порядок любой. path — путь к товару, «product__»."""
    return all_words(f"{path}name_key", name_key(text))


def search_products(
    query: str = "", *, limit: int = 50, offset: int = 0, lack: str = ""
) -> tuple[list[Product], int]:
    """Активные товары по названию, коду или артикулу. Копии в список не входят.

    Поиск по коду копии находит главную запись её группы. lack — только товары, где чего-то
    не хватает (LACKS).
    """
    rows = _on_sale()
    if lack:
        rows = _lacking(rows, lack)
    text = " ".join(query.split())
    if text:
        condition = (
            Q(code__icontains=text) | Q(article__icontains=text) | Q(copies__code__icontains=text)
        )
        rows = rows.filter(condition | either(text, titled)).distinct()
    total = rows.count()
    page = list(rows.prefetch_related("prices__price_type", "copies")[offset : offset + limit])
    return page, total


def _by_words(text: str) -> list[tuple[Product, int]]:
    """Товары и число совпавших слов текста: больше слов — выше. Слово короче 4 букв система не
    ищет: «мне», «для»."""
    words = [word for word in name_key(text).split() if len(word) >= 4][:12]
    if not words:
        return []
    stems = {word[:-2] if len(word) > 6 else word for word in words}  # «глазурь» и «глазури»
    rows = _on_sale()
    found = {}
    for stem in stems:
        for product in rows.filter(name_key__folded=stem)[:50]:
            found.setdefault(product.pk, [product, 0])[1] += 1
    return sorted(
        ((product, count) for product, count in found.values()),
        key=lambda pair: (-pair[1], pair[0].name_key),
    )


def match_ids(text: str) -> tuple[list[int], bool]:
    """Товары, где совпало больше всего слов текста, и совпали ли все слова (S80)."""
    found = _by_words(text)
    words = {word for word in name_key(text).split() if len(word) >= 4}
    best = found[0][1] if found else 0
    return [product.pk for product, count in found if count == best], best >= len(words) > 0


def match_products(text: str, *, limit: int = 6, price_type_id: int | None = None) -> list[dict]:
    """Товары для ответа агента по словам сообщения клиента. Больше совпавших слов — выше.
    price_type_id: тип цен клиента — в ответе цена этого типа, если она в тенге (D-347)."""
    result = []
    for product, _ in _by_words(text)[:limit]:
        card = {"товар": product.name, "единица": product.unit}
        if product.pack_size:
            card["фасовка"] = pack_text(product.pack_size, product.pack_unit)
        if price_type_id is not None:
            rows = product.prices.filter(price_type_id=price_type_id)
            price = rows.select_related("price_type").first()
            # Цену без НДС называет менеджер: «без НДС» агенту писать нельзя (D-354, limits.md).
            # Закупочную цену не называет никто (T93).
            kind = price.price_type if price else None
            if kind and kind.for_sale and kind.with_vat and in_tenge(price):
                card["цена в тенге"] = float(price.value)
        result.append(card)
    return result


def price_ids(ids) -> set[int]:
    """Номера товаров из списка, которые ещё попадают в прайс."""
    return set(_on_sale().filter(pk__in=list(ids)).values_list("pk", flat=True))


def price_products() -> list[dict]:
    """Товары раздела «Прайс»: рубрика 1С, фасовка и цена каждого типа цен.

    Цена типа: значение, валюта и дата цены из 1С.
    """
    rows = (
        _on_sale().prefetch_related("prices__price_type").order_by("group_name", "name_key", "id")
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
                if price.price_type.for_sale
            },
        }
        for product in rows
    ]


def _rebuild_stock(payloads: Callable[..., Iterable[dict]]) -> int:
    """Склады и остатки по товару и складу из среза 1С (S35). Счета 1310–1330 складываются.

    Склад 1С без записи — новая запись без режима документов; склад второй базы — «без
    документов» (D-169). Режим, заданный человеком, сборка не меняет. Товар 1С без записи
    в системе пропускается. Остатки строятся заново."""
    total: dict[tuple[int, str, str], Decimal] = {}
    names: dict[tuple[str, str], str] = {}
    for base in Base.values:
        known = {row.onec_ref: row for row in Warehouse.objects.filter(base=base)}
        seen = set()
        for item in payloads(WAREHOUSES, base):
            ref, name = item["Ref_Key"], _field(item, "Description")[:255]
            active = not item.get("DeletionMark", False)
            seen.add(ref)
            row = known.get(ref)
            if row is None:
                docs = Warehouse.Docs.WITHOUT if base == Base.SECOND else Warehouse.Docs.UNSET
                known[ref] = Warehouse.objects.create(
                    base=base, onec_ref=ref, name=name, is_active=active, docs=docs
                )
            elif (row.name, row.is_active) != (name, active):
                row.name, row.is_active = name, active
                row.save(update_fields=["name", "is_active"])
        Warehouse.objects.filter(base=base).exclude(onec_ref__in=seen).update(is_active=False)
        names.update({(base, ref): row.name for ref, row in known.items()})
        products = dict(Product.objects.filter(base=base).values_list("onec_ref", "id"))
        for item in payloads(STOCK, base):
            product_id = products.get(item.get("Номенклатура_Key", ""))
            if product_id is None:
                continue
            key = (product_id, base, item.get("Склад_Key", "") or "")
            total[key] = total.get(key, Decimal(0)) + Decimal(str(item.get("Количество") or 0))
    StockLine.objects.all().delete()
    StockLine.objects.bulk_create(
        [
            StockLine(
                product_id=product_id,
                base=base,
                warehouse_ref=store,
                quantity=quantity,
                warehouse=names.get((base, store), ""),
            )  # fmt: skip
            for (product_id, base, store), quantity in total.items()
            if quantity
        ],
        batch_size=500,
    )
    return StockLine.objects.count()


def two_bases() -> bool:
    """Подключена вторая база 1С (S69, D-169): у неё есть живой склад. Тогда остаток считается
    по базам: вторая — весь товар на складе, официальная — товар с документами."""
    return Warehouse.objects.filter(base=Base.SECOND, is_active=True).exists()


def stock_state() -> str:
    """Готовность остатков (S35): «none» — среза нет; «no_modes» — складам не задан режим
    документов; «ready» — остаток считается. При 2 базах режим складов официальной базы не
    нужен: склады второй базы CRM создаёт «без документов», и сменить режим им нельзя (D-169)."""
    if not StockLine.objects.exists():
        return "none"
    if not Warehouse.objects.exclude(docs="").exists():
        return "no_modes"
    return "ready"


def stock_of(ids, docs: str) -> dict[int, Decimal]:
    """Остаток 1С главных товаров на складах режима docs и общих складах: главная запись и её
    копии (S35).

    1 заказ не смешивает режимы документов (решение 7 проекта). Товара нет в срезе — 0."""
    stores = Q(pk__in=[])
    for base, ref in Warehouse.objects.filter(docs__in=[docs, Warehouse.Docs.BOTH]).values_list(
        "base", "onec_ref"
    ):
        stores |= Q(base=base, warehouse_ref=ref)
    return _stock_on(ids, stores)


def base_stock(ids, base: str) -> dict[int, Decimal]:
    """Остаток 1 базы 1С по всем её складам (S69, D-169): вторая — товар на складе, официальная —
    товар с документами. Главная запись и её копии; товара нет в срезе — 0."""
    return _stock_on(ids, Q(base=base))


def whole_stock(ids) -> dict[int, Decimal] | None:
    """Весь товар на складе для закупа (D-205): 2 базы — вторая база, 1 база — все её склады.
    Режим документов тут не важен: закупщик смотрит, сколько товара есть. Остаток не готов
    (stock_state) — None: ноль и «не знаем» — разные ответы."""
    if stock_state() != "ready":
        return None
    return base_stock(ids, Base.SECOND if two_bases() else Base.MAIN)


def _stock_on(ids, stores: Q) -> dict[int, Decimal]:
    """Сумма строк среза по главным товарам ids на складах stores: свой код, копии и коды, которые
    в 1С пометили на удаление вместе с остатком. Товар от пометки со склада не пропал."""
    out = dict.fromkeys(ids, Decimal(0))
    mains = {old: main for old, main in replaced_by().items() if main in out and old not in out}
    rows = StockLine.objects.filter(stores, product_id__in=[*out, *mains])
    for product_id, quantity in rows.values_list("product_id", "quantity"):
        out[mains.get(product_id, product_id)] += quantity
    return out


def shared_stock() -> bool:
    """Есть общий склад на оба режима документов: резерв любого заказа уменьшает его остаток."""
    return Warehouse.objects.filter(docs=Warehouse.Docs.BOTH, is_active=True).exists()


def warehouses() -> list[dict]:
    """Склады 1С для консоли: имя, режим документов, число строк остатка."""
    counts = {
        (base, ref): n
        for base, ref, n in StockLine.objects.values("base", "warehouse_ref")
        .annotate(n=Count("id"))
        .values_list("base", "warehouse_ref", "n")
    }
    return [
        {"id": row.pk, "name": row.name, "base": row.base, "docs": row.docs,
         "lines": counts.get((row.base, row.onec_ref), 0)}
        for row in Warehouse.objects.filter(is_active=True)
    ]  # fmt: skip


def set_warehouse_docs(warehouse_id: int, docs: str) -> Warehouse:
    """Режим документов склада. Неизвестный склад — 404, неизвестный режим — 422."""
    if docs not in Warehouse.Docs.values:
        raise ApiProblem(422, "bad_docs")
    row = Warehouse.objects.filter(pk=warehouse_id, is_active=True).first()
    if row is None:
        raise ApiProblem(404, "not_found")
    # Вторая база — товар без документов (D-119, D-169): другой режим её складу не дать.
    if row.base == Base.SECOND and docs != Warehouse.Docs.WITHOUT:
        raise ApiProblem(409, "second_base_without_docs")
    row.docs = docs
    row.save(update_fields=["docs"])
    return row


def lock_products(ids) -> None:
    """Замок строк товаров до конца транзакции (S35). Порядок по номеру: без взаимной блокировки."""
    list(Product.objects.select_for_update().filter(pk__in=list(ids)).order_by("pk").values("pk"))


# Замен у 1 товара не больше 10: форма заказа показывает их в 1 строке.
SUBSTITUTES_MAX = 10


def substitutes(ids) -> dict[int, list[Product]]:
    """Замены товаров (S35, D-141): {товар: [активные главные записи по названию]}."""
    rows = (
        Product.substitutes.through.objects.filter(
            from_product_id__in=list(ids), to_product__is_active=True, to_product__duplicate_of=None
        )
        .select_related("to_product")
        .order_by("to_product__name_key", "to_product_id")
    )
    found: dict[int, list[Product]] = defaultdict(list)
    for row in rows:
        found[row.from_product_id].append(row.to_product)
    return dict(found)


def set_substitutes(product_id: int, ids, *, was=None, actor, request=None) -> list[Product]:
    """Закуп задаёт замены товара вручную. Замена — активная главная запись, не сам товар.
    was — список, который человек видел: меняется только разница с ним. То, что добавил коллега,
    и замена, которую временно отключили в 1С, остаются (D-351). None — заменить целиком."""
    with transaction.atomic():
        product = _on_sale().select_for_update().filter(pk=product_id).first()
        if product is None:
            raise ApiProblem(404, "not_found")
        before = set(product.substitutes.values_list("pk", flat=True))
        after = set(merged(before, ids, was))
        added = after - before
        if _on_sale().filter(pk__in=added).exclude(pk=product.pk).count() != len(added):
            raise ApiProblem(422, "bad_substitute")
        # Отключённую замену человек не видит: в пределе её нет.
        if _on_sale().filter(pk__in=after).count() > SUBSTITUTES_MAX:
            raise ApiProblem(422, "too_many_substitutes")
        product.substitutes.set(after)
    record("catalog.substitutes_set", actor=actor, request=request, obj=product,
           data={"before": sorted(before), "after": sorted(after)})  # fmt: skip
    return substitutes([product.pk]).get(product.pk, [])


def order_products(ids) -> dict[int, Product]:
    """Товары для строк заказа: активные главные записи без услуг, с ценами всех типов.

    Номер прежней записи отдаёт запись, которая её заменила: открытая форма, техкарта и товар
    сайта помнят старый номер (T62)."""
    ids = set(ids)
    moves = replaced_by(ids)
    rows = _on_sale().filter(pk__in=ids | set(moves.values()))
    found = {row.pk: row for row in rows.prefetch_related("prices__price_type")}
    return {pk: found[moves.get(pk, pk)] for pk in ids if moves.get(pk, pk) in found}


def product_names(ids) -> dict[int, str]:
    """Имя товара по номеру, и у снятого с продажи: старая строка называет товар, а не номер."""
    return dict(Product.objects.filter(pk__in=list(ids)).values_list("pk", "name"))


# Единицы меры: цена 1С за такую единицу — цена за кг, литр или грамм, без пересчёта.
MEASURES = {"кг", "г", "л", "мл", "т"}
# В названии несколько тар: «500гр*24шт», «6х1кг», «коробка 6шт». Сколько кг в «шт», не понять.
MANY = re.compile(r"\d\s*шт|\d\s*[^\W\d]*\.?\s*[xх×*]\s*\d", re.I)


def unit_key(unit: str) -> str:
    """Единица для сравнения: «шт», «шт.» и «Шт» — 1 единица."""
    return unit.strip().lower().rstrip(".")


def by_piece(unit: str) -> bool:
    """Товар считают штуками: 1,5 шт в накладной не бывает."""
    return unit_key(unit) == "шт"


def other_unit(was: str, now: str) -> bool:
    """1С сменила единицу товара: «100 кг» и «100 шт» — разное количество. Пустая единица
    ничего не говорит."""
    return bool(unit_key(was) and unit_key(now)) and unit_key(was) != unit_key(now)


def measure(product) -> tuple[Decimal, str]:
    """Делитель цены 1С и мера, за которую выходит цена. 1С даёт цену за единицу товара. Единица —
    мешок, штука или упаковка, а фасовка известна («25 кг»): цену делят на 25 и пишут за кг.
    Единица — мера (кг, л), единицы нет, фасовка не в мере («100 шт») или тар несколько:
    цена остаётся за единицу товара."""
    unit, pack = unit_key(product.unit), unit_key(product.pack_unit)
    if not unit or unit in MEASURES or not product.pack_size or pack not in MEASURES:
        return Decimal(1), product.unit
    if MANY.search(product.name):
        return Decimal(1), product.unit
    return product.pack_size, product.pack_unit


def in_tenge(price: Price) -> bool:
    return (price.currency or price.price_type.currency) in TENGE


def price_of(
    product: Product, price_type_id: int | None, *, vat: bool = False
) -> tuple[Decimal | None, date | None]:
    """Цена товара в тенге для типа цен и дата цены из 1С. Нет цены, тип выключен или закупочный
    (T93) — (None, None). Цена в другой валюте — тоже: заказ, счёт 1С и сайт считают в тенге
    (D-353). vat — цена без НДС тоже не подходит: сайт не говорит о НДС (D-354).

    Читает цены, которые уже загружены вместе с товаром (prefetch_related «prices»).
    """
    for price in product.prices.all():
        kind = price.price_type
        if kind.pk != price_type_id or not kind.for_sale or (vat and not kind.with_vat):
            continue
        if in_tenge(price):
            return price.value, price.period
    return None, None


def get_price_type(price_type_id: int | None, *, vat: bool = False) -> PriceType | None:
    """Тип цен для клиента в тенге по номеру. Нет такого типа, выключен или закупочный — None.
    vat — только с НДС внутри."""
    if price_type_id is None:
        return None
    return next((row for row in price_types(vat=vat) if row.pk == price_type_id), None)


def new_products(since, until) -> list[dict]:
    """Новинки (S102, D-188): товары, впервые пришедшие из 1С после since и не позже until.

    Не новинка: услуга, неактивный товар, копия главной записи и товар, у которого раньше уже
    была запись с тем же названием (тот же товар под новым кодом или во второй базе)."""
    rows = list(
        _on_sale()
        .filter(first_seen_at__gt=since, first_seen_at__lte=until)
        .order_by("first_seen_at", "id")
    )
    older = set(
        Product.objects.filter(name_key__in=[row.name_key for row in rows])
        .filter(Q(first_seen_at__isnull=True) | Q(first_seen_at__lte=since))
        .values_list("name_key", flat=True)
    )
    return [
        {"id": row.pk, "name": row.name, "group": row.group_name}
        for row in rows
        if row.name_key not in older
    ]


def units_of(ids) -> dict[int, str]:
    """Единица учёта товаров: кг, шт. Пусто — в 1С её нет."""
    return dict(Product.objects.filter(pk__in=ids).values_list("pk", "unit"))


def groups_of(ids) -> dict[int, str]:
    """Рубрика 1С каждого товара из списка. Нет рубрики — пустая строка."""
    rows = Product.objects.filter(pk__in=list(ids)).values_list("pk", "group_name")
    return dict(rows)


def group_names() -> list[str]:
    """Группы 1С активных товаров: выбор «белого пятна» в разделе «Кампании»."""
    rows = Product.objects.filter(is_active=True, is_service=False).exclude(group_name="")
    return sorted(set(rows.values_list("group_name", flat=True)), key=alphabet)


def group_products(group: str) -> set[int]:
    """Товары группы 1С, копии включительно: заказ мог взять копию."""
    return set(Product.objects.filter(group_name=group).values_list("pk", flat=True))


def known_ids(ids) -> set[int]:
    """Номера товаров из списка, которые есть в базе."""
    return set(Product.objects.filter(pk__in=list(ids)).values_list("pk", flat=True))


def price_types(*, foreign: bool = False, vat: bool = False) -> list[PriceType]:
    """Типы цен, которые можно назвать клиенту, в тенге. foreign — и в другой валюте: прайс-лист
    и «Товары» пишут её знак. vat — только с НДС внутри: их называют агент и сайт (D-354)."""
    rows = PriceType.objects.all() if foreign else PriceType.objects.filter(currency__in=TENGE)
    return [row for row in rows if row.for_sale and (row.with_vat or not vat)]


def foreign_types() -> list[dict]:
    """Типы цен не в тенге: экран говорит, почему их нет в выборе (D-353)."""
    rows = [row for row in price_types(foreign=True) if row.currency not in TENGE]
    return [{"id": row.pk, "name": row.label, "currency": row.currency} for row in rows]


def bare_types() -> list[str]:
    """Типы цен без НДС: агент и сайт их не называют, экран говорит почему (D-354)."""
    return [row.name for row in price_types() if not row.with_vat]


def cost_types() -> list[PriceType]:
    """Закупочные типы цен и типы без назначения (T93): только с правом catalog.cost."""
    return [row for row in PriceType.objects.filter(is_active=True) if not row.for_sale]


def price_uses() -> list[dict]:
    """Типы цен 1С для консоли: имя, назначение, число цен."""
    rows = PriceType.objects.filter(is_active=True).annotate(n=Count("prices")).order_by("name")
    return [{"id": row.pk, "name": row.name, "use": row.use, "prices": row.n} for row in rows]


def set_price_use(price_type_id: int, use: str) -> PriceType:
    """Владелец задал назначение типа цен. Неизвестный тип — 404, назначение — 422."""
    if use not in (PriceType.Use.SALE, PriceType.Use.COST):
        raise ApiProblem(422, "bad_request")
    row = PriceType.objects.filter(pk=price_type_id, is_active=True).first()
    if row is None:
        raise ApiProblem(404, "not_found")
    row.use = use
    row.save(update_fields=["use"])
    return row


def synced_at():
    """Время последнего изменения товаров из 1С. Нет товаров — None."""
    return Product.objects.aggregate(last=Max("synced_at"))["last"]


def quality() -> dict:
    """Справочник для панели «Качество данных»: активные товары, лишние коды 1С, товары без
    фасовки, без группы и без цены. Копию считает только «лишний код»: товаров здесь столько же,
    сколько в разделе «Товары» (T62)."""
    rows = Product.objects.filter(is_active=True, is_service=False)
    mains = _on_sale()
    return {
        "products": mains.count(),
        "extra_codes": extra_codes(rows).count(),
        **{lack: _lacking(mains, lack).count() for lack in LACKS},
    }


def base_refs(ids, base: str) -> dict[int, str]:
    """Ссылка 1С товара в базе base (T43): сама запись, если она из этой базы, иначе живая копия
    группы из этой базы (вторая база — тот же товар с тем же названием, S69). Нет — товара нет
    в ответе."""
    ids = list(ids)
    found = dict(Product.objects.filter(pk__in=ids, base=base).values_list("pk", "onec_ref"))
    copies = (
        Product.objects.filter(
            duplicate_of_id__in=[pk for pk in ids if pk not in found], base=base, is_active=True
        )  # fmt: skip
        .order_by("pk")
        .values_list("duplicate_of_id", "onec_ref")
    )
    for main, ref in copies:
        found.setdefault(main, ref)
    return found


def ids_by_ref(base: str = Base.MAIN) -> dict[str, int]:
    """Код 1С товара базы → номер главной записи товара (S58): строки продаж 1С идут на 1 товар.
    Товар второй базы — копия главной записи официальной базы (S69, T38)."""
    moves = replaced_by()
    rows = Product.objects.filter(base=base).values_list("onec_ref", "pk")
    return {ref: moves.get(pk, pk) for ref, pk in rows}


# --- Сверка с прайсом Excel (T16, D-106) -----------------------------------------------------

# Пределы те же, что у загрузки клиентов: тексты ошибок общие.
MAX_PRICE_BYTES = 10 * 1024 * 1024
MAX_PRICE_ROWS = 20000
CLOSE = 0.6
CANDIDATES = 5
# Скобка с числом в названии — фасовка или размер: «(25кг)», «(1,5кг/12кг)», «(13кг)».
NUMBER_BRACKET = re.compile(r"\([^)]*\d[^)]*\)")


def match_key(name: str) -> str:
    """Ключ сверки названий: без фасовки, веса и знаков. «Конфитюр "Вишня" (6 кг)» и «Конфитюр
    Вишня 6кг» дают 1 ключ."""
    return name_key(WEIGHT.sub(" ", NUMBER_BRACKET.sub(" ", name)))


def _text(value) -> str:
    return " ".join(str(value).split()) if value is not None else ""


def _price_columns(cells: list[str]) -> dict | None:
    """Заголовок прайса: колонки «Наименование» и «Цена», по возможности «№»."""
    lowered = [cell.lower() for cell in cells]
    name = next((i for i, cell in enumerate(lowered) if cell.startswith("наименование")), None)
    price = next((i for i, cell in enumerate(lowered) if cell.startswith("цена")), None)
    if name is None or price is None:
        return None
    number = next((i for i, cell in enumerate(lowered) if cell in ("№", "n", "no", "#")), None)
    return {"name": name, "price": price, "number": number}


def _prices(value) -> tuple[Decimal | None, Decimal | None, bool]:
    """Цена строки: число — 1 цена; «1295/1380» — без документов и с документами; пусто — нет
    цены. Иное — плохая цена (третье значение)."""
    if value is None or _text(value) == "":
        return None, None, False
    if isinstance(value, bool):
        return None, None, True
    if isinstance(value, int | float | Decimal):
        parts = [str(value)]
    else:
        parts = [part.replace(" ", "").replace(",", ".") for part in str(value).split("/")]
    try:
        numbers = [Decimal(part).quantize(Decimal("0.01"), ROUND_HALF_UP) for part in parts if part]
    except InvalidOperation:
        return None, None, True
    if not 1 <= len(numbers) <= 2 or any(not n.is_finite() or n < 0 for n in numbers):
        return None, None, True
    return numbers[0], numbers[-1], False


def _at(values, index):
    return values[index] if index is not None and index < len(values) else None


def read_price_sheet(data: bytes) -> list[dict]:
    """Строки прайса Excel: группа (строка без товара), название, цены, фасовка из названия."""
    found, header = [], False
    for _name, rows in tables.excel(data):
        columns, group = None, ""
        for values in rows:
            cells = [_text(value) for value in values]
            if columns is None:
                columns = _price_columns(cells)
                header = header or columns is not None
                continue
            name = _text(_at(values, columns["name"]))
            number = _text(_at(values, columns["number"]))
            price, price_docs, bad = _prices(_at(values, columns["price"]))
            item = name and (number.replace(".", "", 1).isdigit() or price is not None or bad)
            if not item:
                text = next((cell for cell in cells if cell), "")
                group = text[:255] if text else group
                continue
            size, unit = parse_pack(name)
            found.append({"group": group, "name": name[:255], "price": price,
                          "price_docs": price_docs, "bad_price": bad, "pack_size": size,
                          "pack_unit": unit})  # fmt: skip
            if len(found) > MAX_PRICE_ROWS:
                raise ApiProblem(422, "too_many_rows")
    if not header:
        raise ApiProblem(422, "price_no_header")
    if not found:
        raise ApiProblem(422, "empty_file")
    return found


def _candidates() -> tuple[dict[str, list[Product]], list[str]]:
    rows = _on_sale()
    by_key: dict[str, list[Product]] = defaultdict(list)
    for product in rows.order_by("name_key", "id"):
        by_key[match_key(product.name)].append(product)
    return by_key, list(by_key)


def _match(row: PriceRow, by_key, keys, links) -> None:
    """Товар строки: решение человека; иначе 1 товар с тем же ключом (при 2 и более — с той
    же фасовкой); иначе вопрос с похожими товарами."""
    link = links.get(row.name_key)
    if link is not None:
        row.product_id = link.product_id
        row.status = PriceRow.Status.LINKED if link.product_id else PriceRow.Status.ABSENT
        return
    key = match_key(row.name)
    same = by_key.get(key, [])
    if len(same) > 1 and row.pack_size:
        same = [p for p in same if (p.pack_size, p.pack_unit) == (row.pack_size, row.pack_unit)]
    if len(same) == 1:
        row.product, row.status = same[0], PriceRow.Status.AUTO
        return
    close = same or [product for near in difflib.get_close_matches(key, keys, n=CANDIDATES,
                                                                  cutoff=CLOSE)
                     for product in by_key[near]]  # fmt: skip
    row.product, row.status = None, PriceRow.Status.QUESTION
    row.candidates = [product.pk for product in close[:CANDIDATES]]


def _price_packs() -> dict[int, tuple[Decimal, str]]:
    """Фасовка из прайса для товаров, связанных со строками с фасовкой в названии. Товар у
    строки есть только при связи системы или человека."""
    rows = PriceRow.objects.filter(product__isnull=False, pack_size__isnull=False)
    return {row.product_id: (row.pack_size, row.pack_unit) for row in rows.order_by("position")}


def _refresh_packs() -> int:
    """Фасовка товара без веса в названии — из связанной строки прайса. Связь снята —
    фасовка из прайса уходит."""
    packs = _price_packs()
    changed = []
    for product in Product.objects.filter(Q(pack_from_price=True) | Q(pk__in=list(packs))):
        size, unit = parse_pack(product.name)
        from_price = size is None and product.pk in packs
        if from_price:
            size, unit = packs[product.pk]
        if (product.pack_size, product.pack_unit, product.pack_from_price) != (
            size,
            unit,
            from_price,
        ):
            product.pack_size, product.pack_unit, product.pack_from_price = size, unit, from_price
            changed.append(product)
    Product.objects.bulk_update(changed, ["pack_size", "pack_unit", "pack_from_price"])
    return len(changed)


def load_price_sheet(*, data: bytes, file_name: str, user, request=None) -> dict:
    """Новый прайс Excel: строки заменяют прошлый прайс, система связывает их с товарами 1С.
    Решения человека по строкам остаются (PriceLink)."""
    if len(data) > MAX_PRICE_BYTES:
        raise ApiProblem(413, "file_too_large")
    if not file_name.lower().endswith(".xlsx"):
        raise ApiProblem(422, "price_xlsx_only")
    parsed = read_price_sheet(data)
    by_key, keys = _candidates()
    links = {link.name_key: link for link in PriceLink.objects.all()}
    with transaction.atomic():
        PriceSheet.objects.all().delete()
        sheet = PriceSheet.objects.create(file_name=file_name[:255], uploaded_by=user)
        rows = []
        for position, item in enumerate(parsed, start=1):
            row = PriceRow(sheet=sheet, position=position, group=item["group"], name=item["name"],
                           name_key=name_key(item["name"])[:255], price=item["price"],
                           price_docs=item["price_docs"], pack_size=item["pack_size"],
                           pack_unit=item["pack_unit"])  # fmt: skip
            _match(row, by_key, keys, links)
            rows.append(row)
        PriceRow.objects.bulk_create(rows)
        packs = _refresh_packs()
    counts = _price_counts()
    record("catalog.price_sheet_loaded", actor=user, request=request, obj=sheet,
           data={"file": sheet.file_name, "packs": packs, **counts})  # fmt: skip
    return price_check()


def _product_out(product: Product) -> dict:
    prices = [{"type": price.price_type.label, "value": price.value}
              for price in product.prices.all() if price.price_type.for_sale]  # fmt: skip
    return {"id": product.pk, "name": product.name, "code": product.code,
            "pack": pack_text(product.pack_size, product.pack_unit),
            "pack_from_price": product.pack_from_price, "prices": prices}  # fmt: skip


def _price_counts() -> dict:
    rows = PriceRow.objects.all()
    by_status = dict(rows.values_list("status").annotate(n=Count("id")).order_by())
    mains = _on_sale()
    total = mains.count()
    packed = mains.exclude(pack_size=None).count()
    share = percent(packed, total)
    return {"rows": rows.count(),
            **{status: by_status.get(status, 0) for status in PriceRow.Status.values},
            "no_price": rows.filter(price=None).count(),
            "two_prices": rows.exclude(price=None).exclude(price=F("price_docs")).count(),
            "packs_from_price": mains.filter(pack_from_price=True).count(),
            "pack_share": None if share is None else float(share)}  # fmt: skip


def price_check(status: str = "") -> dict:
    """Сверка с прайсом: файл, счёт строк по состояниям, строки с товаром или кандидатами."""
    sheet = PriceSheet.objects.select_related("uploaded_by").first()
    rows = PriceRow.objects.select_related("product").prefetch_related(
        "product__prices__price_type"
    )
    if status:
        if status not in PriceRow.Status.values:
            raise ApiProblem(422, "bad_status")
        rows = rows.filter(status=status)
    rows = list(rows)
    ids = {pk for row in rows for pk in row.candidates}
    near = order_products(ids)  # снятый с продажи товар связать нельзя: не предлагаем
    who = sheet.uploaded_by if sheet else None
    return {
        "sheet": {"file_name": sheet.file_name, "uploaded_at": sheet.uploaded_at,
                  "uploaded_by": (who.get_full_name() or who.email) if who else ""}
        if sheet else None,
        "counts": _price_counts(),
        "rows": [{"id": row.pk, "position": row.position, "group": row.group, "name": row.name,
                  "price": row.price, "price_docs": row.price_docs,
                  "pack": pack_text(row.pack_size, row.pack_unit), "status": row.status,
                  "product": _product_out(row.product) if row.product else None,
                  "candidates": [_product_out(product) for product in dict.fromkeys(
                      near[pk] for pk in row.candidates if pk in near)]}
                 for row in rows],
    }  # fmt: skip


def decide_price_row(*, row_id: int, product_id: int | None, user, request=None) -> dict:
    """Человек связывает строку прайса с товаром 1С или отвечает «нет в 1С» (product_id пуст).
    Решение хранится по названию строки и переживает новый прайс."""
    with transaction.atomic():
        row = PriceRow.objects.select_for_update().filter(pk=row_id).first()
        if row is None:
            raise ApiProblem(404, "not_found")
        product = None
        if product_id is not None:
            product = order_products([product_id]).get(product_id)
            if product is None:
                raise ApiProblem(422, "bad_product")
        PriceLink.objects.update_or_create(
            name_key=row.name_key, defaults={"product": product, "decided_by": user}
        )
        PriceRow.objects.filter(name_key=row.name_key).update(
            product=product,
            candidates=[],
            status=PriceRow.Status.LINKED if product else PriceRow.Status.ABSENT,
        )
        _refresh_packs()
    record("catalog.price_row_decided", actor=user, request=request, obj=row,
           data={"product": product.pk if product else None})  # fmt: skip
    return _price_row_out(row_id)


def reopen_price_row(*, row_id: int, user, request=None) -> dict:
    """Решение по строке прайса снято: строка снова такая, какой её связала CRM, — вопрос с
    похожими товарами или своя пара."""
    with transaction.atomic():
        row = PriceRow.objects.select_for_update().filter(pk=row_id).first()
        if row is None:
            raise ApiProblem(404, "not_found")
        PriceLink.objects.filter(name_key=row.name_key).delete()
        by_key, keys = _candidates()
        same = list(PriceRow.objects.filter(name_key=row.name_key))
        for item in same:
            _match(item, by_key, keys, {})
        PriceRow.objects.bulk_update(same, ["product", "status", "candidates"])
        _refresh_packs()
    record("catalog.price_row_reopened", actor=user, request=request, obj=row)
    return _price_row_out(row_id)


def _price_row_out(row_id: int) -> dict:
    return next(item for item in price_check()["rows"] if item["id"] == row_id)
