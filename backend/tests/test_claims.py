"""Претензии (S45): приём, фото, проверка, решение РОП, исполнение, права, срок."""

import importlib
from datetime import UTC, datetime, timedelta

import pytest
from django.apps import apps as registry
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.catalog.models import Product
from apps.claims import service
from apps.claims.models import Claim
from apps.clients.models import Client
from apps.deals import service as deals
from apps.deals.models import Deal, Task
from apps.orders import service as orders

from .conftest import do_login, post_json

CLAIMS = "/api/v1/claims"
DEALS = "/api/v1/deals"
PNG = b"\x89PNG\r\n\x1a\nprobe-photo"


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path / "media"


@pytest.fixture
def staff(make_user):
    return {
        "manager": make_user(email="m1@example.kz", role=Role.MANAGER),
        "other": make_user(email="m2@example.kz", role=Role.MANAGER),
        "head": make_user(email="head@example.kz", role=Role.SALES_HEAD),
        "tech": make_user(email="tech@example.kz", role=Role.TECHNOLOGIST),
        "store": make_user(email="store@example.kz", role=Role.STOREKEEPER),
        "acc": make_user(email="acc@example.kz", role=Role.ACCOUNTANT),
        "marketer": make_user(email="mk@example.kz", role=Role.MARKETER),
    }


@pytest.fixture
def world(staff):
    cafe = Client.objects.create(name="Пекарня Колос", name_key="пекарня колос")
    shop = Client.objects.create(name="Магазин Лютик", name_key="магазин лютик")
    glaze = Product.objects.create(onec_ref="ref-g", code="Г-1", name="Глазурь белая",
                                   name_key="глазурь белая", synced_at=timezone.now())  # fmt: skip
    order, _ = orders.create(staff["manager"], cafe.pk)
    foreign, _ = orders.create(staff["manager"], shop.pk)
    return {"cafe": cafe, "shop": shop, "glaze": glaze, "order": order, "foreign": foreign}


def login(client, user):
    client.logout()
    do_login(client, email=user.email)


def new_claim(client, world, **extra):
    body = {"client_id": world["cafe"].pk, "order_id": world["order"].pk,
            "product_id": world["glaze"].pk, "batch": "П-0412",
            "problem": "Глазурь с комками", **extra}  # fmt: skip
    return post_json(client, CLAIMS, body)


def photo(client, claim_id, name="фото.png", data=PNG):
    upload = SimpleUploadedFile(name, data, content_type="application/octet-stream")
    return client.post(f"{CLAIMS}/{claim_id}/photos", {"file": upload})


