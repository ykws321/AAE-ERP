"""Образцы (S44): заявка из сделки, выдача складом, отзыв, заметка технолога, права."""

from datetime import datetime, timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.catalog.models import Product
from apps.deals import funnels
from apps.deals import service as deals_service
from apps.deals.models import Deal, Task
from apps.samples.models import SampleRequest

from .conftest import do_login, post_json

DEALS = "/api/v1/deals"
SAMPLES = "/api/v1/samples"
STOCK = "/api/v1/stock/samples"
FACTS = {"production": "торты", "volume": "500 кг", "groups": "глазурь", "supplier": "нет"}


@pytest.fixture
def staff(make_user):
    return {
        "manager": make_user(email="m1@example.kz", role=Role.MANAGER),
        "other": make_user(email="m2@example.kz", role=Role.MANAGER),
        "head": make_user(email="head@example.kz", role=Role.SALES_HEAD),
        "tech": make_user(email="tech@example.kz", role=Role.TECHNOLOGIST),
        "store": make_user(email="store@example.kz", role=Role.STOREKEEPER),
        "acc": make_user(email="acc@example.kz", role=Role.ACCOUNTANT),
    }


def login(client, user):
    client.logout()
    do_login(client, email=user.email)


def product(name, code, unit="кг", **extra) -> Product:
    return Product.objects.create(onec_ref=f"ref-{code}", code=code, name=name, unit=unit,
                                  name_key=name.lower(), synced_at=timezone.now(),
                                  **extra)  # fmt: skip


@pytest.fixture
def goods(db):
    return {
        "glaze": product("Глазурь белая (5кг)", "Г-1"),
        "filling": product("Начинка вишня", "Н-1"),
        "old": product("Старая глазурь", "Г-0", is_active=False),
    }


def deal_at_samples(client, manager) -> int:
    """Лид воронки «Новый клиент», доведённый до этапа «Образцы»."""
    login(client, manager)
    deal_id = post_json(client, DEALS, {"name": "Пекарня Колос", "phone": "8 701 000 00 01",
                                        "city": "Алматы"}).json()["id"]  # fmt: skip
    post_json(client, f"{DEALS}/{deal_id}/facts", FACTS)
    for stage in ("qualify", "offer", "samples"):
        assert post_json(client, f"{DEALS}/{deal_id}/stage", {"stage": stage}).status_code == 200
    return deal_id


def ask(client, deal_id, goods, **extra):
    lines = [{"product_id": goods["glaze"].pk, "quantity": "0.5"},
             {"product_id": goods["filling"].pk, "quantity": "1"}]  # fmt: skip
    return post_json(client, SAMPLES, {"deal_id": deal_id, "lines": lines, **extra})


