"""«Смотреть как» (S96): экран сотрудника глазами руководителя, только чтение."""

from datetime import timedelta

import pytest
from django.core.management import call_command
from django.db import InternalError, connection, transaction
from django.utils import timezone

from apps.accounts.models import LoginSession, Role, RoleGrant, SectionOff, User, ViewAs
from apps.accounts.roles import SECTIONS
from apps.agent.models import Draft, Run
from apps.audit.models import AuditLog
from apps.channels.models import Channel, Dialog, Message
from config.api import api

from .conftest import do_login, post_json
from .test_sessions import clock, code_now, second_device  # noqa: F401  clock — фикстура

ME = "/api/v1/me"
END = "/api/auth/view/end"
ONLY = (403, {"error": "view_only"})


def said(answer):
    return answer.status_code, answer.json()


@pytest.fixture
def boss(make_user):
    return make_user(email="boss@example.kz", role=Role.DIRECTOR, first_name="Дамир")


@pytest.fixture
def dana(make_user):
    return make_user(email="dana@example.kz", first_name="Дана")


def begin(client, viewer, target, code=None):
    return post_json(client, f"/api/v1/users/{target.pk}/view", {"code": code or code_now(viewer)})


@pytest.fixture
def watching(client, boss, dana):
    do_login(client, boss.email)
    assert said(begin(client, boss, dana)) == (200, {"ok": True})
    return client


def test_viewer_sees_the_screen_of_the_employee(watching, dana):
    me = watching.get(ME).json()
    assert (me["email"], me["role"], me["viewed"]) == (dana.email, Role.MANAGER, True)
    assert me["id"] == dana.pk  # вкладка видит, что экран чужой
    # Право берётся у сотрудника: «Доступы» директора менеджеру закрыты.
    assert watching.get("/api/v1/users").status_code == 403
    assert watching.get("/api/v1/orders/list").status_code == 200


def test_nothing_is_written_in_the_name_of_the_employee(watching, dana):
    before = AuditLog.objects.count()
    for path in ("/api/v1/clients", "/api/v1/orders", "/api/v1/account/password"):
        assert said(post_json(watching, path, {})) == ONLY
    assert watching.delete("/api/v1/orders/1").status_code == 403
    assert AuditLog.objects.count() == before


def test_database_refuses_a_write_hidden_in_a_read(watching, monkeypatch):
    def sneaky(user):
        User.objects.filter(pk=user.pk).update(first_name="Чужое имя")
        return {}

    monkeypatch.setattr("config.api.me_payload", sneaky)
    assert said(watching.get(ME)) == ONLY
    assert not User.objects.filter(first_name="Чужое имя").exists()


def test_other_database_failure_is_not_hidden(watching, monkeypatch):
    def broken(user):
        raise InternalError("сбой")

    monkeypatch.setattr("config.api.me_payload", broken)
    with pytest.raises(InternalError):
        watching.get(ME)


def test_profile_of_the_employee_is_closed(watching):
    for path in ("logins", "views", "telegram"):
        assert said(watching.get(f"/api/v1/account/{path}")) == ONLY


def test_end_returns_the_viewer(watching, boss, dana):
    assert post_json(watching, END).status_code == 200
    me = watching.get(ME).json()
    assert (me["id"], me["email"], me["viewed"]) == (boss.pk, boss.email, False)
    assert post_json(watching, END).status_code == 200  # второй раз — без записи
    rows = AuditLog.objects.filter(action__startswith="access.view_").order_by("id")
    assert [(row.action, row.actor, row.object_id) for row in rows] == [
        ("access.view_started", boss, str(dana.pk)),
        ("access.view_ended", boss, str(dana.pk)),
    ]


def test_employee_sees_who_looked(watching, boss, dana):
    other = second_device(dana.email)
    row = other.get("/api/v1/account/views").json()[0]
    assert (row["viewer"], row["ended_at"]) == ("Дамир", None)
    post_json(watching, END)
    assert other.get("/api/v1/account/views").json()[0]["ended_at"]
    # Себя сотрудник видит под собой, а смотрящий его входов не закрыл.
    assert other.get(ME).json()["viewed"] is False


