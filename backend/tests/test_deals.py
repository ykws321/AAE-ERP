"""Сделки: лид, этапы воронки «Новый клиент», задачи, отказ, успех, права."""

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.audit.service import record
from apps.clients import dedup
from apps.clients.models import Client, ClientPair, Contact, MergeRecord
from apps.deals import funnels
from apps.deals import service as deals
from apps.deals.models import Deal, Task

from .conftest import do_login, post_json

DEALS = "/api/v1/deals"
FACTS = {"production": "торты", "volume": "500 кг", "groups": "глазурь", "supplier": "нет"}


@pytest.fixture
def staff(make_user):
    return {
        "manager": make_user(email="m1@example.kz", role=Role.MANAGER, first_name="Тимур"),
        "other": make_user(email="m2@example.kz", role=Role.MANAGER),
        "lead": make_user(email="lead@example.kz", role=Role.TEAM_LEAD),
        "head": make_user(email="head@example.kz", role=Role.SALES_HEAD),
        "director": make_user(email="dir@example.kz", role=Role.DIRECTOR),
        "marketer": make_user(email="mk@example.kz", role=Role.MARKETER),
    }


def login(client, user):
    client.logout()
    do_login(client, email=user.email)


def in_days(days: int) -> str:
    """Срок задачи, как его шлёт поле экрана: местное время без пояса."""
    return f"{timezone.localtime() + timedelta(days=days):%Y-%m-%dT%H:%M}"


def new_lead(client, **body):
    data = {"name": "Пекарня Колос", "phone": "8 701 000 00 01", "city": "Алматы", **body}
    return post_json(client, DEALS, data)


def move(client, deal_id, stage):
    return post_json(client, f"{DEALS}/{deal_id}/stage", {"stage": stage})


def kinds(deal_id, state="open"):
    return list(Task.objects.filter(deal_id=deal_id, state=state).values_list("kind", flat=True))


# --- Новый лид -----------------------------------------------------------------------


def test_manager_creates_a_lead(client, staff, at_noon):
    login(client, staff["manager"])
    before = timezone.now()
    response = new_lead(client, source="instagram", contact_person="Марат", note="Просит прайс")
    assert response.status_code == 200, response.content
    deal = response.json()
    assert (deal["funnel"], deal["stage"], deal["result"]) == ("new_client", "new", "open")
    assert (deal["client"], deal["city"], deal["source"]) == (
        "Пекарня Колос",
        "Алматы",
        "instagram",
    )
    assert (deal["owner"], deal["owner_id"]) == ("Тимур", staff["manager"].id)
    card = Client.objects.get(pk=deal["client_id"])
    assert (card.contact_person, card.note) == ("Марат", "Просит прайс")
    assert list(card.contacts.values_list("phone", flat=True)) == ["+77010000001"]
    # Система ставит задачу этапа: ответить за 15 минут.
    task = Task.objects.get(deal_id=deal["id"])
    assert (task.kind, task.assignee, task.state) == ("new", staff["manager"], "open")
    assert timedelta(minutes=14) < task.due_at - before < timedelta(minutes=16)
    assert [t["kind"] for t in deal["tasks"]] == ["new"]
    assert [e["action"] for e in deal["events"]] == ["deals.created"]
    log = AuditLog.objects.get(action="deals.created")
    assert (log.actor, log.data["source"]) == (staff["manager"], "instagram")
    day = client.get(f"{DEALS}/my-day").json()
    assert [d["id"] for d in day["leads"]] == [deal["id"]]
    assert ([t["kind"] for t in day["today"]], day["overdue"], day["idle"]) == (["new"], [], [])


def test_lead_with_a_known_phone_goes_to_the_old_card(client, staff):
    login(client, staff["manager"])
    card = Client.objects.create(name="Колос", name_key="колос", city="Алматы")
    Contact.objects.create(client=card, phone="+77010000001", is_primary=True)
    deal = new_lead(client, name="Пекарня Колос новая").json()
    assert deal["client_id"] == card.id
    assert Client.objects.count() == 1  # система нашла клиента по телефону: дубля нет
    again = new_lead(client)
    assert (again.status_code, again.json()) == (409, {"error": "deal_exists"})
    # Сделка в другой воронке этому не мешает. Клиента называет client_id.
    other = post_json(client, DEALS, {"client_id": card.id, "funnel": "growth"})
    assert (other.status_code, other.json()["stage"]) == (200, "idea")
    assert [d["funnel"] for d in client.get(f"{DEALS}/client/{card.id}").json()] == [
        "growth",
        "new_client",
    ]


