"""Проверка порядка в репозитории. Правила: AGENTS.md и governance/standards/.

Запуск из любого места: python ops/check_order.py
Код выхода 0: порядок соблюдён. Код выхода 1: есть нарушения, список на экране.
Скрипт использует только стандартную библиотеку Python.
"""

import ast
import csv
import re
import sys
from datetime import date
from pathlib import Path

# .worktrees — копии репозитория на ПК разработки (git worktree): их проверяет своя ветка.
SKIP_DIRS = {
    ".git", ".worktrees", "node_modules", ".venv", "dist", "staticfiles", "data",
    "__pycache__", ".pytest_cache", ".ruff_cache",
}  # fmt: skip
REQUIRED = [
    "AGENTS.md", "CLAUDE.md", "NOW.md", "README.md", ".env.example", ".gitignore",
    "governance/decisions.csv", "registry/queue.csv", "registry/risks.csv", "claude/lessons.md",
]  # fmt: skip
SIZE_LIMITS = {"AGENTS.md": 3072, "NOW.md": 2048}
FOLDER_README_LIMIT = 1024
MAX_ACTIVE = 7

BAD_NAME_WORDS = {"final", "финал", "new", "новый", "copy", "копия", "old", "backup", "bak", "испр"}
VERSION_WORD = re.compile(r"^v\d+$")

QUEUE_HEADER = [
    "id", "задача", "ключевой результат", "владелец", "статус",
    "зависимость", "критерий готовности", "доказательство", "дата",
]  # fmt: skip
QUEUE_STATUSES = {"активна", "бэклог", "готово", "архив"}
DECISIONS_HEADER = [
    "id", "дата", "решение", "кто", "почему", "где применено", "как проверить", "заменяет",
]  # fmt: skip
# Реестр сквозной проверки (T27, D-109): 1 строка = 1 проверка системы против требования.
AUDIT_HEADER = [
    "id", "область", "требование", "источник", "как проверить", "статус", "доказательство",
    "задача", "дата",
]  # fmt: skip
AUDIT_OPEN = {"не проверено", "расхождение"}
# «вне CRM»: владелец вывел требование из CRM решением; номер решения — в «доказательстве».
AUDIT_STATUSES = AUDIT_OPEN | {"совпало", "ждёт владельца", "вне CRM"}
RISKS_HEADER = [
    "риск",
    "вероятность",
    "ущерб",
    "признак раннего предупреждения",
    "ответ",
    "владелец",
]

SECRET_PATTERNS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}"),
    re.compile(r"ghp_[A-Za-z0-9]{36}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
]
TEXT_SUFFIXES = {
    ".py", ".ts", ".tsx", ".js", ".json", ".md", ".csv", ".yml", ".yaml", ".toml",
    ".css", ".html", ".txt", ".example", ".webmanifest", "",
}  # fmt: skip
CYRILLIC = re.compile(r"[А-Яа-яЁё]")
RAW_COLOR = re.compile(r"#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(")
BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.S)
BAD_TRANSITION = re.compile(r"transition[^;]*\b(all|width|height|top|left)\b")
# Номер позиционного аргумента encoding у Path.read_text и Path.write_text.
TEXT_FILE_CALLS = {"read_text": 0, "write_text": 1}
TEXT_MODE = re.compile(r"[rwax+t]+")


def walk(root: Path):
    """Все файлы дерева, кроме служебных папок."""
    for path in sorted(root.rglob("*")):
        if path.is_file() and not SKIP_DIRS.intersection(path.relative_to(root).parts):
            yield path


def is_date(text: str) -> bool:
    try:
        date.fromisoformat(text)
    except ValueError:
        return False
    return len(text) == 10


def read_csv(path: Path, header: list[str], problems: list[str]) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as file:
        rows = list(csv.reader(file))
    if not rows or rows[0] != header:
        problems.append(f"{path.name}: заголовок не совпадает со стандартом")
        return []
    result = []
    for number, row in enumerate(rows[1:], start=2):
        if len(row) != len(header):
            problems.append(f"{path.name}:{number}: в строке {len(row)} полей, нужно {len(header)}")
            continue
        result.append(dict(zip(header, (cell.strip() for cell in row), strict=True)))
    return result