def test_sample_request_goes_from_the_deal_to_the_store_and_back(client, staff, goods):
    deal_id = deal_at_samples(client, staff["manager"])
    made = ask(client, deal_id, goods, note="Привезти к 10:00")
    assert made.status_code == 200, made.content
    item = made.json()
    assert (item["status"], item["deal_id"], item["owner"]) == (
        "requested",
        deal_id,
        "m1@example.kz",
    )
    assert [(line["name"], line["quantity"], line["unit"]) for line in item["lines"]] == [
        ("Глазурь белая (5кг)", "0.500", "кг"),
        ("Начинка вишня", "1.000", "кг"),
    ]
    assert "price" not in str(item)  # склад видит заявку: цен в ней нет
    # Отзыв до выдачи записать нельзя; менеджер не выдаёт образцы.
    assert post_json(client, f"{SAMPLES}/{item['id']}/answer", {"result": "good"}).json() == {
        "error": "sample_status"
    }
    assert post_json(client, f"{STOCK}/{item['id']}/issue").status_code == 403

    # Склад видит заявку в своём разделе и выдаёт образцы.
    login(client, staff["store"])
    queue = client.get(STOCK).json()
    assert ([row["id"] for row in queue["items"]], queue["counts"]) == (
        [item["id"]],
        {"requested": 1, "issued": 0},
    )
    assert client.get(STOCK, {"view": "done"}).json() == {"error": "bad_view"}
    assert client.get(SAMPLES).status_code == 403  # у склада нет раздела «Образцы»
    issued = post_json(client, f"{STOCK}/{item['id']}/issue")
    assert issued.json()["status"] == "issued"
    assert post_json(client, f"{STOCK}/{item['id']}/issue").json() == {"error": "sample_status"}

    # «Клиент получил образцы»: сделка в тесте, задача «получить отзыв» через 5 дней.
    deal = Deal.objects.get(pk=deal_id)
    assert deal.stage == "trial"
    task = Task.objects.get(deal=deal, kind=funnels.SAMPLE_FEEDBACK)
    wait = task.due_at - timezone.now()
    assert timedelta(days=4, hours=23) < wait <= timedelta(days=5)
    assert task.assignee == staff["manager"] and task.state == Task.State.OPEN
    moved = AuditLog.objects.get(action="deals.stage_changed", data__by="samples")
    assert moved.data == {"from": "samples", "to": "trial", "by": "samples"}

    # Технолог видит все заявки, пишет заметку и отзыв клиента.
    login(client, staff["tech"])
    assert client.get(SAMPLES, {"view": "issued"}).json()["counts"]["issued"] == 1
    noted = post_json(client, f"{SAMPLES}/{item['id']}/tech-note", {"note": "Темперировать 30°"})
    assert noted.json()["tech_note"] == "Темперировать 30°"
    answered = post_json(client, f"{SAMPLES}/{item['id']}/answer",
                         {"result": "good", "note": "Глазурь легла ровно"})  # fmt: skip
    assert (answered.json()["status"], answered.json()["result"]) == ("done", "good")
    task.refresh_from_db()
    assert task.state == Task.State.DONE
    actions = list(AuditLog.objects.filter(action__startswith="samples.").values_list(
        "action", flat=True).order_by("id"))  # fmt: skip
    assert actions == ["samples.requested", "samples.issued", "samples.tech_note",
                       "samples.answered"]  # fmt: skip
    assert AuditLog.objects.get(action="samples.answered").data == {"result": "good"}


def test_sample_request_rules_and_scope(client, staff, goods):
    deal_id = deal_at_samples(client, staff["manager"])
    for lines, code in [
        ([], "sample_lines_required"),
        ([{"product_id": goods["old"].pk, "quantity": "1"}], "bad_product"),
        ([{"product_id": 999999, "quantity": "1"}], "bad_product"),
        ([{"product_id": goods["glaze"].pk, "quantity": "0"}], "sample_quantity"),
        ([{"product_id": goods["glaze"].pk, "quantity": "1001"}], "sample_quantity"),
        ([{"product_id": goods["glaze"].pk, "quantity": "x"}], "sample_quantity"),
        ([{"product_id": goods["glaze"].pk, "quantity": "1"}] * 21, "sample_too_many_lines"),
    ]:
        answer = post_json(client, SAMPLES, {"deal_id": deal_id, "lines": lines})
        assert answer.json() == {"error": code}, lines
    # 2 строки одного товара складываются.
    twice = [{"product_id": goods["glaze"].pk, "quantity": "1"}] * 2
    one = post_json(client, SAMPLES, {"deal_id": deal_id, "lines": twice}).json()
    assert [line["quantity"] for line in one["lines"]] == ["2.000"]
    assert ask(client, deal_id, goods, note="я" * 501).json() == {"error": "too_long"}

    # Карточка клиента: его заявки во всех состояниях; чужой клиент — пусто (T62).
    owner_id = one["client"]["id"]
    assert [row["id"] for row in client.get(SAMPLES, {"client_id": owner_id}).json()["items"]] == [
        one["id"]
    ]
    assert client.get(SAMPLES, {"client_id": owner_id + 1000}).json()["total"] == 0

    # Чужую сделку менеджер не видит; другой менеджер не видит чужую заявку.
    login(client, staff["other"])
    assert client.get(SAMPLES, {"client_id": owner_id}).json()["total"] == 0
    assert ask(client, deal_id, goods).json() == {"error": "not_found"}
    assert client.get(f"{SAMPLES}/{one['id']}").json() == {"error": "not_found"}
    assert client.get(SAMPLES).json()["total"] == 0

    # Сделка без этапа образцов (экспорт) и закрытая сделка заявку не берут.
    login(client, staff["manager"])
    export = post_json(client, DEALS, {"name": "Бишкек Нан", "phone": "+996 555 000 001",
                                       "funnel": "export"}).json()  # fmt: skip
    assert ask(client, export["id"], goods).json() == {"error": "sample_funnel"}
    Deal.objects.filter(pk=deal_id).update(result=Deal.Result.LOST, closed_at=timezone.now())
    assert ask(client, deal_id, goods).json() == {"error": "deal_closed"}

    # Заметку технолога пишет только технолог.
    assert post_json(client, f"{SAMPLES}/{one['id']}/tech-note", {"note": "x"}).json() == {
        "error": "forbidden"
    }
    # Отмена до выдачи; после отмены склад заявку не видит и не выдаёт.
    cancelled = post_json(client, f"{SAMPLES}/{one['id']}/cancel").json()
    assert cancelled["status"] == "cancelled"
    assert client.get(SAMPLES, {"client_id": owner_id}).json()["total"] == 1
    assert post_json(client, f"{SAMPLES}/{one['id']}/cancel").json() == {"error": "sample_status"}
    login(client, staff["store"])
    assert post_json(client, f"{STOCK}/{one['id']}/issue").json() == {"error": "sample_status"}
    # Бухгалтер не видит ни раздел, ни склад; технолог не создаёт заявку.
    login(client, staff["acc"])
    assert client.get(SAMPLES).status_code == 403 and client.get(STOCK).status_code == 403
    login(client, staff["tech"])
    assert ask(client, deal_id, goods).json() == {"error": "forbidden"}
    assert client.get(SAMPLES, {"view": "nope"}).json() == {"error": "sample_view"}


