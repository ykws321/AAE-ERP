"""«Вернуть» (T62, D-237): свой шаг в 1 нажатие человек отменяет сам в течение часа."""

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.agent.models import Fact, Profile
from apps.audit.models import AuditLog
from apps.channels.models import Channel, Dialog, Message
from apps.clients.models import Client, ClientPair
from apps.deals.models import Deal, Task
from apps.demand.models import Ask, Pair, Waiting
from apps.pricelists.models import RubricHint
from config.undo import UNDO_TIME, can_undo

from .conftest import do_login, post_json
from .test_orders import cafe, item, kinds, people, shop  # noqa: F401

DEALS = "/api/v1/deals"
DEMAND = "/api/v1/demand"
LATE = {"error": "undo_late"}
GONE = {"error": "undo_gone"}


def login(client, user):
    client.logout()
    do_login(client, email=user.email)


def actions():
    return set(AuditLog.objects.values_list("action", flat=True))


def test_the_hour_and_the_owner(make_user):
    user, now = make_user(), timezone.now()
    assert UNDO_TIME == timedelta(minutes=60)
    assert can_undo(user, user.pk, now - timedelta(minutes=59))
    assert not can_undo(user, user.pk, now - timedelta(minutes=61))
    assert not can_undo(user, user.pk + 1, now)
    assert not can_undo(user, None, now)
    assert not can_undo(user, user.pk, None)


# ---------- Задача ----------


@pytest.fixture
def task(client, people):  # noqa: F811
    login(client, people["manager"])
    body = {"name": "Проба Пекарня", "phone": "8 701 000 00 01", "city": "Алматы"}
    deal = post_json(client, DEALS, body).json()
    return Task.objects.get(deal_id=deal["id"], kind="new")


def test_done_task_opens_again(client, task):
    url = f"{DEALS}/tasks/{task.pk}"
    assert post_json(client, f"{url}/reopen").json() == GONE  # ещё не сделана
    assert post_json(client, f"{url}/done").json()["can_reopen"] is True
    back = post_json(client, f"{url}/reopen").json()
    assert (back["state"], back["can_reopen"]) == ("open", False)
    task.refresh_from_db()
    assert (task.state, task.done_at, task.done_by) == ("open", None, None)
    assert "deals.task_reopened" in actions()
    assert post_json(client, f"{DEALS}/tasks/999999/reopen").status_code == 404


def test_late_and_foreign_task_stays_done(client, task, people):  # noqa: F811
    url = f"{DEALS}/tasks/{task.pk}/reopen"
    post_json(client, f"{DEALS}/tasks/{task.pk}/done")
    login(client, people["head"])  # РОП видит сделку, но «Готово» нажал не он
    assert (post_json(client, url).status_code, post_json(client, url).json()) == (409, LATE)
    login(client, people["other"])  # чужая сделка
    assert post_json(client, url).status_code == 404
    login(client, people["manager"])
    Task.objects.filter(pk=task.pk).update(done_at=timezone.now() - timedelta(minutes=61))
    assert post_json(client, url).json() == LATE
    row = client.get(f"{DEALS}/{task.deal_id}").json()["tasks"][0]
    assert (row["state"], row["can_reopen"]) == ("done", False)


@pytest.mark.parametrize("change", [{"result": Deal.Result.LOST}, {"stage": "qualify"}])
def test_task_of_a_passed_stage_stays_done(client, task, change):
    post_json(client, f"{DEALS}/tasks/{task.pk}/done")
    Deal.objects.filter(pk=task.deal_id).update(**change)
    assert client.get(f"{DEALS}/{task.deal_id}").json()["tasks"][0]["can_reopen"] is False
    assert post_json(client, f"{DEALS}/tasks/{task.pk}/reopen").json() == GONE


def test_own_task_of_a_person_opens_on_any_stage(client, task, people):  # noqa: F811
    own = Task.objects.create(deal=task.deal, title="Позвонить", due_at=timezone.now(),
                              assignee=people["manager"])  # fmt: skip
    Task.objects.create(deal=task.deal, title="Другая", due_at=timezone.now(),
                        assignee=people["manager"])  # fmt: skip
    post_json(client, f"{DEALS}/tasks/{own.pk}/done")
    Deal.objects.filter(pk=task.deal_id).update(stage="qualify")
    rows = {row["id"]: row for row in client.get(f"{DEALS}/{task.deal_id}").json()["tasks"]}
    assert rows[own.pk]["can_reopen"] is True  # другая задача человека её не заменяет
    assert post_json(client, f"{DEALS}/tasks/{own.pk}/reopen").json()["state"] == "open"


# ---------- Спрос ----------