@pytest.mark.parametrize(
    ("body", "status", "code"),
    [
        ({"funnel": "orders"}, 422, "bad_funnel"),
        ({"source": "radio"}, 422, "bad_source"),
        ({"phone": "позже"}, 422, "bad_phone"),
        ({"name": "", "phone": ""}, 422, "name_required"),
        ({"title": "я" * 201}, 422, "too_long"),
        ({"client_id": 999999}, 404, "not_found"),
    ],
)
def test_bad_lead_is_refused(client, staff, body, status, code):
    login(client, staff["manager"])
    response = new_lead(client, **body)
    assert (response.status_code, response.json()) == (status, {"error": code})
    assert (Deal.objects.count(), Client.objects.count()) == (0, 0)


def test_owner_of_a_new_lead(client, staff):
    manager, other = staff["manager"], staff["other"]
    login(client, manager)
    refused = new_lead(client, owner_id=other.id)
    assert (refused.status_code, refused.json()) == (403, {"error": "forbidden"})
    # Директор не ведёт сделки сам: он называет ответственного.
    login(client, staff["director"])
    assert new_lead(client).json() == {"error": "owner_required"}
    assert new_lead(client, owner_id=staff["marketer"].id).json() == {"error": "bad_owner"}
    assert new_lead(client, owner_id=other.id).json()["owner_id"] == other.id
    assert Task.objects.get().assignee == other


def test_routes_need_the_sales_role(client, staff):
    urls = [f"{DEALS}/meta", f"{DEALS}/my-day", f"{DEALS}/board", f"{DEALS}/1", f"{DEALS}/client/1"]
    for url in urls:
        assert client.get(url).status_code == 401, url
    assert new_lead(client).status_code == 401
    login(client, staff["marketer"])  # раздел «Клиенты» есть, права на сделки нет
    for url in urls:
        assert client.get(url).json() == {"error": "forbidden"}, url
    assert new_lead(client).json() == {"error": "forbidden"}
    assert Deal.objects.count() == 0


def test_meta_lists_funnels_and_people(client, staff):
    login(client, staff["manager"])
    meta = client.get(f"{DEALS}/meta").json()
    codes = [f["code"] for f in meta["funnels"]]
    assert codes == ["new_client", "growth", "complaint", "export", "return"]
    first = meta["funnels"][0]["stages"]
    assert [(s["code"], s["minutes"]) for s in first][:3] == [
        ("new", 15),
        ("qualify", 1440),
        ("offer", 1440),
    ]
    assert len(first) == 7 and len(meta["reasons"]) == 7
    assert meta["facts"] == list(funnels.FACTS)
    assert sorted(p["role"] for p in meta["people"]) == [
        "manager",
        "manager",
        "sales_head",
        "team_lead",
    ]


# --- Этапы ---------------------------------------------------------------------------


