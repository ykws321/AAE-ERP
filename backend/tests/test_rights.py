"""Права ролей (T37, D-172): умолчания roles.py с поправками руководителя.

Владелец платформы меняет права всех ролей, кроме своей. Директор и РОП — права менеджера,
руководителя группы и менеджера по закупу, и только в пределах своих прав. Опасные права
меняет только владелец. Отказ раздела проверяет каждый маршрут API."""

import pytest
from django.test import RequestFactory
from django.utils import timezone

from apps.accounts.models import Role, RoleGrant, SectionOff, User
from apps.accounts.permissions import actions_of, menu_of
from apps.accounts.roles import ACTIONS, ALL_SECTIONS, MENU, SECTIONS, actions_for, sections_for
from apps.audit.models import AuditLog
from apps.catalog.models import Product
from apps.clients.models import Client
from apps.orders.models import Order
from config.api import api
from config.errors import ApiProblem

from .conftest import do_login, post_json

RIGHTS = "/api/v1/rights"


def right(client, role, code, allowed, kind="action"):
    return post_json(client, RIGHTS, {"role": role, "kind": kind, "code": code, "allowed": allowed})


@pytest.fixture
def staff(make_user):
    return {
        "owner": make_user(email="owner@example.kz", role=Role.PLATFORM_OWNER),
        "director": make_user(email="boss@example.kz", role=Role.DIRECTOR),
        "head": make_user(email="head@example.kz", role=Role.SALES_HEAD),
        "manager": make_user(email="mgr@example.kz", role=Role.MANAGER),
        "other": make_user(email="mgr2@example.kz", role=Role.MANAGER),
        "lead": make_user(email="lead@example.kz", role=Role.TEAM_LEAD),
    }


def test_without_grants_every_role_keeps_the_defaults(db):
    for role in Role.values:
        user = User(email=f"{role}@example.kz", role=role)
        assert menu_of(user) == MENU[role], role
        assert actions_of(user) == actions_for(role), role


def test_director_turns_off_orders_for_managers_and_turns_them_back(client, staff):
    do_login(client, "boss@example.kz")
    answer = right(client, "manager", "orders", False, kind="section")
    assert answer.status_code == 200, answer.json()
    row = next(item for item in answer.json()["roles"] if item["role"] == "manager")
    orders = next(item for item in row["items"] if item["code"] == "orders")
    assert (orders["allowed"], orders["default"]) == (False, True)
    log = AuditLog.objects.get(action="access.right_changed")
    assert (log.actor_email, log.data) == (
        "boss@example.kz",
        {"role": "manager", "kind": "section", "code": "orders", "allowed": False, "was": True},
    )

    do_login(client, "mgr@example.kz")
    assert "orders" not in client.get("/api/v1/me").json()["menu"]
    assert client.get("/api/v1/orders/list").json() == {"error": "forbidden"}

    do_login(client, "boss@example.kz")
    assert right(client, "manager", "orders", None, kind="section").status_code == 200
    assert not RoleGrant.objects.exists()  # умолчание строку не хранит
    do_login(client, "mgr@example.kz")
    assert "orders" in client.get("/api/v1/me").json()["menu"]
    assert client.get("/api/v1/orders/list").status_code == 200


