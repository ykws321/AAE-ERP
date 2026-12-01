"""База файлов CRM (S30, D-067): фото товара, документы о качестве, прайсы, сканы.

Файл лежит в MEDIA_ROOT/library. Сотрудник шлёт файл из базы в диалог. Агент прикладывает
файл только из списка базы: номер файла, которого нет в списке, система не берёт.
"""

import hashlib
import mimetypes
import re
from datetime import date
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from apps.audit.service import record
from apps.catalog import service as catalog
from apps.channels import service as channels
from config.errors import ApiProblem

from .models import LibraryFile

PAGE = 50
MAX_TITLE = 160
MAX_NOTE = 500
MAX_PRODUCTS = 20
CANDIDATES = 200  # файлов, из которых агент выбирает подходящие
EDITABLE = ("title", "kind", "note", "valid_until", "product_ids")


def _clean_title(text: str) -> str:
    return " ".join(str(text or "").split())


def _store(data: bytes, mime: str, name: str) -> dict:
    """Кладёт файл в MEDIA_ROOT/library. Имя на диске — хеш содержимого."""
    extension = Path(name).suffix.lower() or mimetypes.guess_extension(mime) or ".bin"
    if not re.fullmatch(r"\.[a-z0-9]{1,8}", extension):
        extension = ".bin"
    digest = hashlib.sha256(data).hexdigest()
    relative = Path("library") / digest[:2] / f"{digest}{extension}"
    target = Path(settings.MEDIA_ROOT) / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        target.write_bytes(data)
    return {"path": relative.as_posix(), "digest": digest}


def upload(*, name: str, data: bytes, title: str = "", kind: str = "other", actor,
           request=None) -> LibraryFile:  # fmt: skip
    """Новый файл базы. Вид файла и предел размера — те же, что у файла из окна сообщений."""
    name = Path(str(name or "")).name[:255]
    mime = channels.UPLOADS.get(Path(name).suffix.lower())
    if mime is None:
        raise ApiProblem(422, "attachment_type")
    if not data:
        raise ApiProblem(422, "file_required")
    if len(data) > channels.MAX_UPLOAD:
        raise ApiProblem(422, "file_too_big")
    if kind not in LibraryFile.Kind.values:
        raise ApiProblem(422, "bad_file_kind")
    title = _clean_title(title) or _clean_title(Path(name).stem) or name
    if len(title) > MAX_TITLE:
        raise ApiProblem(422, "too_long")
    digest = hashlib.sha256(data).hexdigest()
    if LibraryFile.objects.filter(digest=digest, archived_at=None).exists():
        raise ApiProblem(409, "file_exists")
    stored = _store(data, mime, name)
    item = LibraryFile.objects.create(
        title=title, kind=kind, name=name, mime=mime, size=len(data), uploaded_by=actor, **stored
    )
    # Имя файла и название в журнал не идут: в них бывают имена клиентов.
    record("library.uploaded", actor=actor, request=request, obj=item,
           data={"file": item.pk, "kind": kind, "size": len(data)})  # fmt: skip
    return item


def get_file(file_id: int) -> LibraryFile:
    item = LibraryFile.objects.prefetch_related("products").filter(pk=file_id).first()
    if item is None:
        raise ApiProblem(404, "not_found")
    return item


def _clean_changes(changes: dict) -> dict:
    clean = {}
    for key in EDITABLE:
        if key not in changes:
            continue
        value = changes[key]
        if key == "title":
            value = _clean_title(value)
            if not value:
                raise ApiProblem(422, "file_title_required")
            if len(value) > MAX_TITLE:
                raise ApiProblem(422, "too_long")
        elif key == "kind":
            if value not in LibraryFile.Kind.values:
                raise ApiProblem(422, "bad_file_kind")
        elif key == "note":
            value = str(value or "").strip()
            if len(value) > MAX_NOTE:
                raise ApiProblem(422, "too_long")
        elif key == "valid_until":
            try:
                value = date.fromisoformat(value) if value else None
            except (TypeError, ValueError):
                raise ApiProblem(422, "bad_date") from None
        else:
            ids = list(dict.fromkeys(int(item) for item in (value or [])))
            if len(ids) > MAX_PRODUCTS:
                raise ApiProblem(422, "too_many_products")
            if catalog.known_ids(ids) != set(ids):
                raise ApiProblem(404, "not_found")
            value = ids
        clean[key] = value
    return clean


