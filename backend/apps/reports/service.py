"""Раздел «Отчёты»: панели по ролям. Данные берёт у модулей через их service.py."""

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone

from apps.accounts import service as accounts
from apps.accounts.models import Role
from apps.accounts.permissions import has_action, sections_of, sees_stock
from apps.agent import service as agent
from apps.audit.service import record
from apps.catalog import service as catalog
from apps.channels import service as channels
from apps.clients import service as clients
from apps.deals import funnels
from apps.deals import service as deals
from apps.demand import service as demand
from apps.ledger import service as ledger
from apps.onec import service as onec
from apps.orders import service as orders
from apps.payments import service as payments
from apps.plans import service as plans
from apps.pricelists import service as pricelists
from apps.printing import service as printing
from config.bases import Base
from config.errors import ApiProblem

from . import bonus as bonus_rules
from . import forecast as fc
from . import metrics as m
from .models import Analysis

# Панель → роли (вкладка «Отчёты и прогнозы»). Владелец платформы видит все панели.
PANELS = {
    # «Мои показатели»: менеджер видит свои отгрузки, лиды и долги (вкладка «Роли и экраны»).
    "mine": {Role.MANAGER, Role.TEAM_LEAD},
    "sales": {Role.TEAM_LEAD, Role.SALES_HEAD, Role.DIRECTOR, Role.PLATFORM_OWNER},
    "debts": {Role.DIRECTOR, Role.ACCOUNTANT, Role.PLATFORM_OWNER},
    "clients": {Role.SALES_HEAD, Role.DIRECTOR, Role.PLATFORM_OWNER},
    "chat": {Role.TEAM_LEAD, Role.SALES_HEAD, Role.PLATFORM_OWNER},
    "marketing": {Role.MARKETER, Role.SALES_HEAD, Role.DIRECTOR, Role.PLATFORM_OWNER},
    # S50: «Компания» — директор; «Товары» — РОП и закуп (S65); «Качество данных» —
    # администратор системы, то есть владелец платформы.
    "company": {Role.DIRECTOR, Role.PLATFORM_OWNER},
    "products": {Role.SALES_HEAD, Role.DIRECTOR, Role.PURCHASER, Role.PLATFORM_OWNER},
    "quality": {Role.PLATFORM_OWNER},
    # S52: «Работа с клиентами» — отработанные клиенты и звонки (ответы отделов: первый набор).
    "work": {Role.TEAM_LEAD, Role.SALES_HEAD, Role.DIRECTOR, Role.PLATFORM_OWNER},
    # S57: прогноз компании — директор, РОП; закуп по прогнозу спроса — РОП и менеджеры по закупу.
    "forecast": {Role.SALES_HEAD, Role.DIRECTOR, Role.PLATFORM_OWNER},
    "purchase": {Role.SALES_HEAD, Role.DIRECTOR, Role.PURCHASER, Role.PLATFORM_OWNER},
    # A-033: «Сверка с 1С» — бухгалтерия и руководство видят расхождения CRM и 1С после обмена.
    "reconcile": {Role.ACCOUNTANT, Role.SALES_HEAD, Role.DIRECTOR, Role.PLATFORM_OWNER},
    # T10: «Оплаты из 1С» — оплаты 1С за период и заказы, что ждут оплату. Менеджер видит свои.
    "payments": {
        Role.MANAGER,
        Role.TEAM_LEAD,
        Role.ACCOUNTANT,
        Role.SALES_HEAD,
        Role.DIRECTOR,
        Role.PLATFORM_OWNER,
    },
    # S53: выполнение плана месяца и бонус по людям.
    "plan": {Role.TEAM_LEAD, Role.SALES_HEAD, Role.DIRECTOR, Role.PLATFORM_OWNER},
    # S60: «Рынок» — сегменты клиентов, закуп в месяц и потенциал роста.
    "market": {Role.MARKETER, Role.SALES_HEAD, Role.DIRECTOR, Role.PLATFORM_OWNER},
    # S54: «Агенты» — 8 показателей; РОП разбирает ответы агента, директор их видит.
    "agents": {Role.SALES_HEAD, Role.DIRECTOR, Role.PLATFORM_OWNER},
}
# Фильтр «режим документов» есть у панелей с заказами.
DOCS_PANELS = ("sales", "debts", "clients", "company", "products", "market")
# Панели на сегодня: период на них не влияет.
UNDATED_PANELS = ("debts", "quality", "forecast", "purchase", "reconcile")
# Строк таблицы на экране: таблица сама называет предел в «limit». Экран пишет, сколько строк не
# показано, Excel получает все (T62).
TABLE_ROWS = 300
TOP_CLIENTS = 10
TOP_PRODUCTS = 10
GROUP_BARS = 12
OTHER = "_other"
# Товар без движения: продажи за год до конца периода, но без отгрузок за 90 дней.
STILL_DAYS = 90
YEAR_DAYS = 365
DOCS = ("", "with", "without")
MAX_DAYS = 731
ACTIVE_DAYS = 30


def panels_of(user) -> list[str]:
    """Панели роли. Раздел «Отчёты» убран — панелей нет, в том числе на экране дня (S97)."""
    if "reports" not in sections_of(user):
        return []
    return [name for name, roles in PANELS.items() if user.role in roles]


def setup(user) -> dict:
    today = timezone.localdate()
    return {"panels": panels_of(user), "docs_panels": list(DOCS_PANELS),
            "undated_panels": list(UNDATED_PANELS), "today": today,
            "export": has_action(user, "reports.export")}  # fmt: skip


def headline(user) -> list[dict]:
    """Числа главного экрана (S47): долги для панели «Долги»; отгрузки месяца, тот же
    период прошлого месяца и прогноз — если у роли есть и панель «Продажи»."""
    panels = panels_of(user)
    if "debts" not in panels:
        return []
    today = timezone.localdate()
    tiles = []
    if "sales" in panels:
        start = today.replace(day=1)
        outlook = orders.shipped_between(fc.outlook_start(today), today)
        shipped = m.shipped_sum([row for row in outlook if row["shipped_on"] >= start])
        before = (start - timedelta(days=1)).replace(day=1)
        last_day = before + timedelta(days=min(today.day, (start - before).days) - 1)
        tiles += [
            _tile("shipped_sum", shipped),
            _tile("month_before", m.shipped_sum(orders.shipped_between(before, last_day))),
            _tile("forecast", fc.month_forecast(fc.by_day(outlook), today)),
        ]
    debts = orders.open_debts()
    return tiles + [
        _tile("debt", m.shipped_sum(debts)),
        _tile("overdue", m.overdue(debts, today)),
        _tile("debt_orders", len(debts)),
    ]


def _period(start: date | None, end: date | None) -> tuple[date, date]:
    today = timezone.localdate()
    end = end or today
    start = start or end.replace(day=1)
    if start > end or (end - start).days > MAX_DAYS:
        raise ApiProblem(422, "bad_period")
    return start, end


def _card(client_id: int) -> int | None:
    """Карточка клиента для ссылки. У контрагента 1С без карточки номер с минусом: ссылки нет."""
    return client_id if client_id > 0 else None


def _tile(key, value) -> dict:
    return {"key": key, "kind": m.CATALOG[key], "value": value}


# Первая колонка называет строку: на телефоне она — заголовок карточки, на компьютере закреплена.
# В таблице с клиентом это клиент: «54» и 100 раз «Отгружен без накладной» никого не называли.
def _columns(*keys) -> list[dict]:
    # Сумма долга по сроку (age_0_30 и др.) — деньги, как сам долг.
    return [
        {"key": key, "kind": "money" if key.startswith("age_") else m.CATALOG.get(key, "text")}
        for key in keys
    ]


def _history(start, end, docs) -> list[dict]:
    """Отгрузки для оттока, XYZ, ценности и когорт: 2 года до конца периода, но не позже
    начала периода минус срок «потерянного».

    Клиент, ушедший в начале длинного периода, сделал последнюю отгрузку за срок ритма
    до начала периода: она должна попасть в выборку."""
    lost_days = deals.rhythm_config()["lost_days"]
    since = min(end - timedelta(days=MAX_DAYS - 1), start - timedelta(days=lost_days))
    return orders.shipped_between(since, end, docs=docs)


def _churned(history, start, end) -> dict[int, dict]:
    return m.churned(history, start, end, deals.rhythm_config()["lost_days"])


def _losses(found, start, end) -> dict:
    """Причины отказов лидов: РОП видел число, а не причину (T62, круг 94)."""
    return {"key": "lead_losses", "columns": _columns("reason", "lost_leads", "share"),
            "rows": m.losses(found, start, end)}  # fmt: skip