def test_sales_head_grants_only_own_rights_of_the_led_roles(client, staff):
    do_login(client, "head@example.kz")
    view = client.get(RIGHTS).json()["roles"]
    assert [row["role"] for row in view] == ["manager", "team_lead", "purchaser"]
    items = {item["code"]: item for item in view[0]["items"]}
    # Экран пишет причину: опасное право — владельца, чужое право — нет у РОП.
    assert (items["reports.export"]["editable"], items["reports.export"]["locked"]) == (False, True)
    assert (items["orders.pay"]["editable"], items["orders.pay"]["locked"]) == (False, False)
    assert (items["orders.work"]["editable"], items["orders.work"]["locked"]) == (True, False)
    # Своё право РОП выдаёт руководителю группы.
    assert right(client, "team_lead", "deals.settings", True).status_code == 200
    # Права, которого нет у РОП, он не выдаёт: оплата заказа — бухгалтерия.
    assert right(client, "manager", "orders.pay", True).json() == {"error": "right_not_yours"}
    # Опасное право — только владелец платформы, даже если оно есть у РОП.
    assert right(client, "manager", "reports.export", True).json() == {"error": "right_locked"}
    assert right(client, "manager", "access", True, kind="section").json() == {
        "error": "right_locked"}  # fmt: skip
    # Роль директора и свою роль РОП не настраивает.
    assert right(client, "director", "orders.all", False).json() == {"error": "forbidden"}
    assert right(client, "sales_head", "orders.all", False).json() == {"error": "forbidden"}
    # Выключить РОП может не опасное право роли.
    assert right(client, "purchaser", "orders.purchase", False).status_code == 200
    assert right(client, "manager", "nope.nope", True).json() == {"error": "bad_right"}
    # Закуп по отметке «Товара нет» у РОП есть: он даёт его менеджерам.
    assert right(client, "manager", "orders.purchase", True).status_code == 200
    assert set(RoleGrant.objects.values_list("role", "code", "allowed")) == {
        ("team_lead", "deals.settings", True), ("purchaser", "orders.purchase", False),
        ("manager", "orders.purchase", True)}  # fmt: skip

    do_login(client, "lead@example.kz")
    assert "deals.settings" in client.get("/api/v1/me").json()["actions"]
    # Маршрут с правом действия пускает менеджера по выданному праву.
    do_login(client, "mgr@example.kz")
    assert client.get("/api/v1/orders/purchases").status_code == 200


def test_turned_off_home_screen_leaves_the_rest_of_the_menu(db):
    RoleGrant.objects.create(role="manager", kind="section", code="my_day", allowed=False)
    user = User(email="m@example.kz", role="manager")
    assert menu_of(user) == MENU["manager"][1:]
    assert MENU["manager"][0] == "my_day"


def test_owner_changes_locked_rights_but_not_the_owner_role(client, staff):
    do_login(client, "owner@example.kz")
    roles = {row["role"] for row in client.get(RIGHTS).json()["roles"]}
    assert roles == set(Role.values) - {"platform_owner", "agent"}
    assert right(client, "manager", "reports.export", True).status_code == 200
    assert right(client, "platform_owner", "console", False, kind="section").json() == {
        "error": "forbidden"}  # fmt: skip
    do_login(client, "mgr@example.kz")
    assert "reports.export" in client.get("/api/v1/me").json()["actions"]


def test_director_opens_a_section_the_role_lacks(client, staff):
    do_login(client, "mgr@example.kz")
    assert client.get("/api/v1/site/catalog").json() == {"error": "forbidden"}
    do_login(client, "boss@example.kz")
    assert right(client, "manager", "site", True, kind="section").status_code == 200
    do_login(client, "mgr@example.kz")
    assert "site" in client.get("/api/v1/me").json()["menu"]
    assert client.get("/api/v1/site/catalog").status_code == 200


def test_access_section_given_to_another_role_does_not_let_it_edit_rights(client, staff,
                                                                          make_user):  # fmt: skip
    """Владелец открыл «Доступы» бухгалтеру: права ролей меняют только владелец, директор и
    РОП — проверка роли стоит в сервисе, не только в разделе."""
    make_user(email="acc@example.kz", role=Role.ACCOUNTANT)
    do_login(client, "owner@example.kz")
    assert right(client, "accountant", "access", True, kind="section").status_code == 200
    do_login(client, "acc@example.kz")
    assert client.get(RIGHTS).json() == {"roles": []}
    assert right(client, "manager", "orders.all", True).json() == {"error": "forbidden"}
    assert right(client, "manager", "orders.all", False).json() == {"error": "forbidden"}
    assert set(RoleGrant.objects.values_list("role", "code")) == {("accountant", "access")}


