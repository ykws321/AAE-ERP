"""Доля в процентах — 1 функция на всю CRM: 1 доля стоит одним числом на всех экранах (D-357)."""

from decimal import ROUND_HALF_UP, Decimal


def percent(part, whole) -> Decimal | None:
    """Доля в процентах, 1 знак, половина — вверх. Пустое целое — нет числа."""
    if not whole:
        return None
    return (Decimal(part) * 100 / Decimal(whole)).quantize(Decimal("0.1"), ROUND_HALF_UP)