def _sales(start, end, docs) -> dict:
    shipped = orders.shipped_between(start, end, docs=docs)
    window = orders.shipped_between(end - timedelta(days=ACTIVE_DAYS - 1), end, docs=docs)
    firsts = orders.first_shipments(docs=docs)
    found = deals.report_leads(start, end)
    gone = _churned(_history(start, end, docs), start, end)
    replies = m.first_replies(channels.report_messages(start, end))
    by_owner = defaultdict(lambda: {"orders": [], "deals": [], "new": set(), "gone": 0,
                                    "replies": []})  # fmt: skip
    names = {}
    for row in shipped:
        by_owner[row["owner_id"]]["orders"].append(row)
        names[row["owner_id"]] = row["owner"]
    for owner, found_new in m.new_by_owner(shipped, firsts).items():
        by_owner[owner]["new"] = found_new
    for row in found:
        by_owner[row["owner_id"]]["deals"].append(row)
        names.setdefault(row["owner_id"], row["owner"])
    for row in gone.values():
        by_owner[row["owner_id"]]["gone"] += 1
        names.setdefault(row["owner_id"], row["owner"])
    for row in replies:
        by_owner[row["author_id"]]["replies"].append(row)
        names.setdefault(row["author_id"], row["author"])
    rows = []
    for owner, part in by_owner.items():
        own_leads = m.leads(part["deals"], start, end)
        rows.append({
            "owner": names.get(owner) or "",
            "shipped_orders": len(part["orders"]),
            "shipped_sum": m.shipped_sum(part["orders"]),
            "avg_check": m.avg_check(part["orders"]),
            "new_clients": len(part["new"]),
            "churned": part["gone"],
            "leads": len(own_leads),
            "won": sum(1 for row in own_leads if row["result"] == "won"),
            "conversion": m.conversion(part["deals"], start, end),
            "first_reply": m.first_reply(part["replies"]),
        })  # fmt: skip
    rows.sort(key=lambda row: (-row["shipped_sum"], row["owner"]))
    period_leads = m.leads(found, start, end)
    return {
        "tiles": [
            _tile("shipped_sum", m.shipped_sum(shipped)),
            _tile("shipped_orders", len(shipped)),
            _tile("avg_check", m.avg_check(shipped)),
            _tile("new_clients", m.new_clients(shipped, firsts, start, end)),
            _tile("churned", len(gone)),
            _tile("active_base", m.active_base(window)),
            _tile("first_reply", m.first_reply(replies)),
            _tile("leads", len(period_leads)),
            _tile("conversion", m.conversion(found, start, end)),
            _tile("deal_days", m.deal_days(found, start, end)),
        ],
        "tables": [
            {
                "key": "managers",
                "columns": _columns(
                    "owner",
                    "shipped_orders",
                    "shipped_sum",
                    "avg_check",
                    "new_clients",
                    "churned",
                    "leads",
                    "won",
                    "conversion",
                    "first_reply",
                ),
                "rows": rows,
            },
            _losses(found, start, end),
        ],  # fmt: skip
        "bars": [],
    }


def _onec_debts(debts) -> list[dict]:
    """Клиенты, которые должны по 1С (T71): рядом — долг по заказам CRM. Разница — старый долг,
    продажа мимо CRM или оплата, которую CRM ещё не видит. Аванс клиента — не долг: без строки."""
    book = {client: sums for client, sums in ledger.debts().items() if max(sums.values()) > 0}
    if not book:
        return []
    own: dict[int, Decimal] = defaultdict(Decimal)
    for row in debts:
        own[row["client_id"]] += row["total"]
    names = clients.names(book)
    owners = {**deals.client_owners(book), **orders.client_owners(book)}
    people = {row["id"]: row["name"] for row in accounts.staff()}
    second = any(Base.SECOND in sums for sums in book.values())
    rows = [
        {"client": names.get(client, ""), "client_id": client,
         "owner": people.get(owners.get(client), ""), "crm_debt": own[client],
         "onec_debt": sums.get(Base.MAIN),
         **({"onec_debt_second": sums.get(Base.SECOND)} if second else {})}
        for client, sums in book.items()
    ]  # fmt: skip
    rows.sort(key=lambda row: (-max(book[row["client_id"]].values()), row["client"]))
    columns = [
        "client",
        "owner",
        "crm_debt",
        "onec_debt",
        *(["onec_debt_second"] if second else []),
    ]
    return [{"key": "onec_debts", "columns": _columns(*columns), "rows": rows}]


def _debts(docs) -> dict:
    today = timezone.localdate()
    debts = orders.open_debts(docs=docs)
    by_owner = defaultdict(list)
    names = {}
    for row in debts:
        by_owner[row["owner_id"]].append(row)
        names[row["owner_id"]] = row["owner"]
    rows = []
    for owner, part in by_owner.items():
        ages = m.debt_ages(part, today)
        rows.append({"owner": names.get(owner) or "", "debt_orders": len(part),
                     "debt": m.shipped_sum(part), "overdue": m.overdue(part, today),
                     **{f"age_{age}": value for age, value in ages.items()}})  # fmt: skip
    rows.sort(key=lambda row: (-row["debt"], row["owner"]))
    # Долг и просрочка по клиентам (A-032): тот же расчёт, что у менеджеров.
    by_client = defaultdict(list)
    for row in debts:
        by_client[row["client_id"]].append(row)
    # client_id в строке любой таблицы: имя клиента на экране открывает его карточку (T62).
    rows_by_client = []
    for client_id, part in by_client.items():
        ages = m.debt_ages(part, today)
        rows_by_client.append({"client": part[0]["client"], "client_id": client_id,
                        "owner": part[0]["owner"] or "",
                        "debt_orders": len(part), "debt": m.shipped_sum(part),
                        "overdue": m.overdue(part, today),
                        **{f"age_{age}": value for age, value in ages.items()}})  # fmt: skip
    rows_by_client.sort(key=lambda row: (-row["debt"], row["client"]))
    ages = m.debt_ages(debts, today)
    return {
        "tiles": [
            _tile("debt", m.shipped_sum(debts)),
            _tile("overdue", m.overdue(debts, today)),
            _tile("debt_orders", len(debts)),
        ],
        "tables": [
            {
                "key": "managers",
                "columns": _columns(
                    "owner",
                    "debt_orders",
                    "debt",
                    "overdue",
                    *(f"age_{age}" for age in m.DEBT_AGES),
                ),
                "rows": rows,
            },
            {
                "key": "clients",
                "columns": _columns(
                    "client",
                    "owner",
                    "debt_orders",
                    "debt",
                    "overdue",
                    *(f"age_{age}" for age in m.DEBT_AGES),
                ),
                "rows": rows_by_client,
            },
            # 1С не делит долг на «с документами» и «без»: с отбором таблицы нет.
            *([] if docs else _onec_debts(debts)),
        ],  # fmt: skip
        "bars": [
            {
                "key": "debt_ages",
                "kind": "money",
                "items": [{"key": age, "value": ages[age]} for age in m.DEBT_AGES],
            }
        ],  # fmt: skip
    }


def _clients(start, end, docs) -> dict:
    shipped = orders.shipped_between(start, end, docs=docs)
    window = orders.shipped_between(end - timedelta(days=ACTIVE_DAYS - 1), end, docs=docs)
    history = _history(start, end, docs)
    gone = _churned(history, start, end)
    churn = m.churn(history, gone, start, deals.rhythm_config()["lost_days"])
    classes = m.xyz(history, end)
    values = m.client_value(history, end)
    grades = m.abc(shipped)
    counts = deals.rhythm_counts()
    summary = []
    for grade, _limit in m.ABC_LIMITS:
        part = [row for row in grades if row["grade"] == grade]
        summary.append({"key": grade, "value": sum((row["sum"] for row in part), Decimal(0)),
                        "count": len(part)})  # fmt: skip
    return {
        "tiles": [
            _tile("active_base", m.active_base(window)),
            _tile("top10_share", m.top10_share(grades)),
            _tile("churned", len(gone)),
            _tile("churn", churn),
        ],
        "tables": [
            {
                "key": "top",
                "columns": _columns(
                    "client", "grade", "xyz", "shipped_sum", "share", "client_value"
                ),
                "rows": [
                    {
                        "client": row["client"],
                        "client_id": _card(row["client_id"]),
                        "grade": row["grade"],
                        "xyz": classes.get(row["client_id"], ""),
                        "shipped_sum": row["sum"],
                        "share": row["share"],
                        "client_value": values.get(row["client_id"]),
                    }
                    for row in grades
                ],
                "limit": 20,
            },
            {
                "key": "cohorts",
                "columns": _columns(
                    "cohort", "cohort_size", *(f"month_{n}" for n in m.COHORT_MONTHS)
                ),
                "rows": m.cohorts(history, orders.first_shipments(docs=docs), end),
            },
        ],  # fmt: skip
        "bars": [
            {"key": "abc", "kind": "money", "items": summary},
            {
                "key": "xyz",
                "kind": "count",
                "items": [
                    {"key": name, "value": sum(1 for grade in classes.values() if grade == name)}
                    for name in ("X", "Y", "Z")
                ],
            },  # fmt: skip
            {
                "key": "rhythm",
                "kind": "count",
                "items": [
                    {"key": status, "value": counts[status]} for status in funnels.RHYTHM_STATUSES
                ],
            },
        ],  # fmt: skip
    }


