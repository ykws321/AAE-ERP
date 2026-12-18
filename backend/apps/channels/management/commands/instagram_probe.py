"""Проба Instagram на настоящем аккаунте до подключения в CRM (S71).

Токен — только из переменной среды IG_PROBE_TOKEN, секрет приложения — IG_PROBE_SECRET: не в
аргументах и не в истории оболочки. Команда только читает Meta: не шлёт сообщений, не пишет в
базу, не выводит текст сообщений и токен. Вывод: аккаунт, число бесед и сообщений, хосты файлов
и прошли ли они проверку T41. Чужой хост файла — код выхода 1: список FILE_HOSTS надо дополнить.
"""

import os
import time
import urllib.parse

from django.core.management.base import BaseCommand, CommandError

from apps.channels import instagram

DAY = 24 * 60 * 60


def summary(events: list[dict]) -> dict:
    """Числа пробы без текста сообщений: беседы, входящие, свои, файлы и их хосты."""
    hosts: dict[str, bool] = {}
    files = 0
    for event in events:
        for item in event["files"]:
            files += 1
            host = (urllib.parse.urlsplit(item["url"]).hostname or "").lower()
            hosts[host] = instagram.meta_file(item["url"])
    return {
        "chats": len({event["chat_id"] for event in events}),
        "messages": len(events),
        "own": sum(1 for event in events if event["from_me"]),
        "files": files,
        "hosts": hosts,
    }


class Command(BaseCommand):
    help = "Читает Instagram по токену из IG_PROBE_TOKEN и печатает числа. Ничего не пишет."
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=7, help="За сколько дней, 1–60.")

    def handle(self, *args, days: int, **options):
        token = os.environ.get("IG_PROBE_TOKEN", "").strip()
        if not token:
            raise CommandError("Нет токена: задайте переменную среды IG_PROBE_TOKEN.")
        if not 1 <= days <= 60:
            raise CommandError("--days: от 1 до 60.")
        secret = os.environ.get("IG_PROBE_SECRET", "").strip()
        try:
            link = instagram.account(token, secret)
            found = instagram.fetch(link, since=time.time() - days * DAY, secret=secret)
        except instagram.InstagramError as problem:
            raise CommandError(f"Meta отказала: {problem.code}") from None
        report = summary(found["events"])
        write = self.stdout.write
        write(f"Аккаунт: @{link['username']}, страница {link['page_id']}.")
        write(
            f"За {days} дн.: бесед {report['chats']}, сообщений {report['messages']}: "
            f"входящих {report['messages'] - report['own']}, своих {report['own']}."
        )
        write(f"Файлов: {report['files']}.")
        for host, ok in sorted(report["hosts"].items()):
            write(f"Хост файла: {host} — {'Meta' if ok else 'чужой: файл не скачается'}.")
        foreign = sorted(host for host, ok in report["hosts"].items() if not ok)
        if foreign:
            raise CommandError(
                "Чужой хост файла: " + ", ".join(foreign) + ". Дополнить FILE_HOSTS."
            )