def test_people_without_the_access_section_do_not_see_rights(client, staff):
    for email in ("mgr@example.kz", "lead@example.kz"):
        do_login(client, email)
        assert client.get(RIGHTS).json() == {"error": "forbidden"}
        assert right(client, "manager", "orders.all", True).json() == {"error": "forbidden"}
    assert not RoleGrant.objects.exists()


def test_grant_opens_and_closes_orders_of_other_managers(client, staff):
    cafe = Client.objects.create(name="Проба кафе", name_key="проба кафе", city="Алматы")
    order = Order.objects.create(client=cafe, owner=staff["manager"], stage_at=timezone.now())
    do_login(client, "mgr2@example.kz")
    assert client.get(f"/api/v1/orders/{order.pk}").json() == {"error": "not_found"}

    do_login(client, "boss@example.kz")
    assert right(client, "manager", "orders.all", True).status_code == 200
    do_login(client, "mgr2@example.kz")
    assert client.get(f"/api/v1/orders/{order.pk}").status_code == 200

    do_login(client, "boss@example.kz")
    assert right(client, "manager", "orders.all", None).status_code == 200
    do_login(client, "mgr2@example.kz")
    assert client.get(f"/api/v1/orders/{order.pk}").json() == {"error": "not_found"}


def _operations():
    for prefix, router in api._routers:
        for path, path_view in router.path_operations.items():
            for operation in path_view.operations:
                section = getattr(operation.view_func, "section", None)
                if section:
                    yield f"{prefix}{path}", operation, section


def _refused(operation, user) -> str:
    request = RequestFactory().get("/")
    request.user = user
    try:
        operation.view_func(request)
    except ApiProblem as problem:
        return f"{problem.status} {problem.code}"
    except Exception as problem:  # маршрут пустил человека дальше проверки
        return type(problem).__name__
    return "passed"


def _opens(role, section) -> bool:
    """Маршрут нескольких разделов (D-282) открывает любой из них."""
    sections = {section} if isinstance(section, str) else set(section)
    return bool(sections & set(MENU[role]))


def test_every_route_refuses_every_role_without_its_section(db):
    """Матрица «роль × маршрут»: роль без раздела получает 403 на каждом маршруте раздела."""
    checked = 0
    for role in Role.values:
        user = User(email=f"{role}@example.kz", role=role, totp_on=timezone.now())
        for full, operation, section in _operations():
            if _opens(role, section):
                continue
            assert _refused(operation, user) == "403 forbidden", (role, full)
            checked += 1
    print("пар маршрут и роль без раздела:", checked)
    assert checked > 500


def test_every_route_refuses_every_role_without_its_action(db):
    """Роль с разделом, но без действия маршрута получает 403 до работы маршрута."""
    checked = 0
    for role in Role.values:
        user = User(email=f"{role}@example.kz", role=role, totp_on=timezone.now())
        for full, operation, section in _operations():
            action = getattr(operation.view_func, "action", None)
            if not _opens(role, section) or not action or role in ACTIONS[action]:
                continue
            assert _refused(operation, user) == "403 forbidden", (role, full, action)
            checked += 1
    print("пар маршрут и роль без действия:", checked)
    assert checked > 100


def test_turned_off_section_refuses_every_route_of_it(db):
    RoleGrant.objects.create(role="manager", kind="section", code="orders", allowed=False)
    user = User(email="m@example.kz", role="manager")
    routes = [operation for full, operation, section in _operations() if section == "orders"]
    assert len(routes) > 20
    assert {_refused(operation, user) for operation in routes} == {"403 forbidden"}


def test_old_grant_of_a_removed_right_opens_nothing(db):
    RoleGrant.objects.create(role="manager", kind="section", code="no_such_section", allowed=True)
    RoleGrant.objects.create(role="manager", kind="action", code="no.such", allowed=True)
    user = User(email="m@example.kz", role="manager")
    assert menu_of(user) == MENU["manager"]
    assert actions_of(user) == actions_for("manager")