def _chat(start, end) -> dict:
    messages = channels.report_messages(start, end)
    replies = m.first_replies(messages)
    open_dialogs = m.unanswered(messages)
    dialogs = {row["dialog_id"]: row for row in messages}
    ordered = orders.clients_ordered(start, end)
    with_order = {key for key, row in dialogs.items() if row["client_id"] in ordered}
    by_channel = defaultdict(lambda: {"dialogs": set(), "replies": []})
    names = {}
    for row in messages:
        by_channel[row["channel_id"]]["dialogs"].add(row["dialog_id"])
        names[row["channel_id"]] = row["channel"]
    for row in replies:
        by_channel[row["channel_id"]]["replies"].append(row)
    rows = [{"channel": names[key], "dialogs": len(part["dialogs"]),
             "replies": len(part["replies"]), "first_reply": m.first_reply(part["replies"]),
             "unanswered": len(part["dialogs"] & open_dialogs)}
            for key, part in by_channel.items()]  # fmt: skip
    rows.sort(key=lambda row: (-row["dialogs"], row["channel"]))
    return {
        "tiles": [
            _tile("first_reply", m.first_reply(replies)),
            _tile("unanswered", len(open_dialogs)),
            _tile("dialogs", len(dialogs)),
            _tile("dialogs_with_order", m.percent(len(with_order), len(dialogs))),
        ],
        "tables": [
            {
                "key": "channels",
                "columns": _columns("channel", "dialogs", "replies", "first_reply", "unanswered"),
                "rows": rows,
            }
        ],  # fmt: skip
        "bars": [],
    }


def _marketing(start, end) -> dict:
    found = deals.report_leads(start, end)
    period = m.leads(found, start, end)
    by_source = defaultdict(list)
    for row in period:
        by_source[row["source"] or "other"].append(row)
    rows = [{"source": source, "leads": len(part),
             "won": sum(1 for row in part if row["result"] == "won"),
             "conversion": m.conversion(part, start, end)}
            for source, part in by_source.items()]  # fmt: skip
    rows.sort(key=lambda row: (-row["leads"], row["source"]))
    return {
        "tiles": [
            _tile("leads", len(period)),
            _tile("won", sum(1 for row in period if row["result"] == "won")),
            _tile("conversion", m.conversion(found, start, end)),
        ],
        "tables": [
            {
                "key": "sources",
                "columns": _columns("source", "leads", "won", "conversion"),
                "rows": rows,
            },
            _losses(found, start, end),
        ],  # fmt: skip
        "bars": [
            {
                "key": "sources",
                "kind": "count",
                "items": [{"key": row["source"], "value": row["leads"]} for row in rows],
            }
        ],  # fmt: skip
    }


def _mine_plan(facts, mine) -> list[dict]:
    """План продавца: утверждён ли он, цель по сумме и цель по новым клиентам. Правку РОП он до
    решения директора не видит (D-346)."""
    tiles = [_tile("plan_sum", mine["plan_sum"]), _tile("completion", mine["completion"])]
    if mine["plan_new"] is not None:
        tiles += [_tile("plan_new", mine["plan_new"]), _tile("new_clients", mine["new_clients"])]
    elif mine["plan_sum"] is None:
        return tiles
    status = facts["targets"]["status"]
    return [_tile("plan_status", "approved" if status == "changed" else status), *tiles]


def _mine(user, start, end) -> dict:
    """Свои показатели: только заказы и сделки сотрудника."""
    today = timezone.localdate()

    def own(rows):
        return [row for row in rows if row["owner_id"] == user.pk]

    shipped = own(orders.shipped_between(start, end))
    window = own(orders.shipped_between(end - timedelta(days=ACTIVE_DAYS - 1), end))
    found = own(deals.report_leads(start, end))
    debts = own(orders.open_debts())
    done, rang = _work_parts(start, end)
    facts = _month_facts(end)
    mine = _person_plan(facts, user.pk)
    return {
        "tiles": [
            _tile("shipped_sum", m.shipped_sum(shipped)),
            _tile("shipped_orders", len(shipped)),
            _tile("avg_check", m.avg_check(shipped)),
            _tile("active_base", m.active_base(window)),
            _tile("leads", len(m.leads(found, start, end))),
            _tile("conversion", m.conversion(found, start, end)),
            _tile("debt", m.shipped_sum(debts)),
            _tile("overdue", m.overdue(debts, today)),
            _tile("clients_worked", len(done[user.pk]["clients"])),
            _tile("calls_not_returned", rang["people"][user.pk]["calls_not_returned"]),
            *_mine_plan(facts, mine),
            _tile("bonus", mine["bonus"]["total"] if mine["bonus"] else None),
        ],
        "tables": [
            {
                "key": "bonus",
                "columns": _columns("part", "base", "rate", "new_count", "amount", "bonus_note"),
                "rows": _bonus_rows(mine["bonus"]),
            }
        ],
        "bars": [],
    }


def _month_forecast(today, docs) -> Decimal:
    return fc.month_forecast(fc.by_day(orders.shipped_between(fc.outlook_start(today), today,
                                                              docs=docs)), today)  # fmt: skip


MARKET_GROUPS = 3
# Средний месяц: 365 дней ÷ 12.


def _market(start, end, docs) -> dict:
    """Рынок (S60): сегменты клиентов по индустриям, закуп в месяц, что берут, потенциал."""
    shipped = orders.shipped_between(start, end, docs=docs)
    lines = orders.shipped_lines(start, end, docs=docs)
    people = clients.market_rows()
    cards = {row["id"]: row for row in people}
    segment_of = pricelists.client_segments(people)
    sums: dict[int, Decimal] = defaultdict(Decimal)
    for row in shipped:
        sums[row["client_id"]] += row["total"] or Decimal(0)
    months = max(Decimal((end - start).days + 1) / pricelists.MONTH_DAYS, Decimal(1))
    found = m.market(sums, segment_of, months)
    groups = []
    for segment in (row["segment"] for row in found["segments"]):
        part = [line for line in lines if segment_of.get(line["client_id"], "") == segment]
        groups += [{"segment": segment, "group": row["group"], "shipped_sum": row["shipped_sum"],
                    "share": row["share"]} for row in m.by_group(part)[:MARKET_GROUPS]]  # fmt: skip
    gaps = [{"client": cards[row["client_id"]]["name"], "city": cards[row["client_id"]]["city"],
             **{key: row[key] for key in ("client_id", "segment", "month_now", "month_q3", "gap")}}
            for row in found["gaps"]]  # fmt: skip
    segments = found["segments"]
    return {
        "tiles": [
            _tile("clients_total", len(people)),
            _tile("segmented_share", found["segmented_share"]),
            _tile("buyers", sum(row["buyers"] for row in segments)),
            _tile("shipped_sum", sum((row["shipped_sum"] for row in segments), Decimal(0))),
            _tile("lift", sum((row["lift"] for row in segments), Decimal(0))),
            _tile(
                "sleeping_potential",
                sum((row["sleeping_potential"] for row in segments), Decimal(0)),
            ),
        ],  # fmt: skip
        "tables": [
            {
                "key": "market_segments",
                "columns": _columns(
                    "segment",
                    "clients",
                    "buyers",
                    "shipped_sum",
                    "month_avg",
                    "month_q3",
                    "lift",
                    "sleeping_potential",
                ),
                "rows": segments,
            },
            {
                "key": "market_groups",
                "columns": _columns("segment", "group", "shipped_sum", "share"),
                "rows": groups,
            },
            {
                "key": "market_gaps",
                "columns": _columns("client", "city", "segment", "month_now", "month_q3", "gap"),
                "rows": gaps,
            },
        ],  # fmt: skip
        "bars": [],
    }


TOP_MARGIN = 30
TOP_LOW_MARGIN = 10
MARGIN_COLUMNS = ("revenue_1c", "cost_1c", "margin_1c", "margin_share")


def _margin_lines(start, end, docs) -> list[dict] | None:
    """Строки продаж 1С для маржи (S58, D-103). Все продажи — книга 1С (при 2 базах вторая,
    T38), «с документами» — официальная база. «Без документов» 1С отдельно не ведёт: маржи 1С
    нет. До первого чтения продаж 1С маржи тоже нет: нет нулей."""
    if docs == "without" or not ledger.has_sales():
        return None
    return ledger.sales_lines(start, end, docs=docs)


def _margin_tiles(sold, start, end, docs) -> list[dict]:
    if sold is None:
        return []
    found = m.margin(sold)
    unknown = m.without_cost(sold)
    return [_tile(key, found[key]) for key in MARGIN_COLUMNS] + [
        *([_tile("no_cost_1c", unknown)] if unknown else []),
        _tile("bought_1c", ledger.bought_between(start, end, docs=docs)),
    ]