@pytest.mark.parametrize(
    ("stage", "asked", "issued"),
    [
        ("qualify", "qualify", "qualify"),  # «Предложение» менеджер не пропускает
        ("offer", "samples", "trial"),
        ("samples", "samples", "trial"),
        ("trial", "trial", "trial"),  # вторые образцы не возвращают сделку назад
    ],
)
def test_request_takes_the_offer_to_the_samples_stage(client, staff, goods, stage, asked, issued):
    """Образцы заказали с «Предложения», а сделка там и осталась до конца (круг 73, D-254)."""
    deal_id = deal_at_samples(client, staff["manager"])
    Deal.objects.filter(pk=deal_id).update(stage=stage)
    tasks = Task.objects.filter(deal_id=deal_id, state=Task.State.OPEN)
    AuditLog.objects.filter(action="deals.stage_changed").delete()
    item = ask(client, deal_id, goods).json()
    assert Deal.objects.get(pk=deal_id).stage == asked
    moves = AuditLog.objects.filter(action="deals.stage_changed")
    if stage == "offer":
        assert moves.get().data == {"from": "offer", "to": "samples", "by": "samples"}
        assert [task.kind for task in tasks] == ["samples"]
    else:
        assert not moves.exists()
    login(client, staff["store"])
    post_json(client, f"{STOCK}/{item['id']}/issue")
    assert Deal.objects.get(pk=deal_id).stage == issued


def test_sample_steps_finish_the_tasks_of_the_manager_only(client, staff, goods):
    """Задачи закрывают заявка, выдача и отзыв. Кладовщик и технолог — не отдел продаж (D-255)."""
    deal_id = deal_at_samples(client, staff["manager"])
    move = f"{DEALS}/{deal_id}/stage"
    post_json(client, move, {"stage": "offer"})
    Task.objects.filter(deal_id=deal_id).exclude(state=Task.State.OPEN).delete()

    def done():
        rows = Task.objects.filter(deal_id=deal_id, state=Task.State.DONE).order_by("done_at")
        return [(task.kind, task.done_by) for task in rows]

    item = ask(client, deal_id, goods).json()
    assert done() == [("offer", staff["manager"])]
    login(client, staff["store"])
    post_json(client, f"{STOCK}/{item['id']}/issue")
    steps = [("offer", staff["manager"]), ("samples", None)]
    assert done() == steps
    login(client, staff["manager"])
    post_json(client, f"{SAMPLES}/{item['id']}/answer", {"result": "good"})
    steps.append((funnels.SAMPLE_FEEDBACK, staff["manager"]))
    assert done() == steps

    again = ask(client, deal_id, goods).json()
    login(client, staff["store"])
    post_json(client, f"{STOCK}/{again['id']}/issue")
    login(client, staff["tech"])
    post_json(client, f"{SAMPLES}/{again['id']}/answer", {"result": "bad"})
    assert done() == [*steps, (funnels.SAMPLE_FEEDBACK, None)]


