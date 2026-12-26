"""Маршруты раздела «Документы»: база файлов CRM (S30)."""

from datetime import date, datetime

from ninja import Field, File, Form, Router, Schema
from ninja.files import UploadedFile

from apps.accounts.permissions import require_action, require_section
from apps.accounts.service import person_name
from apps.channels import service as channels
from config import files

from . import service

router = Router(tags=["library"])


class ProductRef(Schema):
    id: int
    name: str


class FileOut(Schema):
    id: int
    title: str
    kind: str
    note: str
    valid_until: date | None
    expired: bool
    soon: bool
    products: list[ProductRef]
    name: str
    mime: str
    size: int
    sent: int
    archived: bool
    created_at: datetime
    # Текст файла для агента (S74): ok, empty, unsupported, failed; пусто — ещё не прочитан.
    text_state: str
    text_chars: int


class FilePage(Schema):
    total: int
    items: list[FileOut]


class DueOut(Schema):
    count: int
    # Документы о качестве, которых ждут клиенты (D-310).
    asked: int = 0
    # Сертификаты и фото без товара (T62, круг 114).
    bare: int = 0


class AskOut(Schema):
    order_id: int
    asked_by: str
    asked_at: datetime


class WantedOut(Schema):
    product: ProductRef
    code: str
    asks: list[AskOut]


class RefuseIn(Schema):
    note: str = Field("", max_length=2000)


class FileIn(Schema):
    title: str | None = Field(None, max_length=400)
    kind: str | None = Field(None, max_length=20)
    note: str | None = Field(None, max_length=2000)
    valid_until: str | None = None
    product_ids: list[int] | None = Field(None, max_length=200)
    # Товары, которые видела форма: сервер меняет только разницу с ними (D-351).
    products_was: list[int] | None = Field(None, max_length=200)


class ArchiveIn(Schema):
    archived: bool


def file_out(item) -> dict:
    return {
        "id": item.pk,
        "title": item.title,
        "kind": item.kind,
        "note": item.note,
        "valid_until": item.valid_until,
        "expired": service.expired(item),
        "soon": service.soon(item),
        "products": [{"id": row.pk, "name": row.name} for row in item.products.all()],
        "name": item.name,
        "mime": item.mime,
        "size": item.size,
        "sent": item.sent,
        "archived": item.archived_at is not None,
        "created_at": item.created_at,
        "text_state": item.text_state,
        "text_chars": item.text_chars if hasattr(item, "text_chars") else len(item.text),
    }


@router.get("", response=FilePage)
@require_section("documents")
def list_files(request, q: str = "", kind: str = "", archived: bool = False,
               due: bool = False, bare: bool = False, offset: int = 0):  # fmt: skip
    rows, total = service.search(q, kind, archived=archived, due=due, bare=bare,
                                 offset=max(offset, 0))  # fmt: skip
    return {"total": total, "items": [file_out(row) for row in rows]}


@router.get("/due", response=DueOut)
@require_section("documents")
@require_action("library.edit")
def due(request):
    """Скольким документам нужна замена: число в меню у того, кто ведёт базу файлов."""
    return {"count": service.due_count(), "asked": service.wanted_count(),
            "bare": service.bare_count()}  # fmt: skip


@router.get("/wanted", response=list[WantedOut])
@require_section("documents")
@require_action("library.edit")
def wanted(request):
    """Документы о качестве, которых ждут клиенты: их просят менеджеры из заказов (D-310)."""
    return [
        {
            "product": {"id": row["product"].pk, "name": row["product"].name},
            "code": row["product"].code,
            "asks": [
                {"order_id": ask.order_id, "asked_by": person_name(ask.asked_by),
                 "asked_at": ask.asked_at}
                for ask in row["asks"]
            ],
        }
        for row in service.wanted()
    ]  # fmt: skip


@router.post("/wanted/{product_id}/refuse", response=DueOut)
@require_section("documents")
@require_action("library.edit")
def refuse(request, product_id: int, body: RefuseIn):
    service.refuse(product_id, body.note, actor=request.user, request=request)
    return due(request)


@router.post("/wanted/{product_id}/file", response=FileOut)
@require_section("documents")
@require_action("library.edit")
def give(request, product_id: int, file: File[UploadedFile]):
    """Документ в ответ на просьбу. Предел размера — тот же, что у загрузки."""
    data = file.read(channels.MAX_UPLOAD + 1)
    item = service.give(product_id, name=file.name or "", data=data, actor=request.user,
                        request=request)  # fmt: skip
    return file_out(item)


@router.post("", response=FileOut)
@require_section("documents")
@require_action("library.edit")
def upload(request, file: File[UploadedFile], title: Form[str] = "", kind: Form[str] = "other"):
    """Новый файл базы. Сервер читает не больше предела: большой файл получает отказ."""
    data = file.read(channels.MAX_UPLOAD + 1)
    item = service.upload(name=file.name or "", data=data, title=title, kind=kind,
                          actor=request.user, request=request)  # fmt: skip
    return file_out(service.get_file(item.pk))


@router.post("/{file_id}", response=FileOut)
@require_section("documents")
@require_action("library.edit")
def update(request, file_id: int, body: FileIn):
    changes = body.model_dump(exclude_unset=True)
    return file_out(service.update(file_id, changes, actor=request.user, request=request))


@router.post("/{file_id}/replace", response=FileOut)
@require_section("documents")
@require_action("library.edit")
def replace(request, file_id: int, file: File[UploadedFile]):
    """Новый документ вместо прежнего. Предел размера — тот же, что у загрузки."""
    data = file.read(channels.MAX_UPLOAD + 1)
    item = service.replace(file_id, name=file.name or "", data=data, actor=request.user,
                           request=request)  # fmt: skip
    return file_out(item)


@router.post("/{file_id}/archive", response=FileOut)
@require_section("documents")
@require_action("library.edit")
def archive(request, file_id: int, body: ArchiveIn):
    item = service.set_archived(file_id, body.archived, actor=request.user, request=request)
    return file_out(item)


@router.get("/{file_id}/file")
@require_section("documents")
def download(request, file_id: int, view: bool = False):
    item = service.get_file(file_id)
    return files.answer(service.file_path(item), item.name, item.mime, view=view)