def test_deal_goes_through_the_funnel(client, staff):
    login(client, staff["manager"])
    deal = new_lead(client).json()
    url = f"{DEALS}/{deal['id']}"
    post_json(client, f"{url}/tasks", {"title": "Отправить каталог", "due_at": in_days(3)})
    assert client.get(url).json()["missing"] == []  # с «Нового лида» уходят без данных
    assert move(client, deal["id"], "qualify").json()["stage"] == "qualify"
    assert sorted(kinds(deal["id"])) == ["", "qualify"]  # задача человека остаётся
    names = ["production", "volume", "groups", "supplier"]
    assert client.get(url).json()["missing"] == names  # город у клиента уже есть
    assert kinds(deal["id"], "done") == ["new"]  # сделка пошла дальше: задача сделана (D-255)
    # Квалификация: без 4 полей и города сделка не идёт дальше.
    for target in ("offer", "terms"):
        assert move(client, deal["id"], target).status_code == 422
    assert move(client, deal["id"], "offer").json() == {"error": "facts_required"}
    part = post_json(client, f"{url}/facts", {"production": " торты ", "volume": "500 кг"})
    assert part.json()["facts"] == {"production": "торты", "volume": "500 кг"}
    assert part.json()["missing"] == ["groups", "supplier"]
    assert move(client, deal["id"], "offer").json() == {"error": "facts_required"}
    post_json(client, f"{url}/facts", {"groups": "глазурь", "supplier": "нет"})
    Client.objects.update(city="")
    assert client.get(url).json()["missing"] == ["city"]
    Deal.objects.filter(pk=deal["id"]).update(result="lost")  # закрытой сделке ничего не нужно
    assert client.get(url).json()["missing"] == []
    Deal.objects.filter(pk=deal["id"]).update(result="open")
    assert move(client, deal["id"], "offer").json() == {"error": "facts_required"}
    Client.objects.update(city="Алматы")
    assert client.get(url).json()["missing"] == []
    assert move(client, deal["id"], "offer").json()["stage"] == "offer"
    # С «Предложения» менеджер идёт к «Условиям» через образцы и тест. Другой прыжок запрещён.
    assert move(client, deal["id"], "trial").json() == {"error": "bad_stage"}
    assert move(client, deal["id"], "offer").json() == {"error": "bad_stage"}
    assert move(client, deal["id"], "shipment").json() == {"error": "bad_stage"}
    assert post_json(client, f"{url}/won").json() == {"error": "bad_stage"}
    assert move(client, deal["id"], "terms").json()["stage"] == "terms"
    # Условия утверждает РОП.
    refused = move(client, deal["id"], "first_order")
    assert (refused.status_code, refused.json()) == (403, {"error": "approval_required"})
    login(client, staff["head"])
    assert move(client, deal["id"], "first_order").json()["stage"] == "first_order"
    login(client, staff["manager"])
    assert move(client, deal["id"], "terms").json()["stage"] == "terms"  # шаг назад разрешён
    login(client, staff["head"])
    move(client, deal["id"], "first_order")
    done = post_json(client, f"{url}/won").json()
    assert (done["result"], done["due_at"]) == ("won", None)
    assert done["closed_at"] is not None
    assert kinds(deal["id"]) == []
    assert move(client, deal["id"], "terms").json() == {"error": "deal_closed"}
    actions = list(AuditLog.objects.filter(object_id=str(deal["id"]), object_type="deals.deal")
                   .order_by("id").values_list("action", flat=True))  # fmt: skip
    assert actions.count("deals.stage_changed") == 6 and actions[-1] == "deals.won"
    assert AuditLog.objects.filter(action="deals.facts_changed").count() == 2


def test_window_offers_only_the_stages_the_server_accepts(client, staff):
    """Кнопка этапа, который сервер не примет, выглядела живой (T62, круг 73)."""
    login(client, staff["head"])
    deal = new_lead(client).json()
    assert deal["next_stages"] == ["qualify"]
    full = {"production": "торты", "volume": "1", "groups": "глазурь", "supplier": "нет"}
    row = Deal.objects.get(pk=deal["id"])
    checked = 0
    for funnel, order in funnels.FUNNELS.items():
        for stage, _ in order:
            Deal.objects.filter(pk=row.pk).update(funnel=funnel, stage=stage, facts=full)
            offered = client.get(f"{DEALS}/{row.pk}").json()["next_stages"]
            took = []
            for target, _ in order:
                Deal.objects.filter(pk=row.pk).update(stage=stage)
                if move(client, row.pk, target).status_code == 200:
                    took.append(target)
                checked += 1
            assert (funnel, stage, offered) == (funnel, stage, took)
    assert checked == sum(len(order) ** 2 for order in funnels.FUNNELS.values())
    # Через этапы — только с «Предложения» к «Условиям».
    assert funnels.reach("new_client", "offer") == ["new", "qualify", "samples", "terms"]
    Deal.objects.filter(pk=row.pk).update(funnel="new_client", stage="offer", result="lost")
    assert client.get(f"{DEALS}/{row.pk}").json()["next_stages"] == []


