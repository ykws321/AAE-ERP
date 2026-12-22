"""Сверка перед отправкой ветки: номера клиентов не уходят в публичный репозиторий (T64, урок 264).

Запуск на ПК с CRM из любого места: python ops/client_leak.py
Другая база: python ops/client_leak.py --container aae-test-db --db aae_audit

Смотрит все файлы репозитория и строки, добавленные коммитами ветки: история публична так же.
Код выхода 1: номер найден или сверять не с чем (0 номеров в базе — не результат).
Имя клиента — подсказка, код она не меняет: «Мадина» бывает и у выдуманного клиента.
Номера и имена целиком на экран не выходят.
"""

import argparse
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

GAP = r"[ \-()\u00a0]*"
PHONE = re.compile(rf"(?<!\d)(?:(?:\+?7|8){GAP})?(7(?:{GAP}\d){{9}})(?!\d)")
# Выдуманные номера примеров и демо-клиентов.
INVENTED = re.compile(r"00000|1112233|1234567")
DEMO = ("Демо", "Проба", "ТОО Проба", "Нагрузка")
NAME_MIN = 6

PHONES = {
    "channels_channel": ("phone",),
    "channels_dialog": ("phone", "chat_id"),
    "clients_contact": ("phone",),
    "prospects_prospect": ("phone", "whatsapp"),
    "summary_recipient": ("phone",),
    "website_lead": ("phone",),
}
NAMES = {
    "channels_dialog": ("title",),
    "clients_client": ("name",),
    "clients_contact": ("name",),
    "ledger_counterparty": ("name",),
}


def query() -> str:
    """1 запрос: вид и значение через табуляцию. Перенос строки в имени — пробел."""
    parts = [
        f"select '{kind}' || chr(9) || regexp_replace({column}, '\\s+', ' ', 'g') from {table}"
        for kind, tables in (("phone", PHONES), ("name", NAMES))
        for table, columns in tables.items()
        for column in columns
    ]
    return " union ".join(parts)


def read_base(container: str, base: str) -> str:
    """Строки базы. Пользователя берём внутри контейнера: пароль скрипту не нужен."""
    shell = 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "${1:-$POSTGRES_DB}" -At -c "$2"'
    return subprocess.run(
        ["docker", "exec", container, "sh", "-c", shell, "sh", base, query()],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout


def known(text: str) -> tuple[set[str], set[str]]:
    """Номера (10 цифр без кода страны) и имена клиентов из строк базы."""
    phones, names = set(), set()
    for line in text.splitlines():
        kind, _, value = line.partition("\t")
        value = value.strip()
        if kind == "phone":
            phones.update(digits for _, digits in numbers(value))
        elif kind == "name" and len(value) >= NAME_MIN and not value.startswith(DEMO):
            names.add(value)
    return phones, names


def numbers(text: str) -> Iterator[tuple[int, str]]:
    """Место и 10 цифр каждого номера в тексте, кроме выдуманных."""
    for match in PHONE.finditer(text):
        digits = re.sub(r"\D", "", match.group(1))
        if not INVENTED.search(digits):
            yield match.start(), digits


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "core.quotepath=off", *args],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    ).stdout


def added(root: Path, main: str) -> Iterator[tuple[str, str]]:
    """Коммит и строка, которую он добавил: удалённый позже номер в истории остаётся."""
    commit = ""
    for line in git(root, "log", "-p", "--format=commit %h", f"{main}..HEAD").splitlines():
        if line.startswith("commit "):
            commit = line.removeprefix("commit ")
        elif line.startswith("+"):
            yield commit, line[1:]


def check(root: Path, rows: str, main: str) -> tuple[list[str], int]:
    """Строки отчёта и код выхода."""
    phones, names = known(rows)
    if not phones:
        return ["В базе нет номеров: сверять не с чем."], 1
    lines, hits, seen, binary = [], 0, 0, 0
    # Новый файл, который ещё не в git, тоже уйдёт с ближайшим коммитом.
    files = git(root, "ls-files", "--cached", "--others", "--exclude-standard").splitlines()
    fresh = set(git(root, "diff", "--name-only", main).splitlines())
    fresh.update(git(root, "ls-files", "--others", "--exclude-standard").splitlines())
    for name in files:
        path = root / name
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            binary += 1
            continue
        seen += 1
        for place, digits in numbers(text):
            if digits in phones:
                hits += 1
                row = text.count("\n", 0, place) + 1
                lines.append(f"НОМЕР {name}:{row} — {digits[:3]}…{digits[-2:]}")
        if name in fresh:
            for client in sorted(item for item in names if item in text):
                row = text.count("\n", 0, text.index(client)) + 1
                lines.append(f"имя, посмотрите {name}:{row} — {client[:3]}…")
    commits = set()
    for commit, text in added(root, main):
        commits.add(commit)
        for _, digits in numbers(text):
            if digits in phones:
                hits += 1
                lines.append(f"НОМЕР в истории, коммит {commit} — {digits[:3]}…{digits[-2:]}")
    lines.append(
        f"Номеров в базе: {len(phones)}, имён: {len(names)}. Файлов: {seen}, не текст: {binary}. "
        f"Коммитов ветки: {len(commits)}. Совпадений номеров: {hits}."
    )
    return lines, int(hits > 0)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Сверка номеров клиентов перед отправкой ветки")
    parser.add_argument("--container", default="aae-crm-db-1")
    parser.add_argument("--db", default="", help="пусто — база контейнера")
    parser.add_argument("--main", default="origin/main")
    options = parser.parse_args()
    try:
        rows = read_base(options.container, options.db)
    except (OSError, subprocess.CalledProcessError) as problem:
        reason = getattr(problem, "stderr", None) or str(problem)
        print(f"База не ответила, сверки не было: {reason.strip()[:300]}")
        return 1
    lines, code = check(ROOT, rows, options.main)
    print("\n".join(lines))
    return code


if __name__ == "__main__":
    sys.exit(main())
