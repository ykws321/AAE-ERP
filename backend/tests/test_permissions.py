import pytest

from apps.accounts.models import Role
from apps.accounts.permissions import require_action, require_section
from apps.audit.service import record
from apps.channels.api import HookAuth
from apps.onec.api import ConnectorAuth
from config.api import api

from .conftest import do_login

URL = "/api/v1/audit"
# Маршруты без раздела. Каждый новый пункт списка — решение в governance/decisions.csv.
# Профиль доступен каждой роли: свой пароль и своя почта (D-030).
# Второй фактор настраивает сам сотрудник до работы в разделах (D-081).
# Свой чат Telegram для сводки (D-098): роль проверяет service.
OPEN_ROUTES = {"/health", "/me", "/account/password", "/account/email", "/account/totp/start",
               "/account/totp/confirm", "/account/totp/off", "/account/telegram",
               "/account/telegram/link", "/account/telegram/unlink",
               "/account/telegram/morning", "/account/logins",
               "/account/logins/close", "/account/views", "/account/faults",
               "/account/guide"}  # fmt: skip
# Маршруты программ: вход по ключу программы, а не по сессии человека.
# Коннектор 1С (D-025) и свой шлюз WhatsApp (D-038).
MACHINE_ROUTES = {
    "/onec/ingest": ConnectorAuth,
    "/onec/finish": ConnectorAuth,
    # Задания записи в 1С (S10): коннектор берёт задание и шлёт итог.
    "/onec/tasks": ConnectorAuth,
    "/onec/tasks/{task_id}": ConnectorAuth,
    # Печатная форма накладной в заказ (S90).
    "/onec/tasks/{task_id}/file": ConnectorAuth,
    # Накладная, которую исправляют в 1С: её нынешние строки (T82).
    "/onec/tasks/{task_id}/look": ConnectorAuth,
    "/onec/acts/{act_id}": ConnectorAuth,
    "/chat/hook": HookAuth,
}
# Право на действие для маршрутов раздела «Сообщения». Первое совпадение по концу пути.
CHAT_ACTIONS = (
    ("/connect", "chat.numbers"),
    ("/refresh", "chat.numbers"),
    ("/qr", "chat.numbers"),
    ("/logout", "chat.numbers"),
    ("/alerts", "chat.numbers"),
)


def test_anonymous_gets_401(client, db):
    response = client.get(URL)
    assert response.status_code == 401
    assert response.json() == {"error": "unauthorized"}


def test_role_without_the_section_gets_403(client, make_user):
    make_user(role=Role.STOREKEEPER)
    do_login(client)
    response = client.get(URL)
    assert response.status_code == 403
    assert response.json() == {"error": "forbidden"}


def test_owner_reads_the_journal_new_first(client, make_user):
    make_user(role=Role.PLATFORM_OWNER)
    do_login(client)
    for number in range(3):
        record("test.event", data={"n": number})
    rows = client.get(URL, {"limit": 2}).json()
    assert [row["data"] for row in rows] == [{"n": 2}, {"n": 1}]
    older = client.get(URL, {"limit": 2, "before": rows[-1]["id"]}).json()
    assert older[0]["data"] == {"n": 0}
    assert older[1]["action"] == "auth.login"


@pytest.mark.parametrize("limit", [0, 101, "many"])
def test_bad_limit_is_refused(client, make_user, limit):
    make_user(role=Role.PLATFORM_OWNER)
    do_login(client)
    response = client.get(URL, {"limit": limit})
    assert response.status_code == 422
    assert response.json() == {"error": "bad_request"}


def test_unknown_section_is_refused_when_the_code_loads():
    with pytest.raises(ValueError):
        require_section("no_such_section")