def check_names(root: Path, files: list[Path], problems: list[str]) -> None:
    seen = set()
    for path in files:
        relative = path.relative_to(root)
        if "migrations" in relative.parts:
            continue
        for index, part in enumerate(relative.parts):
            key = relative.parts[: index + 1]
            if key in seen:
                continue
            seen.add(key)
            words = [word for word in re.split(r"[^0-9a-zа-яё]+", part.lower()) if word]
            bad = BAD_NAME_WORDS.intersection(words)
            if len(words) > 1 and any(VERSION_WORD.match(word) for word in words):
                bad.add("версия в имени")
            if bad:
                problems.append(
                    f"{'/'.join(key)}: запрещённое слово в имени: {', '.join(sorted(bad))}"
                )


def check_queue(root: Path, problems: list[str]) -> None:
    rows = read_csv(root / "registry/queue.csv", QUEUE_HEADER, problems)
    ids = [row["id"] for row in rows]
    for task_id in {i for i in ids if ids.count(i) > 1 or not i}:
        problems.append(f"queue.csv: id пустой или повторяется: {task_id!r}")
    active = 0
    for row in rows:
        name = f"queue.csv {row['id']}"
        if row["статус"] not in QUEUE_STATUSES:
            problems.append(f"{name}: неизвестный статус {row['статус']!r}")
        if len(row["задача"]) > 300 or not row["задача"]:
            problems.append(f"{name}: задача пустая или длиннее 300 знаков")
        if row["дата"] and not is_date(row["дата"]):
            problems.append(f"{name}: дата не в виде ГГГГ-ММ-ДД")
        if row["статус"] == "активна":
            active += 1
            if not row["владелец"] or not row["критерий готовности"]:
                problems.append(
                    f"{name}: активная задача без владельца или без критерия готовности"
                )
        if row["статус"] == "готово" and not (row["доказательство"] and row["дата"]):
            problems.append(f"{name}: статус «готово» без доказательства или без даты")
        for other in filter(None, (part.strip() for part in row["зависимость"].split(";"))):
            if other not in ids:
                problems.append(f"{name}: зависимость {other!r} не найдена")
    if active > MAX_ACTIVE:
        problems.append(f"queue.csv: активных задач {active}, предел {MAX_ACTIVE}")


def check_decisions(root: Path, problems: list[str]) -> None:
    rows = read_csv(root / "governance/decisions.csv", DECISIONS_HEADER, problems)
    ids = [row["id"] for row in rows]
    for row in rows:
        name = f"decisions.csv {row['id']}"
        if not row["id"] or ids.count(row["id"]) > 1:
            problems.append(f"{name}: id пустой или повторяется")
        if not is_date(row["дата"]):
            problems.append(f"{name}: дата не в виде ГГГГ-ММ-ДД")
        if not (row["решение"] and row["кто"] and row["почему"]):
            problems.append(f"{name}: пустое поле «решение», «кто» или «почему»")
        if len(row["почему"]) > 200:
            problems.append(f"{name}: поле «почему» длиннее 200 знаков")
        if row["заменяет"] and row["заменяет"] not in ids:
            problems.append(f"{name}: поле «заменяет» называет неизвестное решение")