def test_stage_sets_the_deadline(client, staff):
    login(client, staff["manager"])
    deal = new_lead(client).json()
    post_json(client, f"{DEALS}/{deal['id']}/facts", FACTS)
    before = timezone.now()
    move(client, deal["id"], "qualify")
    saved = Deal.objects.get(pk=deal["id"])
    assert timedelta(hours=23, minutes=59) < saved.due_at - before < timedelta(hours=24, minutes=1)
    task = Task.objects.get(deal=saved, state="open")
    assert (task.kind, task.due_at) == ("qualify", saved.due_at)
    assert client.get(f"{DEALS}/{deal['id']}").json()["overdue"] is False
    Deal.objects.update(due_at=timezone.now() - timedelta(minutes=1))
    assert client.get(f"{DEALS}/{deal['id']}").json()["overdue"] is True


def test_refusal_needs_a_reason(client, staff):
    login(client, staff["manager"])
    deal = new_lead(client).json()
    url = f"{DEALS}/{deal['id']}/lost"
    assert post_json(client, url, {"reason": "дорого"}).json() == {"error": "bad_reason"}
    assert post_json(client, url, {"reason": "price", "note": "я" * 256}).status_code == 422
    lost = post_json(client, url, {"reason": "price", "note": "Дороже на 5%"}).json()
    assert (lost["result"], lost["lost_reason"], lost["lost_note"]) == (
        "lost",
        "price",
        "Дороже на 5%",
    )
    assert kinds(deal["id"]) == [] and kinds(deal["id"], "cancelled") == ["new"]
    assert post_json(client, url, {"reason": "price"}).json() == {"error": "deal_closed"}
    assert AuditLog.objects.get(action="deals.lost").data == {"stage": "new", "reason": "price"}
    # После отказа клиент получает новую сделку в той же воронке.
    assert new_lead(client).status_code == 200
    assert client.get(f"{DEALS}/my-day").json()["open"] == 1


# --- Кто видит и кто меняет ----------------------------------------------------------


def test_manager_sees_only_his_deals(client, staff):
    login(client, staff["manager"])
    mine = new_lead(client).json()
    login(client, staff["other"])
    theirs = new_lead(client, name="Сладкий дом", phone="87010000002").json()
    for url, body in [
        (f"{DEALS}/{mine['id']}/stage", {"stage": "qualify"}),
        (f"{DEALS}/{mine['id']}/facts", FACTS),
        (f"{DEALS}/{mine['id']}/lost", {"reason": "price"}),
        (f"{DEALS}/{mine['id']}/won", None),
        (f"{DEALS}/{mine['id']}/tasks", {"title": "Чужая", "due_at": in_days(3)}),
        (f"{DEALS}/tasks/{Task.objects.get(deal_id=mine['id']).id}/done", None),
    ]:
        assert post_json(client, url, body).status_code == 404, url
    assert client.get(f"{DEALS}/{mine['id']}").status_code == 404
    assert client.get(f"{DEALS}/client/{mine['client_id']}").json() == []
    assert client.get(f"{DEALS}/my-day", {"scope": "all"}).json() == {"error": "forbidden"}
    assert client.get(f"{DEALS}/board", {"scope": "all"}).json() == {"error": "forbidden"}
    board = client.get(f"{DEALS}/board").json()
    assert [(c["code"], c["total"]) for c in board["stages"]][:2] == [("new", 1), ("qualify", 0)]
    assert [d["id"] for d in board["stages"][0]["deals"]] == [theirs["id"]]
    assert Deal.objects.get(pk=mine["id"]).stage == "new"
    # Руководитель группы видит все сделки.
    login(client, staff["lead"])
    assert client.get(f"{DEALS}/{mine['id']}").status_code == 200
    everyone = client.get(f"{DEALS}/board", {"scope": "all"}).json()
    assert (everyone["stages"][0]["total"], everyone["won"], everyone["lost"]) == (2, 0, 0)
    assert client.get(f"{DEALS}/board").json()["stages"][0]["total"] == 0  # своих сделок нет
    assert len(client.get(f"{DEALS}/my-day", {"scope": "all"}).json()["leads"]) == 2
    assert client.get(f"{DEALS}/board", {"funnel": "x"}).json() == {"error": "bad_funnel"}