# --- Разделы человека (S97) ---


def sections_url(user):
    return f"/api/v1/users/{user.pk}/sections"


def off(client, user, code, allowed=False):
    return post_json(client, sections_url(user), {"code": code, "allowed": allowed})


def test_owner_hides_a_section_from_one_person_and_returns_it(client, staff):
    do_login(client, "owner@example.kz")
    answer = off(client, staff["director"], "orders")
    assert answer.status_code == 200, answer.json()
    shown = {row["code"]: row["allowed"] for row in answer.json()["items"]}
    assert shown["orders"] is False
    assert set(shown) == set(MENU["director"])  # показаны разделы роли, не все разделы
    log = AuditLog.objects.get(action="access.section_changed")
    assert log.object_id == str(staff["director"].pk)
    assert log.data == {"code": "orders", "allowed": False}

    do_login(client, "boss@example.kz")
    assert client.get("/api/v1/orders/list").json() == {"error": "forbidden"}
    menu = client.get("/api/v1/me").json()["menu"]
    assert menu == [code for code in MENU["director"] if code != "orders"]

    do_login(client, "owner@example.kz")
    assert off(client, staff["director"], "orders", allowed=True).status_code == 200
    assert not SectionOff.objects.exists()
    do_login(client, "boss@example.kz")
    assert client.get("/api/v1/orders/list").status_code == 200
    assert AuditLog.objects.filter(action="access.section_changed").count() == 2


def test_section_is_hidden_from_that_person_only(client, staff):
    do_login(client, "owner@example.kz")
    assert off(client, staff["manager"], "clients").status_code == 200
    assert "clients" not in menu_of(User.objects.get(pk=staff["manager"].pk))
    assert "clients" in menu_of(User.objects.get(pk=staff["other"].pk))


def test_same_answer_twice_changes_nothing(client, staff):
    do_login(client, "owner@example.kz")
    for _ in range(2):
        assert off(client, staff["manager"], "clients").status_code == 200
    assert off(client, staff["other"], "clients", allowed=True).status_code == 200
    assert SectionOff.objects.count() == 1
    assert AuditLog.objects.filter(action="access.section_changed").count() == 1


def test_person_never_gets_more_than_the_role(client, staff):
    do_login(client, "owner@example.kz")
    for allowed in (True, False):
        answer = off(client, staff["manager"], "console", allowed=allowed)
        assert (answer.status_code, answer.json()) == (409, {"error": "section_not_in_role"})
    assert off(client, staff["manager"], "no_such").json() == {"error": "bad_right"}
    assert not SectionOff.objects.exists()


def test_section_turned_off_for_the_role_stays_off_for_the_person(client, staff):
    do_login(client, "owner@example.kz")
    assert right(client, "manager", "orders", False, kind="section").status_code == 200
    codes = [row["code"] for row in client.get(sections_url(staff["manager"])).json()["items"]]
    assert "orders" not in codes
    assert off(client, staff["manager"], "orders", allowed=True).status_code == 409


def test_last_section_stays(client, staff, make_user):
    cashier = make_user(email="cash@example.kz", role=Role.CASHIER)
    do_login(client, "owner@example.kz")
    assert off(client, cashier, "audit").status_code == 200
    answer = off(client, cashier, "payments")
    assert (answer.status_code, answer.json()) == (409, {"error": "last_section"})
    assert menu_of(User.objects.get(pk=cashier.pk)) == ["payments"]


@pytest.mark.parametrize("email", ["boss@example.kz", "head@example.kz"])
def test_only_the_platform_owner_sets_sections_of_a_person(client, staff, email):
    do_login(client, email)
    assert client.get(sections_url(staff["manager"])).json() == {"error": "forbidden"}
    assert off(client, staff["manager"], "orders").json() == {"error": "forbidden"}
    assert not SectionOff.objects.exists()


