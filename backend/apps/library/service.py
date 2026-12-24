"""База файлов CRM (S30, D-067): фото товара, документы о качестве, прайсы, сканы.

Файл лежит в MEDIA_ROOT/library. Сотрудник шлёт файл из базы в диалог. Агент прикладывает
файл только из списка базы: номер файла, которого нет в списке, система не берёт.
"""

import hashlib
import mimetypes
import re
from datetime import date, timedelta
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.db.models import F, Q
from django.db.models.functions import Length
from django.utils import timezone

from apps.audit.service import named, record
from apps.catalog import service as catalog
from apps.channels import service as channels
from apps.jobs import service as jobs
from config.errors import ApiProblem
from config.text import one_line

from . import text as texts
from .models import LibraryFile

# Чем журнал действий называет записи модуля (D-238).
named(LibraryFile, "title", seen="documents")

PAGE = 50
MAX_TITLE = 160
MAX_NOTE = 500
MAX_PRODUCTS = 20
DUE_DAYS = 30  # за сколько дней до конца срока документ просит замену (T62)
CANDIDATES = 200  # файлов, из которых агент выбирает подходящие
EDITABLE = ("title", "kind", "note", "valid_until", "product_ids")
# Текст файлов базы (S74): задание читает новые файлы пачками раз в 10 минут и сразу после загрузки.
TEXT = "library.text"
TEXT_EVERY = 600
TEXT_BATCH = 10
# Выдержки для агента: не больше 3 файлов, по 600 знаков.
EXCERPTS = 3
EXCERPT_SIZE = 600
EXCERPT_ROWS = 40  # файлов, среди которых система ищет выдержки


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
    name, mime = channels.check_upload(name, data)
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
    transaction.on_commit(lambda: jobs.enqueue(TEXT, {}, key=f"{TEXT}:now"))
    return item


def read_text(item: LibraryFile) -> str:
    """Читает текст 1 файла базы и записывает его состояние. Файла нет на диске — «failed»."""
    try:
        data = (Path(settings.MEDIA_ROOT) / item.path).read_bytes()
    except OSError:
        state, body = texts.State.FAILED, ""
    else:
        state, body = texts.extract(item.name, data)
    LibraryFile.objects.filter(pk=item.pk).update(text=body, text_state=state)
    item.text, item.text_state = body, state
    return state


@jobs.handler(TEXT, every=TEXT_EVERY)
def _text_job(payload: dict) -> None:
    """Текст новых файлов базы: пачка за проход. Ошибка 1 файла не держит остальные."""
    rows = LibraryFile.objects.filter(text_state="").order_by("id")[:TEXT_BATCH]
    for item in rows:
        read_text(item)
    if LibraryFile.objects.filter(text_state="").exists():
        jobs.enqueue(TEXT, {}, key=f"{TEXT}:now")  # остались файлы: следующая пачка сразу


def excerpts(said: str, *, limit: int = EXCERPTS) -> list[dict]:
    """Выдержки из текста файлов базы под вопрос клиента: номер, название, кусок текста.

    Файл в архиве и документ с истёкшим сроком не идут: их агент не предлагает и в выдержках.
    """
    asked = texts.words(said)
    if not asked:
        return []
    today = timezone.localdate()
    # База отбирает файлы, где есть хотя бы 1 длинное слово вопроса: весь текст всех файлов
    # в память не идёт.
    hit = Q()
    for word in sorted(asked, key=len, reverse=True)[:8]:
        hit |= Q(text__folded=word) | Q(title__folded=word)
    rows = (
        LibraryFile.objects.filter(archived_at=None, text_state=texts.State.OK)
        .filter(Q(valid_until=None) | Q(valid_until__gte=today))
        .filter(hit)
        .only("pk", "title", "text")
        .order_by("-sent", "-created_at", "-id")[:EXCERPT_ROWS]
    )
    found = []
    for item in rows:
        score, piece = texts.excerpt(item.text, asked, EXCERPT_SIZE)
        score += len(texts.words(item.title) & asked)
        if score and piece:
            found.append((score, item.pk, item.title, piece))
    # Устойчивая сортировка: при равном счёте остаётся порядок базы.
    found.sort(key=lambda row: -row[0])
    return [{"id": pk, "title": title, "excerpt": piece} for _, pk, title, piece in found[:limit]]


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
            except TypeError, ValueError:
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


def replace(file_id: int, *, name: str, data: bytes, actor, request=None) -> LibraryFile:
    """Новый файл вместо прежнего (T62): название, вид, заметка и товары переходят, прежний файл
    уходит в архив. Срок у нового документа свой: его вносит человек."""
    with transaction.atomic():
        old = LibraryFile.objects.select_for_update().filter(pk=file_id).first()
        if old is None:
            raise ApiProblem(404, "not_found")
        if old.archived_at is not None:
            raise ApiProblem(409, "file_archived")
        item = upload(name=name, data=data, title=old.title, kind=old.kind, actor=actor,
                      request=request)  # fmt: skip
        LibraryFile.objects.filter(pk=item.pk).update(note=old.note)
        item.products.set(old.products.all())
        set_archived(old.pk, True, actor=actor, request=request)
    return get_file(item.pk)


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


def _due():
    """Документы, которым нужна замена: срок истёк или выходит. Архив не в счёт."""
    edge = timezone.localdate() + timedelta(days=DUE_DAYS)
    return LibraryFile.objects.filter(archived_at=None, valid_until__lte=edge)


def due_count() -> int:
    return _due().count()


def search(query: str = "", kind: str = "", *, archived: bool = False, due: bool = False,
           offset: int = 0, limit: int = PAGE) -> tuple[list[LibraryFile], int]:  # fmt: skip
    """Файлы базы по названию, имени файла, заметке, товарам и тексту. Архив — отдельно.
    due — только документы, которым нужна замена: ближайший срок сверху."""
    rows = LibraryFile.objects.filter(archived_at__isnull=not archived)
    if due:
        rows = _due().order_by("valid_until", "id")
    if kind:
        rows = rows.filter(kind=kind)
    text = one_line(query)
    if text:
        found = Q()
        for word in text.split()[:6]:
            found &= (
                Q(title__folded=word)
                | Q(name__folded=word)
                | Q(note__folded=word)
                | Q(products__name__folded=word)
                | Q(text__folded=word)  # текст файла (S74)
            )
        rows = rows.filter(found).distinct()
    total = rows.count()
    # Текст файла в список не идёт: только его длина (S74).
    rows = rows.defer("text").annotate(text_chars=Length("text"))
    page = list(rows.prefetch_related("products")[offset : offset + min(limit, 100)])
    return page, total


def expired(item: LibraryFile, today: date | None = None) -> bool:
    return item.valid_until is not None and item.valid_until < (today or timezone.localdate())


def soon(item: LibraryFile) -> bool:
    """Срок ещё не истёк, но выходит: пора заказать новый документ."""
    today = timezone.localdate()
    return item.valid_until is not None and (
        today <= item.valid_until <= today + timedelta(days=DUE_DAYS)
    )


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
