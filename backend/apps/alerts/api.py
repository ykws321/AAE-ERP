"""Уведомления на устройство: включить, выключить, проверить (T67, D-314)."""

from ninja import Router, Schema

from apps.accounts.permissions import require_action, require_section

from . import service, webpush

router = Router(tags=["alerts"])


class KeyOut(Schema):
    key: str


class AddressIn(Schema):
    endpoint: str


class DoneOut(Schema):
    ok: bool = True


@router.get("/push", response=KeyOut)
@require_section("chat")
@require_action("chat.work")
def push_key(request):
    """Открытый ключ CRM: браузер просит его, чтобы выдать адрес уведомлений."""
    return {"key": webpush.public_key()}


@router.post("/push", response=DoneOut)
@require_section("chat")
@require_action("chat.work")
def push_on(request, data: AddressIn):
    service.turn_on(request.user, request.login_session, data.endpoint, request=request)
    return {}


@router.post("/push/off", response=DoneOut)
@require_section("chat")
@require_action("chat.work")
def push_off(request, data: AddressIn):
    service.turn_off(request.user, request.login_session, data.endpoint, request=request)
    return {}


@router.post("/push/check", response=DoneOut)
@require_section("chat")
@require_action("chat.work")
def push_check(request, data: AddressIn):
    """Проверочное уведомление на это устройство."""
    service.check(request.user, data.endpoint)
    return {}
