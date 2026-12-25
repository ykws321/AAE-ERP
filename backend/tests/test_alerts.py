"""Клиент написал, а CRM закрыта (T67, D-314): уведомление на устройство, без имени и текста."""

import base64
import io
import json
import urllib.error
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from django.conf import settings as conf
from django.utils import timezone

from apps.accounts.models import LoginSession, RoleGrant, SectionOff
from apps.alerts import service, webpush
from apps.alerts.models import Device
from apps.audit.models import AuditLog
from apps.channels.models import Dialog
from apps.clients.models import Client, Contact
from apps.deals.models import Deal, Handover
from apps.jobs import service as jobs
from apps.jobs.models import Job

from .conftest import post_json
from .test_channels import (  # noqa: F401
    JID,
    gateway_settings,
    gw,
    hook,
    login,
    make_channel,
    staff,
    upsert,
)

API = "/api/v1/alerts/push"
PHONE = "https://fcm.googleapis.com/fcm/send/phone"
DESK = "https://updates.push.services.mozilla.com/wpush/v2/desk"
NOON = datetime(2026, 12, 23, 12, 0, tzinfo=ZoneInfo("Asia/Almaty"))


class Clock:
    now = NOON

    def go(self, **step):
        self.now += timedelta(**step)


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    fake = Clock()
    monkeypatch.setattr(timezone, "now", lambda: fake.now)
    return fake


@pytest.fixture
def rung(monkeypatch):
    """Адреса, на которые ушёл сигнал."""
    sent = []
    monkeypatch.setattr(webpush, "send", sent.append)
    return sent


def turn_on(client, user, endpoint):
    login(client, user)
    answer = post_json(client, API, {"endpoint": endpoint})
    assert answer.status_code == 200, answer.content


def write(client, clock, channel, code="IN-1", *, wait=20, **extra):
    """Клиент написал, и прошло wait секунд."""
    assert hook(client, upsert(channel.code, code, **extra)).status_code == 200
    clock.go(seconds=wait)
    while jobs.work_once():
        pass


# ---------- Кого зовём ----------


@pytest.mark.django_db
def test_the_phone_rings_when_nobody_is_in_the_crm(client, staff, gw, clock, rung):  # noqa: F811
    channel = make_channel(staff, owner="m1")
    turn_on(client, staff["m1"], PHONE)
    turn_on(client, staff["m2"], DESK)  # не сотрудник номера: переписки не видит
    clock.go(minutes=3)
    write(client, clock, channel, wait=19)
    assert rung == []  # диалог открыт — сообщение прочтут и без телефона
    clock.go(seconds=1)
    jobs.work_once()
    assert rung == [PHONE]
    assert Device.objects.get(endpoint=PHONE).sent_at == clock.now
    job = Job.objects.get(kind="alerts.client")
    assert job.state == Job.State.DONE and set(job.payload) == {"dialog", "till"}


@pytest.mark.django_db
def test_a_read_or_answered_dialog_is_silent(client, staff, gw, clock, rung):  # noqa: F811
    channel = make_channel(staff, owner="m1")
    turn_on(client, staff["m1"], PHONE)
    clock.go(minutes=3)
    hook(client, upsert(channel.code, "IN-1"))
    Dialog.objects.update(unread=0)
    clock.go(seconds=20)
    while jobs.work_once():
        pass
    assert rung == []  # прочитали на другом устройстве, ответа ещё нет
    write(client, clock, channel, "OUT-1", from_me=True, stamp=1764500100)
    assert rung == []
    write(client, clock, channel, "IN-2", stamp=1764500200)
    assert rung == [PHONE]
    # Ответили с телефона номера, а непрочитанным диалог остался: звать не к чему.
    clock.go(minutes=5)
    hook(client, upsert(channel.code, "IN-3", stamp=1764500300))
    hook(client, upsert(channel.code, "OUT-2", from_me=True, stamp=1764500400))
    Dialog.objects.update(unread=1)
    clock.go(seconds=20)
    jobs.work_once()
    assert rung == [PHONE]