def test_issue_of_a_closed_deal_and_a_deal_past_samples(client, staff, goods):
    """Сделка ушла с этапа образцов: этап не меняется, задача «получить отзыв» ставится."""
    deal_id = deal_at_samples(client, staff["manager"])
    item = ask(client, deal_id, goods).json()
    post_json(client, f"{DEALS}/{deal_id}/stage", {"stage": "trial"})
    login(client, staff["store"])
    post_json(client, f"{STOCK}/{item['id']}/issue")
    deal = Deal.objects.get(pk=deal_id)
    assert deal.stage == "trial"
    assert Task.objects.filter(deal=deal, kind=funnels.SAMPLE_FEEDBACK).count() == 1
    assert not AuditLog.objects.filter(action="deals.stage_changed", data__by="samples").exists()
    # Этап «Тест» не начинается заново: задача этапа одна.
    assert Task.objects.filter(deal=deal, kind="trial").count() == 1

    # Сделка закрылась успехом до выдачи: клиент купил, образцы ему ещё нужны. Сделку не трогаем.
    login(client, staff["manager"])
    second = ask(client, deal_id, goods).json()
    Deal.objects.filter(pk=deal_id).update(result=Deal.Result.WON, closed_at=timezone.now())
    login(client, staff["store"])
    issued = post_json(client, f"{STOCK}/{second['id']}/issue").json()
    assert (issued["status"], issued["deal_closed"]) == ("issued", True)
    assert Task.objects.filter(deal=deal, kind=funnels.SAMPLE_FEEDBACK).count() == 1
    assert SampleRequest.objects.get(pk=second["id"]).issued_by == staff["store"]


def test_head_sees_all_and_the_menu_has_samples(client, staff, goods):
    deal_id = deal_at_samples(client, staff["manager"])
    ask(client, deal_id, goods)
    login(client, staff["head"])
    page = client.get(SAMPLES).json()
    assert (page["total"], page["counts"]["requested"]) == (1, 1)
    assert client.get(SAMPLES, {"deal_id": deal_id}).json()["total"] == 1
    # РОП заказывает образцы в сделке менеджера: заявка — менеджера сделки.
    assert ask(client, deal_id, goods).json()["owner"] == "m1@example.kz"
    login(client, staff["other"])
    assert client.get(SAMPLES, {"deal_id": deal_id}).json() == {"error": "not_found"}
    login(client, staff["head"])
    me = client.get("/api/v1/me").json()
    assert "samples" in me["menu"]
    login(client, staff["tech"])
    assert client.get("/api/v1/me").json()["menu"][0] == "samples"  # главный экран технолога


def test_people_are_named_by_name_and_only_then_by_mail(client, make_user, goods):
    """T62: в заявке стоял адрес почты менеджера. Имя есть — имя, имени нет — почта."""
    from apps.accounts.service import person_name

    named = make_user(email="n1@example.kz", first_name="Дана", last_name="Сеитова")
    login(client, named)
    deal_id = deal_at_samples(client, named)
    assert ask(client, deal_id, goods).json()["owner"] == "Дана Сеитова"
    assert person_name(make_user(email="n2@example.kz")) == "n2@example.kz"
    assert person_name(None) == ""


def test_the_longest_waiting_request_stands_first(client, staff, goods):
    """Заявка от 22.12 стояла под заявками от 24.12: склад выдавал новые первыми (круг 73)."""
    deal_id = deal_at_samples(client, staff["manager"])
    ids = [ask(client, deal_id, goods).json()["id"] for _ in range(2)]

    def queue(url, view):
        return [row["id"] for row in client.get(url, {"view": view}).json()["items"]]

    assert queue(SAMPLES, "requested") == ids
    login(client, staff["store"])
    assert queue(STOCK, "requested") == ids
    for item in ids:
        post_json(client, f"{STOCK}/{item}/issue")
    assert queue(STOCK, "issued") == ids
    SampleRequest.objects.update(status="done")
    login(client, staff["tech"])
    assert queue(SAMPLES, "done") == ids[::-1]  # история — от новых к старым


# ---------- Путь образца целиком (круг 91, D-309) ----------


def open_tasks(deal_id, kind) -> list[Task]:
    return list(Task.objects.filter(deal_id=deal_id, kind=kind, state=Task.State.OPEN))


def missing(client, item, product, value=True):
    return post_json(client, f"{STOCK}/{item['id']}/missing",
                     {"product_id": product.pk, "missing": value})  # fmt: skip


