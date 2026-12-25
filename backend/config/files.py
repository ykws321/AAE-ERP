"""Файлы на диске сервера: MEDIA_ROOT/<папка>/<год>/<месяц>/<случайное имя>.<расширение>.

Имя на диске не содержит имя файла человека: в нём бывают имена клиентов.
"""

import io
import re
import uuid
from pathlib import Path

from django.conf import settings
from django.http import FileResponse
from django.utils import timezone

# Бумаги и фото, которые браузер показывает сам. HTML и SVG сюда не входят: они исполняют код.
VIEW = frozenset({"application/pdf", "image/jpeg", "image/png", "image/webp"})


# Виды HEIC: так снимает iPhone. Файл с телефона на компьютер переносят и под именем .jpg.
HEIC = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1"}


def is_heic(name: str, data: bytes) -> bool:
    """Фото iPhone: Chrome и Windows его не показывают. «Файл не фото» о нём сказать нельзя."""
    named = name.lower().endswith((".heic", ".heif"))
    return named or (data[4:8] == b"ftyp" and data[8:12] in HEIC)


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


def answer(source: Path | bytes, name: str, mime: str, *, view: bool = False,
           kinds: frozenset = VIEW) -> FileResponse:  # fmt: skip
    """Файл человеку. view — показать во вкладке: оттуда бумагу печатают (D-322). Вид файла вне
    kinds браузер только скачивает."""
    body = io.BytesIO(source) if isinstance(source, bytes) else source.open("rb")
    response = FileResponse(body, as_attachment=not (view and mime in kinds), filename=name,
                            content_type=mime)  # fmt: skip
    response["X-Content-Type-Options"] = "nosniff"
    return response
