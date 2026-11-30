"""Служба фоновых заданий. Запуск: python manage.py runjobs (контейнер worker)."""

import logging
import signal
import sys
import threading

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from apps.jobs import service

log = logging.getLogger(__name__)
TICK = 5  # секунд между шагами службы: отметка, зависшие задания, задания с периодом
IDLE = 1  # секунд ждёт поток, когда готовых заданий нет


class Command(BaseCommand):
    help = "Служба фоновых заданий: берёт задания из очереди и исполняет их."

    def add_arguments(self, parser):
        parser.add_argument("--threads", type=int, default=4, help="Число потоков.")
        parser.add_argument("--once", action="store_true", help="Исполнить готовое и выйти.")
        parser.add_argument("--check", action="store_true", help="Код 0: служба жива.")

    def handle(self, *args, threads, once, check, **options):
        if check:
            sys.exit(0 if service.alive() else 1)
        if once:
            service.tick()
            while service.work_once():
                pass
            return
        stop = threading.Event()
        for name in (signal.SIGTERM, signal.SIGINT):
            signal.signal(name, lambda *_: stop.set())
        pool = [
            threading.Thread(target=self.loop, args=(stop,), daemon=True) for _ in range(threads)
        ]
        for thread in pool:
            thread.start()
        while not stop.is_set():
            self.step(service.tick)
            stop.wait(TICK)
        for thread in pool:  # поток заканчивает своё задание
            thread.join(timeout=30)

    def step(self, action) -> bool:
        """Шаг службы. Ошибка шага (база не отвечает) не роняет службу."""
        try:
            return bool(action())
        except Exception as problem:
            log.error("jobs: шаг службы упал: %s", type(problem).__name__)
            return False
        finally:
            close_old_connections()

    def loop(self, stop: threading.Event) -> None:
        while not stop.is_set():
            if not self.step(service.work_once):
                stop.wait(IDLE)