def test_board_counts_open_deals_of_every_funnel(client, staff):
    # Список воронок показывает, где лежат сделки (T62): пустая доска не прячет соседнюю.
    login(client, staff["other"])
    new_lead(client, name="Чужой", phone="87010000003")
    login(client, staff["manager"])
    first = new_lead(client).json()
    growth = {"client_id": first["client_id"], "funnel": "growth"}
    assert post_json(client, DEALS, growth).status_code == 200
    closed = new_lead(client, name="Отказ", phone="87010000004").json()
    assert post_json(client, f"{DEALS}/{closed['id']}/lost", {"reason": "price"}).status_code == 200
    board = client.get(f"{DEALS}/board", {"funnel": "export"}).json()
    assert board["funnels"] == {"new_client": 1, "growth": 1}
    login(client, staff["lead"])
    everyone = client.get(f"{DEALS}/board", {"scope": "all"}).json()
    assert everyone["funnels"] == {"new_client": 2, "growth": 1}


def test_head_passes_a_deal_to_another_manager(client, staff):
    manager, other = staff["manager"], staff["other"]
    login(client, manager)
    deal = new_lead(client).json()
    url = f"{DEALS}/{deal['id']}/owner"
    assert post_json(client, url, {"owner_id": other.id}).json() == {"error": "forbidden"}
    login(client, staff["head"])
    assert post_json(client, url, {"owner_id": staff["marketer"].id}).json() == {
        "error": "bad_owner"
    }
    moved = post_json(client, url, {"owner_id": other.id}).json()
    assert moved["owner_id"] == other.id
    assert Task.objects.get(deal_id=deal["id"]).assignee == other
    assert AuditLog.objects.get(action="deals.reassigned").data == {
        "from": manager.id,
        "to": other.id,
    }
    post_json(client, url, {"owner_id": other.id})  # повтор ничего не пишет
    assert AuditLog.objects.filter(action="deals.reassigned").count() == 1
    login(client, manager)
    assert client.get(f"{DEALS}/{deal['id']}").status_code == 404


def test_history_names_the_person_and_the_task(client, staff):
    """История говорит, кому передали сделку и какую задачу сделали (круг 98)."""
    login(client, staff["head"])
    deal = new_lead(client, owner_id=staff["other"].id).json()
    url = f"{DEALS}/{deal['id']}"
    post_json(client, f"{url}/owner", {"owner_id": staff["manager"].id})
    later = (timezone.now() + timedelta(days=3)).isoformat()
    post_json(client, f"{url}/tasks", {"title": "Позвонить про образцы", "due_at": later})
    post_json(client, f"{DEALS}/tasks/{Task.objects.get(kind='new').id}/done")
    other = Task.objects.create(deal=Deal.objects.create(client=Client.objects.create(name="Б"),
                                funnel="new_client", stage="new", stage_at=timezone.now()),
                                title="Чужая", due_at=timezone.now())  # fmt: skip
    row = Deal.objects.get(pk=deal["id"])
    record("deals.reassigned", actor=staff["head"], obj=row,
           data={"from": staff["manager"].id, "to": None})  # fmt: skip
    record("deals.task_done", actor=staff["head"], obj=row, data={"task": other.id})
    record("deals.stage_changed", obj=row, data={"from": "new", "to": "qualification"})
    seen = [(e["action"].split(".")[1], e["whom"], e["task"])
            for e in client.get(url).json()["events"]]  # fmt: skip
    assert seen == [
        ("stage_changed", "", None),  # «to» здесь — этап, а не сотрудник
        ("task_done", "", None),  # задачу другой сделки история не называет
        ("reassigned", "", None),  # сделка осталась без менеджера
        ("task_done", "", {"title": "", "kind": "new"}),
        ("task_added", "", {"title": "Позвонить про образцы", "kind": ""}),
        ("reassigned", "Тимур", None),
        ("created", "", None),
    ]


