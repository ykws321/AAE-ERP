"""Файлы на диске сервера: MEDIA_ROOT/<папка>/<год>/<месяц>/<случайное имя>.<расширение>.

Имя на диске не содержит имя файла человека: в нём бывают имена клиентов.
"""

import re
import uuid
from pathlib import Path

from django.conf import settings
from django.utils import timezone


def save(folder: str, name: str, data: bytes) -> str:
    """Кладёт файл в папку модуля. Ответ — путь от MEDIA_ROOT для записи в базу."""
    extension = Path(name).suffix.lower()
    if not re.fullmatch(r"\.[a-z0-9]{1,8}", extension):
        extension = ".bin"
    now = timezone.now()
    relative = Path(folder) / f"{now:%Y}" / f"{now:%m}" / f"{uuid.uuid4().hex}{extension}"
    target = Path(settings.MEDIA_ROOT) / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return relative.as_posix()


def remove(relative: str) -> None:
    """Удаляет файл, если он есть: откат записи, которая не легла в базу."""
    (Path(settings.MEDIA_ROOT) / relative).unlink(missing_ok=True)


def path_of(relative: str) -> Path:
    return Path(settings.MEDIA_ROOT) / relative
