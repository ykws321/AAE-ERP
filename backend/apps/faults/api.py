"""Сбои CRM (T92, T100): экран сообщает о своих, сервер пишет сам; список — в консоли."""

from datetime import datetime

from ninja import Field, Router, Schema

from apps.accounts.permissions import require_section

from . import service

account = Router(tags=["account"])
console = Router(tags=["console"])


class FaultIn(Schema):
    place: str = Field(default="", max_length=200)
    cause: str = Field(default="", max_length=2000)
    build: str = Field(default="", max_length=400)


class DoneOut(Schema):
    ok: bool = True


class FaultOut(Schema):
    place: str
    cause: str
    build: str
    times: int
    last_at: datetime
    last_by: str


class FaultsOut(Schema):
    items: list[FaultOut]


@account.post("/faults", response=DoneOut)
def fault(request, data: FaultIn):
    """Экран упал у сотрудника. Раздела нет: сообщает любой вошедший, в ответе данных нет."""
    service.report(request.user, data.place, data.cause, data.build)
    return {}


@console.get("/faults", response=FaultsOut)
@require_section("console")
def faults(request):
    return service.overview()
