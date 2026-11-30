from django.contrib import admin

from apps.accounts.models import User
from apps.audit.admin import AuditLogAdmin
from apps.audit.models import AuditLog
from apps.audit.service import client_ip, record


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
