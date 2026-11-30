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
                    if name != "prices"
                },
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
