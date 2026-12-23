"""Проверки здоровья служб в compose.yml выдерживают занятый ПК (T61)."""

import re
import unittest
from pathlib import Path

COMPOSE = Path(__file__).resolve().parents[2] / "compose.yml"


def health(text: str, service: str) -> dict[str, int]:
    block = re.search(rf"^  {service}:\n(.*?)(?=^  \S|^\S|\Z)", text, re.M | re.S)
    if not block or "healthcheck:" not in block.group(1):
        return {}
    rows = re.findall(r"^      (interval|timeout|start_period): (\d+)s$", block.group(1), re.M)
    return {name: int(value) for name, value in rows}


class Healthchecks(unittest.TestCase):
    def test_busy_pc_does_not_mark_services_broken(self):
        # ПК 22.12: рендер занял 16 ядер из 20, проверка worker шла 21-27 секунд при пределе 15.
        # Запуск с --wait считал CRM неисправной, а crm-name.ps1 откатил бы имя CRM.
        text = COMPOSE.read_text(encoding="utf-8")
        self.assertGreaterEqual(health(text, "worker")["timeout"], 60)
        self.assertGreaterEqual(health(text, "worker")["start_period"], 120)
        # Проверка сервера под той же нагрузкой шла 2 секунды.
        self.assertGreaterEqual(health(text, "backend")["timeout"], 10)
        self.assertGreaterEqual(health(text, "backend")["start_period"], 120)

    def test_waiting_requests_do_not_stop_the_crm(self):
        # Черновик агента ждёт модель до 60 с, файл — шлюз и телефон. С 3 местами 3 таких запроса
        # останавливали CRM у всех (T62, замер 23.12: чужой запрос не ответил за 12 с).
        start = (COMPOSE.parent / "backend" / "Dockerfile").read_text(encoding="utf-8")
        flags = dict(re.findall(r"--(workers|threads|keep-alive) (\d+)", start))
        places = int(flags["workers"]) * int(flags["threads"])
        self.assertGreaterEqual(places, 20)
        # У каждого места своё соединение с базой: Postgres даёт 100 на всех.
        self.assertLessEqual(places, 60)
        self.assertEqual(flags["keep-alive"], "0")

    def test_check_reads_only_its_service(self):
        text = "  a:\n    x: 1\n  b:\n    healthcheck:\n      timeout: 5s\nvolumes:\n"
        self.assertEqual(health(text, "a"), {})
        self.assertEqual(health(text, "b"), {"timeout": 5})


if __name__ == "__main__":
    unittest.main()
