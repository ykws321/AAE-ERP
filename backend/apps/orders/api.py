"""Маршруты раздела «Заказы» (S09, D-072)."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from ninja import Field, File, Form, Query, Router, Schema
from ninja.files import UploadedFile
from pydantic import StrictBool

from apps.accounts.permissions import require_action, require_section
from apps.channels import service as channels
from apps.clients import service as clients
from config import files
from config.clock import Day

from . import service

router = Router(tags=["orders"])


class PriceTypeOut(Schema):
    id: int
    name: str
    currency: str


class SetupOut(Schema):
    price_types: list[PriceTypeOut]
    foreign_types: list[PriceTypeOut]  # не в тенге: заказ их не берёт (D-353)
    synced_at: datetime | None
    can_work: bool
    can_all: bool
    can_approve: bool
    can_terms: bool
    can_documents: bool
    can_pay: bool
    can_ship: bool
    # «Склад работает в CRM» (S65, D-148) и право его переключать.
    warehouse_active: bool
    can_settings: bool
    onec_post: bool
    can_onec_post: bool
    reserve_days: int


class RowOut(Schema):
    id: int
    client_id: int
    client_name: str
    owner: str
    stage: str
    stage_at: datetime
    docs: str
    deferral_days: int
    total: Decimal | None
    paid_sum: Decimal | None = None
    left_sum: Decimal | None = None
    lines: int | None
    # Строки «товара нет» и отметка склада «собран».
    missing: int
    supply: str  # что с этим товаром: wait, ordered, came; пусто — всё на месте
    packed: bool
    # Коробка собрана на прежний состав (D-307).
    old_box: bool = False
    shipped: bool
    created_at: datetime
    due_on: date | None
    reserved_until: datetime | None
    reserve_released: bool
    returned: bool
    refund_asked: bool = False  # клиент отказался от оплаченного заказа (D-305)
    # Когда и куда везти (T75).
    ship_on: date | None = None
    ship_way: str = ""
    ship_to: str = ""
    # Накладная 1С, по номеру которой нашли этот заказ. В других списках пусто.
    waybill: str = ""
    bill: str = ""  # счёт 1С с набранным номером (T88)
    reasons: list[str]


class CountOut(Schema):
    count: int
    sum: Decimal | None


class CountsOut(Schema):
    attention: int
    mine: int
    all: int
    waiting: int


class ListOut(Schema):
    total: int
    counts: dict[str, CountOut]
    items: list[RowOut]


class ListFilter(Schema):
    stage: str = ""
    q: str = ""
    client_id: int | None = None
    mine: bool = False
    offset: int = Field(0, ge=0)
    limit: int = Field(service.LIST_LIMIT, ge=1, le=500)


class TermsOut(Schema):
    price_type_id: int | None
    price_type: str
    deferral_days: int
    credit_limit: Decimal
    docs: str
    updated_by: str
    updated_at: datetime


class TermsIn(Schema):
    price_type_id: int | None = None
    deferral_days: int = 0
    credit_limit: str = "0"
    docs: str = "on_request"


class FrequentOut(Schema):
    product_id: int
    name: str
    orders: int
    packs: Decimal | None
    quantity: Decimal | None


class RhythmOut(Schema):
    orders: int
    last_order_on: date
    interval_days: int | None
    threshold_days: int
    expected_on: date
    days: int
    ratio: Decimal
    status: str
    signals: list[dict]


class ClientValueOut(Schema):
    # Класс ABC и сумма отгрузок за год; за год не покупал — класса нет.
    grade: str | None
    sum: Decimal
    since: date


class ClientOrdersOut(Schema):
    client_id: int
    client_name: str
    terms: TermsOut | None
    debt: Decimal
    overdue: Decimal
    overdue_orders: int
    # Сальдо расчётов в каждой базе 1С (T71): минус — аванс клиента, None — 1С о нём молчит.
    onec_debt: Decimal | None
    onec_debt_second: Decimal | None
    onec_debt_at: datetime | None
    # Лимит минус долг; условий клиента нет — None (A-035).
    free_limit: Decimal | None
    orders: list[RowOut]
    orders_total: int
    frequent: list[FrequentOut]
    rhythm: RhythmOut | None
    value: ClientValueOut | None
    can_terms: bool
    can_order: bool


class SubstituteOut(Schema):
    product_id: int
    code: str
    name: str
    unit: str
    free: Decimal


class ReceiptOut(Schema):
    """Поступление 1С, которое закрыло задачу закупа."""

    day: date
    number: str


class LineOut(Schema):
    id: int
    position: int
    product_id: int
    code: str
    name: str
    unit: str
    pack_base: Decimal | None
    pack_label: str
    packs: Decimal | None
    quantity: Decimal
    list_price: Decimal | None
    price: Decimal | None
    manual: bool
    amount: Decimal | None
    gone: bool = False
    price_now: Decimal | None = None
    unit_now: str | None = None
    missing: bool
    missing_note: str
    missing_at: datetime | None
    # Задача закупа (S65, D-147): «Заказали у поставщика» и поступление 1С.
    purchase_ordered_at: datetime | None = None
    purchase_ordered_by: str = ""
    purchase_note: str = ""
    purchase_received: ReceiptOut | None = None
    # Остаток 1С и свободный остаток: остаток минус резерв других заказов (S35).
    stock: Decimal | None = None
    free: Decimal | None = None
    # 2 базы 1С (S69, D-169): свободно на складе и свободно с документами. 1 база — None.
    free_shelf: Decimal | None = None
    free_docs: Decimal | None = None
    substitutes: list[SubstituteOut] = []


class FileOut(Schema):
    id: int
    kind: str
    name: str
    size: int
    added_by: str
    added_at: datetime
    sent_by: str
    sent_at: datetime | None
    state: str
    outdated: bool = False  # документ 1С на прежний состав заказа (D-304)


class CutOut(Schema):
    """Уменьшение строки (D-304): что было и что стало."""

    product: str
    was: str
    now: str
    unit: str


class HistoryOut(Schema):
    action: str
    actor: str
    at: datetime
    times: int = 1  # сколько правок подряд сделал сотрудник
    total: str | None = None  # сумма после правки; роль без цен её не видит
    cut: CutOut | None = None


class OnecSaleOut(Schema):
    base: str
    status: str
    number: str
    posted: bool
    error: str
    error_text: str
    created_at: datetime
    done_at: datetime | None
    old: bool = False  # на прежний состав: бухгалтерия исправляет её в 1С (D-304)
    left: bool = False  # заказ отменён, а накладная в 1С осталась
    gone: bool = False  # накладную удалили в 1С


class OnecBuyerOut(Schema):
    """Покупатель 1С клиента (D-331): picked — выбран в заказе, last — в прошлом заказе."""

    id: int
    name: str
    bin: str
    picked: bool
    last: bool


class BoxMoveOut(Schema):
    code: str
    name: str
    unit: str
    quantity: Decimal  # больше нуля — доложить, меньше — выложить
    pack: str = ""  # размер упаковки; пусто — товар без упаковки


class OldBoxOut(Schema):
    at: datetime
    apart_at: datetime | None
    moves: list[BoxMoveOut]


class QualityFileOut(Schema):
    id: int
    title: str
    valid_until: date | None
    expired: bool
    products: list[str]
    sent_at: datetime | None  # когда ушёл этому клиенту


class QualityNoneOut(Schema):
    product_id: int
    name: str
    state: str  # new — просили, refused — документа не будет; пусто — не просили
    asked_at: datetime | None
    note: str


class QualityOut(Schema):
    """Документы о качестве товаров заказа (D-310)."""

    files: list[QualityFileOut]
    none: list[QualityNoneOut]
    fresh: bool  # на просьбу ответили, а менеджер заказа ответа ещё не видел


class OrderWaitOut(Schema):
    id: int
    product: str
    quantity: Decimal
    unit: str


class OrderOut(RowOut):
    updated_at: datetime
    client_city: str
    owner_id: int | None
    price_type_id: int | None
    price_type: str
    currency: str
    deferral_days: int
    note: str
    checks: list[dict]
    approval_note: str
    approved_by: str
    approved_at: datetime | None
    submitted_at: datetime | None
    docs_ready_at: datetime | None
    docs_handed_at: datetime | None
    paid_at: datetime | None
    paid_by: str
    shipped_at: datetime | None
    shipped_by: str
    packed_at: datetime | None
    packed_by: str
    # Когда сменили состав подтверждённого заказа (D-304) и прежняя коробка склада (D-307).
    changed_at: datetime | None = None
    box: OldBoxOut | None = None
    ship_note: str
    closed_at: datetime | None
    cancel_reason: str
    cancel_note: str
    repeat_of: int | None
    lines_items: list[LineOut]
    # Время среза остатков 1С: конец последнего прогона коннектора (S35).
    stock_at: datetime | None = None
    files: list[FileOut]
    history: list[HistoryOut]
    terms: TermsOut | None
    onec_sale: OnecSaleOut | None = None
    onec_sale_second: OnecSaleOut | None = None
    onec_bill: OnecSaleOut | None = None  # счёт на оплату (T88)
    onec_buyers: list[OnecBuyerOut] = []  # ТОО и ИП клиента: выбрать, на кого документы (D-331)
    # Прежние адреса клиента — подсказка тому, кто меняет отгрузку.
    places: list[str] = []
    quality: QualityOut | None = None
    waits: list[OrderWaitOut] = []
    actions: list[str]
    skipped: int = 0


class OnecBuyerIn(Schema):
    buyer_id: int


class OnecPaperIn(Schema):
    """Счёт или накладная в 1С: на кого, если человек выбрал в том же окне (D-331)."""

    buyer_id: int | None = None


class CreateIn(Schema):
    client_id: int
    repeat_of: int | None = None


class LineIn(Schema):
    product_id: int
    packs: str | None = None
    quantity: str | None = None
    price: str | None = None
    unit: str | None = None  # единица, в которой человек видел количество


class ChangeIn(Schema):
    docs: str | None = None
    price_type_id: int | None = None
    deferral_days: int | None = None
    note: str | None = None
    lines: list[LineIn] | None = None
    fresh_prices: bool = False


class DecideIn(Schema):
    approve: bool
    note: str = ""


class CancelIn(Schema):
    reason: str
    note: str = ""
    drop_waits: bool = False  # клиент и товара больше не ждёт (D-327)


class SendIn(Schema):
    file_id: int | None = None
    caption: str = ""
    contact_id: int | None = None
    channel_id: int | None = None  # с какого номера, если с человеком ещё не писали


class QualityAskIn(Schema):
    product_ids: list[int] = Field(max_length=500)


class QualitySendIn(Schema):
    file_ids: list[int] = Field(max_length=10)
    caption: str = ""
    contact_id: int | None = None
    channel_id: int | None = None  # с какого номера, если с человеком ещё не писали


class SeenOut(Schema):
    seen: bool


class ShipIn(Schema):
    note: str = ""


class PackIn(Schema):
    packed: bool = True
    # Время состава, который видел кладовщик. Старая вкладка его не шлёт.
    seen: str | None = Field(None, max_length=40)


class ApartIn(Schema):
    done: bool = True


class ShippingIn(Schema):
    ship_on: Day | None = None
    way: str
    place: str = ""


class AskCancelIn(Schema):
    asked: bool = True
    reason: str = ""
    note: str = ""
    drop_waits: bool = False


class ReduceIn(Schema):
    line_id: int
    quantity: str
    wait: bool = False


class MissingIn(Schema):
    line_id: int
    missing: bool = True
    note: str = ""


class PurchaseIn(Schema):
    line_id: int
    note: str = ""


class PurchaseChangeIn(PurchaseIn):
    ordered: bool = True


class PurchaseOut(Schema):
    order_id: int
    line_id: int
    client: str
    docs: str
    product_id: int
    product: str
    code: str
    unit: str
    quantity: Decimal
    missing_at: datetime | None
    missing_by: str
    missing_note: str
    ordered_at: datetime | None
    ordered_by: str
    note: str


class ProductOut(Schema):
    id: int
    code: str
    name: str
    unit: str
    group: str
    pack_base: Decimal | None
    pack_label: str
    price: Decimal | None
    price_date: date | None
    # Остаток 1С и свободный остаток режима документов заказа (S35). Не готов — None.
    stock: Decimal | None = None
    free: Decimal | None = None
    # 2 базы 1С (S69, D-169): свободно на складе и свободно с документами. 1 база — None.
    free_shelf: Decimal | None = None
    free_docs: Decimal | None = None


class ClientOut(Schema):
    id: int
    name: str
    city: str


def _out(request, order, skipped: int = 0) -> dict:
    order = service.get_order(request.user, order.pk)
    return {**service.view(request.user, order), "skipped": skipped}


@router.get("/setup", response=SetupOut)
@require_section("orders")
def setup(request):
    return service.setup(request.user)


class WarehouseIn(Schema):
    warehouse_active: StrictBool  # «да» или 1 — не ответ: 422


class WarehouseOut(Schema):
    warehouse_active: bool


@router.post("/settings/warehouse", response=WarehouseOut)
@require_section("orders")
@require_action("orders.settings")
def warehouse(request, body: WarehouseIn):
    """«Склад работает в CRM»: выключено — «Отгружен» и «Товара нет» отмечает отдел продаж."""
    active = service.set_warehouse(request.user, body.warehouse_active, request=request)
    return {"warehouse_active": active}


class OnecPostIn(Schema):
    onec_post: StrictBool


@router.post("/settings/onec-post", response=OnecPostIn)
@require_section("orders")
@require_action("orders.onec_post")
def onec_post(request, body: OnecPostIn):
    """Режим накладной в 1С (A-022): черновик или CRM проводит документ."""
    return {"onec_post": service.set_onec_post(request.user, body.onec_post, request=request)}


@router.get("/list", response=ListOut)
@require_section("orders")
def list_orders(request, filters: Query[ListFilter]):
    return service.search(request.user, stage=filters.stage, q=filters.q,
                          client_id=filters.client_id, mine=filters.mine,
                          offset=filters.offset, limit=filters.limit)  # fmt: skip


@router.get("/attention", response=list[RowOut])
@require_section("orders")
def attention(request):
    return service.attention(request.user)


@router.get("/purchases", response=list[PurchaseOut])
@require_section("orders")
@require_action("orders.purchase")
def purchases(request):
    """Задачи закупа (S65, D-147): строки «товара нет», поступления 1С ещё нет."""
    return service.purchase_tasks(request.user)


@router.get("/counts", response=CountsOut)
@require_section("orders")
def counts(request):
    return service.counts(request.user)


@router.get("/products", response=list[ProductOut])
@require_section("orders")
@require_action("orders.work")
def products(request, q: str = "", price_type_id: int | None = None, id: int | None = None,
             docs: Literal["with", "without"] = "with"):  # fmt: skip
    return service.find_products(q, price_type_id, product_id=id, docs=docs)


@router.get("/clients", response=list[ClientOut])
@require_section("orders")
@require_action("orders.work")
def find_clients(request, q: str = ""):
    """Прежний адрес подбора: его зовёт вкладка, открытая до обновления (D-218, D-329)."""
    return clients.pick(q)


class HistoryLineOut(Schema):
    product: str
    quantity: Decimal
    unit: str


class HistorySaleOut(Schema):
    id: int
    kind: str
    day: date
    number: str
    total: Decimal
    lines: list[HistoryLineOut]


class HistoryYearOut(Schema):
    year: int
    sales: int
    returns: int
    sum: Decimal


class SalesHistoryOut(Schema):
    years: list[HistoryYearOut]
    count: int
    rows: list[HistorySaleOut]
    more: bool
    linked: bool  # у карточки есть покупатель 1С: без него продаж не видно


@router.get("/clients/{client_id}/sales", response=SalesHistoryOut)
@require_section("orders")
def client_history(request, client_id: int, offset: int = 0):
    """Реализации и возвраты 1С клиента за всё время (S06): итоги по годам и страница."""
    return service.client_history(request.user, client_id, offset)


@router.get("/clients/{client_id}", response=ClientOrdersOut)
@require_section("orders")
def client_orders(request, client_id: int):
    return service.client_summary(request.user, client_id)


@router.post("/clients/{client_id}/terms", response=ClientOrdersOut)
@require_section("orders")
@require_action("orders.terms")
def set_terms(request, client_id: int, body: TermsIn):
    service.set_terms(request.user, client_id, body.model_dump(), request=request)
    return service.client_summary(request.user, client_id)


@router.post("", response=OrderOut)
@require_section("orders")
@require_action("orders.work")
def create(request, body: CreateIn):
    order, skipped = service.create(request.user, body.client_id, repeat_of=body.repeat_of,
                                    request=request)  # fmt: skip
    return _out(request, order, skipped)


@router.get("/{order_id}", response=OrderOut)
@require_section("orders")
def get_order(request, order_id: int):
    return _out(request, service.get_order(request.user, order_id))


@router.post("/{order_id}", response=OrderOut)
@require_section("orders")
@require_action("orders.work")
def change(request, order_id: int, body: ChangeIn):
    data = body.model_dump(exclude_unset=True)
    if "lines" in data and data["lines"] is not None:
        data["lines"] = [
            {key: value for key, value in line.items() if value is not None or key == "product_id"}
            for line in data["lines"]
        ]
    return _out(request, service.update(request.user, order_id, data, request=request))


@router.post("/{order_id}/submit", response=OrderOut)
@require_section("orders")
@require_action("orders.work")
def submit(request, order_id: int):
    return _out(request, service.submit(request.user, order_id, request=request))


@router.post("/{order_id}/decide", response=OrderOut)
@require_section("orders")
@require_action("orders.approve")
def decide(request, order_id: int, body: DecideIn):
    order = service.decide(request.user, order_id, approve=body.approve, note=body.note,
                           request=request)  # fmt: skip
    return _out(request, order)


@router.post("/{order_id}/draft", response=OrderOut)
@require_section("orders")
@require_action("orders.work")
def to_draft(request, order_id: int):
    return _out(request, service.to_draft(request.user, order_id, request=request))


@router.post("/{order_id}/cancel", response=OrderOut)
@require_section("orders")
@require_action("orders.work")
def cancel(request, order_id: int, body: CancelIn):
    order = service.cancel(request.user, order_id, body.reason, body.note,
                           drop_waits=body.drop_waits, request=request)  # fmt: skip
    return _out(request, order)


@router.post("/{order_id}/ask-cancel", response=OrderOut)
@require_section("orders")
@require_action("orders.work")
def ask_cancel(request, order_id: int, body: AskCancelIn):
    order = service.ask_cancel(request.user, order_id, asked=body.asked, reason=body.reason,
                               note=body.note, drop_waits=body.drop_waits,
                               request=request)  # fmt: skip
    return _out(request, order)


@router.post("/{order_id}/shipping", response=OrderOut)
@require_section("orders")
@require_action("orders.work")
def set_shipping(request, order_id: int, body: ShippingIn):
    """Дата отгрузки, доставка или самовывоз, адрес (T75)."""
    order = service.set_shipping(request.user, order_id, ship_on=body.ship_on, way=body.way,
                                 place=body.place, request=request)  # fmt: skip
    return _out(request, order)


@router.post("/{order_id}/reserve", response=OrderOut)
@require_section("orders")
@require_action("orders.work")
def extend(request, order_id: int):
    return _out(request, service.extend_reserve(request.user, order_id, request=request))


@router.post("/{order_id}/files", response=OrderOut)
@require_section("orders")
@require_action("orders.documents")
def add_document(request, order_id: int, file: File[UploadedFile], kind: Form[str] = "invoice"):
    """Документ 1С. Сервер читает не больше предела: большой файл получает отказ."""
    data = file.read(channels.MAX_UPLOAD + 1)
    item = service.add_document(request.user, order_id, kind=kind, name=file.name or "",
                                data=data, request=request)  # fmt: skip
    return _out(request, item.order)


@router.get("/{order_id}/files/{file_id}")
@require_section("orders")
def download(request, order_id: int, file_id: int, view: bool = False):
    path, name, mime = service.file_of(request.user, order_id, file_id)
    return files.answer(path, name, mime, view=view)


@router.get("/{order_id}/quality-file/{file_id}")
@require_section("orders")
def quality_file(request, order_id: int, file_id: int, view: bool = False):
    """Документ о качестве товара этого заказа (D-310)."""
    path, name, mime = service.quality_file(request.user, order_id, file_id)
    return files.answer(path, name, mime, view=view)


@router.post("/{order_id}/quality/ask", response=OrderOut)
@require_section("orders")
@require_action("orders.work")
def ask_quality(request, order_id: int, body: QualityAskIn):
    return _out(request, service.ask_quality(request.user, order_id, body.product_ids,
                                             request=request))  # fmt: skip


@router.post("/{order_id}/quality/drop", response=OrderOut)
@require_section("orders")
@require_action("orders.work")
def drop_quality(request, order_id: int):
    return _out(request, service.drop_quality(request.user, order_id, request=request))


@router.post("/{order_id}/quality/seen", response=SeenOut)
@require_section("orders")
@require_action("orders.work")
def see_quality(request, order_id: int):
    """Заказ открыт: ответы о документах уходят с экрана дня его менеджера."""
    service.see_quality(request.user, order_id)
    return {"seen": True}


@router.post("/{order_id}/quality/send", response=OrderOut)
@require_section("orders")
@require_action("orders.work")
def send_quality(request, order_id: int, body: QualitySendIn):
    order = service.send_quality(request.user, order_id, file_ids=body.file_ids,
                                 caption=body.caption, contact_id=body.contact_id,
                                 channel_id=body.channel_id, request=request)  # fmt: skip
    return _out(request, order)


@router.post("/{order_id}/onec-bill", response=OrderOut)
@require_section("orders")
@require_action("orders.onec_sale")
def onec_bill(request, order_id: int, body: OnecPaperIn | None = None):
    """Счёт на оплату в 1С (T88): задание коннектору; 1С создаёт документ и печатает форму."""
    return _out(request, service.onec_bill(request.user, order_id, body and body.buyer_id,
                                           request=request))  # fmt: skip


@router.post("/{order_id}/onec-buyer", response=OrderOut)
@require_section("orders")
@require_action("orders.onec_sale")
def onec_buyer(request, order_id: int, body: OnecBuyerIn):
    """На кого 1С выписывает счёт и накладную, когда у клиента 2 покупателя 1С (D-331)."""
    return _out(request, service.onec_buyer(request.user, order_id, body.buyer_id,
                                            request=request))  # fmt: skip


@router.post("/{order_id}/onec-sale", response=OrderOut)
@require_section("orders")
@require_action("orders.onec_sale")
def onec_sale(request, order_id: int, body: OnecPaperIn | None = None):
    """Накладная в 1С (S10): задание коннектору; 1С получает непроведённый документ."""
    return _out(request, service.onec_sale(request.user, order_id, body and body.buyer_id,
                                           request=request))  # fmt: skip


@router.post("/{order_id}/send", response=OrderOut)
@require_section("orders")
@require_action("orders.work")
def send(request, order_id: int, body: SendIn):
    item = service.send(request.user, order_id, file_id=body.file_id, caption=body.caption,
                        contact_id=body.contact_id, channel_id=body.channel_id,
                        request=request)  # fmt: skip
    return _out(request, item.order)


@router.post("/{order_id}/handed", response=OrderOut)
@require_section("orders")
@require_action("orders.work")
def handed(request, order_id: int):
    return _out(request, service.handed(request.user, order_id, request=request))


@router.post("/{order_id}/paid", response=OrderOut)
@require_section("orders")
@require_action("orders.pay")
def paid(request, order_id: int):
    return _out(request, service.mark_paid(request.user, order_id, request=request))


@router.post("/{order_id}/unpaid", response=OrderOut)
@require_section("orders")
@require_action("orders.pay")
def unpaid(request, order_id: int):
    return _out(request, service.unpay(request.user, order_id, request=request))


@router.post("/{order_id}/shipped", response=OrderOut)
@require_section("orders")
@require_action("orders.ship_mark")
def shipped(request, order_id: int, body: ShipIn):
    order = service.mark_shipped(request.user, order_id, note=body.note, request=request)
    return _out(request, order)


@router.post("/{order_id}/packed", response=OrderOut)
@require_section("orders")
@require_action("orders.ship")
def packed(request, order_id: int, body: PackIn):
    order = service.pack(request.user, order_id, packed=body.packed, seen=body.seen,
                         request=request)  # fmt: skip
    return _out(request, order)


@router.post("/{order_id}/apart", response=OrderOut)
@require_section("orders")
@require_action("orders.ship")
def apart(request, order_id: int, body: ApartIn):
    """Коробку отменённого заказа разложили по полкам (D-307)."""
    return _out(request, service.take_apart(request.user, order_id, done=body.done,
                                            request=request))  # fmt: skip


@router.post("/{order_id}/missing", response=OrderOut)
@require_section("orders")
@require_action("orders.ship_mark")
def missing(request, order_id: int, body: MissingIn):
    order = service.mark_missing(request.user, order_id, body.line_id, missing=body.missing,
                                 note=body.note, request=request)  # fmt: skip
    return _out(request, order)


@router.post("/{order_id}/reduce", response=OrderOut)
@require_section("orders")
@require_action("orders.work")
def reduce(request, order_id: int, body: ReduceIn):
    """Отгрузить меньше, чем заказали (D-304). Ноль убирает товар из заказа."""
    return _out(request, service.reduce_line(request.user, order_id, body.line_id, body.quantity,
                                             wait=body.wait, request=request))  # fmt: skip


@router.post("/{order_id}/purchase-ordered", response=OrderOut)
@require_section("orders")
@require_action("orders.purchase")
def purchase_ordered(request, order_id: int, body: PurchaseIn):
    """Закупщик: «Заказали у поставщика» по строке «товара нет»."""
    order = service.purchase_ordered(request.user, order_id, body.line_id, note=body.note,
                                     request=request)  # fmt: skip
    return _out(request, order)


@router.post("/{order_id}/purchase-change", response=OrderOut)
@require_section("orders")
@require_action("orders.purchase")
def change_purchase(request, order_id: int, body: PurchaseChangeIn):
    """Закупщик: новая заметка к отметке «Заказали» или снятие отметки."""
    order = service.change_purchase(request.user, order_id, body.line_id, note=body.note,
                                    ordered=body.ordered, request=request)  # fmt: skip
    return _out(request, order)


@router.get("/{order_id}/picking")
@require_section("orders")
def picking(request, order_id: int, view: bool = False):
    data, name = service.picking(request.user, order_id)
    return files.answer(data, name, service.render.MIME, view=view)


@router.get("/{order_id}/copy")
@require_section("orders")
def copy(request, order_id: int, view: bool = False):
    data, name = service.copy(request.user, order_id)
    return files.answer(data, name, service.render.MIME, view=view)
