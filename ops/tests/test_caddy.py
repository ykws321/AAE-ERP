"""Заголовки защиты в Caddyfile: политика содержимого и доступ к микрофону."""

import re
import unittest
from pathlib import Path

CADDY = Path(__file__).resolve().parents[1] / "Caddyfile"


def header(name: str) -> str:
    match = re.search(rf'header {re.escape(name)} "([^"]+)"', CADDY.read_text(encoding="utf-8"))
    return match.group(1) if match else ""


def rules(policy: str) -> dict[str, list[str]]:
    rows = (part.strip().split() for part in policy.split(";") if part.strip())
    return {row[0]: row[1:] for row in rows}


class CaddyHeaders(unittest.TestCase):
    def test_page_runs_only_its_own_code(self):
        csp = rules(header("Content-Security-Policy"))
        self.assertEqual(csp["default-src"], ["'self'"])
        self.assertEqual(csp["script-src"], ["'self'"])
        self.assertEqual(csp["frame-ancestors"], ["'none'"])
        self.assertEqual(csp["connect-src"], ["'self'"])
        self.assertNotIn("'unsafe-inline'", " ".join(sum(csp.values(), [])))

    def test_recorded_voice_plays_before_sending(self):
        # Запись голосового лежит в памяти браузера (адрес blob:). Других адресов звука нет.
        self.assertEqual(rules(header("Content-Security-Policy"))["media-src"], ["'self'", "blob:"])

    def test_only_the_crm_gets_the_microphone(self):
        policy = dict(
            part.strip().split("=", 1) for part in header("Permissions-Policy").split(",")
        )
        self.assertEqual(policy["microphone"], "(self)")
        self.assertEqual(policy["camera"], "()")
        self.assertEqual(policy["geolocation"], "()")

    def test_check_sees_a_missing_header(self):
        self.assertEqual(header("No-Such-Header"), "")


if __name__ == "__main__":
    unittest.main()
