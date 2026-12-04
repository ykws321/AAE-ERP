"""Маршруты раздела «Клиенты»: список, карточка и загрузка из файла."""

from datetime import date, datetime
from typing import Literal

from django.http import FileResponse
from ninja import File, Query, Router, Schema
from ninja.files import UploadedFile

from apps.accounts.permissions import has_action, require_action, require_section
from apps.deals import service as deals
from apps.ledger import service as ledger
from apps.onec import service as onec
from config import files

from . import dedup, importer, service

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
    mailing_consent: bool
    mailing_consent_at: datetime | None
    contacts: list[ContactOut]
    # Лид: открытая сделка в воронке «Новый клиент» (S70). Список ставит метку, карточка — нет.
    lead: bool = False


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


def _client(client, leads: set[int] = frozenset()) -> dict:
    skip = ("contacts", "lead")
    return {
        **{name: getattr(client, name) for name in ClientOut.model_fields if name not in skip},
        "contacts": list(client.contacts.all()),
        "lead": client.id in leads,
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
    kind: Literal["", "clients", "leads"] = "",
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    """Клиенты по названию, контакту, городу, БИН или телефону. kind: «Клиенты» или «Лиды» (S70)."""
    items, total = service.search_clients(
        q,
        city=city,
        status=status,
        leads=deals.lead_client_ids() if kind else None,
        only_leads={"": None, "clients": False, "leads": True}[kind],
        limit=limit,
        offset=offset,
    )
    leads = deals.lead_ids(item.id for item in items)
    return {
        "total": total,
        "cities": service.cities(),
        "items": [_client(item, leads) for item in items],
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


class PairOut(Schema):
    id: int
    score: float
    reasons: list[str]
    low: ClientOut
    high: ClientOut
    needs_head: bool


class PairPage(Schema):
    total: int
    items: list[PairOut]


class VerdictIn(Schema):
    verdict: str
    keep: int | None = None


@router.get("/pairs", response=PairPage)
@require_section("clients")
@require_action("clients.pairs")
def list_pairs(request, limit: int = Query(20, ge=1, le=50), offset: int = Query(0, ge=0)):
    """Вопросы о похожих клиентах: сначала самые похожие."""
    items, total = dedup.list_pairs(limit=limit, offset=offset)
    return {
        "total": total,
        "items": [
            {
                "id": pair.id,
                "score": pair.score,
                "reasons": pair.reasons,
                "low": _client(pair.low),
                "high": _client(pair.high),
                "needs_head": dedup.needs_head(pair),
            }
            for pair in items
        ],
    }


@router.post("/pairs/scan")
@require_section("clients")
@require_action("clients.merge")
def scan_pairs(request):
    """Ищет похожих клиентов заново."""
    return dedup.scan(actor=request.user, request=request)


@router.post("/pairs/{pair_id}")
@require_section("clients")
@require_action("clients.pairs")
def decide_pair(request, pair_id: int, body: VerdictIn):
    """Ответ на вопрос: «same» с id карточки, которая остаётся, или «different»."""
    dedup.decide(
        pair_id,
        verdict=body.verdict,
        keep=body.keep,
        head=has_action(request.user, "clients.merge"),
        actor=request.user,
        request=request,
    )
    return {"ok": True}


class ContactIn(Schema):
    phone: str
    name: str = ""


class ClientIn(Schema):
    """Поля карточки. Правка шлёт только те поля, которые человек меняет."""

    name: str | None = None
    city: str | None = None
    activity: str | None = None
    status: str | None = None
    contact_person: str | None = None
    bin: str | None = None
    address: str | None = None
    email: str | None = None
    site: str | None = None
    note: str | None = None
    manager_name: str | None = None
    next_contact_on: str | None = None
    next_step: str | None = None
    contacts: list[ContactIn] | None = None


class MergeOut(Schema):
    id: int
    name: str
    city: str
    created_at: datetime
    auto: bool
    by: str
    reasons: list[str]
    undone: bool


@router.post("", response=ClientOut)
@require_section("clients")
@require_action("clients.edit")
def create_client(request, body: ClientIn):
    """Новая карточка клиента. Название обязательно."""
    data = body.dict(exclude_unset=True)
    return _client(service.create_client(data, actor=request.user, request=request))


@router.post("/merges/{record_id}/undo", response=ClientOut)
@require_section("clients")
@require_action("clients.merge")
def undo_merge(request, record_id: int):
    """Отмена слияния. Ответ — карточка, которая вернулась."""
    return _client(dedup.undo(record_id, actor=request.user, request=request))


@router.get("/{client_id}/merges", response=list[MergeOut])
@require_section("clients")
def list_merges(request, client_id: int):
    """Карточки, которые слиты в эту карточку."""
    service.get_client(client_id)
    return [
        {
            "id": entry.id,
            "name": entry.snapshot.get("name", ""),
            "city": entry.snapshot.get("city", ""),
            "created_at": entry.created_at,
            "auto": entry.auto,
            "by": entry.merged_by.email if entry.merged_by else "",
            "reasons": entry.reasons,
            "undone": entry.undone_at is not None,
        }
        for entry in dedup.list_merges(client_id)
    ]


class ConsentIn(Schema):
    consent: bool


@router.post("/{client_id}/consent", response=ClientOut)
@require_section("clients")
@require_action("clients.edit")
def set_consent(request, client_id: int, body: ConsentIn):
    """Согласие клиента на рассылку: сотрудник записывает его или снимает."""
    service.set_consent(client_id, body.consent, actor=request.user, request=request)
    return _client(service.get_client(client_id))


@router.post("/{client_id}", response=ClientOut)
@require_section("clients")
@require_action("clients.edit")
def update_client(request, client_id: int, body: ClientIn):
    """Правка карточки клиента."""
    data = body.dict(exclude_unset=True)
    return _client(service.update_client(client_id, data, actor=request.user, request=request))


@router.get("/{client_id}", response=ClientOut)
@require_section("clients")
def read_client(request, client_id: int):
    """Карточка клиента. Клиента видит каждая роль с разделом «Клиенты»."""
    return _client(service.get_client(client_id))


class ActIn(Schema):
    """Период акта сверки (A-031)."""

    start: date
    end: date


class ActOut(Schema):
    id: int
    start: date
    end: date
    status: str
    number: str
    error: str
    created_at: datetime
    done_at: datetime | None


def _act(act) -> dict:
    return {"id": act.pk, "start": act.start, "end": act.end, "status": act.status,
            "number": act.onec_number, "error": act.error, "created_at": act.created_at,
            "done_at": act.done_at}  # fmt: skip


@router.get("/{client_id}/acts", response=list[ActOut])
@require_section("clients")
@require_action("clients.act")
def list_acts(request, client_id: int):
    """Последние акты сверки клиента (A-031)."""
    service.get_client(client_id)
    return [_act(act) for act in onec.acts_of(client_id)]


@router.post("/{client_id}/acts", response=ActOut)
@require_section("clients")
@require_action("clients.act")
def request_act(request, client_id: int, body: ActIn):
    """Акт сверки за период: коннектор 1С печатает форму 1С и кладёт PDF в карточку."""
    client = service.get_client(client_id)
    ref = client.onec_ref or ledger.client_onec_ref(client_id)
    act = onec.request_act(client_id, ref, body.start, body.end, user=request.user,
                           request=request)  # fmt: skip
    return _act(act)


@router.get("/{client_id}/acts/{act_id}/file")
@require_section("clients")
@require_action("clients.act")
def act_file(request, client_id: int, act_id: int):
    service.get_client(client_id)
    relative, name = onec.act_file(client_id, act_id)
    path = files.path_of(relative)
    return FileResponse(path.open("rb"), as_attachment=True, filename=name,
                        content_type="application/pdf")  # fmt: skip