# Маршрут агента -> раздел и право. Другие маршруты агента: раздел «Сообщения» и chat.work.
AGENT_ROUTES = {
    ("/agent/policy", "POST"): ("console", "console.agent"),
    ("/agent/hours", "POST"): ("console", "console.agent"),
    ("/agent/state", "GET"): ("agent", None),
    ("/agent/stop", "POST"): ("agent", "agent.stop"),
    ("/agent/resume", "POST"): ("agent", "agent.resume"),
    ("/agent/launches", "GET"): ("agent", None),
    ("/agent/launches", "POST"): ("agent", "agent.launch"),
    ("/agent/launches/{launch_id}", "POST"): ("agent", "agent.launch"),
    ("/agent/launches/{launch_id}/state", "POST"): ("agent", "agent.stop"),
    ("/agent/runs", "GET"): ("agent", "agent.review"),
    ("/agent/runs/{run_id}/review", "POST"): ("agent", "agent.review"),
    ("/agent/costs", "GET"): ("agent", "agent.launch"),
    ("/agent/learning", "GET"): ("agent", "agent.review"),
    ("/agent/learning/{channel_id}/study", "POST"): ("agent", "agent.lessons"),
    ("/agent/learning/{channel_id}/digest", "POST"): ("agent", "agent.lessons"),
    ("/agent/lessons", "GET"): ("agent", "agent.review"),
    ("/agent/lessons/{lesson_id}", "POST"): ("agent", "agent.lessons"),
    ("/agent/skills", "GET"): ("agent", None),
    ("/agent/skills", "POST"): ("agent", "agent.skills"),
    ("/agent/skills/{skill_id}", "GET"): ("agent", None),
    ("/agent/skills/{skill_id}/versions", "POST"): ("agent", "agent.skills"),
    ("/agent/skills/versions/{version_id}/probe", "POST"): ("agent", "agent.skills"),
    ("/agent/skills/versions/{version_id}/activate", "POST"): ("agent", "agent.launch"),
    ("/agent/clients/{client_id}/profile", "GET"): ("clients", None),
    ("/agent/clients/{client_id}/profile", "POST"): ("clients", "clients.edit"),
    ("/agent/clients/{client_id}/profile/facts", "POST"): ("clients", "clients.edit"),
    ("/agent/facts/{fact_id}", "POST"): ("clients", "clients.edit"),
}


# Заказы: маршрут -> право. POST без строки в списке требует orders.work.
# GET без строки — только раздел: видимость заказа проверяет service.visible.
ORDER_ACTIONS = {
    ("/orders/products", "GET"): "orders.work",
    ("/orders/clients", "GET"): "orders.work",
    ("/orders/clients/{client_id}/terms", "POST"): "orders.terms",
    ("/orders/{order_id}/decide", "POST"): "orders.approve",
    ("/orders/{order_id}/files", "POST"): "orders.documents",
    ("/orders/{order_id}/onec-sale", "POST"): "orders.onec_sale",
    ("/orders/{order_id}/onec-bill", "POST"): "orders.onec_sale",
    ("/orders/{order_id}/onec-buyer", "POST"): "orders.onec_sale",
    ("/orders/settings/onec-post", "POST"): "orders.onec_post",
    ("/orders/{order_id}/paid", "POST"): "orders.pay",
    ("/orders/{order_id}/unpaid", "POST"): "orders.pay",
    ("/orders/{order_id}/shipped", "POST"): "orders.ship_mark",
    ("/orders/{order_id}/packed", "POST"): "orders.ship",
    ("/orders/{order_id}/apart", "POST"): "orders.ship",
    ("/orders/{order_id}/missing", "POST"): "orders.ship_mark",
    # «Склад работает в CRM» (S65, D-148): РОП, директор, владелец платформы.
    ("/orders/settings/warehouse", "POST"): "orders.settings",
    # Закуп по отметке «Товара нет» (S65, D-147): РОП и менеджеры по закупу.
    ("/orders/purchases", "GET"): "orders.purchase",
    ("/orders/{order_id}/purchase-ordered", "POST"): "orders.purchase",
    ("/orders/{order_id}/purchase-change", "POST"): "orders.purchase",
}