def test_claim_goes_through_check_decision_and_execution(client, staff, world):
    login(client, staff["manager"])
    made = new_claim(client, world)
    assert made.status_code == 200, made.content
    item = made.json()
    assert (item["status"], item["owner"], item["order_id"], item["product"]["name"]) == (
        "accepted",
        "m1@example.kz",
        world["order"].pk,
        "Глазурь белая",
    )
    deal = Deal.objects.get(pk=item["deal_id"])
    assert (deal.funnel, deal.stage, deal.owner) == ("complaint", "accepted", staff["manager"])
    # Вторая претензия того же клиента — своя сделка: претензий может быть несколько.
    second = new_claim(client, world, problem="Нет маркировки").json()
    assert second["deal_id"] != item["deal_id"]

    # Фото: только картинки, до 10 штук. Файл отдаёт раздел «Претензии».
    with_photo = photo(client, item["id"]).json()
    assert [row["name"] for row in with_photo["photos"]] == ["фото.png"]
    assert photo(client, item["id"], "акт.pdf", b"%PDF").json() == {"error": "photo_bad"}
    # От фото только имя: раньше файл сохранялся и стоял в претензии битой картинкой (T62).
    assert photo(client, item["id"], "фото.jpg", b"text").json() == {"error": "photo_bad"}
    # Фото iPhone с компьютера: «Файл не фото» о нём неправда (T62, круг 112).
    for name, data in (("IMG_1.HEIC", b"x"), ("IMG_1.jpg", b"\0\0\0\x18ftypheic\0\0\0\0")):
        assert photo(client, item["id"], name, data).json() == {"error": "photo_heic"}
    picture = client.get(f"{CLAIMS}/{item['id']}/photos/{with_photo['photos'][0]['id']}")
    assert b"".join(picture.streaming_content) == PNG

    # Правка на этапе «Принята»: только переданные поля.
    edited = post_json(client, f"{CLAIMS}/{item['id']}", {"batch": "П-0413"}).json()
    assert (edited["batch"], edited["problem"]) == ("П-0413", "Глазурь с комками")
    moved = post_json(client, f"{CLAIMS}/{item['id']}/to-check").json()
    assert moved["status"] == "check"
    assert post_json(client, f"{CLAIMS}/{item['id']}", {"batch": "x"}).json() == {
        "error": "claim_stage"
    }
    assert post_json(client, f"{CLAIMS}/{item['id']}/checked", {"note": "x"}).json() == {
        "error": "forbidden"
    }

    # Технолог проверяет партию; без итога проверки шаг не идёт.
    login(client, staff["tech"])
    assert post_json(client, f"{CLAIMS}/{item['id']}/checked", {"note": " "}).json() == {
        "error": "claim_check_note"
    }
    checked = post_json(client, f"{CLAIMS}/{item['id']}/checked",
                        {"note": "Партия влажная,\nсклад нарушил хранение"}).json()  # fmt: skip
    assert checked["status"] == "decision"
    assert post_json(client, f"{CLAIMS}/{item['id']}/decide",
                     {"decision": "return", "source": "warehouse"}).json() == {
        "error": "forbidden"
    }  # fmt: skip
    login(client, staff["manager"])
    assert photo(client, item["id"]).json() == {"error": "claim_stage"}

    # РОП выбирает решение и источник проблемы.
    login(client, staff["head"])
    for body, code in [
        ({"decision": "gift", "source": "warehouse"}, "claim_decision"),
        ({"decision": "return", "source": "client"}, "claim_source"),
    ]:
        assert post_json(client, f"{CLAIMS}/{item['id']}/decide", body).json() == {"error": code}
    decided = post_json(client, f"{CLAIMS}/{item['id']}/decide",
                        {"decision": "return", "source": "warehouse",
                         "note": "Вернуть 5 кг"}).json()  # fmt: skip
    assert (decided["status"], decided["decision"], decided["source"]) == (
        "execution",
        "return",
        "warehouse",
    )
    assert post_json(client, f"{CLAIMS}/{item['id']}/executed", {"note": "x"}).json() == {
        "error": "forbidden"
    }

    # Бухгалтерия оформляет возврат в 1С: претензия закрыта, сделка с успехом.
    login(client, staff["acc"])
    assert post_json(client, f"{CLAIMS}/{item['id']}/executed", {}).json() == {
        "error": "claim_execution_note"
    }
    done = post_json(client, f"{CLAIMS}/{item['id']}/executed",
                     {"note": "Возврат № 15 в 1С"}).json()  # fmt: skip
    assert done["status"] == "closed" and not done["late"]
    deal.refresh_from_db()
    assert (deal.result, deal.stage) == ("won", "execution")
    actions = list(AuditLog.objects.filter(action__startswith="claims.").values_list(
        "action", flat=True).order_by("id"))  # fmt: skip
    assert actions == ["claims.created", "claims.created", "claims.photo_added", "claims.edited",
                       "claims.to_check", "claims.checked", "claims.decided",
                       "claims.executed"]  # fmt: skip
    assert AuditLog.objects.get(action="claims.edited").data == {"fields": ["batch"]}
    moves = AuditLog.objects.filter(action="deals.stage_changed", data__by="claims")
    assert [row.data["to"] for row in moves.order_by("id")] == ["check", "decision", "execution"]
    # Задача у менеджера одна — принять и передать. Проверка, решение и исполнение — шаги других
    # ролей: они стояли в его списке с кнопкой «Готово» (D-257).
    steps = Task.objects.filter(deal=deal)
    assert [(task.kind, task.state, task.done_by) for task in steps] == [
        ("accepted", "done", staff["manager"]),
    ]  # fmt: skip

    # Отказ закрывает претензию сразу: исполнять нечего.
    login(client, staff["manager"])
    post_json(client, f"{CLAIMS}/{second['id']}/to-check")
    login(client, staff["store"])
    post_json(client, f"{CLAIMS}/{second['id']}/checked", {"note": "Маркировка на месте"})
    login(client, staff["head"])
    refused = post_json(client, f"{CLAIMS}/{second['id']}/decide",
                        {"decision": "refuse", "source": "none"}).json()  # fmt: skip
    assert refused["status"] == "closed"
    assert Deal.objects.get(pk=second["deal_id"]).result == "won"