def test_owner_and_agent_accounts_are_not_limited(client, staff, make_user):
    second = make_user(email="owner2@example.kz", role=Role.PLATFORM_OWNER)
    agent = make_user(email="agent@example.kz", role=Role.AGENT)
    do_login(client, "owner@example.kz")
    for user in (staff["owner"], second, agent):
        answer = off(client, user, "access")
        assert (answer.status_code, answer.json()) == (409, {"error": "sections_not_for_role"})
    assert client.get("/api/v1/users/999999/sections").status_code == 404


def test_hidden_section_refuses_every_route_of_it(db, make_user):
    user = make_user(email="m9@example.kz", role=Role.MANAGER)
    SectionOff.objects.create(user=user, code="orders")
    user = User.objects.get(pk=user.pk)
    routes = [operation for full, operation, section in _operations() if section == "orders"]
    assert len(routes) > 20
    assert {_refused(operation, user) for operation in routes} == {"403 forbidden"}


def test_every_action_belongs_to_a_section_of_its_role():
    """Право без раздела не работает (S97): у каждой роли по умолчанию есть раздел её действий."""
    for action, roles in ACTIONS.items():
        assert sections_for(action) <= set(ALL_SECTIONS), action
        for role in roles:
            assert sections_for(action) & SECTIONS[role], (action, role)


def test_action_works_only_with_its_section(db, make_user):
    manager = make_user(email="m9@example.kz", role=Role.MANAGER)
    SectionOff.objects.create(user=manager, code="orders")
    keeper = make_user(email="k9@example.kz", role=Role.STOREKEEPER)
    SectionOff.objects.create(user=keeper, code="orders")
    manager, keeper = User.objects.get(pk=manager.pk), User.objects.get(pk=keeper.pk)
    assert not [action for action in actions_of(manager) if action.startswith("orders.")]
    assert "clients.edit" in actions_of(manager)
    # Отгрузка есть и в «Складе»: хватает 1 раздела из 2.
    assert "orders.ship" in actions_of(keeper)
    # Раздел выключен для всей роли (T37): действий раздела тоже нет.
    RoleGrant.objects.create(role=Role.TEAM_LEAD, kind="section", code="orders", allowed=False)
    lead = make_user(email="l9@example.kz", role=Role.TEAM_LEAD)
    assert "orders.work" not in actions_of(lead)


@pytest.mark.parametrize(
    ("role", "section", "keys"),
    [
        (Role.DIRECTOR, "reports", {"money"}),
        (Role.DIRECTOR, "clients", {"funnel", "risk", "missing", "missing_days", "waiting"}),
        (Role.DIRECTOR, "orders", {"missing", "missing_days", "waiting"}),
        (Role.ACCOUNTANT, "payments", {"payments"}),
        (Role.ACCOUNTANT, "orders", {"exchange"}),
        (Role.PURCHASER, "orders", {"purchases"}),
        (Role.SALES_HEAD, "agent", {"agent"}),
        (Role.SALES_HEAD, "chat", {"dialogs", "drafts", "stuck"}),
        (Role.SALES_HEAD, "orders", {"arrived", "asks", "papers"}),
        (Role.SALES_HEAD, "clients", {"load", "handovers", "funnel", "risk"}),
    ],
)
def test_day_screen_hides_the_numbers_of_a_hidden_section(client, make_user, role, section, keys):
    user = make_user(email="day@example.kz", role=role)
    do_login(client, "day@example.kz")

    def shown():
        day = client.get("/api/v1/today").json()
        return {key for key, value in day.items() if value is not None and key != "sales"}

    before = shown()
    assert keys <= before  # блоки есть, пока раздел открыт
    SectionOff.objects.create(user=user, code=section)
    assert not keys & shown()