def test_store_says_there_is_no_sample(client, staff, goods):
    deal_id = deal_at_samples(client, staff["manager"])
    item = ask(client, deal_id, goods).json()
    assert missing(client, item, goods["glaze"]).status_code == 403  # отмечает склад
    login(client, staff["store"])
    seen = missing(client, item, goods["glaze"]).json()
    assert [line["missing"] for line in seen["lines"]] == [True, False]
    assert missing(client, item, goods["old"]).json() == {"error": "not_found"}
    # Менеджер узнаёт сразу: 1 задача на сделку, второе нажатие её не удваивает.
    missing(client, item, goods["glaze"])
    missing(client, item, goods["filling"])
    task = open_tasks(deal_id, funnels.SAMPLE_MISSING)
    assert [row.assignee for row in task] == [staff["manager"]]
    assert task[0].due_at - timezone.now() <= timedelta(hours=2)
    # Нет ничего — выдавать нечего.
    assert post_json(client, f"{STOCK}/{item['id']}/issue").json() == {"error": "sample_nothing"}
    # Начинка нашлась: глазури всё ещё нет, задача стоит.
    missing(client, item, goods["filling"], False)
    assert len(open_tasks(deal_id, funnels.SAMPLE_MISSING)) == 1
    # Выдали то, что есть. Клиент глазурь не получил: отметка остаётся, решать больше нечего.
    issued = post_json(client, f"{STOCK}/{item['id']}/issue").json()
    assert [line["missing"] for line in issued["lines"]] == [True, False]
    assert open_tasks(deal_id, funnels.SAMPLE_MISSING) == []
    assert missing(client, item, goods["glaze"]).json() == {"error": "sample_status"}
    names = AuditLog.objects.filter(action__in=("samples.missing", "samples.found"))
    assert [(row.action, row.data["product"]) for row in names.order_by("id")] == [
        ("samples.missing", "Глазурь белая (5кг)"),
        ("samples.missing", "Начинка вишня"),
        ("samples.found", "Начинка вишня"),
    ]


@pytest.mark.parametrize("ends", ["found", "cancel"])
def test_the_missing_task_goes_with_its_reason(client, staff, goods, ends):
    deal_id = deal_at_samples(client, staff["manager"])
    first, second = (ask(client, deal_id, goods).json() for _ in range(2))
    login(client, staff["store"])
    missing(client, first, goods["glaze"])
    missing(client, second, goods["glaze"])
    # Задачу закрывает заявка, а не «Готово»: иначе склад ждал бы ответа молча.
    login(client, staff["manager"])
    task = open_tasks(deal_id, funnels.SAMPLE_MISSING)[0]
    answer = post_json(client, f"{DEALS}/tasks/{task.pk}/done")
    assert (answer.status_code, answer.json()) == (422, {"error": "sample_required"})
    for item, left in ((first, 1), (second, 0)):
        if ends == "cancel":
            login(client, staff["manager"])
            post_json(client, f"{SAMPLES}/{item['id']}/cancel")
        else:
            login(client, staff["store"])
            missing(client, item, goods["glaze"], False)
        assert len(open_tasks(deal_id, funnels.SAMPLE_MISSING)) == left


def test_issue_by_mistake_goes_back(client, staff, goods):
    deal_id = deal_at_samples(client, staff["manager"])
    first, second = (ask(client, deal_id, goods).json() for _ in range(2))
    login(client, staff["store"])
    assert post_json(client, f"{STOCK}/{first['id']}/back").json() == {"error": "sample_status"}
    for item in (first, second):
        post_json(client, f"{STOCK}/{item['id']}/issue")
    # Вторые образцы у клиента: сделка остаётся на тесте, отзыв ждём только о них.
    back = post_json(client, f"{STOCK}/{first['id']}/back").json()
    assert (back["status"], back["issued_at"], back["feedback_due"]) == ("requested", None, None)
    assert SampleRequest.objects.get(pk=first["id"]).issued_by is None
    assert Deal.objects.get(pk=deal_id).stage == "trial"
    assert len(open_tasks(deal_id, funnels.SAMPLE_FEEDBACK)) == 1
    # Не выдавали ничего: сделка возвращается на образцы, у менеджера её задача.
    post_json(client, f"{STOCK}/{second['id']}/back")
    deal = Deal.objects.get(pk=deal_id)
    assert deal.stage == "samples" and open_tasks(deal_id, funnels.SAMPLE_FEEDBACK) == []
    assert len(open_tasks(deal_id, "samples")) == 1
    moved = AuditLog.objects.filter(action="deals.stage_changed").order_by("id").last()
    assert moved.data == {"from": "trial", "to": "samples", "by": "samples"}
    assert AuditLog.objects.filter(action="samples.taken_back").count() == 2
    # После отзыва выдачу не снять: образцы у клиента были.
    post_json(client, f"{STOCK}/{first['id']}/issue")
    login(client, staff["manager"])
    post_json(client, f"{SAMPLES}/{first['id']}/answer", {"result": "good"})
    login(client, staff["store"])
    assert post_json(client, f"{STOCK}/{first['id']}/back").json() == {"error": "sample_status"}