@pytest.mark.parametrize("step", ["done", "cancel"])
@pytest.mark.parametrize("arrived", [True, False])
def test_waiting_comes_back(client, people, shop, cafe, step, arrived):  # noqa: F811
    row = Waiting.objects.create(client=cafe, product=shop["glaze"], quantity=5, docs="with",
                                 owner=people["manager"], state="arrived" if arrived else "waiting",
                                 arrived_at=timezone.now() if arrived else None)  # fmt: skip
    login(client, people["manager"])
    url = f"{DEMAND}/waiting/{row.pk}"
    assert post_json(client, f"{url}/reopen").json() == GONE
    post_json(client, f"{url}/{step}")
    login(client, people["other"])
    assert post_json(client, f"{url}/reopen").status_code == 404
    login(client, people["head"])
    assert post_json(client, f"{url}/reopen").json() == LATE
    login(client, people["manager"])
    assert post_json(client, f"{url}/reopen").json()["state"] == (
        "arrived" if arrived else "waiting"
    )
    row.refresh_from_db()
    assert (row.closed_at, row.closed_by) == (None, None)
    assert "demand.waiting_reopened" in actions()


def test_waiting_added_again_is_not_doubled(client, people, shop, cafe):  # noqa: F811
    login(client, people["manager"])
    body = {"client_id": cafe.pk, "product_id": shop["glaze"].pk, "quantity": "5", "docs": "with"}
    first = post_json(client, f"{DEMAND}/waiting", body).json()
    post_json(client, f"{DEMAND}/waiting/{first['id']}/cancel")
    assert post_json(client, f"{DEMAND}/waiting", body).json()["id"] != first["id"]
    assert post_json(client, f"{DEMAND}/waiting/{first['id']}/reopen").json() == GONE
    # Тот же товар «без документов» — другая запись: возврату она не мешает.
    Waiting.objects.filter(client=cafe, state="waiting").update(docs="without")
    assert post_json(client, f"{DEMAND}/waiting/{first['id']}/reopen").status_code == 200


@pytest.mark.parametrize(("kind", "accept"), [("swap", True), ("swap", False), ("together", True)])
def test_pair_waits_for_an_answer_again(client, people, kind, accept):  # noqa: F811
    cocoa, coco, sugar = (item(name, f"U-{name}") for name in ("Какао", "Кокос", "Сахар"))
    cocoa.substitutes.set([sugar] if kind == "swap" else [sugar, coco])
    pair = Pair.objects.create(kind=kind, product=cocoa, other=coco, clients=3)
    login(client, people["head"])
    url = f"{DEMAND}/pairs/{pair.pk}"
    assert post_json(client, f"{url}/reopen").json() == GONE
    post_json(client, url, {"accept": accept})
    assert post_json(client, f"{url}/reopen").json()["total"] == 1
    # Уходит только замена, которую добавил этот ответ. Ручные замены остаются.
    left = {"Сахар"} if kind == "swap" else {"Сахар", "Кокос"}
    assert set(cocoa.substitutes.values_list("name", flat=True)) == left
    pair.refresh_from_db()
    assert (pair.state, pair.decided_at, pair.decided_by) == ("new", None, None)
    assert "demand.pair_reopened" in actions()
    post_json(client, url, {"accept": accept})
    Pair.objects.update(decided_at=timezone.now() - timedelta(minutes=61))
    assert post_json(client, f"{url}/reopen").json() == LATE
    login(client, people["manager"])
    assert post_json(client, f"{url}/reopen").status_code == 403


def test_question_of_a_client_comes_back(client, people, cafe):  # noqa: F811
    channel = Channel.objects.create(kind="whatsapp", code="wa1", title="Проба",
                                     owner=people["manager"])  # fmt: skip
    channel.members.create(user=people["manager"])
    dialog = Dialog.objects.create(channel=channel, client=cafe, chat_id="7701@s")
    said = Message.objects.create(dialog=dialog, direction="in", origin="client", kind="text",
                                  text="Есть кокос?", sent_at=timezone.now())  # fmt: skip
    ask = Ask.objects.create(message=said, name="кокос")
    login(client, people["manager"])
    url = f"{DEMAND}/asks/{ask.pk}"
    assert post_json(client, f"{url}/reopen").status_code == 404
    assert post_json(client, url, {"log": False}).json() == []
    login(client, people["other"])
    assert post_json(client, f"{url}/reopen").json() == LATE
    Ask.objects.update(decided_by=people["other"])  # свой шаг, но диалог уже чужой
    assert post_json(client, f"{url}/reopen").status_code == 404
    assert Ask.objects.get().state == "dismissed"
    Ask.objects.update(decided_by=people["manager"])
    login(client, people["manager"])
    assert [row["id"] for row in post_json(client, f"{url}/reopen").json()] == [ask.pk]
    assert "demand.ask_reopened" in actions()


