"""Заголовки защиты в Caddyfile: политика содержимого и доступ к микрофону."""

import re
import unittest
from pathlib import Path

OPS = Path(__file__).resolve().parents[1]
CADDY = OPS / "Caddyfile"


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

    def test_name_and_address_open_the_same_crm(self):
        # Имя CRM (T59) — те же правила и заголовки, что и адрес ПК: 1 блок crm на оба входа.
        main = CADDY.read_text(encoding="utf-8")
        name = (OPS / "site-name.caddy").read_text(encoding="utf-8")
        self.assertEqual(main.count("import crm\n"), 1)
        self.assertEqual(name.count("import crm\n"), 1)
        self.assertNotIn("reverse_proxy", name)

    def test_name_joins_only_with_the_key_and_the_key_stays_in_web(self):
        compose = (OPS.parent / "compose.yml").read_text(encoding="utf-8")
        self.assertIn("CADDY_SITE: ${CRM_NAME:+${CF_DNS_TOKEN:+name}}", compose)
        self.assertEqual(compose.count("CF_DNS_TOKEN: "), 1)
        # {env.…} Caddy читает при работе: ключа в конфигурации нет. {$…} вставил бы его в текст.
        name = (OPS / "site-name.caddy").read_text(encoding="utf-8")
        self.assertIn("dns cloudflare {env.CF_DNS_TOKEN}", name)
        self.assertNotIn("{$CF_DNS_TOKEN}", name)

    def test_slow_phone_waits_for_caddy_and_not_for_the_server(self):
        """Обычный запрос и фото Caddy берёт целиком: медленный телефон не держит сервер (T62).

        Замер 23.12.2026: 3 медленные отправки фото — чужой запрос не ответил за 12 с, с буфером
        0,06 с. Буфер лежит в памяти web: 30 медленных ответов входят в её предел с запасом 2 раза
        (24 фото по 5 МБ заняли 220 МБ)."""
        text = CADDY.read_text(encoding="utf-8")
        proxy = re.search(r"reverse_proxy backend:8000 \{(.+?)\}", text, re.S)
        self.assertIsNotNone(proxy)
        buffers = dict(re.findall(r"(request|response)_buffers (\d+)MB", proxy.group(1)))
        self.assertEqual(set(buffers), {"request", "response"})
        # До этого размера тело ждёт Caddy, больше — сервер пускает только вошедшего.
        guard = (OPS.parent / "backend" / "config" / "bodies.py").read_text(encoding="utf-8")
        self.assertIn(f"\nBIG = {buffers['request']}_000_000\n", guard)
        self.assertGreaterEqual(int(buffers["response"]), 5)
        web = (OPS.parent / "compose.yml").read_text(encoding="utf-8").split("\n  web:\n")[1]
        memory = int(re.search(r"mem_limit: (\d+)m", web).group(1))
        self.assertLessEqual(30 * 2 * max(map(int, buffers.values())), memory)
        soft = int(re.search(r"GOMEMLIMIT: (\d+)MiB", web).group(1))
        self.assertLess(soft, memory)

    def test_request_has_a_limit_and_every_crm_file_fits(self):
        """Тело без предела заполнило бы диск, замолчавший запрос держал бы место (T62)."""
        text = CADDY.read_text(encoding="utf-8")
        # MAX_PART — часть архива .docx в памяти сервера, по сети такой файл не идёт.
        limits = [
            int(size) * 1024 * 1024
            for file in (OPS.parent / "backend" / "apps").rglob("*.py")
            for name, size in re.findall(
                r"(\w+)(?:: int)? = (\d+) \* 1024 \* 1024", file.read_text(encoding="utf-8")
            )
            if name != "MAX_PART"
        ]
        self.assertGreaterEqual(len(limits), 10)
        top = int(re.search(r"max_size (\d+)MB", text).group(1)) * 1_000_000
        self.assertGreater(top, 2 * max(limits))
        self.assertRegex(text, r"read_header \d+s")
        self.assertRegex(text, r"read_body \d+m")

    def test_check_sees_a_missing_header(self):
        self.assertEqual(header("No-Such-Header"), "")


if __name__ == "__main__":
    unittest.main()