def test_going_back_leaves_a_deal_that_moved_on(client, staff, goods):
    deal_id = deal_at_samples(client, staff["manager"])
    item = ask(client, deal_id, goods).json()
    login(client, staff["store"])
    post_json(client, f"{STOCK}/{item['id']}/issue")
    Deal.objects.filter(pk=deal_id).update(stage="terms")
    post_json(client, f"{STOCK}/{item['id']}/back")
    assert Deal.objects.get(pk=deal_id).stage == "terms"
    post_json(client, f"{STOCK}/{item['id']}/issue")
    Deal.objects.filter(pk=deal_id).update(stage="trial", result=Deal.Result.LOST)
    post_json(client, f"{STOCK}/{item['id']}/back")
    assert Deal.objects.get(pk=deal_id).stage == "trial"  # закрытую сделку CRM не двигает


def test_refusal_cancels_the_samples_not_yet_given(client, staff, goods):
    deal_id = deal_at_samples(client, staff["manager"])
    given, waits = (ask(client, deal_id, goods).json() for _ in range(2))
    login(client, staff["store"])
    post_json(client, f"{STOCK}/{given['id']}/issue")
    login(client, staff["manager"])
    post_json(client, f"{DEALS}/{deal_id}/lost", {"reason": "price"})
    login(client, staff["store"])
    # Склад не готовит образцы тому, кто отказался.
    assert client.get(STOCK).json()["counts"] == {"requested": 0, "issued": 1}
    assert client.get(f"{STOCK}/{waits['id']}").json()["status"] == "cancelled"
    log = AuditLog.objects.get(action="samples.cancelled")
    assert (log.data, log.object_id) == ({"by": "deal"}, str(waits["id"]))
    # Выданные остались: отзыв записать можно, но срок уже не горит.
    login(client, staff["manager"])
    seen = client.get(f"{SAMPLES}/{given['id']}").json()
    assert (seen["status"], seen["deal_closed"]) == ("issued", True)


def test_feedback_has_a_day_and_can_be_corrected(client, staff, goods):
    deal_id = deal_at_samples(client, staff["manager"])
    first, second = (ask(client, deal_id, goods).json() for _ in range(2))
    assert first["feedback_due"] is None and first["deal_closed"] is False
    login(client, staff["store"])
    for item in (first, second):
        post_json(client, f"{STOCK}/{item['id']}/issue")
    login(client, staff["manager"])
    row = SampleRequest.objects.get(pk=first["id"])
    seen = client.get(f"{SAMPLES}/{first['id']}").json()
    late = datetime.fromisoformat(seen["feedback_due"]) - row.issued_at - timedelta(days=5)
    assert abs(late) < timedelta(seconds=1)
    # Отзыв об одной заявке не снимает напоминание о другой.
    done = post_json(client, f"{SAMPLES}/{first['id']}/answer", {"result": "bad"}).json()
    assert (done["result"], done["feedback_due"]) == ("bad", None)
    assert len(open_tasks(deal_id, funnels.SAMPLE_FEEDBACK)) == 1
    # Менеджер ошибся строкой: исправил, напоминание о второй заявке на месте.
    fixed = post_json(client, f"{SAMPLES}/{first['id']}/answer",
                      {"result": "good", "note": "Легла ровно"}).json()  # fmt: skip
    assert (fixed["status"], fixed["result"], fixed["result_note"]) == (
        "done",
        "good",
        "Легла ровно",
    )
    task = open_tasks(deal_id, funnels.SAMPLE_FEEDBACK)
    assert len(task) == 1
    # «Готово» без отзыва оставляло заявку ждать вечно.
    answer = post_json(client, f"{DEALS}/tasks/{task[0].pk}/done")
    assert answer.json() == {"error": "sample_required"}
    post_json(client, f"{SAMPLES}/{second['id']}/answer", {"result": "none"})
    assert open_tasks(deal_id, funnels.SAMPLE_FEEDBACK) == []


