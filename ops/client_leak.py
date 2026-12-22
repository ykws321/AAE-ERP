"""Сверка перед отправкой ветки: номера клиентов не уходят в публичный репозиторий (T64, урок 264).

Запуск на ПК с CRM из любого места: python ops/client_leak.py
Другая база: python ops/client_leak.py --container aae-test-db --db aae_audit

Смотрит имена и текст всех файлов, сообщения коммитов ветки и строки, которые они добавили:
история публична так же. Номер узнаёт в любой записи: с точками, дробью, пробелами Юникода.
Код выхода 1: номер найден, изменённый файл или номер базы не прочитан, сверять не с чем.
Имя клиента — подсказка, код она не меняет: «Мадина» бывает и у выдуманного клиента.
Номера и имена целиком на экран не выходят. Текст на картинке сверка не видит.
"""

import argparse
import html
import io
import re
import subprocess
import sys
import zipfile
from collections.abc import Iterator
from itertools import pairwise
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent

# Между цифрами номера стоит до 3 знаков, которые не буква и не цифра.
GAP = 3
SHORT, LONG = 10, 15
# Пробел, записанный кодом: \u00a0 в строке, %20 в адресе, &nbsp; в разметке.
CODED = re.compile(
    r"\\u(?:00a0|202f|2009|2007)|\\x[aA]0|\\[tnr]|(?:%C2%A0|%20)|&nbsp;|&#160;", re.I
)
# Выдуманные номера примеров и демо-клиентов.
INVENTED = re.compile(r"00000|1112233|1234567")
# Картинки, шрифты и видео: слов в них нет. Остальное, что не прочиталось, — отказ сверки.
MEDIA = {".png", ".jpg", ".jpeg", ".webp", ".avif", ".gif", ".ico", ".mp4", ".webm", ".ttf"}
MEDIA |= {".otf", ".woff", ".woff2"}
ARCHIVES = {".xlsx", ".docx", ".pptx", ".zip"}
TAGS = re.compile(r"\s*(?:<[^>]*>\s*)+")
DEMO = ("Демо", "Проба", "ТОО Проба", "Нагрузка")
NAME_MIN = 6

PHONES = {
    "channels_channel": ("phone",),
    "channels_dialog": ("phone", "chat_id"),
    "channels_stop": ("contact",),
    "clients_contact": ("phone",),
    "prospects_prospect": ("phone", "whatsapp"),
    "summary_recipient": ("phone",),
    "website_lead": ("phone",),
}
# Карточка контакта — JSON: номера лежат внутри текста.
CARDS = {"channels_message": ("card::text",)}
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
        for kind, tables in (("phone", PHONES), ("card", CARDS), ("name", NAMES))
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


def core(digits: str) -> str:
    """Казахстан и Россия: 10 цифр без кода страны. Другая страна — номер целиком."""
    return digits[1:] if len(digits) == 11 and digits[0] in "78" else digits


def row_phone(value: str) -> str | None:
    """Номер из поля базы. Пусто — не номер (почта, имя, внутренний код), None — не разобран."""
    name, _, domain = value.partition("@")
    if domain and domain not in ("c.us", "s.whatsapp.net", "g.us"):
        return ""
    # У группы первым стоит номер того, кто её создал.
    digits = re.sub(r"\D", "", name.split("-")[0] if domain == "g.us" else name)
    # До 6 цифр — короткий номер службы или код, не телефон клиента.
    if len(digits) < 7 or re.search(r"[^\W\d_]", name):
        return ""
    return core(digits) if SHORT <= len(digits) <= LONG else None


def known(text: str) -> tuple[set[str], set[str], int]:
    """Номера и имена клиентов из строк базы и число полей, где номер не разобран."""
    phones, names, unread = set(), set(), 0
    for line in text.splitlines():
        kind, _, value = line.partition("\t")
        value = value.strip()
        if kind == "phone" and value:
            phone = row_phone(value)
            unread += phone is None
            phones.add(phone or "")
        elif kind == "card":
            phones.update(core(run) for run in re.findall(r"\d{10,15}", value))
        elif kind == "name" and len(value) >= NAME_MIN and not value.startswith(DEMO):
            names.add(value)
    return {one for one in phones if one and not INVENTED.search(one)}, names, unread


