"""Округление 1 на всю CRM: половина — вверх (T62, круг 131).

Decimal.quantize без правила округляет «по-банковски»: 6,25 → 6,2. Отчёты считали 6,3, и 1 доля
в «Кампаниях» и в отчёте стояла разными числами."""

import ast
import re
from decimal import Decimal
from pathlib import Path

from apps.campaigns import service as campaigns
from apps.catalog import service as catalog
from apps.pricelists import service as pricelists
from apps.reports import metrics
from config import numbers

ROOT = Path(__file__).parents[2]


def test_every_rounding_names_its_rule():
    paths = [*ROOT.glob("backend/apps/**/*.py"), *ROOT.glob("backend/config/*.py"),
             *ROOT.glob("connector-1c/*.py")]  # fmt: skip
    seen, bare = 0, []
    for path in paths:
        if "migrations" in path.parts:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "quantize":
                seen += 1
                if len(node.args) < 2 and not node.keywords:
                    bare.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert seen > 40
    assert bare == []


def test_a_share_has_one_function():
    """Кампании, справочник, техкарты и отчёты берут 1 функцию: 1 из 16 — 6,3 % везде."""
    assert numbers.percent(1, 16) == Decimal("6.3")
    assert numbers.percent(1, 0) is None
    for module in (campaigns, catalog, pricelists, metrics):
        assert module.percent is numbers.percent
    own = [str(path.relative_to(ROOT)) for path in ROOT.glob("backend/apps/**/*.py")
           if re.search(r"\* 100 ?/[^=]*(quantize|round)|round\([^)]*\* 100",
                        path.read_text(encoding="utf-8"))]  # fmt: skip
    assert own == []


def test_half_a_tiyn_of_a_price_goes_up():
    assert catalog._prices("12,345")[:2] == (Decimal("12.35"), Decimal("12.35"))
