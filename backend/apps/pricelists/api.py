"""Маршруты раздела «Прайс» (S34, D-069)."""

from datetime import date, datetime
from decimal import Decimal

from django.http import HttpResponse
from django.utils.http import content_disposition_header
from ninja import Query, Router, Schema

from apps.accounts.permissions import has_action, require_action, require_section
from config import files

from . import render, service

router = Router(tags=["prices"])


class IndustryOut(Schema):
    id: int
    name: str
    keywords: str
    groups: list[str]
    products: list[int]
    excluded: list[int]
    related: list[int]
    count: int
    # Рубрики и товары индустрии, которых в прайсе больше нет (D-234).
    gone_groups: list[str]
    gone_products: list[int]
    updated_at: datetime


class GroupOut(Schema):
    name: str
    count: int


class PriceTypeOut(Schema):
    id: int
    name: str
    currency: str


class SetupOut(Schema):
    industries: list[IndustryOut]
    groups: list[GroupOut]
    price_types: list[PriceTypeOut]
    foreign_types: list[PriceTypeOut]  # не в тенге: техкарта их не берёт (D-353)
    # Названия товаров из списков «вручную» и «убраны» для окна индустрии.
    names: dict[int, str]
    synced_at: datetime | None
    can_edit: bool
    can_send: bool
    can_discount: bool
    can_history: bool


class SpecIn(Schema):
    industries: list[int] = []
    with_related: bool = True
    groups: list[str] = []
    added: list[int] = []
    removed: list[int] = []
    price_types: list[int] = []
    columns: list[str] = []
    hide_empty: bool = True
    sort: str = "group"
    note: str = ""
    discount: str = "0"


class RowOut(Schema):
    id: int
    code: str
    name: str
    article: str
    unit: str
    pack: str
    group: str
    prices: list[Decimal | None]
    period: date | None
    why: str
    industries: list[str]


class PreviewOut(Schema):
    items: list[RowOut]
    total: int
    hidden: int
    price_date: date | None
    price_types: list[PriceTypeOut]
    industries: list[str]
    discount: str


class FileIn(Schema):
    spec: SpecIn
    title: str
    format: str = "pdf"
    list_id: int | None = None


class SendIn(FileIn):
    client_id: int | None = None
    dialog_id: int | None = None
    contact_id: int | None = None
    channel_id: int | None = None
    caption: str = ""


class ListIn(Schema):
    title: str
    spec: SpecIn


class ListOut(Schema):
    id: int
    title: str
    spec: dict
    # Товары, добавленные вручную, которых в прайсе больше нет (D-234).
    gone_products: list[int]
    created_by: str
    mine: bool
    updated_at: datetime


class IndustryIn(Schema):
    name: str
    keywords: str = ""
    groups: list[str] = []
    products: list[int] = []
    excluded: list[int] = []
    related: list[int] = []


class ProductOut(Schema):
    id: int
    code: str
    name: str
    group: str
    measure: str


class PriceKindOut(Schema):
    id: int
    name: str


class ClientOut(Schema):
    id: int
    name: str
    city: str
    activity: str
    industries: list[int]
    # Тип цен из условий клиента: по нему CRM считает его заказ.
    price_type: PriceKindOut | None = None


class DialogTypeOut(Schema):
    price_type: PriceKindOut | None


class SendingOut(Schema):
    id: int
    title: str
    list_id: int | None
    rows: int
    price_date: date | None
    format: str
    client_id: int | None
    client_name: str
    dialog_id: int | None
    state: str
    sent_by: str
    sent_at: datetime
    size: int
    discount: str


class HistoryOut(Schema):
    total: int
    items: list[SendingOut]


class HintOut(Schema):
    group: str
    count: int
    industries: list[int]
    why: str


class HintsOut(Schema):
    running: bool
    started_at: datetime | None
    finished_at: datetime | None
    error: str
    made: int
    items: list[HintOut]


class HintIn(Schema):
    group: str
    accept: bool
    industries: list[int] | None = None


class HintBackIn(Schema):
    group: str


class HistoryFilter(Schema):
    client_id: int | None = None
    mine: bool = False
    limit: int = 50
    offset: int = 0


