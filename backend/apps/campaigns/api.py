"""Раздел «Кампании» (S40): рассылка WhatsApp по сегменту."""

from datetime import datetime
from decimal import Decimal

from ninja import Query, Router, Schema

from apps.accounts.permissions import require_action, require_section

from . import service

router = Router(tags=["campaigns"])


class SetupOut(Schema):
    segments: list[str]
    channels: list[dict]
    groups: list[str]
    can_work: bool
    can_approve: bool
    approval_from: int
    control_from: int
    stop_line: str


class CampaignIn(Schema):
    name: str = ""
    segment: str = ""
    city: str = ""
    product_id: int | None = None
    group: str = ""
    group_without: str = ""
    channel_id: int | None = None
    text: str = ""
    text_b: str = ""
    subject: str = ""


class ReturnIn(Schema):
    note: str = ""


class PreviewOut(Schema):
    segment: int
    no_consent: int
    no_dialog: int
    recipients: int
    control: int
    approval: bool
    ab: bool


class VariantOut(Schema):
    variant: str
    sent: int
    delivered: Decimal | None
    read: Decimal | None
    replied: Decimal | None
    conversion: Decimal | None
    revenue: Decimal
    revenue_per_message: Decimal | None


class ResultsOut(Schema):
    recipients: int
    control: int
    pending: int
    sent: int
    # Номер принял, а клиент не получил (T62).
    lost: int = 0
    skipped: int
    delivered: Decimal | None
    read: Decimal | None
    replied: Decimal | None
    conversion: Decimal | None
    revenue: Decimal
    revenue_per_message: Decimal | None
    unsubscribed: Decimal | None
    control_conversion: Decimal | None
    effect: Decimal | None
    variants: list[VariantOut]


class CampaignOut(Schema):
    id: int
    name: str
    segment: str
    city: str
    product_id: int | None
    product: str
    group: str
    group_without: str
    channel_id: int
    channel: str
    text: str
    text_b: str
    subject: str
    channel_kind: str
    status: str
    held: bool = False  # идёт, а номер не отправляет
    # Черновик по событию (S102): вид автосообщения; пусто — собрал человек.
    origin: str = ""
    size: int
    control_size: int
    sent: int
    created_by: str
    created_at: datetime
    updated_at: datetime
    approved_by: str
    return_note: str = ""  # РОП вернул кампанию автору
    started_at: datetime | None
    finished_at: datetime | None
    actions: list[str]
    results: ResultsOut | None = None


class AutoOut(Schema):
    kind: str
    enabled: bool
    text: str
    channel_id: int | None
    channel: str
    held: bool = False
    ads: bool
    fields: list[str]
    sent: int
    lost: int = 0
    skipped: int
    last_sent_at: datetime | None
    # Черновики кампаний по событию за 30 дней (S102); у автосообщений — None.
    drafts: int | None = None
    updated_by: str
    # Пусто — текст по умолчанию, его ещё никто не правил.
    updated_at: datetime | None


class AutoListOut(Schema):
    items: list[AutoOut]
    days: int
    can_work: bool


class ChainOut(Schema):
    id: int
    name: str
    trigger: str
    channel_id: int | None
    channel: str
    held: bool = False
    steps: list[dict]
    enabled: bool
    runs: dict[str, int]
    updated_by: str
    updated_at: datetime


class ChainListOut(Schema):
    items: list[ChainOut]
    sample: dict
    can_work: bool


class ChainIn(Schema):
    name: str = ""
    trigger: str = ""
    channel_id: int | None = None
    steps: list = []
    enabled: bool = False


class AutoIn(Schema):
    enabled: bool = False
    text: str = ""
    channel_id: int | None = None


class ListOut(Schema):
    items: list[CampaignOut]
    counts: dict[str, int]


@router.get("/setup", response=SetupOut)
@require_section("campaigns")
def setup(request):
    return service.setup(request.user)


@router.get("", response=ListOut)
@require_section("campaigns")
def listing(request, status: str = "", limit: int = Query(service.PAGE, ge=1, le=500)):
    return service.listing(request.user, status, limit)