# ---------- Клиенты, прайс, профиль ----------


def test_different_clients_become_a_question_again(client, people):  # noqa: F811
    low, high = (Client.objects.create(name=name) for name in ("Проба 1", "Проба 2"))
    pair = ClientPair.objects.create(low=low, high=high, score=0.8, reasons=["name"])
    login(client, people["manager"])
    url = f"/api/v1/clients/pairs/{pair.pk}"
    assert post_json(client, f"{url}/reopen").json() == GONE
    post_json(client, url, {"verdict": "different"})
    login(client, people["head"])
    assert post_json(client, f"{url}/reopen").json() == LATE
    login(client, people["manager"])
    Client.objects.filter(pk=low.pk).update(manager_name="Тимур")
    Client.objects.filter(pk=high.pk).update(manager_name="Дана")
    assert post_json(client, f"{url}/reopen").json() == {"error": "needs_head"}
    Client.objects.update(manager_name="")
    assert post_json(client, f"{url}/reopen").json() == {"ok": True}
    pair.refresh_from_db()
    assert (pair.status, pair.decided_by, pair.decided_at) == ("open", None, None)
    assert "clients.pair_reopened" in actions()
    # Слияние отменяют в карточке клиента: здесь вернулся бы вопрос про убранную карточку.
    ClientPair.objects.update(
        status="same", decided_by=people["manager"], decided_at=timezone.now()
    )
    assert post_json(client, f"{url}/reopen").json() == GONE
    assert post_json(client, "/api/v1/clients/pairs/999999/reopen").status_code == 404


def test_declined_hint_comes_back(client, people):  # noqa: F811
    item("Проба глазурь", "U-1")  # рубрика «Проба»
    RubricHint.objects.create(group="Проба", industries=[], why="Для тортов")
    login(client, people["head"])
    url, body = "/api/v1/prices/hints", {"group": "Проба"}
    assert post_json(client, f"{url}/reopen", body).json() == GONE
    assert post_json(client, f"{url}/decide", {**body, "accept": False}).json()["items"] == []
    back = post_json(client, f"{url}/reopen", body).json()
    assert [row["group"] for row in back["items"]] == ["Проба"]
    assert "prices.hint_reopened" in actions()
    post_json(client, f"{url}/decide", {**body, "accept": False})
    RubricHint.objects.update(decided_at=timezone.now() - timedelta(minutes=61))
    assert post_json(client, f"{url}/reopen", body).json() == LATE
    assert post_json(client, f"{url}/reopen", {"group": "Нет"}).status_code == 404
    # Принятую рубрику убирают в самой индустрии: возврат подсказки её там оставил бы.
    now = timezone.now()
    RubricHint.objects.update(state="accepted", decided_by=people["head"], decided_at=now)
    assert post_json(client, f"{url}/reopen", body).json() == GONE


def test_removed_fact_waits_for_an_answer_again(client, people, cafe):  # noqa: F811
    profile = Profile.objects.create(client=cafe)
    fact = Fact.objects.create(profile=profile, field="needs", value="мука", sources=[])
    login(client, people["manager"])
    url = f"/api/v1/agent/facts/{fact.pk}"
    assert post_json(client, url, {"state": "new"}).json() == {"error": "bad_fact_state"}
    post_json(client, url, {"state": "removed"})
    assert post_json(client, url, {"state": "new"}).json()["state"] == "new"
    post_json(client, url, {"state": "removed"})
    # Повтор и правка из старого окна «Вернуть» не забирают и факт мимо него не возвращают.
    login(client, people["head"])
    for body in ({"state": "removed"}, {"state": "confirmed"}, {"value": "сахар", "state": "new"}):
        answer = post_json(client, url, body)
        assert (answer.status_code, answer.json()) == (409, {"error": "fact_closed"})
    assert post_json(client, url, {"state": "new"}).json() == LATE
    fact.refresh_from_db()
    assert (fact.state, fact.value, fact.by) == ("removed", "мука", people["manager"])


def test_undo_needs_the_right_of_the_step(client, make_user, task):
    """Право шага нужно и для возврата: кладовщик чужую работу не открывает."""
    login(client, make_user(email="st@example.kz", role=Role.STOREKEEPER))
    for path in (f"{DEALS}/tasks/{task.pk}", f"{DEMAND}/waiting/1", f"{DEMAND}/pairs/1",
                 f"{DEMAND}/asks/1", "/api/v1/clients/pairs/1"):  # fmt: skip
        assert post_json(client, f"{path}/reopen").status_code == 403, path
    body = {"group": "Проба"}
    assert post_json(client, "/api/v1/prices/hints/reopen", body).status_code == 403