def _margin_table(key, sold, field, rows, limit=TABLE_ROWS) -> list[dict]:
    if sold is None:
        return []
    first = ("product", "group", "sold_qty") if field == "product" else (field,)
    return [{"key": key, "columns": _columns(*first, *MARGIN_COLUMNS), "rows": rows,
             "limit": limit}]  # fmt: skip


def _company(start, end, docs) -> dict:
    """Компания (директор): выручка, прогноз месяца, главные клиенты и товары, долги, маржа 1С."""
    today = timezone.localdate()
    sold = _margin_lines(start, end, docs)
    shipped = orders.shipped_between(start, end, docs=docs)
    window = orders.shipped_between(end - timedelta(days=ACTIVE_DAYS - 1), end, docs=docs)
    lines = orders.shipped_lines(start, end, docs=docs)
    debts = orders.open_debts(docs=docs)
    grades = m.abc(shipped)
    groups = m.by_group(lines)
    return {
        "tiles": [
            _tile("shipped_sum", m.shipped_sum(shipped)),
            _tile("shipped_orders", len(shipped)),
            _tile("avg_check", m.avg_check(shipped)),
            _tile(
                "new_clients", m.new_clients(shipped, orders.first_shipments(docs=docs), start, end)
            ),
            _tile("active_base", m.active_base(window)),
            _tile("forecast", _month_forecast(today, docs)),
            _tile("debt", m.shipped_sum(debts)),
            _tile("overdue", m.overdue(debts, today)),
            _tile("top10_share", m.top10_share(grades)),
            *_margin_tiles(sold, start, end, docs),
        ],  # fmt: skip
        "tables": [
            {
                "key": "top",
                "columns": _columns("client", "grade", "shipped_sum", "share"),
                "rows": [
                    {
                        "client": row["client"],
                        "client_id": _card(row["client_id"]),
                        "grade": row["grade"],
                        "shipped_sum": row["sum"],
                        "share": row["share"],
                    }
                    for row in grades
                ],
                "limit": TOP_CLIENTS,
            },
            {
                "key": "products",
                "columns": _columns("product", "group", "shipped_sum", "share", "buyers"),
                "rows": m.top_products(lines),
                "limit": TOP_PRODUCTS,
            },
            *_margin_table("margin_groups", sold, "group", m.margin_by(sold or [], "group")),
            *_margin_table(
                "margin_clients",
                sold,
                "client",
                m.margin_by(sold or [], "client"),
                TOP_CLIENTS,
            ),
        ],  # fmt: skip
        "bars": [_group_bars(groups)],
    }


def _group_bars(groups) -> dict:
    items = [{"key": row["group"], "value": row["shipped_sum"]} for row in groups]
    return {"key": "groups", "kind": "money", "items": m.fold(items, GROUP_BARS, OTHER)}


def _products(start, end, docs) -> dict:
    """Товары (РОП и закуп): продажи по группам, скидки, упущенный спрос, товары без движения,
    маржа 1С по товарам."""
    lines = orders.shipped_lines(start, end, docs=docs)
    sold = _margin_lines(start, end, docs)
    by_product = m.margin_by(sold or [], "product")
    # Упущенный спрос: отметки склада «Товара нет» и отказы клиентов с причиной (S35, D-141).
    missing = orders.missing_between(start, end, docs=docs) + demand.lost_between(
        start, end, docs=docs
    )
    last = orders.last_shipments(end - timedelta(days=YEAR_DAYS - 1), end, docs=docs)
    groups = m.by_group(lines)
    given = m.discount(lines)
    lost = m.lost(missing)
    still = m.still(last, end, STILL_DAYS)
    by_owner = defaultdict(list)
    names = {}
    for row in lines:
        by_owner[row["owner_id"]].append(row)
        names[row["owner_id"]] = row["owner"]
    discounts = [{"owner": names[owner], **m.discount(part)} for owner, part in by_owner.items()]
    discounts = [row for row in discounts if row["discount_lines"]]
    discounts.sort(key=lambda row: (-row["discount_sum"], row["owner"]))
    return {
        "tiles": [
            _tile("shipped_sum", sum((row["amount"] or Decimal(0) for row in lines), Decimal(0))),
            _tile("discount_sum", given["discount_sum"]),
            _tile("discount_share", given["discount_share"]),
            _tile("lost_sum", lost["lost_sum"]),
            _tile("lost_lines", lost["lost_lines"]),
            _tile("lost_clients", lost["lost_clients"]),
            _tile("still_products", len(still)),
            *_margin_tiles(sold, start, end, docs),
        ],
        "tables": [
            {
                "key": "groups",
                "columns": _columns("group", "shipped_sum", "share", "products_sold", "buyers"),
                "rows": groups,
            },
            {
                "key": "lost",
                "columns": _columns(
                    "product", "group", "lost_clients", "lost_lines", "lost_quantity", "lost_sum"
                ),
                "rows": m.lost_by_product(missing),
            },
            {
                "key": "lost_reasons",
                "columns": _columns(
                    "reason", "lost_clients", "lost_lines", "lost_quantity", "lost_sum"
                ),
                "rows": m.lost_by_reason(missing),
            },
            {
                "key": "discounts",
                "columns": _columns("owner", "discount_lines", "discount_sum", "discount_share"),
                "rows": discounts,
            },
            {
                "key": "still",
                "columns": _columns("product", "group", "last_shipped"),
                "rows": still,
            },
            *_margin_table("margin_products", sold, "product", by_product, TOP_MARGIN),
            *_margin_table("margin_low", sold, "product", m.low_margin(by_product), TOP_LOW_MARGIN),
        ],
        "bars": [_group_bars(groups)],
    }


# --- Бонус по сетке (S59, D-105) --------------------------------------------------------------

HISTORY_START = date(2000, 1, 1)
MAX_SIMULATE_MONTHS = 24


def _sequence(docs) -> tuple[dict, dict]:
    """Покупки клиента по порядку (клиент, документ, день): день первой покупки клиента и номер
    каждой покупки — 1, 2, 3…"""
    first, seq, count = {}, {}, defaultdict(int)
    for client, doc, day in docs:
        first.setdefault(client, day)
        count[client] += 1
        seq[doc] = count[client]
    return first, seq


def _crm_source(start, end) -> dict:
    history = orders.shipped_between(HISTORY_START, end)
    # Покупки до CRM — из 1С: старый покупатель не даёт бонус «за нового клиента» (D-248).
    first, seq = _sequence((("c", row["client_id"]), ("s" if row["from_onec"] else "o", row["id"]),
                            row["shipped_on"]) for row in history)  # fmt: skip
    shipped = [{"owner_id": row["owner_id"], "client": ("c", row["client_id"]),
                "doc": ("o", row["id"]), "day": row["shipped_on"], "amount": row["total"]}
               for row in history
               if row["shipped_on"] >= start and not row["from_onec"]]  # fmt: skip
    paid = [{"owner_id": row["owner_id"], "client": ("c", row["client_id"]),
             "doc": ("o", row["id"]), "day": row["paid_on"], "amount": row["total"]}
            for row in orders.paid_between(start, end)]  # fmt: skip
    # Покупка от оплат засчитана в день, когда заказ стал и отгружен, и оплачен.
    sent = {row["id"]: row["shipped_on"] for row in history if not row["from_onec"]}
    settled = [{"owner_id": row["owner_id"], "client": ("c", row["client_id"]),
                "doc": ("o", row["id"]), "day": max(row["paid_on"], sent[row["id"]]),
                "amount": row["total"]}
               for row in orders.paid_between(HISTORY_START, end) if row["id"] in sent]  # fmt: skip
    return {"rows": {"shipped": shipped, "paid": paid, "settled": settled}, "first": first,
            "seq": seq}  # fmt: skip


def _client_key(client_id, party_id):
    return ("c", client_id) if client_id else ("p", party_id)


def _onec_source(start, end) -> dict:
    """Продажи 1С по документам: выручка без НДС и маржа документа. Менеджер — владелец
    последнего заказа клиента в CRM, иначе последней сделки. Без карточки — без менеджера."""
    first, seq = _sequence((_client_key(client, party), ("s", sale), day)
                           for sale, client, party, day in ledger.sale_docs(end))  # fmt: skip
    docs: dict = {}
    for line in ledger.sales_lines(start, end):
        doc = docs.setdefault(line["sale_id"], {
            "client_id": line["client_id"], "client": _client_key(line["client_id"],
                                                                  line["party_id"]),
            "doc": ("s", line["sale_id"]), "day": line["day"], "revenue": Decimal(0),
            "margin": Decimal(0)})  # fmt: skip
        doc["revenue"] += line["revenue"]
        doc["margin"] += m.line_margin(line)
    ids = {doc["client_id"] for doc in docs.values() if doc["client_id"]}
    owners = {**deals.client_owners(ids), **orders.client_owners(ids, by_order=True)}
    rows = {"revenue_1c": [], "margin_1c": []}
    for doc in docs.values():
        common = {"owner_id": owners.get(doc["client_id"]), "client": doc["client"],
                  "doc": doc["doc"], "day": doc["day"]}  # fmt: skip
        rows["revenue_1c"].append({**common, "amount": doc["revenue"]})
        rows["margin_1c"].append({**common, "amount": doc["margin"]})
    return {"rows": rows, "first": first, "seq": seq}


