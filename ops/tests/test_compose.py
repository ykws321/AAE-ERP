"""Службы в compose.yml выдерживают занятый ПК (T61) и заканчивают дело при остановке (T62)."""

import re
import unittest
from pathlib import Path

COMPOSE = Path(__file__).resolve().parents[2] / "compose.yml"


def part(text: str, service: str) -> str:
    block = re.search(rf"^  {service}:\n(.*?)(?=^  \S|^\S|\Z)", text, re.M | re.S)
    return block.group(1) if block else ""


def health(text: str, service: str) -> dict[str, int]:
    block = part(text, service)
    if "healthcheck:" not in block:
        return {}
    rows = re.findall(r"^      (interval|timeout|start_period): (\d+)s$", block, re.M)
    return {name: int(value) for name, value in rows}


def grace(text: str, service: str) -> int:
    row = re.search(r"^    stop_grace_period: (\d+)s$", part(text, service), re.M)
    return int(row.group(1)) if row else 0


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

    def test_services_finish_their_work_on_stop(self):
        # ПК 26.12: без срока Docker убивал службу через 3 с, а «печатает…» перед сообщением идёт
        # до 25 с. Обновление обрывало отправку клиенту и запрос сотрудника.
        text = COMPOSE.read_text(encoding="utf-8")
        backend = COMPOSE.parent / "backend"
        worker = (backend / "apps/jobs/management/commands/runjobs.py").read_text(encoding="utf-8")
        finish = int(re.search(r"^FINISH = (\d+)$", worker, re.M).group(1))
        self.assertGreaterEqual(finish, 30)
        self.assertGreaterEqual(grace(text, "worker"), finish + 5)
        # gunicorn даёт начатым запросам 30 с, если --graceful-timeout не задан.
        self.assertNotIn("--graceful-timeout", (backend / "Dockerfile").read_text(encoding="utf-8"))
        self.assertGreaterEqual(grace(text, "backend"), 35)
        # База пишет всё на диск до выхода. Убитая база на старте разбирает журнал.
        for name in ("db", "gateway-db"):
            self.assertGreaterEqual(grace(text, name), 60, name)

    def test_page_answers_while_the_server_starts(self):
        # Обновление 26.12: Caddy ждал сервер 19 с, адрес CRM молчал. Служба заданий ждёт: ей нужна
        # база после миграций.
        text = COMPOSE.read_text(encoding="utf-8")
        waits = r"depends_on:\n(?: +#.*\n)* +backend:\n +condition: (\w+)"
        self.assertEqual(re.findall(waits, part(text, "web")), ["service_started"])
        self.assertEqual(re.findall(waits, part(text, "worker")), ["service_healthy"])

    def test_check_reads_only_its_service(self):
        text = "  a:\n    x: 1\n  b:\n    healthcheck:\n      timeout: 5s\nvolumes:\n"
        self.assertEqual(health(text, "a"), {})
        self.assertEqual(health(text, "b"), {"timeout": 5})
        text = "  a:\n    x: 1\n  b:\n    stop_grace_period: 5s\nvolumes:\n"
        self.assertEqual((grace(text, "a"), grace(text, "b"), grace(text, "c")), (0, 5, 0))


if __name__ == "__main__":
    unittest.main()