@router.post("/preview", response=PreviewOut)
@require_section("campaigns")
@require_action("campaigns.work")
def preview(request, body: CampaignIn):
    return service.preview(request.user, body.dict())


@router.post("", response=CampaignOut)
@require_section("campaigns")
@require_action("campaigns.work")
def create(request, body: CampaignIn):
    campaign = service.save(request.user, body.dict(), request=request)
    return service.out(campaign, request.user, full=True)


class ProductOut(Schema):
    id: int
    name: str
    code: str


class SuggestionOut(Schema):
    title: str
    why: str
    target: dict
    size: int
    consent: int


@router.post("/segments/suggest", response=list[SuggestionOut])
@require_section("campaigns")
@require_action("campaigns.work")
def suggest(request):
    """Сегменты от модели ИИ (S77): маркетолог или РОП берёт сегмент в кампанию и правит её."""
    return service.suggest(request.user, request=request)


@router.get("/products", response=list[ProductOut])
@require_section("campaigns")
@require_action("campaigns.work")
def products(request, q: str = ""):
    """Товар для сегментов «Покупатели товара» и «Лист ожидания»."""
    return service.products(q)


@router.get("/auto", response=AutoListOut)
@require_section("campaigns")
def auto_list(request):
    """Автосообщения: событие заказа отправляет клиенту текст."""
    return service.auto_list(request.user)


@router.post("/auto/{kind}", response=AutoListOut)
@require_section("campaigns")
@require_action("campaigns.work")
def auto_save(request, kind: str, body: AutoIn):
    service.auto_save(request.user, kind, body.dict(), request=request)
    return service.auto_list(request.user)


@router.get("/chains", response=ChainListOut)
@require_section("campaigns")
def chain_list(request):
    """Цепочки шагов (S103): событие запуска и шаги по дням."""
    return service.chain_list(request.user)


@router.post("/chains", response=ChainListOut)
@require_section("campaigns")
@require_action("campaigns.work")
def chain_create(request, body: ChainIn):
    service.chain_save(request.user, body.dict(), request=request)
    return service.chain_list(request.user)


@router.post("/chains/{chain_id}", response=ChainListOut)
@require_section("campaigns")
@require_action("campaigns.work")
def chain_save(request, chain_id: int, body: ChainIn):
    service.chain_save(request.user, body.dict(), chain_id, request=request)
    return service.chain_list(request.user)


@router.get("/{campaign_id}", response=CampaignOut)
@require_section("campaigns")
def get(request, campaign_id: int):
    return service.get(request.user, campaign_id)


@router.post("/{campaign_id}", response=CampaignOut)
@require_section("campaigns")
@require_action("campaigns.work")
def change(request, campaign_id: int, body: CampaignIn):
    campaign = service.save(request.user, body.dict(), campaign_id, request=request)
    return service.out(campaign, request.user, full=True)


@router.post("/{campaign_id}/launch", response=CampaignOut)
@require_section("campaigns")
@require_action("campaigns.work")
def launch(request, campaign_id: int):
    return service.out(service.launch(request.user, campaign_id, request=request), request.user,
                       full=True)  # fmt: skip


@router.post("/{campaign_id}/approve", response=CampaignOut)
@require_section("campaigns")
@require_action("campaigns.approve")
def approve(request, campaign_id: int):
    return service.out(service.approve(request.user, campaign_id, request=request), request.user,
                       full=True)  # fmt: skip


@router.post("/{campaign_id}/return", response=CampaignOut)
@require_section("campaigns")
@require_action("campaigns.approve")
def give_back(request, campaign_id: int, body: ReturnIn):
    campaign = service.give_back(request.user, campaign_id, body.note, request=request)
    return service.out(campaign, request.user, full=True)


@router.post("/{campaign_id}/stop", response=CampaignOut)
@require_section("campaigns")
@require_action("campaigns.work")
def stop(request, campaign_id: int):
    return service.out(service.stop(request.user, campaign_id, request=request), request.user,
                       full=True)  # fmt: skip
