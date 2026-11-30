"""Маршруты раздела «Клиенты»: список, карточка и загрузка из файла."""

from datetime import date, datetime

from ninja import File, Query, Router, Schema
from ninja.files import UploadedFile

from apps.accounts.permissions import require_action, require_section

from . import importer, service

router = Router(tags=["clients"])


class ContactOut(Schema):
    id: int
    name: str
    phone: str
    kind: str
    is_primary: bool


class ClientOut(Schema):
    id: int
    name: str
    city: str
    activity: str
    status: str
    status_text: str
    contact_person: str
    bin: str
    address: str
    email: str
    site: str
    note: str
    manager_name: str
    last_contact_on: date | None
    next_contact_on: date | None
    next_step: str
    task_status: str
    created_at: datetime
    contacts: list[ContactOut]


class ClientPage(Schema):
    total: int
    cities: list[str]
    items: list[ClientOut]


class ColumnOut(Schema):
    index: int
    title: str
    samples: list[str]


class RowOut(Schema):
    position: int
    sheet: str
    number: int
    action: str
    matched_by: str
    problems: list[str]
    parsed: dict


class ImportOut(Schema):
    id: int
    file_name: str
    status: str
    sheets: list[dict]
    options: dict
    fields: list[str]
    columns: list[ColumnOut]
    mapping: dict
    stats: dict
    rows: list[RowOut]


class MappingIn(Schema):
    mapping: dict[str, int | None]
    city_from_sheet: bool | None = None


def _client(client) -> dict:
    return {
        **{name: getattr(client, name) for name in ClientOut.model_fields if name != "contacts"},
        "contacts": list(client.contacts.all()),
    }


def _import(batch, *, only_problems=False, offset=0) -> dict:
    head = service.import_rows(batch, limit=30)
    columns = []
    for index, title in enumerate(batch.columns):
        samples = [row.raw[index] for row in head if index < len(row.raw) and row.raw[index]]
        columns.append({"index": index, "title": title, "samples": [s[:80] for s in samples[:3]]})
    return {
        "id": batch.id,
        "file_name": batch.file_name,
        "status": batch.status,
        "sheets": batch.sheets,
        "options": batch.options,
        "fields": list(importer.FIELDS),
        "columns": columns,
        "mapping": batch.mapping,
        "stats": batch.stats,
        "rows": service.import_rows(batch, only_problems=only_problems, offset=offset),
    }


@router.get("", response=ClientPage)
@require_section("clients")
def list_clients(
    request,
    q: str = "",
    city: str = "",
    status: str | None = None,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    """Клиенты по названию, контакту, городу, БИН или телефону."""
    items, total = service.search_clients(q, city=city, status=status, limit=limit, offset=offset)
    return {
        "total": total,
        "cities": service.cities(),
        "items": [_client(item) for item in items],
    }


@router.post("/imports", response=ImportOut)
@require_section("clients")
@require_action("clients.import")
def start_import(request, file: File[UploadedFile]):
    """Шаг 1 загрузки: файл .xlsx или .csv. Ответ: найденные колонки и проверка строк."""
    batch = service.start_import(
        data=file.read(), file_name=file.name or "", user=request.user, request=request
    )
    return _import(batch)


@router.get("/imports/{batch_id}", response=ImportOut)
@require_section("clients")
@require_action("clients.import")
def read_import(request, batch_id: int, only_problems: bool = False, offset: int = Query(0, ge=0)):
    return _import(
        service.get_import(batch_id, request.user), only_problems=only_problems, offset=offset
    )


@router.post("/imports/{batch_id}/mapping", response=ImportOut)
@require_section("clients")
@require_action("clients.import")
def set_mapping(request, batch_id: int, body: MappingIn):
    """Шаг 2 загрузки: новые колонки полей. Ответ: проверка строк заново."""
    batch = service.set_mapping(
        service.get_import(batch_id, request.user), body.mapping, body.city_from_sheet
    )
    return _import(batch)


@router.post("/imports/{batch_id}/commit", response=ImportOut)
@require_section("clients")
@require_action("clients.import")
def commit_import(request, batch_id: int):
    """Шаг 3 загрузки: создаёт и дополняет клиентов."""
    batch = service.commit_import(
        service.get_import(batch_id, request.user), user=request.user, request=request
    )
    return _import(batch)


@router.get("/{client_id}", response=ClientOut)
@require_section("clients")
def read_client(request, client_id: int):
    """Карточка клиента. Клиента видит каждая роль с разделом «Клиенты»."""
    return _client(service.get_client(client_id))