def test_claim_rules_rights_and_views(client, staff, world):
    login(client, staff["manager"])
    for extra, code in [
        ({"problem": " "}, "claim_problem"),
        ({"order_id": world["foreign"].pk}, "claim_order"),
        ({"product_id": 999999}, "bad_product"),
        ({"batch": "я" * 81}, "too_long"),
    ]:
        assert new_claim(client, world, **extra).json() == {"error": code}, extra
    bare = new_claim(client, world, order_id=None, product_id=None).json()
    # Без заказа и товара проверка не начинается.
    assert post_json(client, f"{CLAIMS}/{bare['id']}/to-check").json() == {"error": "claim_facts"}
    for _ in range(10):
        photo(client, bare["id"])
    assert photo(client, bare["id"]).json() == {"error": "too_many_photos"}

    # Сделку претензии ведёт только раздел «Претензии».
    deal_id = bare["deal_id"]
    assert post_json(client, f"{DEALS}/{deal_id}/stage", {"stage": "check"}).json() == {
        "error": "bad_stage"
    }
    assert post_json(client, f"{DEALS}/{deal_id}/lost", {"reason": "price"}).json() == {
        "error": "claim_deal"
    }
    assert post_json(client, f"{DEALS}/{deal_id}/won").json() == {"error": "claim_deal"}
    lead = {"name": "Кафе", "phone": "8 701 000 00 09", "funnel": "complaint"}
    assert post_json(client, DEALS, lead).json() == {"error": "bad_funnel"}

    # Другой менеджер не видит чужую претензию; склад и технолог видят все.
    login(client, staff["other"])
    assert client.get(f"{CLAIMS}/{bare['id']}").json() == {"error": "not_found"}
    assert client.get(CLAIMS).json()["total"] == 0
    login(client, staff["store"])
    page = client.get(CLAIMS).json()
    assert (page["total"], page["counts"]["check"]) == (1, 0)
    assert "price" not in str(page)
    assert post_json(client, CLAIMS, {"client_id": world["cafe"].pk, "problem": "x"}).json() == {
        "error": "forbidden"
    }
    assert client.get(CLAIMS, {"view": "nope"}).json() == {"error": "claim_view"}
    # Проверка партии идёт только на этапе «На проверке».
    early = post_json(client, f"{CLAIMS}/{bare['id']}/checked", {"note": "Партия в норме"})
    assert early.json() == {"error": "claim_stage"}
    assert client.get(CLAIMS, {"client_id": world["shop"].pk}).json()["total"] == 0
    # Карточка клиента: претензии на всех этапах, и закрытая тоже (T62).
    everything = {"client_id": world["cafe"].pk, "view": "all"}
    Deal.objects.filter(pk=deal_id).update(stage="check")
    assert [row["id"] for row in client.get(CLAIMS, everything).json()["items"]] == [bare["id"]]
    Deal.objects.filter(pk=deal_id).update(result="won")
    assert client.get(CLAIMS, everything).json()["total"] == 1
    login(client, staff["other"])
    assert client.get(CLAIMS, everything).json()["total"] == 0
    login(client, staff["marketer"])
    assert client.get(CLAIMS).status_code == 403


def test_claim_order_opens_only_for_who_sees_it(client, staff, world):
    """T62: менеджер нажимал номер чужого заказа в своей претензии и видел «Запись не найдена».

    Закрытый заказ после передачи работы остаётся у прежнего менеджера."""
    login(client, staff["manager"])
    item = new_claim(client, world).json()
    assert item["order_open"] is True
    assert new_claim(client, world, order_id=None).json()["order_open"] is False
    type(world["order"]).objects.filter(pk=world["order"].pk).update(owner=staff["other"])
    mine = client.get(f"{CLAIMS}/{item['id']}").json()
    assert (mine["order_id"], mine["order_open"]) == (world["order"].pk, False)
    rows = {row["id"]: row["order_open"] for row in client.get(CLAIMS).json()["items"]}
    assert rows[item["id"]] is False
    # Правка партии не требует открыть чужой заказ: номер заказа остаётся прежним.
    saved = post_json(client, f"{CLAIMS}/{item['id']}",
                      {"order_id": world["order"].pk, "batch": "П-0500"})  # fmt: skip
    assert (saved.status_code, saved.json()["batch"]) == (200, "П-0500")
    assert saved.json()["order_id"] == world["order"].pk
    login(client, staff["head"])
    assert client.get(f"{CLAIMS}/{item['id']}").json()["order_open"] is True