def test_code_is_asked_and_wrong_code_is_counted(client, boss, dana):
    do_login(client, boss.email)
    assert said(begin(client, boss, dana, "000000")) == (403, {"error": "bad_code"})
    assert not ViewAs.objects.exists()
    log = AuditLog.objects.get(action="auth.login_failed")
    assert log.data == {"email": boss.email, "reason": "view"}


def test_viewer_without_a_code_does_not_look(client, boss, dana, settings):
    settings.SECOND_FACTOR_ROLES = ()
    User.objects.filter(pk=boss.pk).update(totp_on=None, totp_token="")
    do_login(client, boss.email)
    assert said(begin(client, boss, dana, "123456")) == (409, {"error": "view_needs_code"})


@pytest.mark.parametrize(
    ("viewer", "target", "code"),
    [
        (Role.DIRECTOR, Role.PLATFORM_OWNER, "forbidden"),
        (Role.DIRECTOR, Role.AGENT, "forbidden"),
        (Role.PLATFORM_OWNER, Role.PLATFORM_OWNER, "view_not_allowed"),
        (Role.PLATFORM_OWNER, Role.AGENT, "view_not_allowed"),
        (Role.SALES_HEAD, Role.MANAGER, "forbidden"),
        (Role.MANAGER, Role.MANAGER, "forbidden"),
    ],
)
def test_who_may_not_look_at_whom(client, make_user, viewer, target, code):
    actor = make_user(email="a@example.kz", role=viewer)
    other = make_user(email="b@example.kz", role=target)
    do_login(client, actor.email)
    answer = begin(client, actor, other, "123456")
    assert answer.status_code in (403, 409)
    assert answer.json() == {"error": code}


def test_self_and_dismissed_employee_are_not_viewed(client, boss, dana):
    do_login(client, boss.email)
    User.objects.filter(pk=dana.pk).update(is_active=False)
    for person in (boss, dana):
        assert said(begin(client, boss, person)) == (409, {"error": "view_not_allowed"})


def test_owner_looks_at_the_director(client, make_user, boss):
    owner = make_user(email="owner@example.kz", role=Role.PLATFORM_OWNER)
    # Директор без кода: экран настройки кода видит он сам, а не тот, кто смотрит.
    User.objects.filter(pk=boss.pk).update(totp_on=None, totp_token="")
    do_login(client, owner.email)
    assert begin(client, owner, boss).status_code == 200
    me = client.get(ME).json()
    assert (me["role"], me["second_factor_setup"]) == (Role.DIRECTOR, False)


def test_removed_section_is_not_reached_through_the_view(client, boss, dana):
    SectionOff.objects.create(user=boss, code="orders")
    do_login(client, boss.email)
    assert said(begin(client, boss, dana)) == (409, {"error": "view_not_allowed"})


@pytest.mark.parametrize("change", ["section", "role", "target", "grant"])
def test_right_lost_during_the_view_ends_it(watching, boss, dana, change):
    if change == "section":
        SectionOff.objects.create(user=boss, code="orders")
    elif change == "role":
        User.objects.filter(pk=boss.pk).update(role=Role.MANAGER)
    elif change == "target":
        User.objects.filter(pk=dana.pk).update(is_active=False)
    else:
        RoleGrant.objects.create(role=Role.DIRECTOR, kind="section", code="orders", allowed=False)
    assert said(watching.get("/api/v1/orders/list")) == (409, {"error": "view_over"})
    assert watching.get(ME).json()["email"] == boss.email
    assert ViewAs.objects.get().ended_at is not None


def test_view_ends_by_itself_in_an_hour(watching, boss, clock):  # noqa: F811
    clock(minutes=59)
    assert watching.get(ME).json()["viewed"] is True
    clock(minutes=1)
    assert said(watching.get(ME)) == (409, {"error": "view_over"})
    assert watching.get(ME).json()["email"] == boss.email


def test_forgotten_view_gets_its_end_at_the_next_login(watching, dana, clock):  # noqa: F811
    started = ViewAs.objects.get().started_at
    clock(hours=3)
    assert second_device(dana.email).get("/api/v1/account/views").json()[0]["ended_at"]
    assert ViewAs.objects.get().ended_at == started + timedelta(minutes=60)
    assert AuditLog.objects.filter(action="access.view_ended").count() == 1
    assert LoginSession.objects.filter(view__isnull=False).count() == 0