@pytest.mark.django_db
@pytest.mark.parametrize("field", ["is_personal", "is_staff"])
def test_personal_and_staff_dialogs_are_silent(client, staff, gw, clock, rung, field):  # noqa: F811
    channel = make_channel(staff, owner="m1")
    turn_on(client, staff["m1"], PHONE)
    clock.go(minutes=3)
    hook(client, upsert(channel.code, "IN-1"))
    Dialog.objects.update(**{field: True})
    clock.go(seconds=20)
    jobs.work_once()
    assert rung == []


@pytest.fixture
def known(staff):  # noqa: F811
    """Клиент, которого ведёт Алия."""
    row = Client.objects.create(name="Пекарня Колос", name_key="пекарня колос", city="Алматы")
    Contact.objects.create(client=row, phone="+" + JID.split("@")[0], is_primary=True)
    Deal.objects.create(client=row, owner=staff["m2"], funnel="new_client", stage="offer",
                        stage_at=timezone.now())  # fmt: skip
    return row


@pytest.mark.django_db
def test_the_manager_of_the_client_is_called_first(client, staff, gw, clock, rung, known):  # noqa: F811
    channel = make_channel(staff, owner="m1", members=("m2",))
    turn_on(client, staff["m1"], PHONE)
    turn_on(client, staff["m2"], DESK)
    clock.go(minutes=3)
    write(client, clock, channel)
    assert rung == [DESK]
    # Алия в отпуске: зовут того, кто её замещает.
    Handover.objects.create(source=staff["m2"], target=staff["m1"], away=True, made_at=clock.now)
    clock.go(minutes=3)
    write(client, clock, channel, "IN-2", stamp=1764500200)
    assert rung == [DESK, PHONE]


@pytest.mark.django_db
def test_a_manager_without_the_number_leaves_the_call_to_its_staff(  # noqa: PLR0913
    client, staff, gw, clock, rung, known  # noqa: F811
):  # fmt: skip
    """Алия ведёт клиента, но номера не видит: молчать нельзя, зовут сотрудников номера."""
    channel = make_channel(staff, owner="m1", members=("lead",))
    turn_on(client, staff["m1"], PHONE)
    turn_on(client, staff["m2"], DESK)
    clock.go(minutes=3)
    write(client, clock, channel)
    assert rung == [PHONE]


@pytest.mark.django_db
def test_an_unknown_client_calls_everyone_but_those_on_leave(client, staff, gw, clock, rung):  # noqa: F811
    channel = make_channel(staff, owner="m1", members=("m2",))
    turn_on(client, staff["m1"], PHONE)
    turn_on(client, staff["m2"], DESK)
    clock.go(minutes=3)
    Deal.objects.all().delete()
    write(client, clock, channel)
    Deal.objects.all().delete()  # новый лид уже получил менеджера: здесь его ещё нет
    rung.clear()
    clock.go(minutes=3)
    dialog = Dialog.objects.get()
    Dialog.objects.update(client=None)
    service.client_wrote(dialog.pk)
    clock.go(seconds=20)
    jobs.work_once()
    assert sorted(rung) == [PHONE, DESK]
    Handover.objects.create(source=staff["m2"], target=staff["m1"], away=True, made_at=clock.now)
    rung.clear()
    clock.go(minutes=3)
    service.client_wrote(dialog.pk)
    clock.go(seconds=20)
    jobs.work_once()
    assert rung == [PHONE]
    # В отпуске все сотрудники номера: клиент всё равно не остаётся без ответа.
    Handover.objects.create(source=staff["m1"], target=staff["lead"], away=True, made_at=clock.now)
    rung.clear()
    clock.go(minutes=3)
    service.client_wrote(dialog.pk)
    clock.go(seconds=20)
    jobs.work_once()
    assert sorted(rung) == [PHONE, DESK]


# ---------- Когда молчим ----------


@pytest.mark.django_db
@pytest.mark.parametrize(("hour", "rings"), [(7, False), (8, True), (19, True), (20, False)])
def test_the_phone_is_silent_at_night(client, staff, gw, clock, rung, hour, rings):  # noqa: F811, PLR0913
    channel = make_channel(staff, owner="m1")
    turn_on(client, staff["m1"], PHONE)
    clock.now = NOON.replace(hour=hour, minute=30) + timedelta(days=1)
    write(client, clock, channel)
    assert rung == ([PHONE] if rings else [])