def _bonus_source(start, end, bases: set[str]) -> dict:
    """Строки баз бонуса за период и покупки клиентов: только источники, что нужны правилам."""
    empty = {"rows": {}, "first": {}, "seq": {}}
    crm = _crm_source(start, end) if bases & {"shipped", "paid"} else empty
    onec = _onec_source(start, end) if bases & {"revenue_1c", "margin_1c"} else empty
    rows = {base: [] for base in (*bonus_rules.SOURCE, "settled")}
    rows.update(crm["rows"])
    rows.update(onec["rows"])
    if "shipped" not in crm["rows"]:  # порог плана всегда смотрит отгрузки CRM
        rows["shipped"] = _crm_source(start, end)["rows"]["shipped"]
    return {"rows": rows, "first": {"crm": crm["first"], "1c": onec["first"]},
            "seq": {"crm": crm["seq"], "1c": onec["seq"]}}  # fmt: skip


def _month_data(source: dict, month, until, people) -> dict:
    """Данные 1 месяца для расчёта бонуса: строки с 1-го числа по until, цели плана."""
    rows = {base: [row for row in found if month <= row["day"] <= until]
            for base, found in source["rows"].items()}  # fmt: skip
    own = defaultdict(Decimal)
    for row in rows["shipped"]:
        own[row["owner_id"]] += row["amount"] or Decimal(0)
    goals = plans.targets(month)["people"]
    targets = {owner: goal["shipped_sum"] for owner, goal in goals.items()
               if goal.get("shipped_sum")}  # fmt: skip
    return {"rows": rows, "first": source["first"], "seq": source["seq"], "targets": targets,
            "own_shipped": dict(own), "people": people}  # fmt: skip


def _bonus_of(month, until) -> dict | None:
    """Бонус месяца по сетке, что действует в этом месяце. Нет сетки — None."""
    grid = plans.grid_for(month)
    if grid is None:
        return None
    bases = {rule["base"] for rule in grid["rules"]}
    data = _month_data(_bonus_source(month, until, bases), month, until,
                       {row["id"] for row in accounts.staff()})  # fmt: skip
    return {"grid": grid["name"], "people": bonus_rules.month_bonus(grid["rules"], data)}


def _month_end(month):
    return (month + timedelta(days=32)).replace(day=1) - timedelta(days=1)


def _months(first, last) -> list:
    found, month = [], first
    while month <= last:
        found.append(month)
        month = (month + timedelta(days=32)).replace(day=1)
    return found


def simulate_bonus(rules: list[dict], first, last) -> dict:
    """Проверка сетки на истории (S59): бонус по каждому месяцу и человеку по новой сетке и по
    сетке, что действовала в том месяце. Текущий месяц — по сегодня."""
    today = timezone.localdate()
    if first.day != 1 or last.day != 1 or first > last or last > today.replace(day=1):
        raise ApiProblem(422, "bad_period")
    months = _months(first, last)
    if len(months) > MAX_SIMULATE_MONTHS:
        raise ApiProblem(422, "bad_period")
    current = {month: plans.grid_for(month) for month in months}
    bases = {rule["base"] for rule in rules}
    for grid in filter(None, current.values()):
        bases |= {rule["base"] for rule in grid["rules"]}
    end = min(today, _month_end(last))
    source = _bonus_source(first, end, bases)
    staff = accounts.staff()
    people = {row["id"] for row in staff}
    names = {row["id"]: row["name"] for row in staff}
    found, totals = [], defaultdict(lambda: {"bonus": Decimal("0.00"), "current": Decimal("0.00")})
    gated, no_plan = any(rule["gate"] for rule in rules), []
    for month in months:
        data = _month_data(source, month, min(today, _month_end(month)), people)
        if gated and not data["targets"]:  # порог плана без плана не пройти: правило даёт 0
            no_plan.append(month)
        fresh = bonus_rules.month_bonus(rules, data)
        grid = current[month]
        before = bonus_rules.month_bonus(grid["rules"], data) if grid else {}
        for person in set(fresh) | set(before):
            new = fresh.get(person, {"total": Decimal("0.00"), "parts": []})
            old = before.get(person, {"total": Decimal("0.00")})
            if not new["total"] and not old["total"]:
                continue
            found.append({"month": month, "owner_id": person, "owner": names.get(person, ""),
                          "bonus": new["total"], "current": old["total"],
                          "grid": grid["name"] if grid else "", "parts": new["parts"]})  # fmt: skip
            totals[person]["bonus"] += new["total"]
            totals[person]["current"] += old["total"]
    missing = {row["owner_id"] for row in found if not row["owner"]}
    if missing:
        extra = {row["id"]: row["name"] for row in accounts.sellers(missing)}
        for row in found:
            row["owner"] = row["owner"] or extra.get(row["owner_id"], "")
    owners = {row["owner_id"]: row["owner"] for row in found}
    summary = [{"owner_id": person, "owner": owners[person], **value}
               for person, value in totals.items()]  # fmt: skip
    summary.sort(key=lambda row: (-row["bonus"], row["owner"]))
    return {
        "months": months,
        "no_plan": no_plan,
        "rows": found,
        "people": summary,
        "total": {
            "bonus": sum((row["bonus"] for row in summary), Decimal("0.00")),
            "current": sum((row["current"] for row in summary), Decimal("0.00")),
        },
    }


def _month_facts(end) -> dict:
    """Факт месяца конца периода по день конца периода, но не позже сегодня: отгрузки,
    новые клиенты, строки по группам, цели плана и бонус по сетке месяца."""
    month = end.replace(day=1)
    until = min(end, timezone.localdate())
    shipped = orders.shipped_between(month, until) if until >= month else []
    lines = orders.shipped_lines(month, until) if until >= month else []
    outlook = orders.shipped_between(fc.outlook_start(until), until)
    return {"month": month, "until": until, "shipped": shipped, "lines": lines,
            "outlook": outlook,
            "new": m.new_by_owner(shipped, orders.first_shipments()),
            "targets": plans.targets(month),
            "bonus": _bonus_of(month, until) if until >= month else None}  # fmt: skip


def month_result(month) -> dict:
    """Итог месяца по продавцам и группам товара: по нему ставят цель следующего месяца. Идущий
    месяц — по сегодня (T62, круг 119)."""
    until = min(_month_end(month), timezone.localdate())
    shipped = orders.shipped_between(month, until) if until >= month else []
    lines = orders.shipped_lines(month, until) if until >= month else []
    new = m.new_by_owner(shipped, orders.first_shipments()) if shipped else {}
    owners = {row["owner_id"] for row in shipped if row["owner_id"]}
    rows = [{"owner_id": owner, "new_clients": len(new.get(owner, ())),
             "shipped_sum": m.shipped_sum([row for row in shipped if row["owner_id"] == owner])}
            for owner in sorted(owners)]  # fmt: skip
    rows += [{"group": row["group"], "shipped_sum": row["shipped_sum"]}
             for row in m.by_group(lines) if row["group"]]  # fmt: skip
    return {"month": month, "rows": rows}


def _person_plan(facts, owner) -> dict:
    """План, факт и бонус 1 человека за месяц. Нет сетки бонусов в этом месяце — бонуса нет."""
    goal = facts["targets"]["people"].get(owner, {})
    own = [row for row in facts["shipped"] if row["owner_id"] == owner]
    fact = m.shipped_sum(own)
    new = len(facts["new"].get(owner, ()))
    found = facts["bonus"]
    bonus = None
    if found is not None:
        bonus = found["people"].get(owner, {"parts": [], "total": Decimal("0.00")})
    done = m.completion(fact, goal.get("shipped_sum"))
    return {
        "plan_sum": goal.get("shipped_sum"),
        "shipped_sum": fact,
        "completion": done,
        "forecast": fc.month_forecast(
            fc.by_day([row for row in facts["outlook"] if row["owner_id"] == owner]), facts["until"]
        ),  # fmt: skip
        "plan_new": goal.get("new_clients"),
        "new_clients": new,
        "bonus": bonus,
    }


def _plan_target(goals) -> Decimal:
    """Цель отгрузок месяца: сумма целей людей."""
    return sum((goal.get("shipped_sum") or 0 for goal in goals["people"].values()), Decimal(0))