def numbers(text: str, phones: set[str]) -> Iterator[tuple[int, str]]:
    """Строка и цифры каждого номера из phones: он начинается и кончается там же, где цифры."""
    text = CODED.sub(" ", text)
    runs = [(run.start(), run.end(), run.group()) for run in re.finditer(r"[0-9]+", text)]
    done = 0
    for first, (place, end, digits) in enumerate(runs):
        # Код страны и сам номер — 1 находка, а не 2.
        if first < done:
            continue
        following = first + 1
        while len(digits) <= LONG:
            if len(digits) >= SHORT and core(digits) in phones:
                yield text.count("\n", 0, place) + 1, core(digits)
                done = following
                break
            if following == len(runs):
                break
            start, stop, more = runs[following]
            between = text[end:start]
            if len(between) > GAP or re.search(r"[^\W_]", between):
                break
            digits, end, following = digits + more, stop, following + 1


def suffix(name: str) -> str:
    return PurePosixPath(name).suffix.lower()


def readable(name: str, data: bytes) -> str | None:
    """Текст файла в UTF-8, UTF-16 или cp1251, текст внутри xlsx и docx. None — не прочитан."""
    kind = suffix(name)
    if kind in MEDIA:
        return None
    if kind in ARCHIVES:
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as box:
                # По записям, а не по именам: 2 части с 1 именем иначе читаются как 1.
                items = [item for item in box.infolist() if not item.is_dir()]
                parts = [(item.filename, readable(item.filename, box.read(item))) for item in items]
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError):
            return None
        # 1 непрочитанная часть — не прочитан весь архив: в ней может лежать выгрузка.
        if any(part is None and suffix(item) not in MEDIA for item, part in parts):
            return None
        # Word делит номер на куски, между ними по 5 тегов подряд: для номера это 1 пробел.
        # Разметку читаем и целиком: ссылка на WhatsApp лежит внутри тега.
        texts = [form for _, part in parts if part for form in (part, TAGS.sub(" ", part))]
        return "\n".join([*(item for item, _ in parts), *map(html.unescape, texts)])
    if data.startswith(b"%PDF"):
        return None
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1251", errors="replace")
    return None if "\0" in text else text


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


def names_of(root: Path, *args: str) -> set[str]:
    """Имена файлов из git. -z: имя с кавычкой git иначе пишет по-своему, и файл не находится."""
    return set(git(root, *args, "-z").split("\0")) - {""}


def history(root: Path, main: str) -> list[tuple[str, str]]:
    """Версия и имя каждого файла, который трогали коммиты ветки. Удалённый файл — из нулей."""
    raw = git(
        root, "log", "--raw", "-z", "--no-abbrev", "--no-renames", "--diff-merges=separate",
        "--format=", f"{main}..HEAD",
    ).split("\0")  # fmt: skip
    return [
        (entry.split()[3], name)
        for entry, name in pairwise(raw)
        if entry.lstrip("\n").startswith(":")
    ]


def past(root: Path, versions: list[tuple[str, str]]) -> Iterator[tuple[str, str | None]]:
    """Версии файлов не из простого текста: имя и текст, None — не прочитан.

    Простой текст построчно смотрит added(): git log -p не видит внутрь архива и UTF-16.
    """
    blobs = {blob: name for blob, name in versions if blob.strip("0") and suffix(name) not in MEDIA}
    if not blobs:
        return
    data = subprocess.run(
        ["git", "cat-file", "--batch"],
        cwd=root,
        input="\n".join(blobs).encode(),
        capture_output=True,
        check=True,
    ).stdout
    place = 0
    for name in blobs.values():
        end = data.index(b"\n", place)
        kind, size = data[place:end].split()[1:3]
        body = data[end + 1 : end + 1 + int(size)]
        place = end + 2 + int(size)
        if kind == b"blob" and (suffix(name) in ARCHIVES or b"\0" in body or body[:4] == b"%PDF"):
            yield name, readable(name, body)