def check_audit(root: Path, problems: list[str]) -> None:
    """Реестр проверок: «совпало» — только с доказательством и датой; «расхождение» — только
    с задачей из очереди; «ждёт владельца» — с вопросом в поле «доказательство»; «вне CRM» —
    с номером решения D-… в поле «доказательство» и датой."""
    rows = read_csv(root / "registry/audit.csv", AUDIT_HEADER, problems)
    tasks = set()
    if (root / "registry/queue.csv").is_file():
        tasks = {row["id"] for row in read_csv(root / "registry/queue.csv", QUEUE_HEADER, [])}
    ids = [row["id"] for row in rows]
    for row in rows:
        name = f"audit.csv {row['id']}"
        if not row["id"] or ids.count(row["id"]) > 1:
            problems.append(f"{name}: id пустой или повторяется")
        if not (row["область"] and row["требование"] and row["источник"] and row["как проверить"]):
            problems.append(f"{name}: пустая область, требование, источник или способ проверки")
        if len(row["требование"]) > 300:
            problems.append(f"{name}: требование длиннее 300 знаков")
        if row["статус"] not in AUDIT_STATUSES:
            problems.append(f"{name}: неизвестный статус {row['статус']!r}")
        if row["статус"] == "совпало" and not (row["доказательство"] and is_date(row["дата"])):
            problems.append(f"{name}: статус «совпало» без доказательства или без даты")
        if row["статус"] == "расхождение" and row["задача"] not in tasks:
            problems.append(f"{name}: расхождение без задачи из очереди")
        if row["статус"] == "ждёт владельца" and not row["доказательство"]:
            problems.append(f"{name}: «ждёт владельца» без вопроса в поле «доказательство»")
        if row["статус"] == "вне CRM" and not (
            re.search(r"\bD-\d+", row["доказательство"]) and is_date(row["дата"])
        ):
            problems.append(f"{name}: «вне CRM» без решения D-… или без даты")
        if row["задача"] and row["задача"] not in tasks:
            problems.append(f"{name}: задача {row['задача']!r} не найдена в очереди")
        if row["дата"] and not is_date(row["дата"]):
            problems.append(f"{name}: дата не в виде ГГГГ-ММ-ДД")


def audit_counts(root: Path) -> dict[str, dict[str, int]]:
    """Счёт реестра проверок: область -> статус -> число строк. Плохая строка не считается."""
    counts: dict[str, dict[str, int]] = {}
    for row in read_csv(root / "registry/audit.csv", AUDIT_HEADER, []):
        area = counts.setdefault(row["область"], dict.fromkeys(sorted(AUDIT_STATUSES), 0))
        if row["статус"] in area:
            area[row["статус"]] += 1
    return counts


def check_risks(root: Path, problems: list[str]) -> None:
    for number, row in enumerate(read_csv(root / "registry/risks.csv", RISKS_HEADER, problems), 2):
        if not all(row.values()):
            problems.append(f"risks.csv:{number}: пустое поле")


def _text_mode(mode: ast.expr | None) -> bool:
    """Режим open() текстовый: режима нет или строка режима без «b». Режим-переменная не судится."""
    if mode is None:
        return True
    is_text = isinstance(mode, ast.Constant) and isinstance(mode.value, str)
    return is_text and TEXT_MODE.fullmatch(mode.value) is not None