def _plan(end) -> dict:
    """Выполнение плана месяца: по людям и по группам товара, каждый день."""
    facts = _month_facts(end)
    goals = facts["targets"]
    owners = set(goals["people"]) | {row["owner_id"] for row in facts["shipped"]}
    names = {row["owner_id"]: row["owner"] for row in facts["shipped"]}
    names.update({row["id"]: row["name"] for row in accounts.sellers(owners)})
    rows = []
    for owner in owners:
        part = _person_plan(facts, owner)
        rows.append({"owner": names.get(owner, ""), **{key: part[key] for key in (
            "plan_sum", "shipped_sum", "completion", "forecast", "plan_new", "new_clients")},
            "bonus": part["bonus"]["total"] if part["bonus"] else None})  # fmt: skip
    rows.sort(key=lambda row: (-(row["plan_sum"] or 0), -row["shipped_sum"], row["owner"]))
    fact = m.shipped_sum(facts["shipped"])
    target = _plan_target(goals)
    sold = {row["group"]: row["shipped_sum"] for row in m.by_group(facts["lines"])}
    groups = [{"group": group, "plan_sum": value, "shipped_sum": sold.get(group, Decimal(0)),
               "completion": m.completion(sold.get(group, Decimal(0)), value)}
              for group, value in sorted(goals["groups"].items())]  # fmt: skip
    return {
        "tiles": [
            _tile("plan_status", goals["status"]),
            _tile("plan_sum", target or None),
            _tile("shipped_sum", fact),
            _tile("completion", m.completion(fact, target)),
            _tile("elapsed", m.elapsed(facts["month"], facts["until"])),
            _tile("forecast", fc.month_forecast(fc.by_day(facts["outlook"]), facts["until"])),
            _tile(
                "plan_new",
                sum((goal.get("new_clients") or 0 for goal in goals["people"].values()), Decimal(0))
                or None,
            ),
            _tile("new_clients", sum(len(found) for found in facts["new"].values())),
        ],  # fmt: skip
        "tables": [
            {
                "key": "plan_people",
                "columns": _columns(
                    "owner",
                    "plan_sum",
                    "shipped_sum",
                    "completion",
                    "forecast",
                    "plan_new",
                    "new_clients",
                    "bonus",
                ),
                "rows": rows,
            },
            {
                "key": "plan_groups",
                "columns": _columns("group", "plan_sum", "shipped_sum", "completion"),
                "rows": groups,
            },
        ],  # fmt: skip
        "bars": [],
    }


def _bonus_rows(found) -> list[dict]:
    """Расчёт бонуса для человека: строка на каждое правило сетки и итог. Правило без имени
    подписано видом правила. Нет сетки — нет строк."""
    if found is None:
        return []
    rows = [{"part": part["name"] or f"rule_{part['kind']}", "base": part["base_value"],
             "rate": part["rate"], "new_count": part["count"], "amount": part["amount"],
             "bonus_note": part["note"]} for part in found["parts"]]  # fmt: skip
    return [*rows, {"part": "bonus_total", "base": None, "rate": None, "new_count": None,
                    "amount": found["total"], "bonus_note": ""}]  # fmt: skip


def _work_parts(start, end):
    messages = channels.report_messages(start, end)
    done = m.worked(messages, deals.report_tasks(start, end), orders.created_between(start, end))
    return done, m.calls(messages)


def _work(start, end) -> dict:
    """Работа с клиентами: отработанные клиенты и звонки WhatsApp по сотрудникам."""
    done, rang = _work_parts(start, end)
    people = rang["people"]
    rows = []
    for person in set(done) | set(people):
        part, call = done[person], people[person]
        rows.append({"owner": part["name"] or call["name"],
                     "clients_worked": len(part["clients"]),
                     "messages_out": part["messages_out"], "tasks_done": part["tasks_done"],
                     "orders_created": part["orders_created"],
                     **{key: call[key] for key in ("calls_in", "calls_missed",
                                                   "calls_not_returned")}})  # fmt: skip
    rows.sort(key=lambda row: (-row["clients_worked"], row["owner"]))

    def total(key):
        return sum(row[key] for row in rows)

    worked_all = set().union(*(part["clients"] for part in done.values()))
    return {
        "tiles": [
            _tile("clients_worked", len(worked_all)),
            _tile("messages_out", total("messages_out")),
            _tile("tasks_done", total("tasks_done")),
            _tile("calls_in", total("calls_in")),
            _tile("calls_missed", total("calls_missed")),
            _tile("calls_not_returned", total("calls_not_returned")),
        ],
        "tables": [
            {
                "key": "managers",
                "columns": _columns(
                    "owner",
                    "clients_worked",
                    "messages_out",
                    "tasks_done",
                    "orders_created",
                    "calls_in",
                    "calls_missed",
                    "calls_not_returned",
                ),
                "rows": rows,
            },
            {
                "key": "not_returned",
                "columns": _columns("client", "channel", "owner", "missed_at"),
                "rows": rang["not_returned"],
            },
        ],  # fmt: skip
        "bars": [],
    }


def _agents(start, end) -> dict:
    """Агенты: 8 показателей вкладки «Агенты и скиллы», по скиллам и по номерам."""
    runs = agent.report_runs(start, end)
    drafts = agent.report_drafts(start, end)
    messages = channels.report_messages(start, end)
    days = orders.order_days(start, end + timedelta(days=m.ORDER_DAYS))
    touched = {row["client_id"] for row in runs if row["client_id"]}
    spoke = {row["client_id"] for row in runs if row["client_id"] and row["status"] == "sent"}
    leads = m.leads(deals.report_leads(start, end), start, end)
    returns = m.leads(deals.report_leads(start, end, funnel="return"), start, end)
    control = [row for row in returns if row["client_id"] not in spoke]
    names = {row["channel_id"]: row["channel"] for row in runs}
    by_channel = m.agent_rows(runs, drafts, "channel_id")
    for row in by_channel:
        row["channel"] = names[row.pop("channel_id")]
    return {
        "tiles": [
            _tile("agent_dialogs", len({row["dialog_id"] for row in runs})),
            _tile("agent_sent", sum(1 for row in runs if row["status"] == "sent")),
            _tile("agent_first_reply", m.agent_first_reply(runs)),
            _tile("fast_share", m.fast_share(messages, channels.new_dialogs(start, end))),
            _tile("drafts_clean", m.drafts_clean(drafts)),
            _tile("handoff_share", m.handoff_share(runs)),
            _tile("lead_to_order", m.ordered_share(leads, touched, days)),
            _tile("return_agent", m.ordered_share(returns, spoke, days)),
            _tile("return_control", m.ordered_share(control, None, days)),
            _tile("complaints", m.complaints(runs)),
            _tile("critical", m.critical(runs)),
            _tile("tokens_per_dialog", m.tokens_per_dialog(runs, drafts)),
        ],
        "tables": [
            {
                "key": "skills",
                "columns": _columns(
                    "skill",
                    "agent_dialogs",
                    "agent_sent",
                    "agent_first_reply",
                    "handoff_share",
                    "drafts_clean",
                    "complaints",
                    "critical",
                    "tokens_per_dialog",
                ),
                "rows": m.agent_rows(runs, drafts, "skill"),
            },
            {
                "key": "agent_channels",
                "columns": _columns(
                    "channel",
                    "agent_dialogs",
                    "agent_sent",
                    "agent_first_reply",
                    "handoff_share",
                    "drafts_clean",
                    "complaints",
                    "critical",
                    "tokens_per_dialog",
                ),
                "rows": by_channel,
            },
        ],  # fmt: skip
        "bars": [],
    }


def _reconcile() -> dict:
    """Сверка CRM и 1С (A-033): документы и суммы заказов, резерв против остатка 1С."""
    found = orders.onec_reconcile()
    docs, stock = found["docs"], found["stock"]
    exchange = onec.exchange_state()
    return {
        "tiles": [
            _tile("exchange", exchange["state"]),
            _tile("no_waybill", sum(row["issue"] == "no_waybill" for row in docs)),
            _tile("not_posted", sum(row["issue"] == "not_posted" for row in docs)),
            _tile("sum_differs", sum(row["issue"] == "sum_differs" for row in docs)),
            _tile("over_stock", len(stock)),
            _tile("sales_apart", len(found["apart"])),
        ],
        "tables": [
            {
                "key": "reconcile_docs",
                "columns": _columns(
                    "client_name", "order", "issue", "number", "crm_sum", "onec_sum"
                ),
                "rows": docs,
            },
            {
                "key": "reconcile_stock",
                "columns": _columns("product", "docs_mode", "reserved", "onec_stock"),
                "rows": stock,
            },
            {
                "key": "reconcile_apart",
                "columns": _columns("client_name", "day", "number", "onec_sum"),
                "rows": found["apart"],
            },
        ],  # fmt: skip
        "bars": [],
    }