@pytest.mark.parametrize("role", [Role.MANAGER, Role.TEAM_LEAD, Role.SALES_HEAD])
@pytest.mark.parametrize("section", ["chat", "orders", "clients"])
def test_day_lists_of_deals_follow_their_own_section(client, make_user, role, section):
    """Без «Сообщений» с экрана дня пропадали сделки и задачи, а без «Клиентов» экран их просил
    и показывал отказ (T62, круг 105): списки дня открывает раздел «Клиенты», а не чат."""
    user = make_user(email="day@example.kz", role=role)
    do_login(client, "day@example.kz")
    lists = "/api/v1/deals/my-day"
    assert client.get("/api/v1/today").json()["sales"] is True
    SectionOff.objects.create(user=user, code=section)
    day = client.get("/api/v1/today").json()
    # Что экран дня спросит дальше, то этому человеку открыто.
    assert day["sales"] is (section != "clients")
    assert (client.get(lists).status_code == 200) is day["sales"]
    for key, path in (("arrived", "/demand/waiting"), ("asks", "/demand/asks")):
        assert (client.get(f"/api/v1{path}").status_code == 200) is (day[key] is not None), key


def test_hidden_section_is_not_reached_through_another_account(client, staff):
    do_login(client, "owner@example.kz")
    assert off(client, staff["director"], "orders").status_code == 200
    do_login(client, "boss@example.kz")
    manager, refused = staff["manager"], {"error": "section_not_yours"}
    person = {"email": "helper@example.kz", "password": "Dlinnyi-parol-2026", "role": "manager"}
    assert post_json(client, "/api/v1/users", person).json() == refused
    assert not User.objects.filter(email="helper@example.kz").exists()
    url = f"/api/v1/users/{manager.pk}"
    was = User.objects.get(pk=manager.pk).password
    answer = post_json(client, f"{url}/password", {"password": "Dlinnyi-parol-2026"})
    assert (answer.status_code, answer.json()) == (403, refused)
    assert User.objects.get(pk=manager.pk).password == was
    assert post_json(client, f"{url}/second-factor", {}).json() == refused
    # Сотрудник без этого раздела — можно. Поднять его до роли с разделом — нельзя.
    person |= {"email": "content@example.kz", "role": "marketer"}
    made = post_json(client, "/api/v1/users", person)
    assert made.status_code == 200, made.json()
    raised = User.objects.get(email="content@example.kz")
    assert post_json(client, f"/api/v1/users/{raised.pk}", {"role": "manager"}).json() == refused
    raised.refresh_from_db()
    assert raised.role == "marketer"
    # Раздел вернули — руководитель снова ведёт сотрудников.
    do_login(client, "owner@example.kz")
    assert off(client, staff["director"], "orders", allowed=True).status_code == 200
    do_login(client, "boss@example.kz")
    answer = post_json(client, f"{url}/password", {"password": "Dlinnyi-parol-2026"})
    assert answer.status_code == 200, answer.json()


def test_section_removed_from_the_role_is_not_reached_through_another_account(client, staff):
    """То же для раздела, снятого у всей роли директора (T37)."""
    RoleGrant.objects.create(role=Role.DIRECTOR, kind="section", code="orders", allowed=False)
    do_login(client, "boss@example.kz")
    url = f"/api/v1/users/{staff['manager'].pk}"
    answer = post_json(client, f"{url}/password", {"password": "Dlinnyi-parol-2026"})
    assert (answer.status_code, answer.json()) == (403, {"error": "section_not_yours"})


def test_action_removed_from_the_role_is_not_reached_through_another_account(client, staff):
    """У роли директора снято 1 действие: сотрудник с этим действием ему закрыт, другой — нет."""
    RoleGrant.objects.create(
        role=Role.DIRECTOR, kind="action", code="orders.approve", allowed=False
    )
    do_login(client, "boss@example.kz")
    password = {"password": "Dlinnyi-parol-2026"}
    head = f"/api/v1/users/{staff['head'].pk}"
    refused = {"error": "section_not_yours"}
    assert post_json(client, f"{head}/password", password).json() == refused
    assert post_json(client, f"{head}/second-factor", {}).json() == refused
    manager = f"/api/v1/users/{staff['manager'].pk}"
    assert post_json(client, manager, {"role": "sales_head"}).json() == refused
    assert post_json(client, f"{manager}/password", password).status_code == 200


