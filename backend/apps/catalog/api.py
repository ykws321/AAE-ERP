"""Маршруты раздела «Товары». Товары и цены приходят из 1С: система их только показывает."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from ninja import File, Query, Router, Schema
from ninja.files import UploadedFile

from apps.accounts.permissions import (
    has_action,
    require_action,
    require_section,
    sections_of,
    sees_stock,
)
from apps.library import service as library
from apps.orders import service as orders

from . import service

router = Router(tags=["products"])
HIDDEN_STOCK = {"stock_state": "hidden", "two_bases": False, "stock_at": None}


class PriceOut(Schema):
    type: str
    value: Decimal
    currency: str
    period: date
    with_vat: bool


class ProductRef(Schema):
    id: int
    code: str
    name: str
    unit: str


class QualityOut(Schema):
    id: int
    valid_until: date | None
    expired: bool


class ProductOut(Schema):
    id: int
    code: str
    name: str
    article: str
    unit: str
    group_name: str
    pack_size: Decimal | None
    pack_unit: str
    other_codes: list[str]
    prices: list[PriceOut]
    # Замены товара (S35): закуп задаёт их вручную.
    substitutes: list[ProductRef]
    # Свободный остаток 1С минус резерв заказов (S04): без документов и с документами.
    # При 2 базах «без документов» — весь товар на складе. Остатки не готовы — None.
    free_without: Decimal | None = None
    free_with: Decimal | None = None
    # Документ о качестве из базы файлов (D-310). Раздела «Документы» у роли нет — None.
    quality: QualityOut | None = None


class SubstitutesIn(Schema):
    ids: list[int]
    # Список, который видело окно: сервер меняет только разницу с ним (D-351).
    was: list[int] | None = None


def _ref(product) -> dict:
    return {"id": product.id, "code": product.code, "name": product.name, "unit": product.unit}


def _quality(item) -> dict | None:
    if item is None:
        return None
    return {"id": item.pk, "valid_until": item.valid_until, "expired": library.expired(item)}


class ProductPage(Schema):
    total: int
    synced_at: datetime | None
    price_types: list[str]
    # Закупочные типы цен (T93, D-336). Пусто — их нет или у человека нет права catalog.cost.
    cost_types: list[str]
    items: list[ProductOut]
    # Остатки 1С (S04): «ready», «none» — среза нет, «no_modes» — складам не задан режим,
    # «hidden» — у роли нет заказов и склада.
    stock_state: str
    two_bases: bool
    stock_at: datetime | None


@router.get("/pick", response=list[ProductRef])
@require_section("products", "orders", "claims", "samples", "documents", "catalog_queue")
def pick_products(request, q: str = "", limit: int = Query(8, ge=1, le=service.PICK_ROWS)):
    """Подбор 1 товара в окне: претензия, образец, лист ожидания, документ, сверка прайса, замена.

    Раздел «Товары» у человека бывает снят (S97), а товар он выбирает в своём окне (D-329).
    Ответ — название и код, без цены и остатка: их показывает раздел «Товары»."""
    items, _ = service.search_products(q, limit=limit)
    return items


@router.get("", response=ProductPage)
@require_section("products")
def list_products(
    request,
    q: str = "",
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    lack: Literal["", *service.LACKS] = "",
):
    """Активные товары с последними ценами и свободным остатком 1С по режимам документов.
    lack — только товары без фасовки, группы или цены: их считает «Качество данных»."""
    items, total = service.search_products(q, limit=limit, offset=offset, lack=lack)
    swaps = service.substitutes(item.pk for item in items)
    visible = sees_stock(request.user)
    free = orders.free_by_docs([item.pk for item in items]) if visible else {}
    stock = orders.stock_info() if visible else HIDDEN_STOCK
    reads = "documents" in sections_of(request.user)
    papers = library.quality_of([item.pk for item in items]) if reads else {}
    sale = service.price_types(foreign=True)
    cost = service.cost_types() if has_action(request.user, "catalog.cost") else []
    shown = {row.pk for row in [*sale, *cost]}
    return {
        "total": total,
        "synced_at": service.synced_at(),
        "price_types": [item.label for item in sale],
        "cost_types": [item.label for item in cost],
        **stock,
        "items": [
            {
                **{
                    name: getattr(item, name)
                    for name in ProductOut.model_fields
                    if name
                    not in (
                        "prices",
                        "other_codes",
                        "substitutes",
                        "free_without",
                        "free_with",
                        "quality",
                    )  # fmt: skip
                },
                "quality": _quality(papers.get(item.pk)),
                "free_without": free[item.pk][0] if item.pk in free else None,
                "free_with": free[item.pk][1] if item.pk in free else None,
                "substitutes": [_ref(other) for other in swaps.get(item.pk, [])],
                "other_codes": sorted(
                    copy.code for copy in service.same_base_copies(item) if copy.is_active
                ),
                "prices": [
                    {
                        "type": price.price_type.label,
                        "with_vat": price.price_type.with_vat,
                        "value": price.value,
                        "currency": price.currency,
                        "period": price.period,
                    }
                    for price in sorted(item.prices.all(), key=lambda price: price.price_type.name)
                    if price.price_type_id in shown
                ],
            }
            for item in items
        ],
    }


@router.post("/{product_id}/substitutes", response=list[ProductRef])
@require_section("products")
@require_action("catalog.substitutes")
def set_substitutes(request, product_id: int, body: SubstitutesIn):
    """Замены товара (S35, D-141)."""
    found = service.set_substitutes(product_id, body.ids, was=body.was, actor=request.user,
                                    request=request)  # fmt: skip
    return [_ref(item) for item in found]


class GroupItem(Schema):
    id: int
    code: str
    is_main: bool
    prices: int
    # Остаток за этим кодом. None — среза остатков нет или роли остаток не показываем (D-182).
    stock: Decimal | None = None


class GroupOut(Schema):
    id: int
    name: str
    unit: str
    chosen: bool
    items: list[GroupItem]


class GroupPage(Schema):
    total: int
    copies: int
    items: list[GroupOut]


class MainIn(Schema):
    product_id: int


def _item(product, is_main: bool, stock: dict | None = None) -> dict:
    return {
        "stock": None if stock is None else stock.get(product.pk, Decimal(0)),
        "id": product.id,
        "code": product.code,
        "is_main": is_main,
        "prices": len(product.prices.all()),
    }


class QueueOut(Schema):
    codes: int
    questions: int


@router.get("/queue", response=QueueOut)
@require_section("catalog_queue")
def queue_counts(request):
    """Сколько ждёт решения в каждом представлении «Очереди справочника»: числа на вкладках."""
    return service.queue_counts()


@router.get("/groups", response=GroupPage)
@require_section("catalog_queue")
def list_groups(request, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)):
    """Товары, которые 1С хранит под 2 и более кодами."""
    mains, total, copies = service.list_groups(limit=limit, offset=offset)
    extra = {main.pk: service.same_base_copies(main) for main in mains}
    stock = None
    if sees_stock(request.user):
        stock = service.code_stock(row.pk for main in mains for row in (main, *extra[main.pk]))
    return {
        "total": total,
        "copies": copies,
        "items": [
            {
                "id": main.id,
                "name": main.name,
                "unit": main.unit,
                "chosen": main.main_fixed,
                "items": [
                    _item(main, True, stock),
                    *(
                        _item(copy, False, stock)
                        for copy in sorted(extra[main.pk], key=lambda c: c.code)
                    ),
                ],
            }
            for main in mains
        ],
    }


@router.post("/groups/main", response=GroupItem)
@require_section("catalog_queue")
def set_main(request, body: MainIn):
    """Человек выбирает главную запись группы."""
    product = service.set_main(body.product_id, actor=request.user, request=request)
    return _item(product, True)


# --- Сверка с прайсом Excel (T16, D-106) -----------------------------------------------------


class PriceTypeValue(Schema):
    type: str
    value: Decimal


class CheckProduct(Schema):
    id: int
    name: str
    code: str
    pack: str
    pack_from_price: bool
    prices: list[PriceTypeValue]


class CheckRow(Schema):
    id: int
    position: int
    group: str
    name: str
    price: Decimal | None
    price_docs: Decimal | None
    pack: str
    status: str
    product: CheckProduct | None
    candidates: list[CheckProduct]


class CheckSheet(Schema):
    file_name: str
    uploaded_at: datetime
    uploaded_by: str


class PriceCheckOut(Schema):
    sheet: CheckSheet | None
    counts: dict[str, int | float | None]
    rows: list[CheckRow]


class DecideIn(Schema):
    product_id: int | None = None


@router.get("/price-check", response=PriceCheckOut)
@require_section("catalog_queue")
def price_check(request, status: str = ""):
    """Сверка товаров с прайсом Excel: строки прайса и их товары 1С."""
    return service.price_check(status)


@router.post("/price-check", response=PriceCheckOut)
@require_section("catalog_queue")
def load_price_sheet(request, file: File[UploadedFile]):
    """Новый прайс Excel. Сервер читает не больше предела: большой файл получает отказ."""
    data = file.read(service.MAX_PRICE_BYTES + 1)
    return service.load_price_sheet(data=data, file_name=file.name or "", user=request.user,
                                    request=request)  # fmt: skip


@router.post("/price-check/{row_id}", response=CheckRow)
@require_section("catalog_queue")
def decide_price_row(request, row_id: int, body: DecideIn):
    """Человек связывает строку прайса с товаром 1С или отвечает «нет в 1С»."""
    return service.decide_price_row(row_id=row_id, product_id=body.product_id,
                                    user=request.user, request=request)  # fmt: skip


@router.post("/price-check/{row_id}/reopen", response=CheckRow)
@require_section("catalog_queue")
def reopen_price_row(request, row_id: int):
    """Человек снял своё решение по строке прайса: «Вернуть»."""
    return service.reopen_price_row(row_id=row_id, user=request.user, request=request)
