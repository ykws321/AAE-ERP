"""Повтор записи после обрыва связи не делает её второй раз (T62, круг 109, D-334)."""

import re
from datetime import timedelta
from pathlib import Path

import pytest
from django.db import connection, connections
from django.http import HttpResponse, StreamingHttpResponse
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.accounts import once
from apps.accounts.models import OnceKey, Role
from apps.clients.models import Client
from config.api import api

from .conftest import do_login, post_json

URL = "/api/v1/clients"
KEY = "0b7c1f7e-6a53-4c0e-9d1a-2f1f5a6b7c8d"
OTHER = "1b7c1f7e-6a53-4c0e-9d1a-2f1f5a6b7c8d"


def card(name="Проба обрыва"):
    return {"name": name, "contacts": [{"phone": "+7 701 222 33 01", "name": ""}]}


@pytest.fixture
def manager(client, make_user):
    user = make_user(email="mgr@example.kz", role=Role.MANAGER)
    do_login(client, user.email)
    return user


def test_the_same_press_writes_once(client, manager):
    first = post_json(client, URL, card(), headers={"X-Once": KEY})
    assert first.status_code == 200, first.content
    again = post_json(client, URL, card(), headers={"X-Once": KEY})
    # Ответ первого нажатия: окно закрывается, карточка открывается, как будто связь не рвалась.
    assert (again.status_code, again.content) == (200, first.content)
    assert again["Content-Type"] == first["Content-Type"]
    assert Client.objects.count() == 1


def test_an_answer_with_a_secret_is_not_kept(client, make_user):
    """Ответ раздела вне списка в базе не лежит: повтор узнаёт, что запись уже есть."""
    owner = make_user(email="own@example.kz", role=Role.PLATFORM_OWNER)
    do_login(client, owner.email)
    url = "/api/v1/console/onec/tokens"
    first = post_json(client, url, {"name": "Проба"}, headers={"X-Once": KEY})
    assert first.status_code == 200, first.content
    assert OnceKey.objects.get().answer == ""
    again = post_json(client, url, {"name": "Проба"}, headers={"X-Once": KEY})
    assert (again.status_code, again.json()) == (409, {"error": "already_done"})


def test_a_long_answer_is_not_kept(client, manager, monkeypatch):
    monkeypatch.setattr("apps.accounts.once.ANSWER_MAX", 10)
    assert post_json(client, URL, card(), headers={"X-Once": KEY}).status_code == 200
    assert OnceKey.objects.get().answer == ""


def test_a_refused_press_may_be_repeated(client, manager):
    """Отказ ничего не записал: исправили причину — то же нажатие проходит."""
    taken = Client.objects.create(name="Занял телефон")
    taken.contacts.create(phone="+77012223301")
    refused = post_json(client, URL, card(), headers={"X-Once": KEY})
    assert refused.status_code == 409 and refused.json()["error"] != "already_done"
    assert not OnceKey.objects.exists()
    taken.delete()
    assert post_json(client, URL, card(), headers={"X-Once": KEY}).status_code == 200


def take(manager):
    """Другой процесс сервера берёт замок этого нажатия своим соединением с базой."""
    other = connections.create_connection("default")
    with other.cursor() as cursor:
        lock = "SELECT pg_try_advisory_lock(hashtextextended(%s, 0))"
        cursor.execute(lock, [f"once:{manager.pk}:{KEY}"])
        return other, cursor.fetchone()[0]


@pytest.fixture
def first_press(manager):
    other, taken = take(manager)
    assert taken
    yield other
    other.close()


def test_a_press_still_running_is_not_started_again(client, manager, first_press):
    answer = post_json(client, URL, card(), headers={"X-Once": KEY})
    assert (answer.status_code, answer.json()) == (409, {"error": "still_running"})
    assert not Client.objects.exists()
    # Замок свой у каждого нажатия: другая запись этого же человека не ждёт.
    assert post_json(client, URL, card(), headers={"X-Once": OTHER}).status_code == 200


def test_a_press_cut_by_a_restart_goes_through(client, manager, first_press):
    """Сервер остановили посреди записи: процесса нет, и его замка тоже. Ждать нечего."""
    first_press.close()
    assert post_json(client, URL, card(), headers={"X-Once": KEY}).status_code == 200
    assert Client.objects.count() == 1


@pytest.mark.parametrize("phone", ["+7 701 222 33 01", "нет"])
def test_the_lock_is_let_go_after_success_and_refusal(client, manager, phone):
    body = {"name": "Проба", "contacts": [{"phone": phone, "name": ""}]}
    post_json(client, URL, body, headers={"X-Once": KEY})
    other, taken = take(manager)
    other.close()
    assert taken


def test_a_crash_forgets_the_key(client, manager, monkeypatch):
    from apps.clients import api

    def broken(*args, **kwargs):
        raise RuntimeError("проба")

    client.raise_request_exception = False
    with monkeypatch.context() as patched:
        patched.setattr(api.service, "create_client", broken)
        assert post_json(client, URL, card(), headers={"X-Once": KEY}).status_code == 500
    assert not OnceKey.objects.exists()


