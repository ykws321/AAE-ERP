"""Ритм заказов клиента и сигналы воронки «Возврат клиента» (S24, D-073).

Чистые функции: история покупок на входе, ритм и сигналы на выходе. База не нужна.
Правила — вкладка «Процессы и воронки» документа проекта:
- ритм = медиана интервалов между последними заказами (окно — 6 заказов);
- порог = ритм × 1,5, не меньше 7 и не больше 90 дней; 1–2 заказа — порог 30 дней;
- статус по доле «дни без заказа ÷ порог»: меньше 1,0 — активный, 1,0–1,5 — под риском,
  1,5–2,0 — высокий риск, от 2,0 — уснувший; 180 дней — потерянный;
- сумма 3 последних заказов ниже обычной на 30% — сигнал «падение суммы»;
- группа товара была в 3 прошлых заказах и пропала из 3 последних — сигнал «ушла группа».
"""

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from statistics import median


@dataclass
class Purchase:
    day: date
    total: Decimal
    groups: frozenset = field(default_factory=frozenset)


def _whole(value) -> int:
    return int(Decimal(str(value)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def compute(purchases: list[Purchase], today: date, cfg: dict) -> dict | None:
    """Ритм клиента на сегодня. Покупок нет — None.

    Покупки одного дня — 1 заказ для ритма: интервал 0 дней ритм не делает.
    """
    if not purchases:
        return None
    days = sorted({item.day for item in purchases})
    last = days[-1]
    window = days[-cfg["window"] :]
    gaps = [(later - earlier).days for earlier, later in zip(window, window[1:], strict=False)]
    interval = _whole(median(gaps)) if gaps else None
    if len(days) <= 2:
        threshold = cfg["new_days"]
    else:
        raw = _whole(Decimal(interval) * Decimal(str(cfg["factor"])))
        threshold = min(max(raw, cfg["min_days"]), cfg["max_days"])
    since = max((today - last).days, 0)
    ratio = (Decimal(since) / Decimal(threshold)).quantize(Decimal("0.01"), ROUND_HALF_UP)
    if since >= cfg["lost_days"]:
        status = "lost"
    elif ratio >= 2:
        status = "sleeping"
    elif ratio >= Decimal("1.5"):
        status = "high"
    elif ratio >= 1:
        status = "risk"
    else:
        status = "active"
    return {
        "orders": len(days),
        "last_order_on": last,
        "interval_days": interval,
        "threshold_days": threshold,
        "expected_on": last + timedelta(days=interval or cfg["new_days"]),
        "days": since,
        "ratio": ratio,
        "status": status,
        "signals": signals(purchases, cfg),
    }


def signals(purchases: list[Purchase], cfg: dict) -> list[dict]:
    """Сигналы, кроме ритма: падение суммы и группа товара, которую клиент перестал брать."""
    rows = sorted(purchases, key=lambda item: item.day)
    found: list[dict] = []
    if len(rows) >= 6:
        recent, before = rows[-3:], rows[:-3]
        usual = Decimal(median([item.total for item in before]))
        now = sum((item.total for item in recent), Decimal(0)) / 3
        limit = usual * (Decimal(100) - Decimal(cfg["drop_percent"])) / Decimal(100)
        if usual > 0 and now <= limit:
            found.append({"code": "drop", "usual": str(usual.quantize(Decimal("0.01"))),
                          "now": str(now.quantize(Decimal("0.01")))})  # fmt: skip
        seen: dict[str, int] = {}
        for item in before:
            for group in item.groups:
                seen[group] = seen.get(group, 0) + 1
        recent_groups = set().union(*(item.groups for item in recent))
        gone = sorted(
            group for group, count in seen.items() if count >= 3 and group not in recent_groups
        )
        if gone:
            found.append({"code": "group", "groups": gone[:5]})
    return found