@pytest.mark.django_db
def test_one_who_works_in_the_crm_is_called_after_leaving(client, staff, gw, clock, rung):  # noqa: F811
    """Человек в CRM видит число в меню. Ушёл, не прочитав, — через 2 минуты телефон позовёт."""
    channel = make_channel(staff, owner="m1")
    turn_on(client, staff["m1"], PHONE)
    clock.go(seconds=30)
    write(client, clock, channel)
    assert rung == []
    clock.go(seconds=119)
    assert jobs.work_once() is False
    clock.go(seconds=1)
    jobs.work_once()
    assert rung == [PHONE]


@pytest.mark.django_db
def test_one_who_stays_in_the_crm_is_not_called_forever(client, staff, gw, clock, rung):  # noqa: F811
    channel = make_channel(staff, owner="m1")
    turn_on(client, staff["m1"], PHONE)
    hook(client, upsert(channel.code, "IN-1"))
    for _ in range(10):
        LoginSession.objects.update(active_at=clock.now)
        clock.go(minutes=2)
        LoginSession.objects.update(active_at=clock.now)
        jobs.work_once()
    assert rung == []
    assert Job.objects.get(kind="alerts.client").state == Job.State.DONE


@pytest.mark.django_db
def test_work_on_the_computer_keeps_the_phone_silent(client, staff, gw, clock, rung):  # noqa: F811
    channel = make_channel(staff, owner="m1", members=("m2",))
    turn_on(client, staff["m2"], DESK)
    turn_on(client, staff["m1"], PHONE)
    clock.go(minutes=30)
    hook(client, upsert(channel.code, "IN-1"))
    Dialog.objects.update(client=None)  # лид ещё ничей: зовут всех сотрудников номера
    login(client, staff["m1"])  # Тимур сел за компьютер
    clock.go(seconds=20)
    jobs.work_once()
    assert rung == [DESK]  # Алия не в CRM: её зовут, а Тимур видит число сам
    # Тимур вышел на компьютере: телефон зовёт сразу, а не через 2 минуты.
    client.post("/api/auth/logout")
    rung.clear()
    Job.objects.filter(kind="alerts.client").delete()
    service.client_wrote(Dialog.objects.get().pk)
    clock.go(seconds=30)
    jobs.work_once()
    assert PHONE in rung


@pytest.mark.django_db
def test_five_clients_at_once_are_one_ring(client, staff, gw, clock, rung):  # noqa: F811
    channel = make_channel(staff, owner="m1")
    turn_on(client, staff["m1"], PHONE)
    clock.go(minutes=3)
    for number in range(5):
        jid = f"7701111{number:04}@s.whatsapp.net"
        hook(client, upsert(channel.code, f"IN-{number}", jid=jid))
        hook(client, upsert(channel.code, f"IN-{number}-2", jid=jid, stamp=1764500010))
    assert Job.objects.filter(kind="alerts.client").count() == 5
    clock.go(seconds=20)
    while jobs.work_once():
        pass
    assert rung == [PHONE]
    write(client, clock, channel, "IN-9", wait=39, stamp=1764500020)
    assert rung == [PHONE]
    write(client, clock, channel, "IN-10", wait=21, stamp=1764500030)
    assert rung == [PHONE, PHONE]


@pytest.mark.django_db
def test_without_devices_there_is_no_work(client, staff, gw, clock, rung):  # noqa: F811
    write(client, clock, make_channel(staff, owner="m1"))
    assert not Job.objects.filter(kind="alerts.client").exists()


# ---------- Чьё устройство ----------