def test_pieces_are_whole(client, staff, goods):
    deal_id = deal_at_samples(client, staff["manager"])
    box = product("Коробка", "К-1", unit="шт")

    def send(quantity):
        lines = [{"product_id": box.pk, "quantity": quantity}]
        return post_json(client, SAMPLES, {"deal_id": deal_id, "lines": lines})

    assert send("0.5").json() == {"error": "whole_pieces"}
    assert send("2").status_code == 200


def test_store_rereads_one_request(client, staff, goods):
    """Раздела «Образцы» у склада нет: окно склада перечитывает заявку по своему адресу."""
    deal_id = deal_at_samples(client, staff["manager"])
    item = ask(client, deal_id, goods).json()
    assert client.get(f"{STOCK}/{item['id']}").status_code == 403
    login(client, staff["store"])
    assert client.get(f"{STOCK}/{item['id']}").json()["status"] == "requested"
    assert client.get(f"{STOCK}/999999").json() == {"error": "not_found"}


def test_store_does_not_read_the_answer(client, staff, goods):
    """Список склада показывает 2 вида заявок: адрес 1 заявки не говорит больше списка (D-309)."""
    deal_id = deal_at_samples(client, staff["manager"])
    item = ask(client, deal_id, goods).json()
    SampleRequest.objects.filter(pk=item["id"]).update(tech_note="Хранить в тепле")
    login(client, staff["store"])
    assert client.get(f"{STOCK}/{item['id']}").json()["tech_note"] == "Хранить в тепле"
    post_json(client, f"{STOCK}/{item['id']}/issue")
    login(client, staff["manager"])
    answer = {"result": "bad", "note": "Берут у другого поставщика"}
    assert post_json(client, f"{SAMPLES}/{item['id']}/answer", answer).status_code == 200
    login(client, staff["store"])
    seen = client.get(f"{STOCK}/{item['id']}")
    assert "поставщика" not in seen.content.decode()
    closed = seen.json()
    assert closed["status"] == "done"
    assert [closed[key] for key in ("result", "result_note", "tech_note")] == ["", "", ""]


def test_second_request_of_a_deal_in_trial(client, staff, goods):
    """Сделка уже в тесте: этап не меняется, а задачи второй заявки живут по её состоянию."""
    deal_id = deal_at_samples(client, staff["manager"])
    first, second = (ask(client, deal_id, goods).json() for _ in range(2))
    login(client, staff["store"])
    post_json(client, f"{STOCK}/{first['id']}/issue")
    missing(client, second, goods["glaze"])
    assert len(open_tasks(deal_id, funnels.SAMPLE_MISSING)) == 1
    post_json(client, f"{STOCK}/{second['id']}/issue")
    assert open_tasks(deal_id, funnels.SAMPLE_MISSING) == []
    # О первых образцах клиент уже сказал: ошибка со вторыми не возвращает сделку назад.
    login(client, staff["manager"])
    post_json(client, f"{SAMPLES}/{first['id']}/answer", {"result": "good"})
    login(client, staff["store"])
    post_json(client, f"{STOCK}/{second['id']}/back")
    assert Deal.objects.get(pk=deal_id).stage == "trial"


def test_closed_deal_gets_no_missing_task(client, staff, goods):
    deal_id = deal_at_samples(client, staff["manager"])
    item = ask(client, deal_id, goods).json()
    Deal.objects.filter(pk=deal_id).update(result=Deal.Result.WON, closed_at=timezone.now())
    login(client, staff["store"])
    assert missing(client, item, goods["glaze"]).status_code == 200
    assert open_tasks(deal_id, funnels.SAMPLE_MISSING) == []


def test_more_requests_wait_than_tasks_stand(client, staff):
    """Этап меняли вручную, и задач меньше, чем заявок без отзыва: ни одна не снимается зря."""
    deal_id = deal_at_samples(client, staff["manager"])
    for _ in range(2):
        Task.objects.create(deal_id=deal_id, kind=funnels.SAMPLE_FEEDBACK, due_at=timezone.now())
    deals_service.samples_answered(deal_id, waiting=3, actor=staff["manager"])
    assert len(open_tasks(deal_id, funnels.SAMPLE_FEEDBACK)) == 2