def update(file_id: int, changes: dict, *, actor, request=None) -> LibraryFile:
    """Правка названия, вида, заметки, срока документа и товаров файла."""
    clean = _clean_changes(changes)
    with transaction.atomic():
        item = LibraryFile.objects.select_for_update().filter(pk=file_id).first()
        if item is None:
            raise ApiProblem(404, "not_found")
        changed = []
        for key, value in clean.items():
            if key == "product_ids":
                if sorted(value) != sorted(item.products.values_list("pk", flat=True)):
                    item.products.set(value)
                    changed.append("products")
            elif getattr(item, key) != value:
                setattr(item, key, value)
                changed.append(key)
        if changed:
            item.save()
    if changed:
        record("library.updated", actor=actor, request=request, obj=item,
               data={"file": item.pk, "fields": changed})  # fmt: skip
    return get_file(file_id)


def set_archived(file_id: int, archived: bool, *, actor, request=None) -> LibraryFile:
    """Архив: файл уходит из окна сообщений и из списка агента. Возврат — тем же действием."""
    with transaction.atomic():
        item = LibraryFile.objects.select_for_update().filter(pk=file_id).first()
        if item is None:
            raise ApiProblem(404, "not_found")
        if (item.archived_at is not None) == archived:
            return get_file(file_id)
        if (
            not archived
            and LibraryFile.objects.filter(digest=item.digest, archived_at=None).exists()
        ):
            raise ApiProblem(409, "file_exists")
        item.archived_at = timezone.now() if archived else None
        item.save(update_fields=["archived_at", "updated_at"])
    record("library.archived" if archived else "library.restored", actor=actor,
           request=request, obj=item, data={"file": item.pk})  # fmt: skip
    return get_file(file_id)


def search(query: str = "", kind: str = "", *, archived: bool = False, offset: int = 0,
           limit: int = PAGE) -> tuple[list[LibraryFile], int]:  # fmt: skip
    """Файлы базы по названию, имени файла, заметке и товарам. Архив — отдельный список."""
    rows = LibraryFile.objects.filter(archived_at__isnull=not archived)
    if kind:
        rows = rows.filter(kind=kind)
    text = " ".join(str(query or "").split())
    if text:
        found = Q()
        for word in text.split()[:6]:
            found &= (
                Q(title__icontains=word)
                | Q(name__icontains=word)
                | Q(note__icontains=word)
                | Q(products__name__icontains=word)
            )
        rows = rows.filter(found).distinct()
    total = rows.count()
    page = list(rows.prefetch_related("products")[offset : offset + min(limit, 100)])
    return page, total


def expired(item: LibraryFile, today: date | None = None) -> bool:
    return item.valid_until is not None and item.valid_until < (today or timezone.localdate())


def for_send(file_id: int) -> tuple[LibraryFile, bytes]:
    """Файл и его байты для отправки клиенту. Архив и потерянный файл не уходят."""
    item = LibraryFile.objects.filter(pk=file_id).first()
    if item is None:
        raise ApiProblem(404, "not_found")
    if item.archived_at is not None:
        raise ApiProblem(409, "file_archived")
    try:
        data = (Path(settings.MEDIA_ROOT) / item.path).read_bytes()
    except OSError:
        raise ApiProblem(409, "no_file") from None
    return item, data


def file_path(item: LibraryFile) -> Path:
    path = Path(settings.MEDIA_ROOT) / item.path
    if not path.is_file():
        raise ApiProblem(404, "not_found")
    return path


def note_sent(file_id: int) -> None:
    LibraryFile.objects.filter(pk=file_id).update(sent=F("sent") + 1)


def candidates(limit: int = CANDIDATES) -> list[LibraryFile]:
    """Файлы, которые агент может приложить: не в архиве и срок документа не истёк.

    Часто отправляемые и новые — выше. Подходящие к сообщению выбирает агент.
    """
    today = timezone.localdate()
    rows = LibraryFile.objects.filter(archived_at=None).filter(
        Q(valid_until=None) | Q(valid_until__gte=today)
    )
    return list(rows.prefetch_related("products").order_by("-sent", "-created_at", "-id")[:limit])


def names(ids: list[int]) -> dict[int, str]:
    """Названия файлов по номерам: подпись в черновике и в журнале агента."""
    return dict(LibraryFile.objects.filter(pk__in=ids).values_list("pk", "title"))