@pytest.mark.django_db
def test_logout_stops_the_device_and_idling_does_not(client, staff, gw, clock, rung):  # noqa: F811
    channel = make_channel(staff, owner="m1")
    turn_on(client, staff["m1"], PHONE)
    clock.go(days=1)  # сессия вышла по времени: утром телефон зовёт раньше, чем открыли CRM
    write(client, clock, channel)
    assert rung == [PHONE]
    clock.go(days=6, hours=1)  # неделя без входа: устройство в столе
    write(client, clock, channel, "IN-2", stamp=1764500100)
    assert rung == [PHONE]
    turn_on(client, staff["m1"], PHONE)  # вошли снова — адрес прежний, вход новый
    assert Device.objects.count() == 1
    clock.go(minutes=3)
    write(client, clock, channel, "IN-3", stamp=1764500200)
    assert rung == [PHONE, PHONE]
    client.post("/api/auth/logout")
    clock.go(minutes=3)
    write(client, clock, channel, "IN-4", stamp=1764500300)
    assert rung == [PHONE, PHONE]


@pytest.mark.django_db
@pytest.mark.parametrize("step", ["close all", "password"])
def test_a_lost_phone_is_silenced_even_after_its_session_ran_out(  # noqa: PLR0913
    client, staff, gw, clock, rung, step  # noqa: F811
):  # fmt: skip
    """Срок сессии вышел сам, а телефон потерян: «Закрыть все» и новый пароль его заглушают."""
    channel = make_channel(staff, owner="m1")
    turn_on(client, staff["m1"], PHONE)
    clock.go(hours=20)
    if step == "password":
        login(client, staff["boss"])
        url = f"/api/v1/users/{staff['m1'].pk}/password"
        answer = post_json(client, url, {"password": "Probe-long-pass-95"})
    else:
        login(client, staff["m1"])
        answer = post_json(client, "/api/v1/account/logins/close", {})
    assert answer.status_code == 200, answer.content
    clock.go(minutes=3)
    write(client, clock, channel)
    assert rung == []
    # Вход, срок которого вышел, данных не отдавал: в журнале закрытия его нет.
    assert not AuditLog.objects.filter(action="auth.session_closed").exists()


@pytest.mark.django_db
def test_a_closed_login_keeps_its_time(client, staff, clock):  # noqa: F811
    login(client, staff["m1"])
    client.post("/api/auth/logout")
    first = LoginSession.objects.get()
    assert first.ended_at == clock.now
    clock.go(hours=1)
    login(client, staff["m1"])
    post_json(client, "/api/v1/account/logins/close", {})
    clock.go(hours=1)
    client.post("/api/auth/logout")
    first.refresh_from_db()
    assert first.ended_at == clock.now - timedelta(hours=2)


@pytest.mark.django_db
def test_one_who_lost_the_right_is_not_called(client, staff, gw, clock, rung):  # noqa: F811
    channel = make_channel(staff, owner="m1")
    turn_on(client, staff["m1"], PHONE)
    clock.go(minutes=3)
    SectionOff.objects.create(user=staff["m1"], code="chat")
    write(client, clock, channel)
    assert rung == []
    SectionOff.objects.all().delete()
    # Роль сохранила раздел, но писать клиентам ей больше нельзя.
    right = RoleGrant.objects.create(role="manager", kind="action", code="chat.work", allowed=False)
    clock.go(minutes=3)
    write(client, clock, channel, "IN-3", stamp=1764500050)
    assert rung == []
    assert client.get(API).status_code == 403
    for path in ("", "/off", "/check"):
        assert post_json(client, API + path, {"endpoint": PHONE}).status_code == 403
    right.delete()
    staff["m1"].is_active = False
    staff["m1"].save()
    clock.go(minutes=3)
    write(client, clock, channel, "IN-2", stamp=1764500100)
    assert rung == []


@pytest.mark.django_db
def test_the_device_goes_to_the_one_who_turned_it_on(client, staff, clock):  # noqa: F811
    turn_on(client, staff["m1"], PHONE)
    turn_on(client, staff["m1"], PHONE)  # CRM открыли ещё раз: в журнале 1 строка
    turn_on(client, staff["m2"], PHONE)
    row = Device.objects.get()
    assert (row.user, row.login.user) == (staff["m2"], staff["m2"])
    seen = AuditLog.objects.filter(action="alerts.on").order_by("pk")
    assert [item.actor for item in seen] == [staff["m1"], staff["m2"]]
    assert PHONE not in json.dumps([item.data for item in seen])
    # Чужое устройство не выключить и не проверить.
    login(client, staff["m1"])
    assert post_json(client, f"{API}/off", {"endpoint": PHONE}).status_code == 200
    assert post_json(client, f"{API}/check", {"endpoint": PHONE}).status_code == 404
    assert Device.objects.count() == 1
    assert not AuditLog.objects.filter(action="alerts.off").exists()
    login(client, staff["m2"])
    post_json(client, f"{API}/off", {"endpoint": PHONE})
    assert not Device.objects.exists()
    assert AuditLog.objects.get(action="alerts.off").actor == staff["m2"]


