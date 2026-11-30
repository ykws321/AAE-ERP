"""Маршруты агента общения: настройка в консоли и черновики в разделе «Сообщения»."""

from datetime import datetime

from ninja import Field, Router, Schema

from apps.accounts.permissions import require_action, require_section

from . import service

router = Router(tags=["agent"])


class PolicyOut(Schema):
    drafts_on: bool
    intro: str
    model: str
    daily_limit: int
    key_set: bool
    drafts_today: int


class PolicyIn(Schema):
    drafts_on: bool | None = None
    intro: str | None = Field(None, max_length=1000)
    model: str | None = Field(None, max_length=200)
    daily_limit: int | None = None


class DraftOut(Schema):
    id: int
    status: str
    reason: str
    text: str
    note: str
    instruction: str
    message_id: int
    created_at: datetime


class DraftBox(Schema):
    draft: DraftOut | None


class RedoIn(Schema):
    instruction: str = Field("", max_length=2000)


@router.get("/policy", response=PolicyOut)
@require_section("chat")
@require_action("chat.work")
def policy(request):
    """Настройка агента. Экран диалога читает её, чтобы знать, просить ли черновик."""
    return service.policy_view()


@router.post("/policy", response=PolicyOut)
@require_section("console")
@require_action("console.agent")
def set_policy(request, body: PolicyIn):
    return service.set_policy(body.dict(exclude_unset=True), actor=request.user, request=request)


@router.get("/dialogs/{dialog_id}/draft", response=DraftBox)
@require_section("chat")
@require_action("chat.work")
def draft(request, dialog_id: int):
    return {"draft": service.current(request.user, dialog_id)}


@router.post("/dialogs/{dialog_id}/draft", response=DraftBox)
@require_section("chat")
@require_action("chat.work")
def make_draft(request, dialog_id: int, body: RedoIn):
    """Новый черновик. Поле instruction — правка менеджера: «короче», «спроси объём»."""
    made = service.make(request.user, dialog_id, body.instruction, request=request)
    return {"draft": made}


@router.post("/dialogs/{dialog_id}/draft/drop", response=DraftBox)
@require_section("chat")
@require_action("chat.work")
def drop_draft(request, dialog_id: int):
    service.drop(request.user, dialog_id, request=request)
    return {"draft": None}