def test_due_is_3_working_days():
    friday = datetime(2026, 12, 4, 10, 0, tzinfo=UTC)
    assert service.due_at(friday) == datetime(2026, 12, 9, 10, 0, tzinfo=UTC)  # среда
    monday = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)
    assert service.due_at(monday) == datetime(2026, 12, 3, 10, 0, tzinfo=UTC)


def test_late_claim_is_marked(client, staff, world):
    login(client, staff["manager"])
    item = new_claim(client, world).json()
    Claim.objects.filter(pk=item["id"]).update(created_at=timezone.now() - timedelta(days=6))
    assert client.get(f"{CLAIMS}/{item['id']}").json()["late"] is True
    # РОП решил: ждём бухгалтерию, срок решения больше не горит (T62, круг 53).
    Claim.objects.filter(pk=item["id"]).update(decided_at=timezone.now())
    assert client.get(f"{CLAIMS}/{item['id']}").json()["late"] is False


def test_old_complaint_deals_get_a_claim(staff, world):
    """Сделки «Рекламация» до раздела «Претензии» получают пустую претензию (миграция)."""
    deal = Deal.objects.create(client=world["cafe"], funnel="complaint", stage="check",
                               owner=staff["manager"], stage_at=timezone.now())  # fmt: skip
    migration = importlib.import_module("apps.claims.migrations.0002_claims_of_old_deals")
    migration.fill(registry, None)
    assert Claim.objects.get(deal=deal).problem == ""
    migration.fill(registry, None)  # второй проход ничего не добавляет
    assert Claim.objects.filter(deal=deal).count() == 1


def test_claim_names_the_manager(client, staff, world):
    """T62: в претензии стоял адрес почты менеджера, а не имя."""
    staff["manager"].first_name, staff["manager"].last_name = "Дана", "Сеитова"
    staff["manager"].save()
    login(client, staff["manager"])
    assert new_claim(client, world).json()["owner"] == "Дана Сеитова"


def test_the_longest_waiting_claim_stands_first(client, staff, world):
    """Кто ждёт дольше, стоял внизу: претензию на 3 дня закрывали новые (T62, круг 73)."""
    login(client, staff["manager"])
    first = new_claim(client, world).json()["id"]
    deal = Deal.objects.create(client=world["shop"], funnel="complaint", stage="accepted",
                               owner=staff["manager"], stage_at=timezone.now())  # fmt: skip
    second = Claim.objects.create(deal=deal, problem="Проба").pk

    def ids(**query):
        return [row["id"] for row in client.get(CLAIMS, query).json()["items"]]

    assert ids(view="accepted") == [first, second]
    Deal.objects.filter(funnel="complaint").update(result="won", closed_at=timezone.now())
    assert ids(view="closed") == [second, first]  # история — от новых к старым
    Claim.objects.update(decided_at=timezone.now())
    assert ids(view="tell") == [first, second]  # ответа клиент ждёт: первым — кто дольше


def step(client, claim, path, **body):
    answer = post_json(client, f"{CLAIMS}/{claim}/{path}", body)
    assert answer.status_code == 200, answer.content
    return answer.json()


def waits(client, user):
    login(client, user)
    return client.get(f"{CLAIMS}/waiting").json()["count"]