def test_the_key_belongs_to_one_person(client, manager, make_user):
    OnceKey.objects.create(user=make_user(email="b@example.kz", role=Role.MANAGER), key=KEY)
    assert post_json(client, URL, card(), headers={"X-Once": KEY}).status_code == 200


@pytest.mark.parametrize("key", ["", "1", KEY.upper(), KEY + "0", "'; drop table"])
def test_no_key_or_a_bad_one_changes_nothing(client, manager, key):
    headers = {"X-Once": key} if key else {}
    assert post_json(client, URL, card(), headers=headers).status_code == 200
    assert not OnceKey.objects.exists()


def test_reading_and_strangers_leave_no_key(client, manager):
    assert client.get(URL, headers={"X-Once": KEY}).status_code == 200
    client.logout()
    assert post_json(client, URL, card(), headers={"X-Once": KEY}).status_code == 401
    assert not OnceKey.objects.exists()


def test_old_keys_go_away_at_the_next_login(client, manager, make_user):
    day = timezone.now() - timedelta(hours=25)
    OnceKey.objects.create(user=make_user(email="b@example.kz", role=Role.MANAGER), key=KEY,
                           at=day)  # fmt: skip
    OnceKey.objects.create(user=manager, key=KEY, at=day)
    OnceKey.objects.create(user=manager, key=OTHER)
    client.logout()
    do_login(client, manager.email)
    assert [row.key for row in OnceKey.objects.all()] == [OTHER]


def test_the_price_of_the_guard_is_small(client, manager):
    """Ключ добавляет записи не больше 5 коротких запросов к базе."""

    def count(name, phone, **extra):
        body = {"name": name, "contacts": [{"phone": phone, "name": ""}]}
        with CaptureQueriesContext(connection) as seen:
            assert post_json(client, URL, body, **extra).status_code == 200
        return len(seen)

    count("Разогрев", "+7 701 222 33 09")
    plain = count("Без ключа", "+7 701 222 33 02")
    keyed = count("С ключом", "+7 701 222 33 03", headers={"X-Once": KEY})
    assert 2 <= keyed - plain <= 5


@pytest.mark.parametrize(
    ("path", "answer", "kept"),
    [
        ("/api/v1/orders/1/send", HttpResponse("{}", content_type="application/json"), "{}"),
        ("/api/v1/orders", HttpResponse("{}", content_type="application/json", status=202), ""),
        ("/api/v1/orders", HttpResponse("PDF", content_type="application/pdf"), ""),
        ("/api/v1/orders", StreamingHttpResponse(["{}"], content_type="application/json"), ""),
        (
            "/api/v1/chat/channels/1/connect",
            HttpResponse("{}", content_type="application/json"),
            "",
        ),
    ],
)
def test_only_a_plain_json_answer_is_kept(rf, path, answer, kept):
    assert once._answer(rf.post(path), answer) == kept


# Последнее слово адресов, которые повторять можно и без ключа: шаг записи сервер второй раз не
# примет, настройка и отметка встанут та же самая, расчёт ничего не пишет.
SAFE = """
activate analysis answer apart approve archive ask ask-cancel back cancel channels check checked
clear close commit confirm connect consent decide delete digest done draft drop edit email executed
facts faults file finish guide hand handed hook hours human import ingest issue launch link logout
look lost main mapping metrics missing morning off onec-bill onec-buyer onec-post onec-sale outcome
owner packed paid password pause personal pin policy poll preview price-check price-types probe
profile publish purchase-change purchase-ordered push react read recipients reduce refresh refuse
reject remove reopen replace reserve restore resume retry return review rights run scan
second-factor sections seen settings shipped shipping simulate spread stage star start state stop
study submit substitutes suggest tech-note terms to-check tokens told touch transcribe transfer
undo unlink unlock unpaid view voice warehouse won
""".split()


def test_every_write_is_told_apart():
    """Новый адрес записи: повтор создаёт ещё 1 запись — в CREATES (api.ts), иначе — в SAFE."""
    text = (Path(__file__).parents[2] / "web/src/api.ts").read_text(encoding="utf-8")
    creates = re.findall(r'"(/[\w/-]+)"', text.split("const CREATES = [")[1].split("];")[0])
    paths = [
        f"{prefix}/{path.lstrip('/')}".rstrip("/")
        for prefix, router in api._routers
        for path, view in router.path_operations.items()
        if any("POST" in operation.methods for operation in view.operations)
    ]
    assert len(paths) > 200 and len(creates) > 30
    keyed = {path for path in paths if any(path.endswith(end) for end in creates)}
    assert [end for end in creates if not any(path.endswith(end) for path in paths)] == []
    both = [path for path in keyed if path.rsplit("/", 1)[1] in SAFE]
    assert sorted(both) == ["/agent/clients/{client_id}/profile/facts", "/demand/lost"]
    # Адрес с номером на конце правит саму запись.
    free = [path for path in paths if path not in keyed and not path.endswith("}")]
    assert [path for path in free if path.rsplit("/", 1)[1] not in SAFE] == []
