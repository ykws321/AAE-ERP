"""Маршруты проверки оплат (T32, D-168). Раздел «Оплаты»."""

from datetime import date, datetime
from decimal import Decimal

from ninja import Router, Schema

from apps.accounts.permissions import require_action, require_section
from config.clock import Day

from . import service

router = Router(tags=["payments"])


class CheckOut(Schema):
    id: int
    day: date
    order_id: int | None
    order_open: bool  # сотрудник откроет этот заказ: иначе номер на экране — текст
    number: str
    client_id: int | None
    client: str
    total: Decimal
    state: str
    method: str
    source: str
    wait_until: date | None
    note: str
    onec_paid: Decimal
    returned: Decimal
    hint: str
    owner: str
    checked_by: str
    checked_at: datetime | None
    carried: bool
    nothing_due: bool  # товар вернули весь, денег не было: отмечать нечего (D-317)


class CountsOut(Schema):
    new: int
    due: int
    waiting: int
    unpaid: int
    paid: int


class ChecksOut(Schema):
    day: date
    scope: str
    counts: CountsOut
    rows: list[CheckOut]


class MarkIn(Schema):
    state: str
    method: str = ""
    wait_until: Day | None = None
    note: str | None = None  # нет — заметка прежняя


@router.get("/checks", response=ChecksOut)
@require_section("payments")
def checks(request, day: Day | None = None, scope: str = "day"):
    """Проверка оплат на день: перенесённые строки, затем отгрузки дня."""
    return service.checks(request.user, day=day, scope=scope)


class AttentionOut(Schema):
    new: int
    due: int


@router.get("/attention", response=AttentionOut)
@require_section("payments")
@require_action("payments.check")
def attention(request):
    """Напоминание раз в час во всей CRM: строк без отметки и обещаний на сегодня и раньше."""
    return service.counts(request.user)


class OnecPayOut(Schema):
    kind: str
    number: str
    day: date
    total: Decimal
    currency: str


class OrderPayOut(Schema):
    check: CheckOut | None
    payments: list[OnecPayOut]


@router.get("/order/{order_id}", response=OrderPayOut)
@require_section("payments")
@require_action("payments.check")
def order_payment(request, order_id: int):
    """Окно заказа (T35): отметка оплаты и найденные оплаты 1С рядом с «Отметить оплату»."""
    return service.order_payment(request.user, order_id)


@router.post("/checks/{check_id}", response=CheckOut)
@require_section("payments")
@require_action("payments.check")
def mark(request, check_id: int, body: MarkIn):
    """Отметка оплаты отгрузки. Менеджер отмечает только свои строки: чужая — 404."""
    return service.mark(request.user, check_id, state=body.state, method=body.method,
                        wait_until=body.wait_until, note=body.note,
                        request=request)  # fmt: skip