def test_switched_off_account_with_a_hidden_section_is_not_switched_on(client, staff):
    SectionOff.objects.create(user=staff["director"], code="orders")
    do_login(client, "boss@example.kz")
    url = f"/api/v1/users/{staff['manager'].pk}"
    assert post_json(client, url, {"is_active": False}).status_code == 200  # отключить можно
    answer = post_json(client, url, {"is_active": True})
    assert (answer.status_code, answer.json()) == (403, {"error": "section_not_yours"})
    assert not User.objects.get(pk=staff["manager"].pk).is_active
    # Имя меняется: доступа оно не даёт.
    assert post_json(client, url, {"first_name": "Тимур"}).status_code == 200


@pytest.mark.parametrize(
    ("role", "closed", "opens"),
    [
        # Директор связывает покупателей 1С с карточками, но заказов не ведёт: подбор молчал.
        (Role.DIRECTOR, (), True),
        # Заказ и претензию заводят и без раздела «Клиенты», претензию — и без «Заказов».
        (Role.MANAGER, ("clients",), True),
        (Role.MANAGER, ("clients", "orders"), True),
        (Role.MANAGER, ("clients", "orders", "claims"), False),
        # Разделы «Заказы» и «Претензии» есть, но клиента эти роли не выбирают.
        (Role.STOREKEEPER, (), False),
        (Role.ACCOUNTANT, (), False),
        (Role.CASHIER, (), False),
    ],
)
def test_client_is_picked_where_a_card_an_order_or_a_claim_is_made(
    client, make_user, role, closed, opens
):
    Client.objects.create(name="Проба подбора", city="Астана")
    user = make_user(email="pick@example.kz", role=role)
    for code in closed:
        SectionOff.objects.create(user=user, code=code)
    do_login(client, "pick@example.kz")
    answer = client.get("/api/v1/clients/pick?q=подбора")
    if opens:
        assert [(row["name"], row["city"]) for row in answer.json()] == [
            ("Проба подбора", "Астана")
        ]
    else:
        assert (answer.status_code, answer.json()) == (403, {"error": "forbidden"})


@pytest.mark.parametrize(
    ("role", "closed", "opens"),
    [
        (Role.MANAGER, ("products",), True),
        (Role.MANAGER, ("products", "orders", "claims", "documents"), True),  # остались образцы
        (Role.MANAGER, ("products", "orders", "claims", "documents", "samples"), False),
        (Role.CATALOG_KEEPER, ("products", "documents"), True),  # сверка прайса
        (Role.MARKETER, (), False),
        (Role.CASHIER, (), False),
    ],
)
def test_product_is_picked_without_the_products_section(client, make_user, role, closed, opens):
    """Без «Товаров» в претензии и заявке на образец товар было не выбрать (T62, круг 106)."""
    for number in range(10):
        Product.objects.create(
            onec_ref=f"r-{number}", code=f"{number}", name=f"Какао {number}", name_key="какао",
            unit="кг", synced_at=timezone.now(),
        )  # fmt: skip
    user = make_user(email="pick@example.kz", role=role)
    for code in closed:
        SectionOff.objects.create(user=user, code=code)
    do_login(client, "pick@example.kz")
    answer = client.get("/api/v1/products/pick?q=какао")
    if not opens:
        assert (answer.status_code, answer.json()) == (403, {"error": "forbidden"})
        return
    rows = answer.json()
    assert len(rows) == 8
    # Цену и остаток подбор не отдаёт: их показывает раздел «Товары».
    assert set(rows[0]) == {"id", "code", "name", "unit"}
    assert rows[0]["unit"] == "кг"
    assert len(client.get("/api/v1/products/pick?q=какао&limit=3").json()) == 3
    assert client.get("/api/v1/products/pick?q=какао&limit=500").status_code == 422
