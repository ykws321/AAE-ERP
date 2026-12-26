"""Резервные копии (T03, D-068) и место на диске (D-246): консоль читает папку BACKUP_DIR.

Копии делает служба backup по скрипту ops/backups.sh. Сервер CRM видит папку только для чтения:
файл status.json и папки копий. Содержимое копий сервер не читает.
"""

import json
import logging
import re
import shutil
from datetime import date, datetime, timedelta
from pathlib import Path

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone

from apps.agent import service as agent
from apps.audit.service import record
from apps.campaigns import service as campaigns
from apps.channels import service as channels
from apps.jobs import service as jobs

log = logging.getLogger(__name__)
# Копия делается 1 раз в сутки. Нет новой копии дольше 26 часов: служба копий стоит.
STALE = timedelta(hours=26)
# Свободно меньше 20 ГБ — владелец видит предупреждение (D-246). Копия и обновление берут до
# 3 ГБ, файлы людей на том же ПК — больше: запас даёт время освободить место до остановки базы.
DISK_LOW = 20 * 1024**3
COPY_NAME = re.compile(r"\d{4}-\d{2}-\d{2}_\d{4}")
STATES = ("off", "none", "ok", "stale", "failed")
# Коды шагов скрипта ops/backups.sh и 2 кода сервера. Другое слово в файле состояния: unknown.
ERRORS = (
    "folder",
    "crm_dump",
    "media",
    "gateway_dump",
    "check",
    "move",
    "status_unreadable",
    "unknown",
)


def folder() -> Path | None:
    """Папка копий или None, если копии не настроены."""
    return Path(settings.BACKUP_DIR) if settings.BACKUP_DIR else None


def _moment(value) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if timezone.is_aware(moment) else None


def _number(value) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def _day(name: str) -> date | None:
    """День копии из имени папки. Папку назвали руками, и такого дня нет — пусто."""
    try:
        return date.fromisoformat(name[:10])
    except ValueError:
        return None


def copies(root: Path) -> list[str]:
    """Полные копии: папка с именем ГГГГ-ММ-ДД_ЧЧММ и меткой done. Новые первыми."""
    return sorted(
        (
            item.name
            for item in root.iterdir()
            if item.is_dir() and COPY_NAME.fullmatch(item.name) and (item / "done").is_file()
        ),
        reverse=True,
    )


def disk(root: Path) -> dict | None:
    """Место на диске с папкой копий: на офисном ПК это тот же диск, где Docker держит базу."""
    try:
        usage = shutil.disk_usage(root)
    except OSError:
        return None
    return {"free": usage.free, "total": usage.total, "low": usage.free < DISK_LOW}


def troubles(now: datetime | None = None) -> list[dict]:
    """Беды для «Моего дня» владельца: мало места, нет свежей копии. Консоль открывают редко."""
    view = overview(now)
    found = []
    if view["disk"] and view["disk"]["low"]:
        found.append({"kind": "disk", "free": view["disk"]["free"], "at": None})
    if view["state"] in ("failed", "stale"):
        found.append({"kind": "backup", "free": None, "at": view["last_ok_at"]})
    return found


def overview(now: datetime | None = None) -> dict:
    """Состояние копий для консоли.

    state: off — папка копий не настроена; none — копий ещё нет; ok — последняя копия цела
    и моложе 26 часов; stale — новой копии нет дольше 26 часов; failed — последняя копия
    не сделана, код шага в error.
    """
    now = now or timezone.now()
    view = {
        "state": "off",
        "finished_at": None,
        "error": "",
        "last_ok_at": None,
        "last_ok_name": "",
        "size": 0,
        "copies": 0,
        "oldest_on": None,
        "keep": 0,
        "disk": None,
    }
    root = folder()
    if root is None or not root.is_dir():
        return view
    view["disk"] = disk(root)
    names = copies(root)
    view["copies"] = len(names)
    # Число копий не говорит, за сколько дней они: 26.12 все 14 были за 1 день (D-359).
    view["oldest_on"] = _day(names[-1]) if names else None
    path = root / "status.json"
    if not path.is_file():
        view["state"] = "none"
        return view
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError, ValueError:
        data = None
    if not isinstance(data, dict):
        view.update(state="failed", error="status_unreadable")
        return view
    name = data.get("last_ok_name")
    view.update(
        finished_at=_moment(data.get("finished_at")),
        last_ok_at=_moment(data.get("last_ok_at")),
        last_ok_name=name if isinstance(name, str) and COPY_NAME.fullmatch(name) else "",
        size=_number(data.get("size")),
        keep=_number(data.get("keep")),
    )
    if data.get("ok") is not True:
        error = data.get("error")
        view["state"] = "failed"
        view["error"] = error if error in ERRORS else "unknown"
    elif view["last_ok_at"] is None or now - view["last_ok_at"] > STALE:
        view["state"] = "stale"
    else:
        view["state"] = "ok"
    return view


# ---------- Первый запуск после восстановления (D-361) ----------

# Метку пишет скрипт копий рядом с файлами людей: в базе её стёрло бы само восстановление.
RESTORED = ".restored"
# Заказ № 343 потерянного дня уже у клиента и в 1С. Новый заказ не берёт его номер.
NUMBERS_AHEAD = 1000


def after_restore() -> dict | None:
    """База вернулась во вчера, а клиенты — нет: всё, что CRM пишет им сама, встаёт до человека.

    Без метки ничего не делает. Зовёт запуск сервера: служба заданий стартует после него."""
    mark = Path(settings.MEDIA_ROOT) / RESTORED
    try:
        name = mark.read_text(encoding="utf-8").strip()[:40]
    except FileNotFoundError:
        return None
    with transaction.atomic():
        held = {
            "copy": name,
            **campaigns.hold_after_restore(),
            "messages": channels.hold_after_restore(),
        }
        agent.hold_after_restore()
        jobs.forget_beat()
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT setval(format('%%I.%%I', schemaname, sequencename)::regclass,"
                " coalesce(last_value, 0) + %s) FROM pg_sequences"
                " WHERE schemaname = current_schema()",
                [NUMBERS_AHEAD],
            )
        record("backups.restored", data=held)
    try:
        mark.unlink()
    except OSError as problem:  # следующий запуск остановит рассылки ещё раз
        log.error("backups: метка восстановления не удалена: %s", type(problem).__name__)
    return held