def _list_out(row, user) -> dict:
    author = row.created_by
    return {
        "id": row.pk,
        "title": row.title,
        "spec": row.spec,
        "gone_products": service.gone_products(row),
        "created_by": (author.get_full_name() or author.email) if author else "",
        "mine": row.created_by_id == user.pk,
        "updated_at": row.updated_at,
    }


@router.get("/setup", response=SetupOut)
@require_section("prices")
def setup(request):
    """Индустрии, рубрики 1С, типы цен и права для экрана сборки."""
    return service.setup(request.user)


@router.post("/preview", response=PreviewOut)
@require_section("prices")
def preview(request, body: SpecIn, list_id: int | None = None):
    """Строки прайса по составу. Ничего не сохраняет."""
    base = service.get_list(list_id).spec if list_id else None
    spec = service.clean_spec(body.dict(), user=request.user, base=base)
    return service.build(spec)


@router.post("/file")
@require_section("prices")
def make_file(request, body: FileIn):
    """Файл прайса для скачивания: PDF или Excel."""
    data, name = service.download(
        request.user,
        raw_spec=body.spec.dict(),
        title=body.title,
        fmt=body.format,
        list_id=body.list_id,
        request=request,
    )
    response = HttpResponse(data, content_type=render.MIME[body.format])
    response["Content-Disposition"] = content_disposition_header(True, name)
    return response


@router.get("/products", response=list[ProductOut])
@require_section("prices")
def products(request, q: str = ""):
    return service.find_products(q)


@router.get("/clients", response=list[ClientOut])
@require_section("prices")
@require_action("prices.send")
def find_clients(request, q: str = ""):
    return service.find_clients(q)


@router.get("/dialogs/{dialog_id}/type", response=DialogTypeOut)
@require_section("prices")
@require_action("prices.send")
def dialog_type(request, dialog_id: int):
    """Тип цен клиента этого диалога: прайс и цены в чате сверяются с его условиями."""
    return {"price_type": service.dialog_price_type(request.user, dialog_id)}


@router.get("/lists", response=list[ListOut])
@require_section("prices")
def lists(request):
    return [_list_out(row, request.user) for row in service.lists(request.user)]


@router.post("/lists", response=ListOut)
@require_section("prices")
def create_list(request, body: ListIn):
    row = service.save_list(
        request.user, title=body.title, raw_spec=body.spec.dict(), request=request
    )
    return _list_out(row, request.user)


@router.post("/lists/{list_id}", response=ListOut)
@require_section("prices")
def change_list(request, list_id: int, body: ListIn):
    row = service.save_list(
        request.user, title=body.title, raw_spec=body.spec.dict(), list_id=list_id,
        request=request,
    )  # fmt: skip
    return _list_out(row, request.user)


@router.post("/lists/{list_id}/archive", response=ListOut)
@require_section("prices")
def archive_list(request, list_id: int):
    return _list_out(service.archive_list(request.user, list_id, request=request), request.user)


@router.post("/industries", response=SetupOut)
@require_section("prices")
@require_action("prices.edit")
def create_industry(request, body: IndustryIn):
    service.save_industry(request.user, body.dict(), request=request)
    return service.setup(request.user)


@router.post("/industries/{industry_id}", response=SetupOut)
@require_section("prices")
@require_action("prices.edit")
def change_industry(request, industry_id: int, body: IndustryIn):
    service.save_industry(request.user, body.dict(), industry_id=industry_id, request=request)
    return service.setup(request.user)


@router.post("/industries/{industry_id}/archive", response=SetupOut)
@require_section("prices")
@require_action("prices.edit")
def archive_industry(request, industry_id: int):
    service.archive_industry(request.user, industry_id, request=request)
    return service.setup(request.user)


class CardLineIn(Schema):
    product_id: int
    qty: str
    unit: str = ""


class CardIn(Schema):
    name: str = ""
    industry_id: int | None = None
    sale_price: str = ""
    units_per_day: str = ""
    other_share: str = "0"
    batch: int = 1
    extra_cost: str = "0"
    price_type_id: int | None = None
    lines: list[CardLineIn] = []


class CardLineOut(Schema):
    product_id: int
    name: str
    unit: str
    qty: Decimal  # на весь рецепт
    unit_qty: Decimal  # на 1 изделие
    price: Decimal | None
    cost: Decimal | None
    month_qty: Decimal
    month_sum: Decimal | None
    gone: bool = False
    unit_now: str | None = None