def test_menu_counts_the_claims_that_wait_for_this_person(client, staff, world, make_user):
    """Технолог, склад и бухгалтер узнавали о претензии, только открыв раздел (T62, круг 74)."""
    lead = make_user(email="lead@example.kz", role=Role.TEAM_LEAD)
    names = ("manager", "other", "head", "tech", "store", "acc")

    def table():
        return {name: waits(client, staff[name]) for name in names}

    login(client, staff["manager"])
    claim = new_claim(client, world).json()["id"]
    # Принимает менеджер. РОП видит чужую претензию в разделе, но ждёт она не его.
    assert table() == {"manager": 1, "other": 0, "head": 0, "tech": 0, "store": 0, "acc": 0}
    login(client, staff["manager"])
    step(client, claim, "to-check")
    assert table() == {"manager": 0, "other": 0, "head": 0, "tech": 1, "store": 1, "acc": 0}
    login(client, staff["tech"])
    step(client, claim, "checked", note="Партия влажная")
    assert table() == {"manager": 0, "other": 0, "head": 1, "tech": 0, "store": 0, "acc": 0}
    login(client, staff["head"])
    step(client, claim, "decide", decision="replace", source="supplier")
    # Решение есть: бухгалтер исполняет, менеджер в это же время говорит клиенту.
    assert table() == {"manager": 1, "other": 0, "head": 0, "tech": 0, "store": 0, "acc": 1}
    assert waits(client, lead) == 0
    login(client, staff["acc"])
    step(client, claim, "executed", note="Замена № 3")
    # Закрытая претензия всё ещё ждёт ответа клиенту.
    assert table() == {"manager": 1, "other": 0, "head": 0, "tech": 0, "store": 0, "acc": 0}
    # Менеджер ушёл: с клиентом говорит тот, кто видит все сделки.
    staff["manager"].is_active = False
    staff["manager"].save()
    assert (waits(client, staff["head"]), waits(client, lead)) == (1, 1)
    assert waits(client, staff["other"]) == 0
    # Директор видит все сделки, но с клиентом о претензии не говорит: отметить он не может.
    assert waits(client, make_user(email="dir@example.kz", role=Role.DIRECTOR)) == 0
    led = {
        name: Deal.objects.filter(deals.led_by(staff[name])).count() for name in ("head", "other")
    }
    assert led == {"head": 1, "other": 0}
    Deal.objects.filter(claim=claim).update(owner=None)
    assert (waits(client, staff["head"]), waits(client, staff["other"])) == (1, 0)
    login(client, staff["marketer"])
    assert client.get(f"{CLAIMS}/waiting").status_code == 403


def test_the_client_is_told_the_decision(client, staff, world):
    """РОП решил, а клиент ждал: менеджеру об этом никто не говорил (T62, круг 74)."""
    login(client, staff["manager"])
    claim = new_claim(client, world).json()["id"]
    assert post_json(client, f"{CLAIMS}/{claim}/told", {}).json() == {"error": "claim_stage"}
    step(client, claim, "to-check")
    login(client, staff["store"])
    step(client, claim, "checked", note="В норме")
    login(client, staff["head"])
    refused = step(client, claim, "decide", decision="refuse", source="none")
    # РОП видит, что клиент ещё не знает, и кто ему скажет. Склад вопроса не видит.
    assert (refused["status"], refused["to_tell"], refused["told_at"]) == (
        "closed",
        "manager",
        None,
    )
    assert client.get("/api/v1/today").json()["answers"] == []
    login(client, staff["store"])
    assert client.get(f"{CLAIMS}/{claim}").json()["to_tell"] == ""
    assert post_json(client, f"{CLAIMS}/{claim}/told", {}).json() == {"error": "forbidden"}
    login(client, staff["other"])
    assert post_json(client, f"{CLAIMS}/{claim}/told", {}).json() == {"error": "not_found"}
    assert client.get("/api/v1/today").json()["answers"] == []

    login(client, staff["manager"])
    assert client.get("/api/v1/today").json()["answers"] == [
        {"id": claim, "decision": "refuse",
         "client": {"id": world["cafe"].pk, "name": "Пекарня Колос"},
         "product": {"id": world["glaze"].pk, "name": "Глазурь белая"}}
    ]  # fmt: skip
    page = client.get(CLAIMS, {"view": "tell"}).json()
    assert ([row["to_tell"] for row in page["items"]], page["counts"]["tell"]) == (["me"], 1)
    told = step(client, claim, "told")
    assert told["to_tell"] == "" and told["told_at"]
    # Второе нажатие и вторая вкладка: отметка и журнал прежние.
    assert step(client, claim, "told")["told_at"] == told["told_at"]
    assert client.get(CLAIMS, {"view": "tell"}).json()["total"] == 0
    assert client.get("/api/v1/today").json()["answers"] == []
    # «Вернуть»: свою отметку снимают в течение часа, чужую — нет.
    login(client, staff["head"])
    assert post_json(client, f"{CLAIMS}/{claim}/told", {"done": False}).json() == {
        "error": "undo_late"
    }
    login(client, staff["manager"])
    assert step(client, claim, "told", done=False)["to_tell"] == "me"
    step(client, claim, "told")
    Claim.objects.filter(pk=claim).update(told_at=timezone.now() - timedelta(minutes=61))
    assert post_json(client, f"{CLAIMS}/{claim}/told", {"done": False}).json() == {
        "error": "undo_late"
    }
    marks = AuditLog.objects.filter(action__in=("claims.told", "claims.untold")).order_by("id")
    assert [row.action for row in marks] == ["claims.told", "claims.untold", "claims.told"]