def _payments(user, start, end) -> dict:
    """Оплаты (T10, D-167): что пришло в 1С за период, к какому заказу, что ждёт оплату."""
    own = user.pk if user.role == Role.MANAGER else None
    found = payments.view(start, end, owner_id=own)
    pays, waiting = found["payments"], found["waiting"]
    tenge = [row["pay_sum"] for row in pays if row["pay_sum"] is not None]
    abroad = ["pay_abroad"] if len(tenge) < len(pays) else []  # столбец — только когда нужен
    return {
        "tiles": [
            _tile("pay_count", len(pays)),
            _tile("pay_total", sum(tenge, Decimal(0))),
            _tile("pay_matched", sum(bool(row["match"]) for row in pays)),
            _tile("pay_unmatched", sum(not row["match"] for row in pays)),
            _tile("pay_not_marked", sum(bool(row["pay_number"]) for row in waiting)),
            _tile("pay_waiting", len(waiting)),
        ],
        "tables": [
            {
                "key": "payments_list",
                "columns": _columns(
                    "client_name",
                    "day",
                    "pay_kind",
                    "pay_doc",
                    "pay_sum",
                    *abroad,
                    "match",
                    "orders",
                    "pay_state",
                    "purpose",
                ),
                "rows": pays,
            },
            {
                "key": "payments_wait",
                "columns": _columns(
                    "client_name", "order", "crm_sum", "left_sum", "due_on", "pay_number", "pay_day"
                ),
                "rows": waiting,
            },
        ],  # fmt: skip
        "bars": [],
    }


def _quality() -> dict:
    """Качество данных (администратор): карточки клиентов, справочник товаров, обмен с 1С."""
    cards = clients.card_quality()
    goods = catalog.quality()
    exchange = onec.exchange_state()
    hours = m.hours_since(exchange["at"], timezone.now())
    return {
        "tiles": [
            _tile("clients_total", cards["total"]),
            _tile("cards_full", m.percent(cards["full"], cards["total"])),
            _tile("pairs_open", cards["pairs_open"]),
            _tile("buyers_loose", ledger.loose_count()),
            _tile("products_total", goods["products"]),
            _tile("extra_codes", goods["extra_codes"]),
            _tile("no_pack", goods["no_pack"]),
            _tile("no_group", goods["no_group"]),
            _tile("no_price", goods["no_price"]),
            _tile("no_quality", goods["no_quality"]),
            _tile("exchange", exchange["state"]),
            _tile("exchange_hours", hours),
        ],
        "tables": [
            {
                "key": "fields",
                "columns": _columns("field", "filled", "share"),
                "rows": [
                    {"field": field, "filled": count, "share": m.percent(count, cards["total"])}
                    for field, count in cards["fields"].items()
                ],
            },
        ],  # fmt: skip
        "bars": [],
    }


MAX_LABELS = 1000
MAX_LABEL_KEY = 300
MAX_LABEL = 300


def _labels(raw) -> dict[str, str]:
    """Подписи файла от веб-приложения: ключ JSON → строка, с пределом числа и длины."""
    if len(raw) > MAX_LABELS:
        raise ApiProblem(422, "bad_labels")
    for key, value in raw.items():
        if not isinstance(value, str) or len(key) > MAX_LABEL_KEY or len(value) > MAX_LABEL:
            raise ApiProblem(422, "bad_labels")
    return raw


def export(
    user, name: str, *, start=None, end=None, docs: str = "", labels=None, request=None
) -> tuple[bytes, str]:
    """Панель в Excel (S50). Право reports.export проверяет маршрут API.

    Журнал хранит панель, период, режим документов и число строк, не данные."""
    clean = _labels(labels or {})
    data = _whole(user, name, start=start, end=end, docs=docs)
    rows = sum(len(table["rows"]) for table in data["tables"])
    from . import export as report_file  # openpyxl нужен только файлу, не каждому запросу

    body = report_file.build(data, clean, dated=name not in UNDATED_PANELS)
    record("reports.exported", actor=user, request=request,
           data={"panel": name, "start": str(data["start"]), "end": str(data["end"]),
                 "docs": data["docs"], "rows": rows})  # fmt: skip
    title = printing.safe_name(clean.get("title", ""), name)
    return body, f"{title} {data['end']:%d.%m.%Y}.xlsx"


# ---------- Прогноз компании и закуп (S57) ----------

EXPECT_DAYS = 7
ANALYSIS_KIND = "forecast"
# Разбор ИИ: что прислать модели. Имён клиентов в запросе нет: только числа, группы и товары.
ANALYSIS_SYSTEM = (
    "Ты аналитик оптовой компании: сырьё для кондитерских и пекарен, начинки, специи. "
    "Ответь на русском, коротко, по пунктам, с числами из данных. Не придумывай чисел. "
    "Разделы: 1) как идут дела сейчас; 2) прогноз на неделю, месяц, квартал, полгода и год "
    "с оговоркой о точности; 3) что и когда закупить; 4) что убрать, добавить или изменить в "
    "ассортименте; 5) главные риски. Прогноз — правило, не модель: учти его ошибку."
)


def _demand(today, *, stock: bool) -> list[dict]:
    """Спрос по товарам за 12 недель и сколько закупить с учётом остатка 1С (D-205).
    stock=False — человек остатков не видит: «Закупить» считает весь спрос."""
    end = today - timedelta(days=1)
    start = end - timedelta(days=7 * fc.DEMAND_WEEKS - 1)
    lines = orders.shipped_lines(start, end)
    have = catalog.whole_stock({row["product_id"] for row in lines}) if stock else None
    return fc.demand(lines, end, have)


def _forecast() -> dict:
    """Прогноз компании: выручка на 7–365 дней с коридором, месяц, ожидаемые заказы, группы."""
    today = timezone.localdate()
    end = today - timedelta(days=1)
    history = orders.shipped_between(end - timedelta(days=fc.HISTORY_DAYS), today)
    days = fc.by_day(history)
    first = min(days) if days else None
    last = today + timedelta(days=EXPECT_DAYS - 1)
    expected = fc.expected(deals.expected_rhythms(today, last), fc.checks(history))
    return {
        "tiles": [
            _tile("forecast", fc.month_forecast(days, today)),
            _tile("forecast_error", fc.error(days, end)),
            _tile("expected_orders", len(expected)),
            _tile(
                "expected_sum",
                sum((row["avg_check"] or Decimal(0) for row in expected), Decimal(0)),
            ),  # fmt: skip
            _tile("risk_clients", deals.risk_count()),
        ],
        "tables": [
            {
                "key": "horizons",
                "columns": _columns("horizon", "forecast_sum", "forecast_low", "forecast_high"),
                "rows": fc.revenue(days, end, first),
            },
            {
                "key": "groups_ahead",
                "columns": _columns(
                    "group", "sum_4w", "products", "products_up", "products_down"
                ),  # fmt: skip
                "rows": fc.group_trends(_demand(today, stock=False)),
                "limit": GROUP_BARS,
            },
            {
                "key": "expected",
                "columns": _columns(
                    "client", "city", "expected_on", "interval_days", "avg_check"
                ),  # fmt: skip
                "rows": expected,
            },
        ],
        "bars": [],
    }


def _purchase(*, stock: bool) -> dict:
    """Закуп по прогнозу спроса: количество на 4–12 недель, остаток 1С, к заказу с запасом, рост
    и падение, последняя закупка 1С: цена без НДС, поставщик, день. Товар, которого хватает,
    стоит в конце: закупщик сначала видит, что заказать. stock — видит ли человек остаток:
    правило то же, что в «Товарах» (sees_stock)."""
    rows = _demand(timezone.localdate(), stock=stock)
    bought = ledger.last_purchases()
    units = catalog.units_of([row["product_id"] for row in rows])
    waits = demand.waiting_sums()
    for row in rows:
        last = bought.get(row["product_id"], {})
        # Без единицы «Закупить 36» не говорило, 36 кг это или 36 мешков (T62, круг 74).
        row.update(unit=units.get(row["product_id"], ""), last_price=last.get("price"),
                   supplier=last.get("supplier", ""), waiting_qty=waits.get(row["product_id"]),
                   last_day=last.get("day"))  # fmt: skip
    count = defaultdict(int)
    for row in rows:
        count[row["signal"]] += 1
    rising = [row for row in rows if row["signal"] in ("up", "new")]
    falling = [row for row in rows if row["signal"] in ("down", "stopped")]
    trend_columns = _columns("product", "group", "sum_4w", "trend", "signal")
    to_buy = sorted(rows, key=lambda row: not row["order_qty"])
    return {
        "tiles": [
            _tile("products", len(rows)),
            _tile("products_up", count["up"]),
            _tile("products_new", count["new"]),
            _tile("products_down", count["down"]),
            _tile("products_stopped", count["stopped"]),
        ],
        "tables": [
            {
                "key": "purchase",
                "columns": _columns(
                    "product",
                    "order_qty",
                    "unit",
                    "stock_qty",
                    "waiting_qty",
                    "signal",
                    "trend",
                    "week_qty",
                    "qty_4w",
                    "qty_8w",
                    "qty_12w",
                    "group",
                    "last_price",
                    "supplier",
                    "last_day",
                ),  # fmt: skip
                "rows": to_buy,
            },
            {"key": "rising", "columns": trend_columns, "rows": rising},
            {"key": "falling", "columns": trend_columns, "rows": falling},
        ],
        "bars": [],
    }