@pytest.mark.django_db
def test_a_person_keeps_the_last_ten_devices(client, staff, clock):  # noqa: F811
    turn_on(client, staff["m2"], DESK)
    login(client, staff["m1"])
    for number in range(11):
        post_json(client, API, {"endpoint": f"{PHONE}-{number}"})
    left = Device.objects.values_list("endpoint", flat=True)
    # Лишнее уходит только своё: устройство коллеги старше всех и стоит на месте.
    assert len(left) == 11 and f"{PHONE}-0" not in left and DESK in left


@pytest.mark.django_db
def test_only_chat_staff_may_turn_it_on(client, staff, clock):  # noqa: F811
    login(client, staff["tech"])
    assert client.get(API).status_code == 403
    for path in ("", "/off", "/check"):
        assert post_json(client, API + path, {"endpoint": PHONE}).status_code == 403
    client.logout()
    assert client.get(API).status_code == 401


@pytest.mark.django_db
def test_check_rings_at_once_and_tells_the_truth(client, staff, clock, monkeypatch):  # noqa: F811
    turn_on(client, staff["m1"], PHONE)
    sent = []
    monkeypatch.setattr(webpush, "send", sent.append)
    assert post_json(client, f"{API}/check", {"endpoint": PHONE}).status_code == 200
    assert sent == [PHONE]

    def refuse(gone):
        def send(endpoint):
            raise webpush.PushError(gone=gone)

        monkeypatch.setattr(webpush, "send", send)
        return post_json(client, f"{API}/check", {"endpoint": PHONE})

    down = refuse(gone=False)
    assert (down.status_code, down.json()) == (502, {"error": "push_down"})
    assert Device.objects.count() == 1  # служба вернётся — адрес тот же
    assert refuse(gone=True).status_code == 502
    assert not Device.objects.exists()


# ---------- Служба уведомлений браузера ----------


@pytest.mark.parametrize(
    ("endpoint", "ours"),
    [
        (PHONE, True),
        (DESK, True),
        ("https://web.push.apple.com/QGk", True),
        ("https://wns2-par02p.notify.windows.com/w/?token=1", True),
        ("https://fcm.googleapis.com:443/fcm/send/1", True),
        ("http://fcm.googleapis.com/fcm/send/1", False),
        ("https://fcm.googleapis.com:8443/fcm/send/1", False),
        ("https://fcm.googleapis.com.evil.example/1", False),
        ("https://evil.example/fcm.googleapis.com", False),
        ("https://fcm.googleapis.com@evil.example/1", False),
        ("https://user@fcm.googleapis.com/1", False),
        ("https://evilpush.apple.com/1", False),
        ("https://db:5432/", False),
        ("https://127.0.0.1/", False),
        ("https://fcm.googleapis.com:x/1", False),
        ("https://[fcm.googleapis.com/1", False),
        ("https://FCM.googleapis.com/fcm/send/1", True),
        ("https://fcm.googleapis.com:/1", False),
        ("https://a..push.apple.com/1", False),
        (f"https://{'a' * 63}.push.apple.com/1", True),
        (f"https://{'a' * 64}.push.apple.com/1", False),
        ("https://evil.example\\.push.apple.com/1", False),
        ("https://evil.example%2f.push.apple.com/1", False),
        ("https://-a.push.apple.com/1", False),
        ("https://fcm.googleapis.com/ключ", False),
        ("https://fcm.googleapis.com/1 2", False),
        ("https://fcm.googleapis.com/1\n", False),
        ("https://fcm.googleapis.com/1\r\nX-Other: 1", False),
        ("", False),
    ],
)
def test_the_server_knocks_only_at_browser_services(endpoint, ours):
    assert webpush.is_ours(endpoint) is ours


