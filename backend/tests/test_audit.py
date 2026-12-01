"""Раздел «Журнал действий»: фильтры по группе, сотруднику, тексту и дням."""

from datetime import timedelta

from django.utils import timezone

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.audit.service import record

from .conftest import do_login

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


def test_manager_has_no_journal(client, make_user):
    make_user(role=Role.MANAGER)
    do_login(client)
    assert client.get(f"{URL}/actors").status_code == 403
