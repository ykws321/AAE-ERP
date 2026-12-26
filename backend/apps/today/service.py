"""Экран дня по роли (вкладка «Роли и экраны», «Экран каждой роли»).

Менеджер: диалоги без ответа, черновики агента на проверку. Руководитель группы и РОП:
нагрузка менеджеров. РОП: согласования, что агент сделал сам и что передал людям, закуп
(упущенный спрос). Директор, «Компания»: продажи, деньги, долги, прогноз, риски,
согласования. Бухгалтер, «Документы и оплаты»: долги и обмен с 1С (S47).
Владелец платформы: беды сервера — диск, копия базы, служба заданий, сертификат (D-246),
сбой экрана у сотрудника (D-365).
Модуль только читает: данные дают модули через свой service.py.
Блок приходит, только если у роли есть право на его данные.
"""

from apps.accounts.permissions import has_action, sections_of
from apps.accounts.roles import SALES
from apps.agent import service as agent
from apps.backups import service as backups
from apps.campaigns import service as campaigns
from apps.channels import service as channels
from apps.claims import service as claims
from apps.clients import service as clients
from apps.deals import service as deals
from apps.demand import service as demand
from apps.faults import service as faults
from apps.jobs import service as jobs
from apps.onec import service as onec
from apps.orders import service as orders
from apps.payments import service as payments
from apps.plans import service as plans
from apps.reports import service as reports
from apps.summary import service as summary
from apps.website import service as website
from config import certificate

# Упущенный спрос: отметки склада «Товара нет» за 30 дней.
MISSING_DAYS = 30
# Сколько товаров к закупу показывает экран дня. Все — в отчёте «Что закупить».
TO_BUY = 5


def day(user) -> dict:
    # Списки сделок и задач — раздел «Клиенты», диалоги — «Сообщения», лист ожидания — «Заказы».
    # Раньше всё держалось на диалогах: без «Сообщений» пропадали и сделки (T62, круг 105).
    sales = user.role in SALES and has_action(user, "deals.work")
    out: dict = {"sales": sales}
    if has_action(user, "chat.work"):
        out["dialogs"] = channels.unanswered(user)
        out["drafts"] = agent.ready_drafts(user)
        out["stuck"] = channels.stuck_count(user)
    if has_action(user, "orders.work"):
        # Лист ожидания (S35): товар пришёл, клиенту ещё не сообщили.
        out["arrived"] = demand.arrived_count(user)
        out["asks"] = demand.asks_count(user)
        # Документ о качестве для заказа: технолог загрузил его или ответил, что не будет (D-310).
        out["papers"] = orders.quality_news(user)
    # Решение по претензии принято, а клиент о нём не знает (D-257).
    if has_action(user, "claims.create"):
        out["answers"] = claims.answers(user)
    if has_action(user, "clients.act"):
        out["acts"] = _acts(user)
    money = reports.headline(user)
    if money:
        out["money"] = money
    if has_action(user, "orders.documents"):
        out["exchange"] = onec.exchange_state()
    seen = sections_of(user)
    if "console" in seen:
        out["troubles"] = [*backups.troubles(), *jobs.troubles(), *certificate.troubles(),
                           *summary.troubles(), *faults.troubles()]  # fmt: skip
    # Заявки с сайта не приходят: это видит и директор, а не только владелец платформы (T62).
    if "site" in seen:
        out["troubles"] = [*out.get("troubles", []), *website.troubles()]
    # Проверка оплат (T32): строки без отметки и обещания на сегодня.
    if has_action(user, "payments.check"):
        out["payments"] = payments.attention(user)
    # Закуп по отметкам «Товара нет» (S65, D-147): РОП и менеджеры по закупу.
    if has_action(user, "orders.purchase"):
        out["purchases"] = orders.purchase_task_count()
        # Лист ожидания закуп не видел: клиент ждал, а товар никто не заказывал (D-312).
        out["supply"] = demand.supply_count()
        # Экран закупщика стоял пустым: что пора заказать, было видно только в «Отчётах» (T62).
        if user.role not in SALES:
            out["to_buy"] = reports.to_buy(user, TO_BUY)
    if sales:
        out["handovers"] = deals.handovers(user)
    if sales and has_action(user, "deals.all"):
        out["load"] = deals.load()
    approvals = {}
    if has_action(user, "campaigns.approve"):
        approvals["campaigns"] = campaigns.waiting_approval()
    if has_action(user, "claims.decide"):
        approvals["claims"] = claims.waiting_decision()
    # Маркетолог сохраняет черновик сайта, а публикует директор: CRM ему об этом не говорила (T62).
    if has_action(user, "site.publish"):
        approvals["site"] = website.waiting()
    # РОП сохраняет план, а утверждает директор: CRM ему об этом не говорила (T62, круг 77).
    if has_action(user, "plans.approve"):
        approvals["plan"] = plans.waiting()
    if has_action(user, "plans.rules"):
        approvals["grids"] = plans.grids_waiting(user)
    if approvals:
        out["approvals"] = approvals
    if has_action(user, "plans.edit"):
        out["plan_missing"] = plans.missing()
    if has_action(user, "agent.review"):
        out["agent"] = agent.day_counts(user)
    if has_action(user, "deals.approve"):
        out["funnel"] = deals.funnel_summary()
        out["risk"] = deals.risk_count()
    # Чего не хватает: данные заказов. Раздел «Заказы» убран — блока нет (S97).
    if has_action(user, "deals.approve") and has_action(user, "orders.approve"):
        out["missing"] = orders.missing_top(MISSING_DAYS)
        out["missing_days"] = MISSING_DAYS
        # Лист ожидания: открытые записи и отметки склада «Товара нет» (S35, D-141).
        out["waiting"] = len(demand.waiting_clients(MISSING_DAYS))
    return out


def _acts(user) -> list[dict]:
    """Ответы 1С по актам сверки, которые этот человек просил и ещё не видел."""
    rows = onec.act_news(user)
    names = clients.names(row.client_id for row in rows)
    return [
        {"id": row.pk, "client_id": row.client_id, "client": names[row.client_id],
         "status": row.status, "number": row.onec_number, "error": row.error}
        for row in rows if row.client_id in names
    ]  # fmt: skip
