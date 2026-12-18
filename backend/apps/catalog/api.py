"""Маршруты раздела «Товары». Товары и цены приходят из 1С: система их только показывает."""

from datetime import date, datetime
from decimal import Decimal

from ninja import File, Query, Router, Schema
from ninja.files import UploadedFile

from apps.accounts.permissions import require_action, require_section, sections_of
from apps.orders import service as orders

from . import service

router = Router(tags=["products"])
HIDDEN_STOCK = {"stock_state": "hidden", "two_bases": False, "stock_at": None}


class PriceOut(Schema):
    type: str
    value: Decimal
    currency: str
    period: date


class ProductRef(Schema):
    id: int
    code: str
    name: str
    unit: str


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


class SubstitutesIn(Schema):
    ids: list[int]


def _ref(product) -> dict:
    return {"id": product.id, "code": product.code, "name": product.name, "unit": product.unit}


class ProductPage(Schema):
    total: int
    synced_at: datetime | None
    price_types: list[str]
    items: list[ProductOut]
    # Остатки 1С (S04): «ready», «none» — среза нет, «no_modes» — складам не задан режим,
    # «hidden» — у роли нет заказов и склада.
    stock_state: str
    two_bases: bool
    stock_at: datetime | None


@router.get("", response=ProductPage)
@require_section("products")
def list_products(
    request, q: str = "", limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)
):
    """Активные товары с последними ценами и свободным остатком 1С по режимам документов."""
    items, total = service.search_products(q, limit=limit, offset=offset)
    swaps = service.substitutes(item.pk for item in items)
    # Остаток (и «без документов») видят только роли с заказами или складом: технолог и
    # ответственный за справочник видят товары и цены, но не остатки.
    sees_stock = bool({"orders", "stock"} & sections_of(request.user))
    free = orders.free_by_docs([item.pk for item in items]) if sees_stock else {}
    stock = orders.stock_info() if sees_stock else HIDDEN_STOCK
    return {
        "total": total,
        "synced_at": service.synced_at(),
        "price_types": [item.name for item in service.price_types()],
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
                    )  # fmt: skip
                },
                "free_without": free[item.pk][0] if item.pk in free else None,
                "free_with": free[item.pk][1] if item.pk in free else None,
                "substitutes": [_ref(other) for other in swaps.get(item.pk, [])],
                "other_codes": sorted(
                    copy.code for copy in service.same_base_copies(item) if copy.is_active
                ),
                "prices": [
                    {
                        "type": price.price_type.name,
                        "value": price.value,
                        "currency": price.currency,
                        "period": price.period,
                    }
                    for price in sorted(item.prices.all(), key=lambda price: price.price_type.name)
                ],
            }
            for item in items
        ],
    }


@router.post("/{product_id}/substitutes", response=list[ProductRef])
@require_section("products")
@require_action("catalog.substitutes")
def set_substitutes(request, product_id: int, body: SubstitutesIn):
    """Замены товара (S35, D-141): список заменяет прежний целиком."""
    found = service.set_substitutes(product_id, body.ids, actor=request.user, request=request)
    return [_ref(item) for item in found]


class GroupItem(Schema):
    id: int
    code: str
    is_main: bool
    prices: int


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


def _item(product, is_main: bool) -> dict:
    return {
        "id": product.id,
        "code": product.code,
        "is_main": is_main,
        "prices": len(product.prices.all()),
    }


@router.get("/groups", response=GroupPage)
@require_section("catalog_queue")
def list_groups(request, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)):
    """Товары, которые 1С хранит под 2 и более кодами."""
    mains, total, copies = service.list_groups(limit=limit, offset=offset)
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
                    _item(main, True),
                    *(
                        _item(copy, False)
                        for copy in sorted(service.same_base_copies(main), key=lambda c: c.code)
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