def test_a_manager_has_no_tasks_for_the_steps_of_others(client, staff, world):
    login(client, staff["manager"])
    claim = new_claim(client, world).json()
    day = client.get(f"{DEALS}/my-day").json()
    assert [(row["kind"], row["claim_id"]) for row in day["today"] + day["overdue"]] in (
        [("accepted", claim["id"])], [],  # срок 24 часа: под вечер он уже завтра
    )  # fmt: skip
    card = client.get(f"{DEALS}/{claim['deal_id']}").json()
    assert (card["claim_id"], [row["claim_id"] for row in card["tasks"]]) == (
        claim["id"], [claim["id"]],
    )  # fmt: skip
    # Приём ещё у менеджера: без задачи такая сделка забыта.
    Task.objects.filter(deal_id=claim["deal_id"]).update(state="cancelled")
    assert [row["id"] for row in client.get(f"{DEALS}/my-day").json()["idle"]] == [claim["deal_id"]]
    step(client, claim["id"], "to-check")
    day = client.get(f"{DEALS}/my-day").json()
    assert (day["overdue"], day["today"], day["idle"], day["later"]) == ([], [], [], 0)
    board = client.get(f"{DEALS}/board", {"funnel": "complaint"}).json()["stages"]
    assert [row["has_task"] for stage in board for row in stage["deals"]] == [True]
    # Обычная сделка претензией не становится.
    plain = Deal.objects.create(client=world["shop"], funnel="growth", stage="idea",
                                owner=staff["manager"], stage_at=timezone.now())  # fmt: skip
    assert client.get(f"{DEALS}/{plain.pk}").json()["claim_id"] is None
    assert [row["id"] for row in client.get(f"{DEALS}/my-day").json()["idle"]] == [plain.pk]


def test_old_tasks_and_old_decisions_do_not_ask_anyone(staff, world):
    """Обновление: чужие задачи сняты, ответы по давно закрытым претензиям не ждут."""
    now = timezone.now()

    def deal(stage, result="open", funnel="complaint"):
        return Deal.objects.create(client=world["cafe"], funnel=funnel, stage=stage, stage_at=now,
                                   owner=staff["manager"], result=result)  # fmt: skip

    closed, live, fresh = deal("execution", "won"), deal("execution"), deal("accepted")
    other = deal("trial", funnel="growth")
    for one, kind in ((live, "execution"), (fresh, "accepted"), (other, "check")):
        Task.objects.create(deal=one, assignee=staff["manager"], kind=kind, due_at=now)
    made = [Claim.objects.create(deal=one, problem="Проба", decided_at=when)
            for one, when in ((closed, now), (live, now), (fresh, None))]  # fmt: skip

    lift = importlib.import_module("apps.deals.migrations.0005_claim_steps_of_others")
    lift.lift(registry, None)
    assert {task.kind: task.state for task in Task.objects.all()} == {
        "execution": "cancelled", "accepted": "open", "check": "open",
    }  # fmt: skip
    importlib.import_module("apps.claims.migrations.0004_told_before").mark(registry, None)
    for row in made:
        row.refresh_from_db()
    assert [row.told_at for row in made] == [now, None, None]
    # Отметку поставила CRM, а не человек: экран о ней не пишет.
    assert service.out(made[0])["told_at"] is None