class CardOut(Schema):
    id: int
    name: str
    industry_id: int | None
    industry: str
    sale_price: Decimal
    units_per_day: Decimal
    other_share: Decimal
    batch: int
    extra_cost: Decimal
    price_type_id: int | None
    price_type: str | None
    updated_at: datetime
    lines: list[CardLineOut]
    missing: int
    unit_cost: Decimal
    unit_extra: Decimal
    unit_other: Decimal
    unit_margin: Decimal
    margin_share: Decimal
    month_units: Decimal
    month_revenue: Decimal
    month_profit: Decimal
    month_ours: Decimal
    clients: int
    segment_month: Decimal


class CardsOut(Schema):
    items: list[CardOut]
    can_edit: bool


def _cards(user) -> dict:
    return {"items": service.cards(), "can_edit": has_action(user, "prices.edit")}


@router.get("/cards", response=CardsOut)
@require_section("prices")
def cards(request):
    """Техкарты клиента: экономика изделия и закуп у нас в месяц (S61)."""
    return _cards(request.user)


@router.post("/cards", response=CardsOut)
@require_section("prices")
@require_action("prices.edit")
def create_card(request, body: CardIn):
    service.save_card(request.user, body.dict(), request=request)
    return _cards(request.user)


@router.post("/cards/{card_id}", response=CardsOut)
@require_section("prices")
@require_action("prices.edit")
def change_card(request, card_id: int, body: CardIn):
    service.save_card(request.user, body.dict(), card_id=card_id, request=request)
    return _cards(request.user)


@router.post("/cards/{card_id}/archive", response=CardsOut)
@require_section("prices")
@require_action("prices.edit")
def archive_card(request, card_id: int):
    service.archive_card(request.user, card_id, request=request)
    return _cards(request.user)


@router.get("/hints", response=HintsOut)
@require_section("prices")
@require_action("prices.edit")
def hints(request):
    """Подсказки модели ИИ: каким индустриям подходит рубрика 1С."""
    return service.hints_view()


@router.post("/hints/run", response=HintsOut)
@require_section("prices")
@require_action("prices.edit")
def run_hints(request):
    return service.start_hints(request.user, request=request)


@router.post("/hints/decide", response=HintsOut)
@require_section("prices")
@require_action("prices.edit")
def decide_hint(request, body: HintIn):
    return service.decide_hint(
        request.user, group=body.group, accept=body.accept, industries=body.industries,
        request=request,
    )  # fmt: skip


@router.post("/hints/reopen", response=HintsOut)
@require_section("prices")
@require_action("prices.edit")
def reopen_hint(request, body: HintBackIn):
    """«Вернуть» отклонённую подсказку: свой шаг, в течение часа."""
    return service.reopen_hint(request.user, group=body.group, request=request)


@router.post("/send", response=SendingOut)
@require_section("prices")
@require_action("prices.send")
def send(request, body: SendIn):
    """Прайс клиенту в диалог. Файл идёт через очередь номера, история хранит копию."""
    row = service.send(
        request.user,
        raw_spec=body.spec.dict(),
        title=body.title,
        fmt=body.format,
        client_id=body.client_id,
        dialog_id=body.dialog_id,
        contact_id=body.contact_id,
        channel_id=body.channel_id,
        caption=body.caption,
        list_id=body.list_id,
        request=request,
    )
    return service.sending_view(row)


@router.get("/history", response=HistoryOut)
@require_section("prices")
@require_action("prices.history")
def history(request, filters: Query[HistoryFilter]):
    limit = min(max(filters.limit, 1), 100)
    items, total = service.history(
        request.user,
        client_id=filters.client_id,
        mine=filters.mine,
        limit=limit,
        offset=max(filters.offset, 0),
    )
    return {"total": total, "items": items}


@router.get("/history/{sending_id}/file")
@require_section("prices")
@require_action("prices.history")
def history_file(request, sending_id: int, view: bool = False):
    """Тот файл, который получил клиент."""
    path, name, mime = service.sending_file(sending_id)
    return files.answer(path, name, mime, view=view)
