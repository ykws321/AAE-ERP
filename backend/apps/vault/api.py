"""Маршруты раздела «Консоль платформы»: ключи и токены внешних служб."""

from datetime import datetime

from ninja import Field, Router, Schema

from apps.accounts.permissions import require_action, require_section

from . import service

router = Router(tags=["console"])


class SecretOut(Schema):
    name: str
    is_set: bool
    readable: bool
    updated_at: datetime | None
    updated_by: str


class SecretsOut(Schema):
    items: list[SecretOut]


class ValueIn(Schema):
    value: str = Field(max_length=20000)


def _rows() -> dict:
    items = []
    for row in service.overview():
        user = row["updated_by"]
        name = ""
        if user is not None:
            name = " ".join(p for p in (user.first_name, user.last_name) if p) or user.email
        items.append({**row, "updated_by": name})
    return {"items": items}


@router.get("/secrets", response=SecretsOut)
@require_section("console")
@require_action("console.secrets")
def secrets(request):
    """Список ключей: задан или нет, кто и когда задал. Значение система не показывает."""
    return _rows()


@router.post("/secrets/{name}", response=SecretsOut)
@require_section("console")
@require_action("console.secrets")
def set_secret(request, name: str, body: ValueIn):
    service.set_value(name, body.value, actor=request.user, request=request)
    return _rows()


@router.post("/secrets/{name}/clear", response=SecretsOut)
@require_section("console")
@require_action("console.secrets")
def clear_secret(request, name: str):
    service.clear(name, actor=request.user, request=request)
    return _rows()