@pytest.mark.django_db
def test_a_foreign_address_is_refused(client, staff, clock):  # noqa: F811
    login(client, staff["m1"])
    for endpoint in ("https://db:5432/", PHONE + "x" * 1000):
        answer = post_json(client, API, {"endpoint": endpoint})
        assert (answer.status_code, answer.json()) == (422, {"error": "bad_push_address"})
    assert not Device.objects.exists()


def raw(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def test_the_signal_is_empty_and_signed(settings, monkeypatch):
    settings.CRM_NAME = "crm.example.kz"
    seen = {}

    def opener(request, timeout):
        seen.update(request=request, timeout=timeout)
        return io.BytesIO(b"")

    monkeypatch.setattr(webpush._opener, "open", opener)
    monkeypatch.setattr(webpush.time, "time", lambda: 1_000_000)
    webpush.send(PHONE)
    request = seen["request"]
    assert (request.full_url, request.get_method(), request.data) == (PHONE, "POST", b"")
    head = {name.lower(): value for name, value in request.header_items()}
    assert (head["ttl"], head["urgency"], head["topic"]) == ("3600", "high", "chat")
    assert head["content-type"] == "application/octet-stream" and seen["timeout"] == 10
    scheme, token, key = head["authorization"].replace("t=", "").replace("k=", "").split(" ")
    assert scheme == "vapid" and key == webpush.public_key()
    kind, claims, sign = token.rstrip(",").split(".")
    assert json.loads(raw(kind)) == {"typ": "JWT", "alg": "ES256"}
    want = {"aud": "https://fcm.googleapis.com", "exp": 1_043_200, "sub": "https://crm.example.kz"}
    assert json.loads(raw(claims)) == want
    point = raw(key)
    assert len(point) == 65 and len(raw(sign)) == 64
    public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), point)
    pair = encode_dss_signature(int.from_bytes(raw(sign)[:32]), int.from_bytes(raw(sign)[32:]))
    public.verify(pair, f"{kind}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))
    with pytest.raises(InvalidSignature):
        public.verify(pair, b"other", ec.ECDSA(hashes.SHA256()))
    settings.CRM_NAME = ""  # CRM без имени: служба требует адрес, стоит сайт компании
    webpush.send(PHONE)
    token = dict(seen["request"].header_items())["Authorization"].split(".")[1]
    assert json.loads(raw(token))["sub"] == "https://almatyagroexport.kz"


def test_the_key_lives_as_long_as_the_secret(settings):
    first = webpush.public_key()
    assert webpush.public_key() == first
    settings.SECRET_KEY = conf.SECRET_KEY + "-other"
    assert webpush.public_key() != first


@pytest.mark.parametrize(
    ("problem", "gone"),
    [(400, True), (403, True), (404, True), (410, True), (302, False), (413, False),
     (429, False), (500, False), (TimeoutError(), False)],
)  # fmt: skip
def test_a_dead_address_is_told_from_a_silent_service(monkeypatch, problem, gone):
    def opener(request, timeout):
        if isinstance(problem, int):
            raise urllib.error.HTTPError(request.full_url, problem, "x", {}, io.BytesIO(b""))
        raise problem

    monkeypatch.setattr(webpush._opener, "open", opener)
    with pytest.raises(webpush.PushError) as caught:
        webpush.send(PHONE)
    assert caught.value.gone is gone
    assert "phone" not in str(caught.value)


def test_the_server_does_not_follow_a_redirect():
    handlers = [type(item).__name__ for item in webpush._opener.handlers]
    assert "_Stay" in handlers and "HTTPRedirectHandler" not in handlers


def test_a_foreign_address_from_the_base_is_dropped(monkeypatch):
    monkeypatch.setattr(webpush._opener, "open", lambda *args, **kwargs: pytest.fail("ушёл"))
    with pytest.raises(webpush.PushError) as caught:
        webpush.send("https://db:5432/")
    assert caught.value.gone is True
