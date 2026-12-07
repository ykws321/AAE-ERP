"""Журнал действий: запись, админка и раздел «Журнал действий» с фильтрами."""

from datetime import timedelta

from django.contrib import admin
from django.utils import timezone

from apps.accounts.models import Role, User
from apps.audit.admin import AuditLogAdmin
from apps.audit.models import AuditLog
from apps.audit.service import client_ip, record

from .conftest import do_login


def test_audit_admin_is_read_only(rf, admin_user):
    model_admin = AuditLogAdmin(AuditLog, admin.site)
    request = rf.get("/")
    request.user = admin_user
    assert model_admin.has_add_permission(request) is False
    assert model_admin.has_change_permission(request) is False
    assert model_admin.has_delete_permission(request) is False


def test_admin_pages_open(admin_client):
    record("test.event")
    for url in [
        "/admin/",
        "/admin/accounts/user/",
        "/admin/accounts/user/add/",
        "/admin/audit/auditlog/",
    ]:
        assert admin_client.get(url).status_code == 200, url


def test_admin_user_creation_writes_audit_without_password(admin_client, admin_user):
    response = admin_client.post(
        "/admin/accounts/user/add/",
        {
            "email": "New.Manager@Example.kz",
            "role": "manager",
            "usable_password": "true",
            "password1": "Long-Secret-77",
            "password2": "Long-Secret-77",
        },
    )
    assert response.status_code == 302, response.content.decode()[:500]
    user = User.objects.get(email="new.manager@example.kz")
    log = AuditLog.objects.get(action="user.created")
    assert log.actor == admin_user
    assert log.object_type == "accounts.user"
    assert log.object_id == str(user.pk)
    assert "Long-Secret-77" not in str(log.data)


def test_forwarded_header_is_used_only_behind_the_proxy(rf, settings):
    request = rf.get("/", HTTP_X_FORWARDED_FOR="203.0.113.9, 10.0.0.2", REMOTE_ADDR="10.0.0.1")
    settings.TRUST_PROXY_HEADERS = False
    assert client_ip(request) == "10.0.0.1"
    settings.TRUST_PROXY_HEADERS = True
    assert client_ip(request) == "203.0.113.9"


def test_bad_address_becomes_none(rf, settings):
    settings.TRUST_PROXY_HEADERS = True
    request = rf.get("/", HTTP_X_FORWARDED_FOR="not-an-address", REMOTE_ADDR="10.0.0.1")
    assert client_ip(request) is None


def test_record_stores_actor_and_object(make_user):
    user = make_user()
    log = record("user.checked", actor=user, obj=user, data={"k": 1})
    assert (log.actor_email, log.object_type, log.object_id) == (
        user.email,
        "accounts.user",
        str(user.pk),
    )
    assert log.ip is None


URL = "/api/v1/audit"


def actions(client, **query):
    answer = client.get(URL, query)
    assert answer.status_code == 200, answer.json()
    return [row["action"] for row in answer.json()]


def test_owner_filters_the_journal(client, make_user):
    owner = make_user(role=Role.PLATFORM_OWNER, first_name="Ерасыл")
    manager = make_user(email="mgr@example.kz", role=Role.MANAGER, first_name="Тимур")
    do_login(client)
    AuditLog.objects.all().delete()
    # Записи идут по порядку номера: старая запись создана первой.
    old = record("clients.updated", actor=owner)
    AuditLog.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=10))
    record("orders.created", actor=manager, data={"client": "Проба кафе"})
    record("chat.message_sent", actor=manager)
    record("auth.login", actor=owner)

    assert actions(client) == ["auth.login", "chat.message_sent", "orders.created",
                               "clients.updated"]  # fmt: skip
    # Группа — несколько модулей через запятую. Чужой модуль с тем же началом не входит.
    record("ordersx.fake", actor=owner)
    assert actions(client, groups="orders,chat") == ["chat.message_sent", "orders.created"]
    assert actions(client, actor="mgr@example.kz") == ["chat.message_sent", "orders.created"]
    # Поиск: код действия, почта или данные записи.
    assert actions(client, q="кафе") == ["orders.created"]
    today = timezone.localdate().isoformat()
    assert "clients.updated" not in actions(client, day_from=today)
    before = (timezone.localdate() - timedelta(days=5)).isoformat()
    assert actions(client, day_to=before) == ["clients.updated"]
    # Границы периода входят в него: день записи и «с», и «по».
    old_day = timezone.localtime(AuditLog.objects.get(pk=old.pk).created_at).date().isoformat()
    assert actions(client, day_from=old_day, day_to=old_day) == ["clients.updated"]
    row = client.get(URL, {"actor": "mgr@example.kz", "limit": 1}).json()[0]
    assert row["actor_name"] == "Тимур"
    assert client.get(URL, {"day_from": "вчера"}).json() == {"error": "bad_request"}


def test_owner_sees_the_people_of_the_journal(client, make_user):
    owner = make_user(role=Role.PLATFORM_OWNER)
    manager = make_user(email="mgr@example.kz", role=Role.MANAGER)
    do_login(client)
    record("chat.message_sent", actor=manager)
    record("chat.message_sent", actor=manager)
    record("jobs.done")  # запись системы: без сотрудника
    people = client.get(f"{URL}/actors").json()
    assert people == sorted({owner.email, "mgr@example.kz"})


def test_journal_scope_follows_the_role(client, make_user):
    manager = make_user(role=Role.MANAGER)
    other = make_user(email="m2@example.kz", role=Role.MANAGER)
    head = make_user(email="head@example.kz", role=Role.SALES_HEAD)
    store = make_user(email="store@example.kz", role=Role.STOREKEEPER)
    director = make_user(email="boss@example.kz", role=Role.DIRECTOR)
    cashier = make_user(email="cash@example.kz", role=Role.CASHIER)
    buyer = make_user(email="buy@example.kz", role=Role.PURCHASER)
    for actor in (manager, other, head, store, cashier, buyer):
        record("test.event", actor=actor)
    record("test.event")  # система

    def emails(user):
        do_login(client, user.email)
        return sorted(row["actor_email"] for row in client.get(URL, {"groups": "test"}).json())

    # Менеджер — свои действия, РОП — отдел продаж, директор — все (вкладка «Роли и экраны»).
    assert emails(manager) == ["manager@example.kz"]
    assert emails(head) == ["head@example.kz", "m2@example.kz", "manager@example.kz"]
    assert len(emails(director)) == 7
    assert emails(cashier) == ["cash@example.kz"]  # касса — только свои отметки (T32)
    assert emails(buyer) == ["buy@example.kz"]  # закуп — только свои действия (T37)
    do_login(client, manager.email)
    assert client.get(f"{URL}/actors").json() == ["manager@example.kz"]
    do_login(client, store.email)
    assert client.get(URL).status_code == 403


def test_journal_pages_back_by_id(client, make_user):
    make_user(role=Role.PLATFORM_OWNER)
    for number in range(3):
        record("test.event", data={"n": number})
    do_login(client)
    page = client.get("/api/v1/audit", {"limit": 2, "groups": "test"}).json()
    assert [row["data"]["n"] for row in page] == [2, 1]
    older = client.get("/api/v1/audit", {"limit": 2, "groups": "test", "before": page[-1]["id"]})
    assert [row["data"]["n"] for row in older.json()] == [0]