def added(root: Path, main: str) -> Iterator[tuple[str, str]]:
    """Коммит и его сообщение или добавленная строка: удалённое позже в истории остаётся."""
    span = f"{main}..HEAD"
    for entry in git(root, "log", "--format=%x00%h%x09%B", span).split("\0")[1:]:
        commit, _, message = entry.partition("\t")
        yield commit, message
    commit = ""
    # Слияние тоже бывает с правкой: показываем его разницу с каждым родителем.
    patch = git(root, "log", "-p", "--text", "--diff-merges=separate", "--format=commit %h", span)
    for line in patch.split("\n"):
        if line.startswith("commit "):
            commit = line.removeprefix("commit ").split()[0]
        elif line.startswith("+"):
            yield commit, line[1:]


def check(root: Path, rows: str, main: str) -> tuple[list[str], int]:
    """Строки отчёта и код выхода."""
    phones, names, unread = known(rows)
    if not phones:
        return ["В базе нет номеров: сверять не с чем."], 1
    lines, hits, seen, media, failed = [], 0, 0, 0, 0
    if unread:
        failed += 1
        lines.append(f"НЕ РАЗОБРАНО полей с номером в базе: {unread}")
    # Новый файл, который ещё не в git, тоже уйдёт с ближайшим коммитом.
    files = sorted(names_of(root, "ls-files", "--cached", "--others", "--exclude-standard"))
    fresh = names_of(root, "diff", "--name-only", main)
    fresh |= names_of(root, "ls-files", "--others", "--exclude-standard")
    versions = history(root, main)
    for name in sorted({*files, *(name for _, name in versions)}):
        for _, digits in numbers(name, phones):
            hits += 1
            lines.append(f"НОМЕР в имени файла — {digits[:3]}…{digits[-2:]}")
    for name in files:
        path = root / name
        shown = "файл с номером в имени" if any(numbers(name, phones)) else name
        if not path.is_file():
            continue
        text = readable(name, path.read_bytes())
        if text is None:
            if suffix(name) in MEDIA:
                media += 1
            else:
                failed += 1
                lines.append(f"НЕ ПРОЧИТАН {shown}")
            continue
        seen += 1
        for row, digits in numbers(text, phones):
            hits += 1
            lines.append(f"НОМЕР {shown}:{row} — {digits[:3]}…{digits[-2:]}")
        if name in fresh:
            for client in sorted(item for item in names if item in text):
                row = text.count("\n", 0, text.index(client)) + 1
                lines.append(f"имя, посмотрите {shown}:{row} — {client[:3]}…")
    for name, text in past(root, versions):
        name = "файл с номером в имени" if any(numbers(name, phones)) else name
        if text is None:
            failed += 1
            lines.append(f"НЕ ПРОЧИТАН в истории {name}")
            continue
        for _, digits in numbers(text, phones):
            hits += 1
            lines.append(f"НОМЕР в истории, файл {name} — {digits[:3]}…{digits[-2:]}")
    commits = set()
    for commit, text in added(root, main):
        commits.add(commit)
        for _, digits in numbers(text, phones):
            hits += 1
            lines.append(f"НОМЕР в истории, коммит {commit} — {digits[:3]}…{digits[-2:]}")
    lines.append(
        f"Номеров в базе: {len(phones)}, имён: {len(names)}. Файлов: {seen}, медиа: {media}, "
        f"не прочитано: {failed}. Коммитов ветки: {len(commits)}. Совпадений номеров: {hits}."
    )
    return lines, int(hits > 0 or failed > 0)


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