def to_buy(user, limit: int) -> dict | None:
    """Что закупить — для экрана дня закупщика: сколько товаров и первые из них (T62, круг 74).
    Порядок и числа — как в панели «Что закупить». Нет панели у роли — None."""
    if "purchase" not in panels_of(user):
        return None
    rows = _purchase(stock=sees_stock(user))["tables"][0]["rows"]
    rows = [row for row in rows if row["order_qty"]]
    return {"count": len(rows), "rows": rows[:limit]}


def _need_forecast(user) -> None:
    if user.role not in PANELS["forecast"]:
        raise ApiProblem(403, "forbidden")


def _analysis_out(row: Analysis | None) -> dict:
    if row is None:
        return {"text": "", "day": None, "made_at": None, "made_by": ""}
    who = (row.made_by.get_full_name() or row.made_by.email) if row.made_by else ""
    return {"text": row.text, "day": row.day, "made_at": row.made_at, "made_by": who}


def analysis(user) -> dict:
    """Разбор ИИ за сегодня. Нет разбора — пустой текст: человек просит его кнопкой."""
    _need_forecast(user)
    return _analysis_out(Analysis.objects.select_related("made_by")
                         .filter(day=timezone.localdate()).first())  # fmt: skip


def _margin_recent() -> list[dict]:
    """Строки продаж 1С за 12 недель по вчера — для разбора ИИ. Нет продаж 1С — пусто."""
    end = timezone.localdate() - timedelta(days=1)
    return _margin_lines(end - timedelta(days=7 * fc.DEMAND_WEEKS - 1), end, "") or []


def _analysis_prompt(data: dict, buy: dict, sold: list[dict]) -> str:
    """Числа для модели: плитки, горизонты, группы, товары с ростом и падением, маржа 1С по
    группам и товарам. Без клиентов."""
    tiles = {tile["key"]: tile["value"] for tile in data["tiles"] + buy["tiles"]}
    tables = {table["key"]: table["rows"] for table in data["tables"] + buy["tables"]}
    lines = [f"Сегодня {timezone.localdate():%d.%m.%Y}. Валюта — тенге."]
    lines += [f"{key}: {value}" for key, value in tiles.items()]
    lines.append("Прогноз выручки (дней: сумма, коридор 80 %):")
    lines += [f"- {row['horizon']}: {row['forecast_sum']} ({row['forecast_low']}–"
              f"{row['forecast_high']})" for row in tables["horizons"]]  # fmt: skip
    lines.append("Группы товара, прогноз 4 недель:")
    ahead = tables["groups_ahead"][:GROUP_BARS]
    lines += [f"- {row['group'] or 'без группы'}: {row['sum_4w']}, рост {row['products_up']}, "
              f"падение {row['products_down']}" for row in ahead]  # fmt: skip
    for key, title in (("rising", "Спрос растёт"), ("falling", "Спрос падает или стоп")):
        lines.append(f"{title}:")
        lines += [f"- {row['product']} ({row['group']}): {row['trend']} %, {row['signal']}"
                  for row in tables[key][:15]]  # fmt: skip
    lines.append("К закупу на срок поставки и 4 недели запаса (товар: количество):")
    lines += [f"- {row['product']}: {row['order_qty']} {row['unit']}".rstrip()
              for row in tables["purchase"][:20]]  # fmt: skip
    if sold:
        lines.append("Маржа 1С за 12 недель по группам (выручка без НДС, маржа, доля маржи %):")
        lines += [f"- {row['group'] or 'без группы'}: {row['revenue_1c']}, {row['margin_1c']}, "
                  f"{row['margin_share']}" for row in m.margin_by(sold, "group")
                  if row["margin_1c"] is not None]  # fmt: skip
        if unknown := m.without_cost(sold):
            lines.append(f"Выручка без себестоимости в 1С, маржа по ней неизвестна: {unknown}")
        lines.append("Самая низкая доля маржи 1С (товар: доля %):")
        low = m.low_margin(m.margin_by(sold, "product"))[:TOP_LOW_MARGIN]
        lines += [f"- {row['product']}: {row['margin_share']}" for row in low]
    return "\n".join(lines)


def make_analysis(user, *, request=None) -> dict:
    """Разбор ИИ по кнопке: прогноз и закуп уходят модели числами, ответ хранится 1 день.

    Разбор 1 на всех, кто видит прогноз. Модель получает только «Закупить»: самого остатка и
    спроса, из которых его можно вычислить, в запросе нет."""
    _need_forecast(user)
    text = agent.ask_text(ANALYSIS_KIND, ANALYSIS_SYSTEM,
                          _analysis_prompt(_forecast(), _purchase(stock=True), _margin_recent()),
                          max_tokens=1500)  # fmt: skip
    row, _ = Analysis.objects.update_or_create(
        day=timezone.localdate(), defaults={"text": text, "made_by": user}
    )
    record("reports.analysis", actor=user, request=request, data={"day": str(row.day)})
    return _analysis_out(row)


def morning(day) -> dict:
    """Числа утренней сводки за день (S55, S56): отгрузки, оплаты, лиды, новые клиенты,
    обращения, просроченный долг на сегодня и план месяца по этот день. Числа — из каталога.

    onec_since: обмен с 1С встал раньше конца этого дня, и часть его продаж CRM не знает."""
    since = onec.silent_since()
    shipped = orders.shipped_between(day, day)
    paid = orders.paid_between(day, day)
    facts = _month_facts(day)
    target = _plan_target(facts["targets"])
    fact = m.shipped_sum(facts["shipped"])
    return {
        "shipped_sum": m.shipped_sum(shipped),
        "shipped_orders": len(shipped),
        "paid_sum": m.shipped_sum(paid),
        "paid_orders": len(paid),
        "leads": len(m.leads(deals.report_leads(day, day), day, day)),
        "new_clients": m.new_clients(shipped, orders.first_shipments(), day, day),
        "dialogs": len(channels.new_dialogs(day, day)),
        "overdue": m.overdue(orders.open_debts(), timezone.localdate()),
        "plan_status": facts["targets"]["status"],
        "plan_sum": target or None,
        "plan_fact": fact,
        "plan_completion": m.completion(fact, target),
        "onec_since": since if since and timezone.localdate(since) <= day else None,
    }


def _year_grades(days: int = YEAR_DAYS) -> list[dict]:
    """Классы ABC за N дней до сегодня: 1 расчёт для карточки клиента и сегмента кампаний."""
    end = timezone.localdate()
    return m.abc(orders.turnover(end - timedelta(days=days - 1), end))


def grade_clients(grade: str, days: int) -> set[int]:
    """Клиенты класса ABC по сумме отгрузок за N дней до сегодня: сегмент «Класс A» кампаний."""
    return {row["client_id"] for row in _year_grades(days)
            if row["grade"] == grade and _card(row["client_id"])}  # fmt: skip


def client_class(client_id: int) -> dict:
    """Класс ABC клиента и сумма отгрузок за год. За год не покупал — класса нет."""
    for row in _year_grades():
        if row["client_id"] == client_id:
            return {"grade": row["grade"], "sum": row["sum"]}
    return {"grade": None, "sum": Decimal(0)}


def panel(user, name: str, *, start=None, end=None, docs: str = "") -> dict:
    """Панель для экрана: у длинной таблицы — первые строки и полное число строк «total»."""
    data = _whole(user, name, start=start, end=end, docs=docs)
    tables = [
        {
            "key": table["key"],
            "columns": table["columns"],
            "rows": table["rows"][: table.get("limit", TABLE_ROWS)],
            "total": len(table["rows"]),
        }
        for table in data["tables"]
    ]
    return {**data, "tables": tables}


def _whole(user, name: str, *, start=None, end=None, docs: str = "") -> dict:
    """Панель целиком, все строки таблиц: из неё берут и экран, и Excel."""
    if name not in PANELS:
        raise ApiProblem(404, "not_found")
    if user.role not in PANELS[name]:
        raise ApiProblem(403, "forbidden")
    if docs not in DOCS:
        raise ApiProblem(422, "bad_docs")
    start, end = _period(start, end)
    docs = docs if name in DOCS_PANELS else ""
    if name == "mine":
        data = _mine(user, start, end)
    elif name == "sales":
        data = _sales(start, end, docs)
    elif name == "debts":
        data = _debts(docs)
    elif name == "clients":
        data = _clients(start, end, docs)
    elif name == "chat":
        data = _chat(start, end)
    elif name == "company":
        data = _company(start, end, docs)
    elif name == "products":
        data = _products(start, end, docs)
    elif name == "quality":
        data = _quality()
    elif name == "work":
        data = _work(start, end)
    elif name == "plan":
        data = _plan(end)
    elif name == "agents":
        data = _agents(start, end)
    elif name == "forecast":
        data = _forecast()
    elif name == "purchase":
        data = _purchase(stock=sees_stock(user))
    elif name == "market":
        data = _market(start, end, docs)
    elif name == "reconcile":
        data = _reconcile()
    elif name == "payments":
        data = _payments(user, start, end)
    else:
        data = _marketing(start, end)
    return {"panel": name, "start": start, "end": end, "docs": docs, **data}