def test_every_route_names_its_section():
    """Новый маршрут без require_section роняет этот тест."""
    checked = 0
    for prefix, router in api._routers:
        for path, path_view in router.path_operations.items():
            for operation in path_view.operations:
                full = f"{prefix}{path}".rstrip("/") or "/"
                checked += 1
                if full in OPEN_ROUTES:
                    continue
                if full in MACHINE_ROUTES:
                    kinds = [type(callback) for callback in operation.auth_callbacks]
                    assert kinds == [MACHINE_ROUTES[full]], f"{full} has no key check"
                    continue
                assert getattr(operation.view_func, "section", None), f"{full} has no section"
                # Агент: черновики видит отдел продаж, настройку меняет владелец платформы.
                # Раздел «Агент»: запуски, «Стоп», журнал. Права — матрица вкладки «Роли и экраны».
                if full.startswith("/agent"):
                    action = getattr(operation.view_func, "action", None)
                    key = (full, "POST" if "POST" in operation.methods else "GET")
                    section, wanted = AGENT_ROUTES.get(key, ("chat", "chat.work"))
                    assert action == wanted, f"{full} must require {wanted}"
                    assert operation.view_func.section == section, f"{full} is not in {section}"
                # Ключи и токены видит и меняет только владелец платформы.
                if full.startswith("/console/secrets"):
                    action = getattr(operation.view_func, "action", None)
                    assert action == "console.secrets", f"{full} has no action"
                    assert operation.view_func.section == "console", f"{full} is not in console"
                # Способ расшифровки голосовых: решает, куда идёт звук клиента.
                if full == "/console/voice":
                    assert operation.view_func.section == "console", f"{full} is not in console"
                    if "POST" in operation.methods:
                        action = getattr(operation.view_func, "action", None)
                        assert action == "console.voice", f"{full} has no action"
                # Раздел «1С» консоли (S63): смотрит консоль, ключ выдаёт и отключает владелец.
                if full.startswith("/console/onec"):
                    assert operation.view_func.section == "console", f"{full} is not in console"
                    action = getattr(operation.view_func, "action", None)
                    wanted = "console.onec" if "POST" in operation.methods else None
                    assert action == wanted, f"{full} must require {wanted}"
                # Очередь фоновых заданий видит только раздел «Консоль платформы».
                if full == "/console/jobs":
                    assert operation.view_func.section == "console", f"{full} is not in console"
                # Раздел «Прайс»: отправка — отдел продаж, история — продажи и директор,
                # индустрии и техкарты — те, кто знает товар. Сборку и файл видит весь раздел.
                if full.startswith("/prices"):
                    action = getattr(operation.view_func, "action", None)
                    assert operation.view_func.section == "prices", f"{full} is not in prices"
                    wanted = None
                    if full in (
                        "/prices/send",
                        "/prices/clients",
                        "/prices/dialogs/{dialog_id}/type",
                    ):
                        wanted = "prices.send"
                    elif full.startswith("/prices/history"):
                        wanted = "prices.history"
                    elif full.startswith(("/prices/industries", "/prices/hints")):
                        wanted = "prices.edit"
                    elif full.startswith("/prices/cards") and "POST" in operation.methods:
                        # Техкарты (S61) смотрит весь раздел, ведут те, кто знает товар.
                        wanted = "prices.edit"
                    assert action == wanted, f"{full} must require {wanted}"
                # Лист ожидания и отказы (S35): раздел «Заказы», отдел продаж.
                # Пары товаров (S80) решает закуп: раздел «Товары», право на замены.
                if full.startswith("/demand"):
                    section, wanted = "orders", "orders.work"
                    if full.startswith("/demand/pairs"):
                        section, wanted = "products", "catalog.substitutes"
                    # Чего ждут клиенты (D-312): отвечает закуп.
                    if full.startswith("/demand/supply"):
                        wanted = "orders.purchase"
                    assert operation.view_func.section == section, f"{full} is not in {section}"
                    action = getattr(operation.view_func, "action", None)
                    assert action == wanted, f"{full} must require {wanted}"
                # Замены товара задаёт закуп (S35).
                if full == "/products/{product_id}/substitutes":
                    action = getattr(operation.view_func, "action", None)
                    assert action == "catalog.substitutes", (
                        f"{full} must require catalog.substitutes"
                    )
                # Раздел «Заказы» (S09): каждое изменение называет действие роли.
                if full.startswith("/orders"):
                    action = getattr(operation.view_func, "action", None)
                    assert operation.view_func.section == "orders", f"{full} is not in orders"
                    method = "POST" if "POST" in operation.methods else "GET"
                    wanted = ORDER_ACTIONS.get((full, method))
                    if wanted is None and method == "POST":
                        wanted = "orders.work"
                    assert action == wanted, f"{full} must require {wanted}"
                # Раздел «Склад»: очереди сборки видит тот, кто отгружает (кладовщик),
                # образцы — тот, кто выдаёт образцы (S44).
                if full.startswith("/stock"):
                    assert operation.view_func.section == "stock", f"{full} is not in stock"
                    action = getattr(operation.view_func, "action", None)
                    wanted = "samples.issue" if full.startswith("/stock/samples") else "orders.ship"
                    assert action == wanted, f"{full} must require {wanted}"
                # Разделы «Образцы» и «Претензии»: каждый маршрут в своём разделе, право
                # действия проверяет модуль.
                if full.startswith("/samples"):
                    assert operation.view_func.section == "samples", f"{full} is not in samples"
                if full.startswith("/claims"):
                    assert operation.view_func.section == "claims", f"{full} is not in claims"
                # Экран дня (S46): блоки по праву роли, маршрут — раздел «Мой день».
                if full.startswith("/today"):
                    assert operation.view_func.section == "my_day", f"{full} is not in my_day"
                # Состояние резервных копий видит только раздел «Консоль платформы».
                if full == "/console/backup":
                    assert operation.view_func.section == "console", f"{full} is not in console"
                # Раздел «Сообщения»: диалоги ведёт отдел продаж, номера ведёт РОП.
                if full.startswith("/chat"):
                    action = getattr(operation.view_func, "action", None)
                    wanted = next((a for end, a in CHAT_ACTIONS if full.endswith(end)), "chat.work")
                    if full.startswith("/chat/channels") and "POST" in operation.methods:
                        wanted = "chat.numbers"
                    assert action == wanted, f"{full} must require {wanted}"
                    assert operation.view_func.section == "chat", f"{full} is not in chat"
                # Каждый маршрут загрузки клиентов требует право на загрузку.
                if full.startswith("/clients/imports"):
                    action = getattr(operation.view_func, "action", None)
                    assert action == "clients.import", f"{full} has no action"
                # Похожие клиенты: ответ — право отдела продаж, поиск — право руководителя.
                if full.startswith("/clients/pairs"):
                    action = getattr(operation.view_func, "action", None)
                    wanted = "clients.merge" if full.endswith("/scan") else "clients.pairs"
                    assert action == wanted, f"{full} has action {action}"
                # Карточка: правка — право отдела продаж, отмена слияния — право руководителя.
                if full in ("/clients", "/clients/{client_id}") and "POST" in operation.methods:
                    assert getattr(operation.view_func, "action", None) == "clients.edit", full
                if full.startswith("/clients/merges"):
                    assert getattr(operation.view_func, "action", None) == "clients.merge", full
                # Сделки: каждый маршрут называет действие. Маркетолог видит клиентов, но не сделки.
                if full.startswith("/deals"):
                    action = getattr(operation.view_func, "action", None)
                    # Передача сделки и всей работы сотрудника — право руководителя (S48).
                    whole = ("/deals/work", "/deals/free", "/deals/handovers")
                    lead = full.endswith("/owner") or full.startswith(whole)
                    wanted = "deals.all" if lead else "deals.work"
                    # Настройку воронок меняет РОП (S24). Читать её может отдел продаж.
                    if full == "/deals/settings" and "POST" in operation.methods:
                        wanted = "deals.settings"
                    assert action == wanted, f"{full} has action {action}"
                # Каждый маршрут раздела «Клиенты», который меняет данные, называет действие.
                if full.startswith("/clients") and "POST" in operation.methods:
                    assert getattr(operation.view_func, "action", None), f"{full} has no action"
    assert checked >= 12
    assert OPEN_ROUTES | set(MACHINE_ROUTES) <= {
        f"{prefix}{path}".rstrip("/") or "/"
        for prefix, router in api._routers
        for path in router.path_operations
    }


def test_unknown_action_is_refused_when_the_code_loads():
    with pytest.raises(ValueError):
        require_action("no.such.action")
