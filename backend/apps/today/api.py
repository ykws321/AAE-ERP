"""Блоки экрана дня по роли: раздел «Мой день»."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ninja import Router, Schema

from apps.accounts.permissions import require_section

from . import service

router = Router(tags=["today"])


class DialogRow(Schema):
    dialog_id: int
    name: str
    since: datetime
    late: bool


class Dialogs(Schema):
    count: int
    late: int
    norm_minutes: int
    # Сотрудник не стоит ни на 1 номере: переписку с клиентами он не видит.
    no_number: bool
    items: list[DialogRow]


class LoadRow(Schema):
    user_id: int
    name: str
    # Сотрудник отключён или сменил роль: его работу нужно передать (S48).
    active: bool
    open: int
    overdue: int
    today: int
    # Отключённый: заказы, образцы и клиенты, которые остались за ним.
    rest: int = 0
    away: bool = False  # в отпуске: его работу ведёт другой


class ClaimsWaiting(Schema):
    count: int
    late: int


class Named(Schema):
    id: int
    name: str


class Answer(Schema):
    id: int
    client: Named
    product: Named | None
    decision: str


class Approvals(Schema):
    campaigns: int | None = None
    claims: ClaimsWaiting | None = None
    site: int | None = None  # разделов сайта в черновике
    plan: date | None = None  # месяц, чей план ждёт утверждения
    grids: int | None = None  # черновиков сетки бонусов, которые ждут ввода в работу


class AgentDay(Schema):
    sent: int
    handoffs: int
    drafts: int
    paused: int = 0
    lessons: int = 0
    failed: int = 0
    failed_reason: str = ""


class MissingRow(Schema):
    product_id: int
    name: str
    clients: int
    lines: int


class Exchange(Schema):
    state: str
    at: datetime | None
    # База 1С с худшим состоянием (D-187): main или second.
    base: str | None = None


class BuyRow(Schema):
    product_id: int
    product: str
    unit: str
    order_qty: Decimal
    stock_qty: Decimal | None
    week_qty: Decimal
    signal: str


class ToBuy(Schema):
    count: int
    rows: list[BuyRow]


class Trouble(Schema):
    kind: str
    free: int | None = None
    at: datetime | None = None
    # CRM стояла с at до until (T102).
    until: datetime | None = None
    # Какие фоновые задания падают (T62): коды, имена у них на экране.
    jobs: list[str] | None = None


class StageRow(Schema):
    code: str
    total: int
    late: int


class Funnel(Schema):
    funnel: str
    stages: list[StageRow]
    won: int
    lost: int


class PaperRow(Schema):
    """Ответ о документах о качестве для заказа (D-310)."""

    order_id: int
    client: str
    ready: int
    refused: int


class ActRow(Schema):
    id: int
    client_id: int
    client: str
    status: str
    number: str
    error: str


class HandoverRow(Schema):
    id: int
    source: str
    target: str
    role: str  # source — моя работа у другого, target — я замещаю, пусто — чужая
    since: datetime
    until: date | None
    over: bool


class DayOut(Schema):
    sales: bool
    # Плитки в виде панели «Отчёты»: key, kind, value (деньги приходят строкой).
    money: list[dict[str, Any]] | None = None
    exchange: Exchange | None = None
    # Беды (D-246): диск, копия базы, служба заданий, сертификат, сводка, экран — владельцу; сайт не
    # отдаёт заявки — тому, у кого есть раздел «Сайт».
    troubles: list[Trouble] | None = None
    risk: int | None = None
    dialogs: Dialogs | None = None
    drafts: int | None = None
    # Диалоги, где сообщение человека или агента не ушло (T62).
    stuck: int | None = None
    # Ответы 1С по актам сверки, которые человек просил и ещё не видел (T62).
    acts: list[ActRow] | None = None
    papers: list[PaperRow] | None = None
    # Лист ожидания (S35): товар пришёл, клиенту ещё не сообщили.
    arrived: int | None = None
    # Вопросы клиентов о товаре, которого нет (S80).
    asks: int | None = None
    # Решение по претензии принято, а клиент о нём не знает (D-257).
    answers: list[Answer] | None = None
    # Задачи бухгалтерии на закуп (S65).
    purchases: int | None = None
    # Товары, которых ждут клиенты, а закуп ещё не ответил (D-312).
    supply: int | None = None
    # Что закупить: первые товары панели «Отчётов» — закупщику.
    to_buy: ToBuy | None = None
    # Проверка оплат (T32): строки без отметки и обещания на сегодня.
    payments: int | None = None
    load: list[LoadRow] | None = None
    # Работа, переданная на время: отпуск, болезнь (D-302).
    handovers: list[HandoverRow] | None = None
    approvals: Approvals | None = None
    # Месяц без плана (T62, круг 77): тому, кто составляет план.
    plan_missing: date | None = None
    agent: AgentDay | None = None
    missing: list[MissingRow] | None = None
    missing_days: int | None = None
    waiting: int | None = None
    funnel: Funnel | None = None


@router.get("", response=DayOut)
@require_section("my_day")
def today(request):
    return service.day(request.user)