def unspecified_encoding(text: str) -> list[int]:
    """Строки кода, где файл читается или пишется текстом без encoding.

    Без encoding Python на Windows берёт кодировку системы (cp1251), а файлы репозитория
    в UTF-8: тест или скрипт падает только на ПК Windows (T31)."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    lines = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or any(k.arg == "encoding" for k in node.keywords):
            continue
        func, args = node.func, node.args
        mode = next((k.value for k in node.keywords if k.arg == "mode"), None)
        if isinstance(func, ast.Attribute) and func.attr in TEXT_FILE_CALLS:
            bad = len(args) <= TEXT_FILE_CALLS[func.attr]
        elif isinstance(func, ast.Name) and func.id == "open":
            bad = _text_mode(mode or (args[1] if len(args) > 1 else None))
        elif isinstance(func, ast.Attribute) and func.attr == "open":
            # Path.open(режим): первый аргумент — режим. Image.open(файл), zip.open(имя) — не режим.
            first = mode or (args[0] if args else None)
            bad = first is None or (isinstance(first, ast.Constant) and _text_mode(first))
        else:
            continue
        if bad:
            lines.append(node.lineno)
    return sorted(lines)


def check_content(root: Path, files: list[Path], problems: list[str]) -> None:
    for path in files:
        relative = path.relative_to(root).as_posix()
        is_env = path.name == ".env" or (
            path.name.startswith(".env.") and path.name != ".env.example"
        )
        if is_env or path.suffix not in TEXT_SUFFIXES or path.stat().st_size > 1_000_000:
            continue
        raw = path.read_bytes()
        if b"\r" in raw:
            # makemigrations и запись текстом на Windows дают CRLF; в репозитории только LF.
            problems.append(f"{relative}: в файле перевод строки CRLF, нужен LF")
        text = raw.decode("utf-8", errors="replace")
        if any(pattern.search(text) for pattern in SECRET_PATTERNS):
            problems.append(f"{relative}: в файле лежит ключ или секрет")
        if path.suffix == ".py":
            problems += [
                f"{relative}:{line}: файл читается или пишется текстом без encoding; "
                'на Windows это cp1251, нужен encoding="utf-8"'
                for line in unspecified_encoding(text)
            ]
        in_web = relative.startswith("web/src/")
        if in_web and path.suffix == ".tsx":
            clean = BLOCK_COMMENT.sub(lambda match: "\n" * match.group().count("\n"), text)
            for number, line in enumerate(clean.splitlines(), start=1):
                if CYRILLIC.search(line.split("//")[0]):
                    problems.append(
                        f"{relative}:{number}: русский текст в компоненте; место текста — "
                        "strings.ts"
                    )
        if in_web and path.suffix == ".css" and path.name != "theme.css":
            if RAW_COLOR.search(BLOCK_COMMENT.sub("", text)):
                problems.append(f"{relative}: цвет задан числом; место цвета — токен в theme.css")
        if in_web and path.suffix == ".css" and BAD_TRANSITION.search(BLOCK_COMMENT.sub("", text)):
            problems.append(
                f"{relative}: переход меняет all, width, height, top или left; используй transform "
                "и opacity"
            )


def check_mutations(root: Path, problems: list[str]) -> None:
    """Каждая порча из ops/mutation_check.py находит свой текст в коде.

    Код изменился, а порча осталась: она больше ничего не портит, и дыра в тестах не видна."""
    script = root / "ops" / "mutation_check.py"
    if not script.is_file():
        return
    rows = []
    for node in ast.walk(ast.parse(script.read_text("utf-8"))):
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "MUTATIONS":
            rows = ast.literal_eval(node.value)
    for path, old, _new in rows:
        target = root / "backend" / path
        if not target.is_file() or old not in target.read_text("utf-8"):
            problems.append(f"ops/mutation_check.py: порча не находит текст: {path}: {old[:50]!r}")


def check(root: Path) -> tuple[list[str], int]:
    """Возвращает список нарушений и число проверенных файлов."""
    problems: list[str] = []
    missing = [name for name in REQUIRED if not (root / name).is_file()]
    problems += [f"{name}: обязательный файл не найден" for name in missing]

    for name, limit in SIZE_LIMITS.items():
        if (root / name).is_file() and (root / name).stat().st_size > limit:
            problems.append(f"{name}: {(root / name).stat().st_size} байт, предел {limit}")
    if (root / "CLAUDE.md").is_file() and "@AGENTS.md" not in (root / "CLAUDE.md").read_text(
        "utf-8"
    ):
        problems.append("CLAUDE.md: нет строки @AGENTS.md")

    for folder in sorted(item for item in root.iterdir() if item.is_dir()):
        if folder.name.startswith(".") or folder.name in SKIP_DIRS:
            continue
        readme = folder / "README.md"
        if not readme.is_file():
            problems.append(f"{folder.name}/: нет README.md")
        elif readme.stat().st_size > FOLDER_README_LIMIT:
            problems.append(
                f"{folder.name}/README.md: {readme.stat().st_size} байт, предел "
                f"{FOLDER_README_LIMIT}"
            )

    if (root / ".gitignore").is_file():
        ignored = {line.strip() for line in (root / ".gitignore").read_text("utf-8").splitlines()}
        problems += [
            f".gitignore: нет строки {line}" for line in (".env", "data/") if line not in ignored
        ]

    files = list(walk(root))
    check_names(root, files, problems)
    check_content(root, files, problems)
    if "registry/queue.csv" not in missing:
        check_queue(root, problems)
    if "governance/decisions.csv" not in missing:
        check_decisions(root, problems)
    if (root / "registry/audit.csv").is_file():
        check_audit(root, problems)
    if "registry/risks.csv" not in missing:
        check_risks(root, problems)
    check_mutations(root, problems)
    return problems, len(files)


def main() -> int:
    # Консоль Windows по умолчанию не печатает русский текст в UTF-8.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    root = Path(__file__).resolve().parent.parent
    problems, count = check(root)
    for problem in problems:
        print(f"НАРУШЕНИЕ  {problem}")
    print(f"Проверено файлов: {count}. Нарушений: {len(problems)}.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
