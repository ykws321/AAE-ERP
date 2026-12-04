"""Счёт реестра сквозной проверки registry/audit.csv (T27, D-109).

Запуск из любого места: python ops/audit_check.py
Код выхода 0: нет строк «не проверено» и «расхождение». Код выхода 1: такие строки есть.
«0 расхождений» при 0 строк — не результат: пустой реестр даёт код выхода 1.
Формат реестра проверяет ops/check_order.py.
"""

import sys
from pathlib import Path

from check_order import AUDIT_OPEN, audit_counts


def report(root: Path) -> tuple[list[str], int]:
    """Строки отчёта и число открытых проверок. Реестра нет или он пуст — 1 открытая."""
    path = root / "registry/audit.csv"
    counts = audit_counts(root) if path.is_file() else {}
    total = sum(sum(area.values()) for area in counts.values())
    if total == 0:
        return ["Реестр проверок пуст или не найден: ничего не проверено."], 1
    lines, opened = [], 0
    for name in sorted(counts):
        area = counts[name]
        opened += sum(area[status] for status in AUDIT_OPEN)
        parts = ", ".join(f"{status}: {count}" for status, count in area.items() if count)
        lines.append(f"{name} — {parts}")
    sums = {
        status: sum(area[status] for area in counts.values())
        for status in next(iter(counts.values()))
    }
    lines.append(
        f"Проверок: {total}. "
        + ". ".join(f"{status[:1].upper()}{status[1:]}: {count}" for status, count in sums.items())
        + "."
    )
    return lines, opened


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    lines, opened = report(Path(__file__).resolve().parent.parent)
    print("\n".join(lines))
    return 1 if opened else 0


if __name__ == "__main__":
    sys.exit(main())
