"""Утренняя сводка в WhatsApp: консоль владельца платформы (S56, D-100)."""

from datetime import date

from ninja import Router, Schema

from apps.accounts.permissions import require_action, require_section

from . import service

router = Router(tags=["summary"])


class ChannelOut(Schema):
    id: int
    title: str
    working: bool


class PersonOut(Schema):
    id: int
    name: str
    sees: bool


class RecipientOut(Schema):
    id: int
    user_id: int
    name: str
    active: bool
    sees: bool
    phone: str
    metrics: list[str]
    sent_on: date | None
    status: str
    error: str


class SampleOut(Schema):
    head: str
    lines: dict[str, str]
    foot: str
    behind: str
    from_onec: list[str]


class StateOut(Schema):
    on: bool
    channel_id: int | None
    channels: list[ChannelOut]
    people: list[PersonOut]
    metrics: list[str]
    max: int
    recipients: list[RecipientOut]
    sample: SampleOut


class ConfigIn(Schema):
    on: bool
    channel_id: int | None = None


class RecipientIn(Schema):
    user_id: int
    phone: str
    metrics: list[str]


class MetricsIn(Schema):
    metrics: list[str]


@router.get("/state", response=StateOut)
@require_section("console")
@require_action("console.summary")
def state(request):
    return service.state()


@router.post("/state", response=StateOut)
@require_section("console")
@require_action("console.summary")
def configure(request, body: ConfigIn):
    return service.configure(request.user, on=body.on, channel_id=body.channel_id,
                             request=request)  # fmt: skip


@router.post("/recipients", response=StateOut)
@require_section("console")
@require_action("console.summary")
def add(request, body: RecipientIn):
    return service.add_recipient(request.user, user_id=body.user_id, phone=body.phone,
                                 metrics=body.metrics, request=request)  # fmt: skip


@router.post("/recipients/{recipient_id}", response=StateOut)
@require_section("console")
@require_action("console.summary")
def change(request, recipient_id: int, body: MetricsIn):
    return service.set_metrics(request.user, recipient_id, body.metrics, request=request)


@router.post("/recipients/{recipient_id}/remove", response=StateOut)
@require_section("console")
@require_action("console.summary")
def remove(request, recipient_id: int):
    return service.remove_recipient(request.user, recipient_id, request=request)
