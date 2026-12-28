"""Маршруты раздела «Клиенты»: список, карточка и загрузка из файла."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from django.utils import timezone
from ninja import File, Query, Router, Schema
from ninja.files import UploadedFile

from apps.accounts.permissions import has_action, require_action, require_section, sections_of
from apps.accounts.service import person_name, person_names, sellers
from apps.audit.service import record
from apps.channels import service as channels
from apps.deals import service as deals
from apps.ledger import service as ledger
from apps.onec import service as onec
from apps.pricelists import service as pricelists
from config import files
from config.clock import Day
from config.errors import ApiProblem

from . import dedup, importer, service

router = Router(tags=["clients"])


class ContactOut(Schema):
    id: int
    name: str
    phone: str
    kind: str
    is_primary: bool


class RhythmDays(Schema):
    days: int
    threshold: int
    status: str
    agreed: dict | None = None  # с клиентом договорились: deals.service.agreed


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
    # Поле «Менеджер» пустое: менеджер последнего заказа или сделки. Видит тот, кто видит все
    # сделки отдела; менеджер видит себя (T62).
    owner_name: str = ""
    # Дата из файла или последняя переписка: что позже (T62).
    last_contact_on: date | None
    next_contact_on: date | None
    next_step: str
    task_status: str
    created_at: datetime
    mailing_consent: bool
    mailing_consent_at: datetime | None
    contacts: list[ContactOut]
    # Лид: открытая сделка в воронке «Новый клиент» (S70). Метка в списке и в карточке.
    lead: bool = False
    # Дни без заказа и порог: только в списке «Под риском» (T62).
    rhythm: RhythmDays | None = None
    # Клиент этого человека: он может передать его другому (T63). Только в карточке, не в списке.
    mine: bool = False


class ClientPage(Schema):
    total: int
    cities: list[str]
    # Чьих клиентов можно выбрать (T62, круг 77): номер и имя. Пусто — выбора нет.
    managers: list[dict]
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


def _facts(user, rows) -> dict:
    """Что CRM знает о клиентах страницы: лиды, последняя переписка, менеджер. По 1 запросу на
    список, а не на клиента."""
    ids = [client.id for client in rows]
    managers = service.crm_managers(rows)
    empty = {client.id for client in rows if not client.manager_name}
    owners = {client: owner for client, owner in managers.items() if client in empty}
    if not has_action(user, "deals.all"):
        owners = {client: owner for client, owner in owners.items() if owner == user.pk}
    names = person_names(set(owners.values()))
    return {
        "leads": deals.lead_ids(ids),
        "talks": channels.last_contacts(ids),
        "owners": {client: names.get(owner, "") for client, owner in owners.items()},
    }


def _client(user, client, facts: dict | None = None, rhythm: dict | None = None) -> dict:
    """facts — данные всей страницы списка (_facts). Без них карточка узнаёт сама."""
    skip = ("contacts", "lead", "rhythm", "owner_name", "last_contact_on", "mine")
    mine = facts is None and service.led_by(client, user)
    facts = facts or _facts(user, [client])
    talk = facts["talks"].get(client.id)
    days = [day for day in (client.last_contact_on, talk and timezone.localdate(talk)) if day]
    return {
        **{name: getattr(client, name) for name in ClientOut.model_fields if name not in skip},
        "contacts": list(client.contacts.all()),
        "lead": client.id in facts["leads"],
        "rhythm": rhythm,
        "owner_name": facts["owners"].get(client.id, ""),
        "mine": mine,
        "last_contact_on": max(days, default=None),
    }


def _managers(user) -> list[dict]:
    """Чьих клиентов можно выбрать в списке: менеджеру — своих, отделу — любого продавца."""
    if not has_action(user, "deals.work"):
        return []
    if not has_action(user, "deals.all"):
        return [{"id": user.pk, "name": person_name(user)}]
    return [{"id": row["id"], "name": row["name"]} for row in sellers()]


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
    kind: Literal["", "clients", "leads", "risk"] = "",
    owner: str = Query("", max_length=12),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    """Клиенты по названию, контакту, городу, БИН или телефону.

    kind: «Клиенты» или «Лиды» (S70), «Под риском» — ритм заказов нарушен (T62). Ритм — данные
    сделок: список видит тот, кто ведёт сделки. owner: номер сотрудника или «none» — без менеджера.
    Менеджер выбирает только своих клиентов: чьи остальные, список ему не говорит.
    """
    managers = _managers(request.user)
    known = {str(row["id"]) for row in managers}
    if owner and owner not in known and not (owner == "none" and len(known) > 1):
        raise ApiProblem(403, "forbidden")
    if kind == "risk" and not has_action(request.user, "deals.work"):
        raise ApiProblem(403, "forbidden")
    risk = deals.risk_rhythms(request.user) if kind == "risk" else None
    split = kind in ("clients", "leads")
    only = set(risk) if risk is not None else None
    if owner:
        mine = set(service.managed_ids(None if owner == "none" else int(owner)))
        only = mine if only is None else only & mine
    items, total = service.search_clients(
        q,
        city=city,
        status=status,
        leads=deals.lead_client_ids() if split else None,
        only_leads=kind == "leads" if split else None,
        only_ids=only,
        last_ids=[key for key, row in (risk or {}).items() if row["agreed"]],
        order=("-rhythm__ratio",) if risk is not None else (),
        limit=limit,
        offset=offset,
    )
    facts = _facts(request.user, items)
    return {
        "total": total,
        "cities": service.cities(),
        "managers": managers,
        "items": [_client(request.user, item, facts, (risk or {}).get(item.id)) for item in items],
    }


class PickOut(Schema):
    id: int
    name: str
    city: str


@router.get("/pick", response=list[PickOut])
@require_section("clients", "orders", "claims")
def pick_client(request, q: str = ""):
    """Подбор 1 клиента в окне: новый заказ, новая претензия, карточка покупателю 1С.

    Видит тот, у кого есть раздел «Клиенты», и тот, кто заводит заказ или претензию (D-329).
    Директор связывает покупателей 1С с карточками, но заказов не ведёт."""
    user = request.user
    makes = has_action(user, "orders.work") or has_action(user, "claims.create")
    if not makes and "clients" not in sections_of(user):
        raise ApiProblem(403, "forbidden")
    return service.pick(q)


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
    cards = [row for pair in items for row in (pair.low, pair.high)]
    facts, managers = _facts(request.user, cards), service.card_managers(cards)
    return {
        "total": total,
        "items": [
            {
                "id": pair.id,
                "score": pair.score,
                "reasons": pair.reasons,
                "low": _client(request.user, pair.low, facts),
                "high": _client(request.user, pair.high, facts),
                "needs_head": dedup.needs_head(pair, managers),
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


@router.post("/pairs/{pair_id}/reopen")
@require_section("clients")
@require_action("clients.pairs")
def reopen_pair(request, pair_id: int):
    """«Вернуть» после «Разные клиенты»: свой шаг, в течение часа."""
    head = has_action(request.user, "clients.merge")
    dedup.reopen(pair_id, head=head, actor=request.user, request=request)
    return {"ok": True}


class UnfilledPage(Schema):
    """Карточки без города или деятельности и слова для подсказки в полях (T62, круг 115)."""

    total: int
    cities: list[str]
    activities: list[str]
    items: list[ClientOut]


@router.get("/unfilled", response=UnfilledPage)
@require_section("clients")
@require_action("clients.edit")
def list_unfilled(request, limit: int = Query(20, ge=1, le=50), offset: int = Query(0, ge=0)):
    """Менеджер заполняет своих клиентов, руководитель — всех."""
    owner = None if has_action(request.user, "deals.all") else request.user.pk
    rows, total = service.unfilled(owner, limit=limit, offset=offset)
    facts = _facts(request.user, rows)
    return {
        "total": total,
        "cities": service.cities(),
        "activities": pricelists.industry_names(),
        "items": [_client(request.user, row, facts) for row in rows],
    }


class BuyerCardOut(Schema):
    """Похожая карточка: почему похожа и сама карточка."""

    reason: str
    client: ClientOut


class BuyerOut(Schema):
    """Покупатель 1С без карточки CRM (T72): продажи за год."""

    id: int
    name: str
    bin: str
    sum: Decimal
    sales: int
    last_on: date
    cards: list[BuyerCardOut]


class BuyerPage(Schema):
    total: int
    items: list[BuyerOut]


class BuyerIn(Schema):
    """client_id — карточка покупателя. Пусто — карточка не нужна."""

    client_id: int | None = None


@router.get("/buyers", response=BuyerPage)
@require_section("clients")
@require_action("clients.merge")
def list_buyers(request, limit: int = Query(20, ge=1, le=50), offset: int = Query(0, ge=0)):
    """Покупатели 1С без карточки (T72): крупные сверху, рядом похожие карточки."""
    rows, total = ledger.loose_buyers(limit=limit, offset=offset)
    like = dedup.cards_like({row.name for row in rows})
    facts = _facts(request.user, [card for found in like.values() for card, _ in found])
    return {
        "total": total,
        "items": [
            {
                "id": row.pk,
                "name": row.name,
                "bin": row.bin,
                "sum": row.year_sum,
                "sales": row.year_sales,
                "last_on": row.last_on,
                "cards": [
                    {"reason": why, "client": _client(request.user, card, facts)}
                    for card, why in like.get(row.name, [])
                ],
            }
            for row in rows
        ],
    }


@router.post("/buyers/{buyer_id}")
@require_section("clients")
@require_action("clients.merge")
def decide_buyer(request, buyer_id: int, body: BuyerIn):
    """Ответ: карточка этого покупателя или «карточка не нужна»."""
    if body.client_id is not None:
        service.get_client(body.client_id)
    buyer = ledger.decide_buyer(buyer_id, client_id=body.client_id, actor=request.user)
    if buyer.client_id is None:
        record("clients.buyer_skipped", actor=request.user, request=request, obj=buyer)
    else:
        deals.refresh_rhythm(buyer.client_id)  # у клиента появилась история покупок
        record("clients.buyer_linked", actor=request.user, request=request, obj=buyer.client,
               data={"buyer": buyer.name, "fields": ["bin"] * buyer.filled_bin})  # fmt: skip
    return {"ok": True}


@router.post("/buyers/{buyer_id}/reopen")
@require_section("clients")
@require_action("clients.merge")
def reopen_buyer(request, buyer_id: int):
    """«Вернуть»: свой ответ, в течение часа."""
    buyer = ledger.reopen_buyer(buyer_id, actor=request.user)
    if buyer.client_id is not None:
        deals.refresh_rhythm(buyer.client_id)
    record("clients.buyer_reopened", actor=request.user, request=request, obj=buyer)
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
    # Телефоны, которые видела форма: сервер меняет только разницу с ними (D-351).
    contacts_was: list[ContactIn] | None = None


class MergeOut(Schema):
    id: int
    name: str
    city: str
    created_at: datetime
    auto: bool
    by: str
    reasons: list[str]
    undone: bool
    # Слияние, которое надо отменить раньше этого: пусто — можно отменять сразу.
    first: str
    # Карточка, которую вернула отмена: имя в списке открывает её.
    back: int | None


@router.post("", response=ClientOut)
@require_section("clients")
@require_action("clients.edit")
def create_client(request, body: ClientIn):
    """Новая карточка клиента. Название обязательно."""
    data = body.dict(exclude_unset=True)
    if not has_action(request.user, "clients.manager"):
        # Новую карточку ведёт тот, кто её завёл. Другого менеджера ставит РОП (T63, D-373).
        data["manager_name"] = person_name(request.user)
    made = service.create_client(data, actor=request.user, request=request)
    ledger.follow_bin(made.pk, made.bin)
    return _client(request.user, made)


@router.post("/merges/{record_id}/undo", response=ClientOut)
@require_section("clients")
@require_action("clients.merge")
def undo_merge(request, record_id: int):
    """Отмена слияния. Ответ — карточка, которая вернулась."""
    return _client(request.user, dedup.undo(record_id, actor=request.user, request=request))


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
            "by": person_name(entry.merged_by),
            "reasons": entry.reasons,
            "undone": entry.undone_at is not None,
            "first": entry.first.snapshot.get("name", "") if entry.first else "",
            "back": entry.back,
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
    return _client(request.user, service.get_client(client_id))


@router.post("/{client_id}", response=ClientOut)
@require_section("clients")
@require_action("clients.edit")
def update_client(request, client_id: int, body: ClientIn):
    """Правка карточки клиента."""
    data = body.dict(exclude_unset=True)
    client = service.update_client(client_id, data, actor=request.user, request=request)
    if "bin" in data:
        ledger.follow_bin(client.pk, client.bin)
    return _client(request.user, client)


@router.get("/{client_id}", response=ClientOut)
@require_section("clients")
def read_client(request, client_id: int):
    """Карточка клиента. Клиента видит каждая роль с разделом «Клиенты».

    Карточку слили — ответ отдаёт общую: ссылка и открытый список помнят прежний номер."""
    return _client(request.user, service.get_client(service.joined_to(client_id)))


class ActIn(Schema):
    """Период акта сверки (A-031)."""

    start: Day
    end: Day
    buyer_id: int | None = None  # ТОО или ИП, когда у клиента 2 покупателя 1С (D-331)


class ActOut(Schema):
    id: int
    buyer: str = ""  # на кого акт, когда у клиента 2 покупателя 1С
    start: date
    end: date
    status: str
    number: str
    error: str
    created_at: datetime
    done_at: datetime | None
    # Ответ 1С пришёл, а тот, кто просил акт, его ещё не видел (T62).
    fresh: bool = False


def _act(act, user, names: dict[str, str] | None = None) -> dict:
    return {"id": act.pk, "buyer": (names or {}).get(act.client_ref, ""),
            "start": act.start, "end": act.end, "status": act.status,
            "number": act.onec_number, "error": act.error, "created_at": act.created_at,
            "done_at": act.done_at,
            "fresh": bool(act.done_at) and act.seen_at is None and act.created_by_id == user.pk
            }  # fmt: skip


class ActBuyer(Schema):
    id: int
    name: str
    bin: str


class ActsOut(Schema):
    in_onec: bool  # покупатель 1С у карточки есть: без него 1С акт не сделает
    items: list[ActOut]
    buyers: list[ActBuyer] = []  # пусто — покупатель 1, выбирать не из кого


class ActsSeen(Schema):
    seen: bool


@router.get("/{client_id}/act-state", response=ActsOut)
@require_section("clients")
@require_action("clients.act")
def list_acts(request, client_id: int):
    """Последние акты сверки клиента (A-031) и связь карточки с покупателем 1С."""
    client = service.get_client(client_id)
    buyers = _act_buyers(client_id)
    names = {buyer.onec_ref: buyer.name for buyer in buyers}
    return {
        "in_onec": bool(ledger.buyer_ref(client)),
        "items": [_act(act, request.user, names) for act in onec.acts_of(client_id)],
        "buyers": [{"id": row.pk, "name": row.name, "bin": row.bin} for row in buyers],
    }


def _act_buyers(client_id: int) -> list:
    found = ledger.buyers_of(client_id)
    return found if len(found) > 1 else []


@router.post("/{client_id}/acts", response=ActOut)
@require_section("clients")
@require_action("clients.act")
def request_act(request, client_id: int, body: ActIn):
    """Акт сверки за период: коннектор 1С печатает форму 1С и кладёт PDF в карточку."""
    client = service.get_client(client_id)
    ref, names = ledger.buyer_ref(client), {}
    if buyers := _act_buyers(client_id):
        # Акт сверяет 1 юрлицо: на какое, говорит человек (D-331).
        buyer = next((row for row in buyers if row.pk == body.buyer_id), None)
        if buyer is None:
            raise ApiProblem(422, "choose_buyer")
        ref, names = buyer.onec_ref, {row.onec_ref: row.name for row in buyers}
    act = onec.request_act(client_id, ref, body.start, body.end, user=request.user,
                           request=request)  # fmt: skip
    return _act(act, request.user, names)


@router.post("/{client_id}/acts/seen", response=ActsSeen)
@require_section("clients")
@require_action("clients.act")
def see_acts(request, client_id: int):
    """Карточка открыта: ответы 1С по актам этого человека уходят с его экрана дня."""
    onec.see_acts(request.user, service.get_client(client_id).pk)
    return {"seen": True}


@router.get("/{client_id}/acts/{act_id}/file")
@require_section("clients")
@require_action("clients.act")
def act_file(request, client_id: int, act_id: int, view: bool = False):
    service.get_client(client_id)
    relative, name = onec.act_file(client_id, act_id)
    return files.answer(files.path_of(relative), name, "application/pdf", view=view)