@pytest.mark.parametrize("way", ["logout", "lock", "closed"])
def test_every_way_out_ends_the_view(watching, boss, clock, way):  # noqa: F811
    if way == "logout":
        post_json(watching, "/api/auth/logout")
    elif way == "lock":
        LoginSession.objects.update(active_at=timezone.now() - timedelta(hours=5))
        assert watching.get(ME).status_code == 423
    else:
        post_json(second_device(boss.email), "/api/v1/account/logins/close", {})
    assert ViewAs.objects.get().ended_at is not None
    assert AuditLog.objects.filter(action="access.view_ended").count() == 1


def reads():
    """Все списки и экраны без номера в адресе."""
    for prefix, router in api._routers:
        for path, view in router.path_operations.items():
            full = f"{prefix}{path}"
            if "{" not in full and any("GET" in op.methods for op in view.operations):
                yield "/api/v1" + full


@pytest.mark.parametrize(
    "role", [r for r in SECTIONS if r not in (Role.PLATFORM_OWNER, Role.AGENT)]
)
def test_every_read_works_in_the_view(client, make_user, role):
    owner = make_user(email="owner@example.kz", role=Role.PLATFORM_OWNER)
    target = make_user(email="target@example.kz", role=role)
    do_login(client, owner.email)
    assert begin(client, owner, target).status_code == 200
    paths = [path for path in reads() if not path.startswith("/api/v1/account/")]
    assert len(paths) > 60
    refused = [path for path in paths if said_only(client.get(path))]
    assert refused == []


def writes():
    """Все адреса записи без номера в адресе."""
    for prefix, router in api._routers:
        for path, view in router.path_operations.items():
            full = f"{prefix}{path}"
            if "{" not in full and any(set(op.methods) - {"GET"} for op in view.operations):
                yield "/api/v1" + full


def test_view_counts_a_price_list_and_nothing_else_by_post(client, make_user):
    """Экран «Прайс» читает строки запросом POST: в просмотре стоял отказ вместо прайса (T62).
    Открыты 2 расчёта, остальные адреса записи закрыты, в базе ничего не меняется."""
    owner = make_user(email="owner@example.kz", role=Role.PLATFORM_OWNER)
    head = make_user(email="head@example.kz", role=Role.SALES_HEAD)
    do_login(client, owner.email)
    assert begin(client, owner, head).status_code == 200
    paths = sorted(set(writes()))
    assert len(paths) > 60
    passed = [path for path in paths if not said_only(post_json(client, path, {}))]
    assert passed == ["/api/v1/campaigns/preview", "/api/v1/prices/preview"]
    logged = AuditLog.objects.count()
    # Пустая база: расчёт дошёл до модуля и просит тип цены, а не отвечает «только чтение».
    answer = post_json(client, "/api/v1/prices/preview", {})
    assert said(answer) == (422, {"error": "price_type_required"})
    assert client.put("/api/v1/prices/preview").status_code == 403
    assert AuditLog.objects.count() == logged


def test_number_is_not_linked_in_the_name_of_the_employee(client, make_user, monkeypatch):
    """QR-код входа номера — GET, но он привязывает WhatsApp: база его не остановит."""
    asked = []
    monkeypatch.setattr("apps.channels.gateway.qr_text", lambda code: asked.append(code) or "код")
    owner = make_user(email="owner@example.kz", role=Role.PLATFORM_OWNER)
    head = make_user(email="head@example.kz", role=Role.SALES_HEAD)
    number = Channel.objects.create(code="n1", title="Номер 1", kind=Channel.Kind.WHATSAPP)
    path = f"/api/v1/chat/channels/{number.pk}/qr"
    assert second_device(head.email).get(path).status_code == 200
    do_login(client, owner.email)
    assert begin(client, owner, head).status_code == 200
    assert said(client.get(path)) == ONLY
    assert asked == ["n1"]