# --- Задачи и «Мой день» -------------------------------------------------------------


def test_tasks_and_my_day(client, staff):
    login(client, staff["manager"])
    deal = new_lead(client).json()
    url = f"{DEALS}/{deal['id']}/tasks"
    assert post_json(client, url, {"title": " ", "due_at": "2026-12-01T10:00"}).json() == {
        "error": "title_required"
    }
    assert post_json(client, url, {"title": "Позвонить", "due_at": "завтра"}).json() == {
        "error": "bad_date"
    }
    # Год набирают по цифре. Срок 0001 года записывался, и карточка сделки больше не открывалась;
    # срок «вчера» сразу становился просроченным делом (T62, круг 111).
    start = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)
    for due, code in (("0001-01-01T00:00", "bad_date"), ("0202-01-05T10:00", "bad_date"),
                      ("9999-12-31T23:59", "bad_date"),
                      ((start - timedelta(minutes=1)).isoformat(), "bad_due"),
                      ((start + timedelta(days=730)).isoformat(), "bad_due")):  # fmt: skip
        answer = post_json(client, url, {"title": "Позвонить", "due_at": due})
        assert (answer.status_code, answer.json()) == (422, {"error": code}), due
    assert Task.objects.filter(deal_id=deal["id"]).count() == 1
    today = post_json(client, url, {"title": "Утром", "due_at": start.isoformat()}).json()
    assert [t["title"] for t in today["tasks"]] == ["Утром", ""]
    Task.objects.filter(title="Утром").delete()
    added = post_json(client, url, {"title": "Позвонить про образцы", "due_at": in_days(3)}).json()
    assert [(t["kind"], t["title"]) for t in added["tasks"]] == [
        ("new", ""),
        ("", "Позвонить про образцы"),
    ]
    stage_task = Task.objects.get(deal_id=deal["id"], kind="new")
    Task.objects.filter(pk=stage_task.pk).update(due_at=timezone.now() - timedelta(hours=1))
    day = client.get(f"{DEALS}/my-day").json()
    assert [t["id"] for t in day["overdue"]] == [stage_task.id]
    assert (day["overdue"][0]["overdue"], day["today"], day["later"]) == (True, [], 1)
    done = post_json(client, f"{DEALS}/tasks/{stage_task.id}/done")
    assert (done.status_code, done.json()["state"]) == (200, "done")
    again = post_json(client, f"{DEALS}/tasks/{stage_task.id}/done")
    assert (again.status_code, again.json()) == (409, {"error": "task_closed"})
    assert post_json(client, f"{DEALS}/tasks/999999/done").status_code == 404
    # Сделка без открытой задачи видна в списке «без задачи».
    Task.objects.filter(state="open").update(state="done")
    day = client.get(f"{DEALS}/my-day").json()
    assert ([d["id"] for d in day["idle"]], day["overdue"], day["later"]) == ([deal["id"]], [], 0)
    card = client.get(f"{DEALS}/board").json()["stages"][0]["deals"][0]
    # «Готово» нажал человек: это не «ждём ответа клиента». Без срока сделка из списка не уходит.
    assert (card["has_task"], card["waits"]) == (False, False)
    Deal.objects.update(due_at=None, client_turn=True)
    assert [d["id"] for d in client.get(f"{DEALS}/my-day").json()["idle"]] == [deal["id"]]


# --- Слияние клиентов ----------------------------------------------------------------


def test_merge_moves_the_deal_and_undo_returns_it(client, staff):
    login(client, staff["head"])
    kept = Client.objects.create(name="Колос", name_key="колос", city="Алматы")
    gone = Client.objects.create(name="ИП Колос", name_key="колос", city="Алматы")
    deal = post_json(client, DEALS, {"client_id": gone.id}).json()
    own = post_json(client, DEALS, {"client_id": kept.id, "funnel": "growth"}).json()
    dedup.merge(kept, gone)
    assert Deal.objects.get(pk=deal["id"]).client_id == kept.id
    dedup.undo(MergeRecord.objects.get().id)
    assert Deal.objects.get(pk=deal["id"]).client_id == gone.id
    assert Deal.objects.get(pk=own["id"]).client_id == kept.id  # своя сделка карточки остаётся


