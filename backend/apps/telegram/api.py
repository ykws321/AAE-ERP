"""Сводка в Telegram: переключатель в консоли и привязка чата в профиле (S55, D-098)."""

from datetime import datetime

from ninja import Router, Schema

from apps.accounts.permissions import require_action, require_section

from . import service

console = Router(tags=["telegram"])
account = Router(tags=["telegram"])


class ChatOut(Schema):
    id: int
    name: str
    morning: bool
    metrics: list[str]


class StateOut(Schema):
    on: bool
    token_set: bool
    bot_name: str
    links: list[ChatOut]


class MetricsIn(Schema):
    metrics: list[str]


class OnIn(Schema):
    on: bool


class OwnOut(Schema):
    on: bool
    allowed: bool
    linked: bool
    morning: bool


class LinkOut(Schema):
    url: str
    until: datetime


@console.get("/state", response=StateOut)
@require_section("console")
def state(request):
    return service.state()


@console.post("/state", response=StateOut)
@require_section("console")
@require_action("console.summary")
def set_state(request, body: OnIn):
    return service.set_on(request.user, body.on, request=request)


@console.post("/links/{link_id}/metrics", response=StateOut)
@require_section("console")
@require_action("console.summary")
def set_metrics(request, link_id: int, body: MetricsIn):
    return service.set_metrics(request.user, link_id, body.metrics, request=request)


@account.get("", response=OwnOut)
def own(request):
    """Свой чат Telegram. Маршрут профиля: раздел не нужен, роль проверяет service."""
    return service.own(request.user)


@account.post("/link", response=LinkOut)
def link(request):
    return service.start_link(request.user, request=request)


@account.post("/unlink", response=OwnOut)
def unlink(request):
    return service.unlink(request.user, request=request)


@account.post("/morning", response=OwnOut)
def morning(request, body: OnIn):
    return service.set_morning(request.user, body.on, request=request)