@pytest.fixture
def chat(make_user):
    """Диалог с клиентом, черновик агента и ответ агента в стол."""
    number = Channel.objects.create(code="n1", title="Номер 1", kind=Channel.Kind.WHATSAPP)
    dialog = Dialog.objects.create(channel=number, chat_id="77001112233@c.us", title="Клиент")
    asked = Message.objects.create(
        dialog=dialog, direction="in", kind="text", text="Есть глазурь?", sent_at=timezone.now()
    )
    Draft.objects.create(dialog=dialog, message=asked, status="ready", text="Да, есть")
    Run.objects.create(dialog=dialog, message=asked, skill="first_reply", function="learn",
                       status="shadow", text="Да")  # fmt: skip
    return dialog


def test_reading_the_client_texts_is_logged_on_the_viewer(client, make_user, chat):
    """Чтение переписки пишется в журнал и в просмотре — от имени того, кто смотрит."""
    owner = make_user(email="owner@example.kz", role=Role.PLATFORM_OWNER)
    head = make_user(email="head@example.kz", role=Role.SALES_HEAD)
    do_login(client, owner.email)
    assert begin(client, owner, head).status_code == 200
    assert client.get("/api/v1/agent/runs").json()["total"] == 1
    row = AuditLog.objects.get(action="agent.runs_opened")
    assert (row.actor, row.data["viewed_as"]) == (owner, head.email)


def test_dialog_opens_in_the_view_on_a_fresh_base(client, make_user, chat):
    """Настройку расшифровки ещё никто не менял: строки в базе нет, чтение её не создаёт."""
    owner = make_user(email="owner@example.kz", role=Role.PLATFORM_OWNER)
    head = make_user(email="head@example.kz", role=Role.SALES_HEAD)
    do_login(client, owner.email)
    assert begin(client, owner, head).status_code == 200
    feed = client.get(f"/api/v1/chat/dialogs/{chat.pk}/messages")
    assert (feed.status_code, len(feed.json()["items"])) == (200, 1)


def test_draft_is_seen_but_not_closed_in_the_view(client, make_user, chat):
    owner = make_user(email="owner@example.kz", role=Role.PLATFORM_OWNER)
    head = make_user(email="head@example.kz", role=Role.SALES_HEAD)
    do_login(client, owner.email)
    assert begin(client, owner, head).status_code == 200
    path = f"/api/v1/agent/dialogs/{chat.pk}/draft"
    assert client.get(path).json()["draft"]["text"] == "Да, есть"
    Message.objects.create(dialog=chat, direction="out", kind="text", text="Есть, 20 кг",
                           status="delivered", remote_id="r2", sent_at=timezone.now())  # fmt: skip
    assert said(client.get(path)) == (200, {"draft": None})
    assert Draft.objects.get().status == "ready"  # закроет его сам сотрудник или система
    assert second_device(head.email).get(path).json() == {"draft": None}
    assert Draft.objects.get().status == "used"


def said_only(answer) -> bool:
    assert answer.status_code < 500 or answer.status_code == 503, answer.request["PATH_INFO"]
    return answer.status_code == 403 and answer.json() == {"error": "view_only"}


def test_transaction_of_a_view_is_read_only_only_for_the_view(watching):
    watching.get(ME)
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SHOW transaction_read_only")
        assert cursor.fetchone() == ("off",)


# ---------- Сброс кода и отключение мимо раздела «Доступы» (S95) ----------


def test_server_command_closes_the_logins_of_the_lost_phone(boss):
    phone = second_device(boss.email)
    call_command("reset_second_factor", boss.email)
    assert phone.get(ME).status_code == 401


def test_dismissal_in_the_console_closes_the_logins(client, make_user, dana):
    owner = make_user(
        email="owner@example.kz", role=Role.PLATFORM_OWNER, is_staff=True, is_superuser=True
    )
    phone = second_device(dana.email)
    do_login(client, owner.email)
    joined = timezone.localtime(dana.date_joined)
    data = {
        "email": dana.email,
        "role": dana.role,
        "first_name": dana.first_name,
        "date_joined_0": joined.strftime("%Y-%m-%d"),
        "date_joined_1": joined.strftime("%H:%M:%S"),
    }  # is_active нет: галочка снята
    answer = client.post(f"/admin/accounts/user/{dana.pk}/change/", data)
    assert answer.status_code == 302, answer.context["errors"]
    dana.refresh_from_db()
    assert dana.is_active is False
    User.objects.filter(pk=dana.pk).update(is_active=True)
    assert phone.get(ME).status_code == 401