def test_merge_stops_when_both_cards_have_an_open_deal(client, staff):
    login(client, staff["head"])
    first = Client.objects.create(name="Колос", name_key="колос", city="Алматы")
    second = Client.objects.create(name="Лютик", name_key="лютик", city="Астана")
    for card in (first, second):
        Contact.objects.create(client=card, phone="+77010000009", is_primary=True)
        assert post_json(client, DEALS, {"client_id": card.id}).status_code == 200
    # Общий телефон: система хотела слить сама. 2 открытые сделки мешают: остаётся вопрос.
    assert dedup.scan() == {"merged": 0, "new_questions": 1, "open": 1}
    pair = ClientPair.objects.get()
    answer = post_json(
        client, f"/api/v1/clients/pairs/{pair.id}", {"verdict": "same", "keep": first.id}
    )
    assert (answer.status_code, answer.json()) == (409, {"error": "merge_conflict"})
    assert Client.objects.count() == 2 and not MergeRecord.objects.exists()
    assert sorted(Deal.objects.values_list("client_id", flat=True)) == [first.id, second.id]


def test_day_task_names_its_funnel(client, staff, at_noon):
    # Подпись задачи этапа зависит от воронки: «Ждём заказ» есть только у воронки возврата.
    shop = Client.objects.create(name="Магазин Арай", name_key="магазин арай")
    deal = Deal.objects.create(client=shop, funnel="return", stage="waiting",
                               owner=staff["manager"], stage_at=timezone.now())  # fmt: skip
    Task.objects.create(deal=deal, assignee=staff["manager"], kind="waiting",
                        due_at=timezone.now() + timedelta(hours=1))  # fmt: skip
    login(client, staff["manager"])
    day = client.get(f"{DEALS}/my-day").json()
    assert [(row["funnel"], row["kind"]) for row in day["today"]] == [("return", "waiting")]


def test_moving_on_counts_the_stage_task_as_done(client, staff):
    """Менеджер ведёт сделку по этапам, а CRM писала его задачам «снята», и отчёт «Работа с
    клиентами» показывал 0 сделанных (T62, круг 73, D-255)."""
    login(client, staff["manager"])
    deal = new_lead(client).json()
    url = f"{DEALS}/{deal['id']}"
    post_json(client, f"{url}/facts", FACTS)
    post_json(client, f"{url}/tasks", {"title": "Отправить каталог", "due_at": in_days(3)})

    def done():
        rows = Task.objects.filter(deal_id=deal["id"], state="done").order_by("id")
        return [(task.kind, task.done_by) for task in rows]

    login(client, staff["director"])  # этап сменил директор: работа его
    move(client, deal["id"], "qualify")
    assert done() == [("new", staff["director"])]
    login(client, staff["manager"])
    move(client, deal["id"], "offer")
    mine = [("new", staff["director"]), ("qualify", staff["manager"])]
    assert done() == mine
    today = timezone.localdate()
    people = [row["person_id"] for row in deals.report_tasks(today, today)]
    assert people == [staff["director"].pk, staff["manager"].pk]

    # Шаг назад работу не добавляет, задача человека ждёт его «Готово».
    move(client, deal["id"], "qualify")
    assert done() == mine and kinds(deal["id"], "cancelled") == ["offer"]
    assert sorted(kinds(deal["id"])) == ["", "qualify"]
    # У этапа уже есть своя открытая задача: прежнюю «Вернуть» не предлагает.
    rows = client.get(url).json()["tasks"]
    assert [row["can_reopen"] for row in rows if row["state"] == "done"] == [False, False]

    # Успех — задача последнего этапа сделана, отказ — снята.
    Deal.objects.filter(pk=deal["id"]).update(stage="first_order")
    Task.objects.filter(deal_id=deal["id"], state="open", kind="qualify").update(kind="first_order")
    assert post_json(client, f"{url}/won").json()["result"] == "won"
    assert done() == [*mine, ("first_order", staff["manager"])]
    assert sorted(kinds(deal["id"], "cancelled")) == ["", "offer"]
