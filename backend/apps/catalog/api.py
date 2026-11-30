"""Маршруты раздела «Товары». Товары и цены приходят из 1С: система их только показывает."""

from datetime import date, datetime
from decimal import Decimal

from ninja import Query, Router, Schema

from apps.accounts.permissions import require_section

from . import service

router = Router(tags=["products"])


class PriceOut(Schema):
    type: str
    value: Decimal
    currency: str
    period: date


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


class ProductPage(Schema):
    total: int
    synced_at: datetime | None
    price_types: list[str]
    items: list[ProductOut]


@router.get("", response=ProductPage)
@require_section("products")
def list_products(
    request, q: str = "", limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)
):
    """Активные товары с последними ценами."""
    items, total = service.search_products(q, limit=limit, offset=offset)
    return {
        "total": total,
        "synced_at": service.synced_at(),
        "price_types": [item.name for item in service.price_types()],
        "items": [
            {
                **{
                    name: getattr(item, name)
                    for name in ProductOut.model_fields
                    if name not in ("prices", "other_codes")
                },
                "other_codes": sorted(copy.code for copy in item.copies.all() if copy.is_active),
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
                        for copy in sorted(main.copies.all(), key=lambda c: c.code)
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
