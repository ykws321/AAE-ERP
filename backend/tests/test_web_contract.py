"""Сервер и веб-приложение называют разделы, роли и коды ошибок одинаково."""

import re
from pathlib import Path

from apps.accounts.models import Role
from apps.accounts.roles import ALL_SECTIONS

ROOT = Path(__file__).resolve().parents[2]
STRINGS = (ROOT / "web" / "src" / "strings.ts").read_text(encoding="utf-8")
BACKEND = ROOT / "backend"


def keys_of(block: str) -> set[str]:
    body = re.search(rf"^  {block}: \{{\n(.*?)^  \}}", STRINGS, re.S | re.M).group(1)
    return set(re.findall(r"^    (\w+):", body, re.M))


def error_codes_of_the_server() -> set[str]:
    codes = set()
    for path in [*BACKEND.glob("apps/**/*.py"), *BACKEND.glob("config/*.py")]:
        text = path.read_text(encoding="utf-8")
        codes |= set(re.findall(r'"error": "(\w+)"', text))
        codes |= set(re.findall(r'ApiProblem\(\d+, "(\w+)"\)', text))
    return codes


def test_every_section_has_a_label():
    assert keys_of("menu") == set(ALL_SECTIONS)


def test_every_role_has_a_label():
    assert keys_of("roles") == set(Role.values)


def test_every_error_code_has_a_text():
    codes = error_codes_of_the_server()
    assert {"invalid_credentials", "forbidden", "unauthorized"} <= codes
    assert codes <= keys_of("errors")
