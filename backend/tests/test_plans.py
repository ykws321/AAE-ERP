"""План месяца, утверждение директором и выполнение плана (S53); бонус по сетке (S59)."""

from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone

from apps.audit.models import AuditLog
from apps.catalog.models import Product
from apps.clients.models import Client
from apps.orders.models import Order
from apps.plans import service as plans
from apps.plans.models import Grid, Plan
from apps.reports import metrics as m

from . import test_channels as chat
from .test_channels import gateway_settings, gw, staff  # noqa: F401
from .test_report_panels import order, product
from .test_reports import at

URL = "/api/v1/plans"
MONTH = "2026-11-01"
DAY = date(2026, 11, 10)


def post(client, path, body=None):
    return client.post(path, body or {}, content_type="application/json")


def people_lines(team, total="1000", new="2"):
    return [{"owner_id": team["m1"].pk, "metric": "shipped_sum", "target": total},
            {"owner_id": team["m1"].pk, "metric": "new_clients", "target": new}]  # fmt: skip


# --- Метрики ----------------------------------------------------------------------------------


def test_elapsed():
    month = date(2026, 11, 1)
    assert m.elapsed(month, date(2026, 10, 15)) == Decimal("0.0")
    assert m.elapsed(month, month) == Decimal("3.3")  # 1 день из 30
    assert m.elapsed(month, date(2026, 11, 30)) == Decimal("100.0")
    assert m.elapsed(month, date(2027, 1, 5)) == Decimal("100.0")


# --- План и правила ---------------------------------------------------------------------------


def test_plan_of_the_next_month_waits_on_the_day_screen(client, staff, monkeypatch):  # noqa: F811
    """План на новый месяц составляют заранее. РОП видит, что плана нет, директор — что план ждёт
    его (T62, круг 77)."""

    def day(user, on):
        monkeypatch.setattr(timezone, "localdate", lambda *args: on)
        chat.login(client, user)
        return client.get("/api/v1/today").json()

    late, early = date(2026, 12, 25), date(2026, 12, 24)
    # Планов компания не ведёт: CRM о них молчит.
    assert day(staff["head"], late)["plan_missing"] is None
    Plan.objects.create(month=date(2026, 11, 1), status="approved")
    # Прошлый месяц был с планом, этот — без: напоминание стоит с первого дня.
    assert day(staff["head"], date(2026, 12, 1))["plan_missing"] == "2026-12-01"
    Plan.objects.create(month=date(2026, 12, 1), status="approved")
    assert day(staff["head"], early)["plan_missing"] is None  # до января 8 дней
    assert day(staff["head"], late)["plan_missing"] == "2027-01-01"  # 7 дней
    assert day(staff["m1"], late)["plan_missing"] is None
    monkeypatch.setattr(timezone, "localdate", lambda *args: late)
    chat.login(client, staff["head"])
    assert post(client, f"{URL}/2027-01-01", {"lines": people_lines(staff)}).status_code == 200
    today = day(staff["head"], late)
    assert (today["plan_missing"], today["approvals"]["plan"]) == (None, None)
    today = day(staff["director"], late)
    assert (today["plan_missing"], today["approvals"]["plan"]) == (None, "2027-01-01")
    # Ждут 2 плана — CRM зовёт к ближайшему.
    Plan.objects.create(month=date(2027, 2, 1), status="approval")
    assert day(staff["director"], late)["approvals"]["plan"] == "2027-01-01"
    Plan.objects.filter(month=date(2027, 2, 1)).delete()
    assert post(client, f"{URL}/2027-01-01/approve").status_code == 200
    assert day(staff["director"], late)["approvals"]["plan"] is None
    # План прошлого месяца утверждать поздно: он не ждёт.
    Plan.objects.filter(month=date(2026, 11, 1)).update(status="approval")
    assert day(staff["director"], late)["approvals"]["plan"] is None


def test_new_plan_starts_with_goals_of_the_month_before(client, staff):  # noqa: F811
    product("G", "Глазурь")
    chat.login(client, staff["head"])
    lines = [*people_lines(staff), {"owner_id": staff["m2"].pk, "metric": "shipped_sum",
             "target": "700"}, {"group": "Глазурь", "metric": "shipped_sum",
             "target": "500"}]  # fmt: skip
    post(client, f"{URL}/{MONTH}", {"lines": lines})
    Plan.objects.get().lines.create(group="Старая группа", metric="shipped_sum", target=9)
    staff["m2"].is_active = False
    staff["m2"].save()
    before = client.get(f"{URL}/2026-12-01").json()["before"]
    # Кто ушёл и какой группы больше нет, в новый план не идёт.
    assert [(row["owner_id"], row["group"], row["metric"], row["target"]) for row in before] == [
        (staff["m1"].pk, "", "shipped_sum", "1000.00"), (staff["m1"].pk, "", "new_clients", "2.00"),
        (None, "Глазурь", "shipped_sum", "500.00")]  # fmt: skip
    assert client.get(f"{URL}/{MONTH}").json()["before"] == []


def test_head_sets_plan_and_director_approves(client, staff):  # noqa: F811
    product("G", "Глазурь")
    chat.login(client, staff["head"])
    lines = [*people_lines(staff), {"group": "Глазурь", "metric": "shipped_sum", "target": "500"},
             {"owner_id": staff["m2"].pk, "metric": "shipped_sum", "target": "0"}]  # fmt: skip
    plan = post(client, f"{URL}/{MONTH}", {"lines": lines}).json()
    assert plan["status"] == "approval" and plan["can_edit"] and not plan["can_approve"]
    assert len(plan["lines"]) == 3  # цель 0 — нет цели
    assert {row["name"] for row in plan["people"]} >= {"Тимур", "Алия"}
    assert plan["groups"] == ["Глазурь"] and plan["updated_by"]
    assert post(client, f"{URL}/{MONTH}/approve").json() == {"error": "forbidden"}
    event = AuditLog.objects.get(action="plans.saved")
    # Сумма целей людей; цель группы — другой разрез тех же продаж, в сумму она не входит.
    assert event.data == {"month": MONTH, "lines": 3, "total_was": "0.00", "total": "1000.00"}

    chat.login(client, staff["director"])
    seen = client.get(f"{URL}/{MONTH}").json()
    assert seen["can_approve"] and not seen["can_edit"]
    assert post(client, f"{URL}/{MONTH}", {"lines": []}).json() == {"error": "forbidden"}
    done = post(client, f"{URL}/{MONTH}/approve").json()
    assert done["status"] == "approved" and done["approved_by"] and not done["can_approve"]
    assert AuditLog.objects.get(action="plans.approved").data == {
        "month": MONTH,
        "total": "1000.00",
    }
    assert post(client, f"{URL}/{MONTH}/approve").json() == {"error": "bad_status"}
    assert post(client, f"{URL}/2026-12-01/approve").json() == {"error": "not_found"}

    chat.login(client, staff["head"])
    again = post(client, f"{URL}/{MONTH}", {"lines": people_lines(staff, "2000")}).json()
    # Любая правка снова ждёт директора.
    assert again["status"] == "approval" and not again["can_approve"]

    # Цели всех продавцов менеджер не видит: свой план — в «Мои показатели».
    chat.login(client, staff["m1"])
    assert client.get(f"{URL}/{MONTH}").json() == {"error": "forbidden"}
    assert post(client, f"{URL}/{MONTH}", {"lines": []}).json() == {"error": "forbidden"}
    chat.login(client, staff["lead"])
    view = client.get(f"{URL}/{MONTH}").json()
    assert not view["can_edit"] and not view["can_approve"]


def test_plan_lines_are_checked(client, staff):  # noqa: F811
    product("G", "Глазурь")
    chat.login(client, staff["head"])
    m1 = staff["m1"].pk

    def save(lines, month=MONTH):
        return post(client, f"{URL}/{month}", {"lines": lines}).json()

    assert save([{"owner_id": m1, "metric": "margin", "target": "1"}]) == {"error": "bad_line"}
    assert save([{"group": "Мак", "metric": "shipped_sum", "target": "1"}]) == {
        "error": "bad_line"}  # группы нет в справочнике  # fmt: skip
    assert save([{"group": "Глазурь", "metric": "new_clients", "target": "1"}]) == {
        "error": "bad_line"}  # fmt: skip
    assert save([{"group": "Глазурь", "owner_id": m1, "metric": "shipped_sum",
                  "target": "1"}]) == {"error": "bad_line"}  # fmt: skip
    director = staff["director"].pk
    assert save([{"owner_id": director, "metric": "shipped_sum", "target": "1"}]) == {
        "error": "bad_line"}  # директор не продавец  # fmt: skip
    assert save([*people_lines(staff), people_lines(staff)[0]]) == {"error": "bad_line"}
    assert save([{"owner_id": m1, "metric": "shipped_sum", "target": "-1"}]) == {
        "error": "bad_target"}  # fmt: skip
    assert save([{"owner_id": m1, "metric": "shipped_sum", "target": "1e13"}]) == {
        "error": "bad_target"}  # fmt: skip
    # 5 миллионов с точками между разрядами — не 5 000 ₸ (T62, круг 110).
    assert save([{"owner_id": m1, "metric": "shipped_sum", "target": "5000.000"}]) == {
        "error": "bad_target"}  # fmt: skip
    assert save([{"owner_id": m1, "metric": "new_clients", "target": "1.5"}]) == {
        "error": "bad_target"}  # fmt: skip
    now = timezone.now()
    Product.objects.bulk_create(
        Product(onec_ref=f"g{n}", name=f"Товар {n}", name_key=f"товар {n}", group_name=f"Г{n}",
                synced_at=now) for n in range(501))  # fmt: skip
    many = [{"group": f"Г{n}", "metric": "shipped_sum", "target": "1"} for n in range(501)]
    assert save(many) == {"error": "bad_line"}  # больше 500 целей
    assert save(many[:500])["status"] == "approval"
    Plan.objects.all().delete()
    assert save(people_lines(staff), "2026-11-15") == {"error": "bad_month"}
    assert client.get(f"{URL}/ноябрь").json() == {"error": "bad_month"}
    assert not Plan.objects.exists()


def test_seller_who_left_stays_in_the_old_plan(client, staff):  # noqa: F811
    chat.login(client, staff["head"])
    post(client, f"{URL}/{MONTH}", {"lines": people_lines(staff)})
    staff["m1"].is_active = False
    staff["m1"].save()
    # Тимур ушёл: его цель в плане остаётся, РОП может её изменить.
    plan = post(client, f"{URL}/{MONTH}", {"lines": people_lines(staff, "3000")}).json()
    assert plan["lines"][0]["target"] == "3000.00"
    assert {row["name"]: row["active"] for row in plan["people"]}["Тимур"] is False
    assert post(client, "/api/v1/plans/2026-12-01", {"lines": people_lines(staff)}).json() == {
        "error": "bad_line"}  # в новом плане его нет  # fmt: skip


def test_plan_with_a_group_gone_from_1c_is_still_saved(client, staff):  # noqa: F811
    """Группу переименовали в 1С: РОП получал отказ на любую правку плана месяца (T62, круг 61)."""
    Product.objects.create(onec_ref="g-1", name="Глазурь", name_key="глазурь", group_name="Глазурь",
                           synced_at=timezone.now())  # fmt: skip
    chat.login(client, staff["head"])
    glaze = {"group": "Глазурь", "metric": "shipped_sum", "target": "500"}
    assert post(client, f"{URL}/{MONTH}", {"lines": [glaze]}).status_code == 200
    Product.objects.filter(group_name="Глазурь").update(group_name="Глазури")
    lines = [*people_lines(staff), {**glaze, "target": "700"}]
    plan = post(client, f"{URL}/{MONTH}", {"lines": lines}).json()
    assert plan["groups"] == ["Глазури"]  # экран видит: группы плана в каталоге нет
    assert [row["target"] for row in plan["lines"] if row["group"]] == ["700.00"]
    # В другой план ушедшую группу не поставить, а убранная из этого назад не вернётся.
    other = post(client, "/api/v1/plans/2026-12-01", {"lines": [glaze]})
    assert other.json() == {"error": "bad_line"}
    assert post(client, f"{URL}/{MONTH}", {"lines": people_lines(staff)}).status_code == 200
    assert post(client, f"{URL}/{MONTH}", {"lines": [glaze]}).json() == {"error": "bad_line"}


def test_the_same_goals_keep_the_approval(client, staff):  # noqa: F811
    """«Сохранить план» без правок снимало утверждение: план снова ждал директора (круг 119)."""
    chat.login(client, staff["head"])
    post(client, f"{URL}/{MONTH}", {"lines": people_lines(staff)})
    chat.login(client, staff["director"])
    post(client, f"{URL}/{MONTH}/approve")
    chat.login(client, staff["head"])
    at = Plan.objects.get().updated_at
    # Порядок строк другой, а цели те же.
    same = post(client, f"{URL}/{MONTH}", {"lines": people_lines(staff)[::-1]}).json()
    assert same["status"] == "approved" and same["approved_by"]
    assert Plan.objects.get().updated_at == at
    assert AuditLog.objects.filter(action="plans.saved").count() == 1


def test_edit_waits_and_the_approved_goals_stay_in_force(client, staff):  # noqa: F811
    """Правка РОП сразу меняла план и порог бонуса, хотя директор её не видел (D-346)."""
    chat.login(client, staff["head"])
    draft = post(client, f"{URL}/{MONTH}", {"lines": people_lines(staff)}).json()
    assert draft["approved_lines"] is None  # плана ещё никто не утверждал: другого нет
    month, m1 = date.fromisoformat(MONTH), staff["m1"].pk
    assert plans.targets(month)["status"] == "approval"
    assert plans.targets(month)["people"][m1]["shipped_sum"] == 1000
    chat.login(client, staff["director"])
    assert post(client, f"{URL}/{MONTH}/approve").json()["approved_lines"] is None

    chat.login(client, staff["head"])
    edit = post(client, f"{URL}/{MONTH}", {"lines": people_lines(staff, "400")}).json()
    assert edit["status"] == "approval" and edit["approved_by"]
    was = {(row["owner_id"], row["metric"]): row["target"] for row in edit["approved_lines"]}
    assert was == {(m1, "shipped_sum"): "1000.00", (m1, "new_clients"): "2.00"}
    kept = plans.targets(month)
    assert kept["status"] == "changed" and kept["people"][m1]["shipped_sum"] == 1000
    # РОП видит, что правка ждёт, а менеджер — свой утверждённый план.
    period = {"day_from": "2026-11-01", "day_to": "2026-11-30"}

    def tiles(panel):
        rows = client.get(f"/api/v1/reports/{panel}", period).json()["tiles"]
        return {tile["key"]: tile["value"] for tile in rows}

    assert (tiles("plan")["plan_status"], tiles("plan")["plan_sum"]) == ("changed", "1000.00")
    chat.login(client, staff["m1"])
    assert (tiles("mine")["plan_status"], tiles("mine")["plan_sum"]) == ("approved", "1000.00")
    chat.login(client, staff["head"])
    assert AuditLog.objects.filter(action="plans.saved").latest("id").data == {
        "month": MONTH, "lines": 2, "total_was": "1000.00", "total": "400.00"}  # fmt: skip
    # Вернул утверждённые цели — директору решать нечего.
    back = post(client, f"{URL}/{MONTH}", {"lines": people_lines(staff)}).json()
    assert back["status"] == "approved" and back["approved_lines"] is None

    post(client, f"{URL}/{MONTH}", {"lines": people_lines(staff, "400")})
    chat.login(client, staff["director"])
    post(client, f"{URL}/{MONTH}/approve")
    assert plans.targets(month)["status"] == "approved"
    assert plans.targets(month)["people"][m1]["shipped_sum"] == 400
    # Следующая правка сравнивается с последним утверждением, а не с первым.
    chat.login(client, staff["head"])
    third = post(client, f"{URL}/{MONTH}", {"lines": people_lines(staff, "900")}).json()
    assert [row["target"] for row in third["approved_lines"]] == ["400.00", "2.00"]


def test_goal_taken_from_a_gone_seller_stays_visible(client, staff):  # noqa: F811
    """РОП убрал цель ушедшего: директор видит, чью цель убрали, а РОП может её вернуть (D-346)."""
    product("G", "Глазурь")
    glaze = {"group": "Глазурь", "metric": "shipped_sum", "target": "500"}
    second = {"owner_id": staff["m2"].pk, "metric": "shipped_sum", "target": "700"}
    chat.login(client, staff["head"])
    post(client, f"{URL}/{MONTH}", {"lines": [*people_lines(staff), second, glaze]})
    chat.login(client, staff["director"])
    post(client, f"{URL}/{MONTH}/approve")
    staff["m1"].is_active = False
    staff["m1"].save()
    Product.objects.update(group_name="Глазури")
    chat.login(client, staff["head"])
    edit = post(client, f"{URL}/{MONTH}", {"lines": [second]}).json()
    assert {row["name"]: row["active"] for row in edit["people"]}["Тимур"] is False
    back = post(client, f"{URL}/{MONTH}", {"lines": [*people_lines(staff), second, glaze]})
    assert back.status_code == 200 and back.json()["status"] == "approved"


def test_plan_without_goals_does_not_wait_for_the_director(client, staff):  # noqa: F811
    chat.login(client, staff["head"])
    empty = [{"owner_id": staff["m1"].pk, "metric": "shipped_sum", "target": "0"}]
    for lines in ([], empty):
        assert post(client, f"{URL}/{MONTH}", {"lines": lines}).json() == {"error": "plan_empty"}
    assert not Plan.objects.exists() and plans.waiting() is None
    # План поставили не на тот месяц: пока его никто не утвердил, он убирается.
    post(client, f"{URL}/{MONTH}", {"lines": people_lines(staff)})
    gone = post(client, f"{URL}/{MONTH}", {"lines": empty}).json()
    assert gone["status"] == "none" and gone["updated_at"] is None and not Plan.objects.exists()
    event = AuditLog.objects.get(action="plans.removed")
    assert event.data == {"month": MONTH, "total_was": "1000.00", "total": "0.00"}
    assert event.object_id and AuditLog.objects.filter(action="plans.saved").count() == 1
    # Утверждённый план пустым не станет.
    post(client, f"{URL}/{MONTH}", {"lines": people_lines(staff)})
    chat.login(client, staff["director"])
    post(client, f"{URL}/{MONTH}/approve")
    chat.login(client, staff["head"])
    assert post(client, f"{URL}/{MONTH}", {"lines": []}).json() == {"error": "plan_empty"}
    assert Plan.objects.get().lines.count() == 2


def test_plan_shows_the_result_of_the_month_before(client, staff, monkeypatch):  # noqa: F811
    glaze, plain = product("G", "Глазурь"), product("P", "Мак", "")
    cafe = Client.objects.create(name="Проба кафе", name_key="проба кафе")
    bakery = Client.objects.create(name="Проба пекарня", name_key="проба пекарня")
    m1, m2 = staff["m1"], staff["m2"]
    order(cafe, m1, shipped=date(2026, 10, 1), items=[(glaze, "600", None, None)])
    order(cafe, m1, shipped=date(2026, 10, 31), items=[(plain, "50", None, None)])
    order(bakery, m2, shipped=date(2026, 9, 30), items=[(glaze, "7", None, None)])
    order(bakery, m2, shipped=date(2026, 10, 5), items=[(glaze, "300", None, None)])
    order(bakery, None, shipped=date(2026, 10, 6), items=[(glaze, "10", None, None)])
    order(bakery, m2, shipped=DAY, items=[(glaze, "999", None, None)])  # ноябрь
    chat.login(client, staff["head"])
    last = client.get(f"{URL}/{MONTH}").json()["last"]
    assert last["month"] == "2026-10-01"
    people = {row["owner_id"]: (row["shipped_sum"], row["new_clients"])
              for row in last["rows"] if not row["group"]}  # fmt: skip
    # Клиент без менеджера и товар без группы ничьей строкой не стоят.
    assert people == {m1.pk: ("650.00", 1), m2.pk: ("300.00", 0)}
    groups = {row["group"]: row["shipped_sum"] for row in last["rows"] if row["group"]}
    assert groups == {"Глазурь": "910.00"}
    # Месяц впереди: прошлый для него ещё не начался.
    monkeypatch.setattr(timezone, "localdate", lambda *args: date(2026, 11, 30))
    assert client.get(f"{URL}/2027-01-01").json()["last"] == {"month": "2026-12-01", "rows": []}
    # Идущий месяц — по сегодня: завтрашней отгрузки ещё нет.
    monkeypatch.setattr(timezone, "localdate", lambda *args: DAY - timedelta(days=1))
    assert client.get(f"{URL}/2026-12-01").json()["last"]["rows"] == []


# --- Выполнение плана -------------------------------------------------------------------------


def test_plan_panel_and_own_bonus(client, staff, monkeypatch):  # noqa: F811
    glaze, poppy = product("G", "Глазурь"), product("P", "Мак", "Мак")
    cafe = Client.objects.create(name="Проба кафе", name_key="проба кафе")
    bakery = Client.objects.create(name="Проба пекарня", name_key="проба пекарня")
    m1, m2 = staff["m1"], staff["m2"]
    order(bakery, m2, shipped=date(2026, 10, 20), items=[(glaze, "100", None, None)])
    paid = order(cafe, m1, shipped=DAY, items=[(glaze, "600", None, None)])
    Order.objects.filter(pk=paid.pk).update(paid_at=at(DAY))
    late = order(bakery, m1, shipped=DAY + timedelta(days=1), items=[(poppy, "200", None, None)])
    Order.objects.filter(pk=late.pk).update(paid_at=at(date(2026, 12, 1)))  # оплата в декабре
    other = order(bakery, m2, shipped=DAY + timedelta(days=2), items=[(poppy, "300", None, None)])
    Order.objects.filter(pk=other.pk).update(paid_at=at(DAY + timedelta(days=2)))
    order(bakery, m2, shipped=date(2026, 12, 1), items=[(glaze, "999", None, None)])  # декабрь
    chat.login(client, staff["head"])
    post(client, f"{URL}/{MONTH}", {"lines": [*people_lines(staff),
         {"group": "Глазурь", "metric": "shipped_sum", "target": "1200"}]})  # fmt: skip
    # Сетка в работе с января: 1 % отгрузок, 2 % оплат, 100 за нового клиента, порог плана 50 %.
    gate = {"who": "all", "gate": "50"}
    rules = [{"name": "Доля отгрузок", "kind": "percent", "base": "shipped", "scope": "own",
              "rate": "1", **gate},
             {"name": "Доля оплат", "kind": "percent", "base": "paid", "scope": "own",
              "rate": "2", **gate},
             {"name": "За нового клиента", "kind": "fixed", "base": "shipped",
              "event": "new_client", "amount": "100", **gate}]  # fmt: skip
    Grid.objects.create(name="Проба", status="active", since=date(2026, 1, 1),
                        rules=plans._stored(plans.clean_rules(rules)))  # fmt: skip
    period = {"day_from": "2026-11-01", "day_to": "2026-11-30"}

    chat.login(client, staff["head"])
    data = client.get("/api/v1/reports/plan", period).json()
    tiles = {tile["key"]: tile["value"] for tile in data["tiles"]}
    assert (tiles["plan_status"], tiles["plan_sum"], tiles["shipped_sum"]) == (
        "approval", "1000.00", "1100.00")  # fmt: skip
    assert (tiles["completion"], tiles["elapsed"]) == ("110.0", "100.0")
    assert (tiles["plan_new"], tiles["new_clients"]) == ("2.00", 1)  # кафе: первая отгрузка
    people = {row["owner"]: row for row in data["tables"][0]["rows"]}
    assert people["Тимур"]["completion"] == "80.0"
    # Бонус Тимура: 1% от 800 + 2% от 600 оплачено + 100 за нового клиента.
    assert people["Тимур"]["bonus"] == "120.00"
    assert people["Тимур"]["plan_new"] == "2.00" and people["Тимур"]["new_clients"] == 1
    groups = data["tables"][1]["rows"]
    assert groups == [{"group": "Глазурь", "plan_sum": "1200.00", "shipped_sum": "600.00",
                       "completion": "50.0"}]  # fmt: skip
    # Алия без плана, но с отгрузкой: она в таблице, порог 50% — бонуса нет.
    assert (people["Алия"]["plan_sum"], people["Алия"]["bonus"]) == (None, "0.00")

    chat.login(client, staff["m1"])
    mine = client.get("/api/v1/reports/mine", period).json()
    tiles = {tile["key"]: tile["value"] for tile in mine["tiles"]}
    assert (tiles["plan_sum"], tiles["completion"], tiles["bonus"]) == ("1000.00", "80.0", "120.00")
    # Свою цель по новым клиентам менеджер не видел нигде (T62, круг 119).
    assert (tiles["plan_status"], tiles["plan_new"], tiles["new_clients"]) == (
        "approval", "2.00", 1)  # fmt: skip
    rows = {row["part"]: row for row in mine["tables"][0]["rows"]}
    assert (rows["Доля отгрузок"]["base"], rows["Доля отгрузок"]["rate"]) == ("800.00", "1.00")
    assert (rows["Доля оплат"]["base"], rows["За нового клиента"]["new_count"]) == ("600.00", 1)
    assert rows["bonus_total"]["amount"] == "120.00"

    chat.login(client, staff["m2"])
    mine = client.get("/api/v1/reports/mine", period).json()
    assert not {tile["key"] for tile in mine["tiles"]} & {"plan_status", "plan_new", "new_clients"}
    rows = {row["part"]: row for row in mine["tables"][0]["rows"]}
    # Плана у Алии нет: порог плана не пройден — 0 и пометка «gate» у каждого правила.
    assert (rows["Доля оплат"]["amount"], rows["Доля оплат"]["bonus_note"]) == ("0.00", "gate")
    assert rows["bonus_total"]["amount"] == "0.00"

    # 15 ноября: факт и прогноз — по сегодня, не по конец периода.
    monkeypatch.setattr(timezone, "now", lambda: at(date(2026, 11, 15), 18))
    chat.login(client, staff["head"])
    tiles = {tile["key"]: tile["value"]
             for tile in client.get("/api/v1/reports/plan", period).json()["tiles"]}  # fmt: skip
    # Прогноз: факт 1100 + 1200 за 8 недель по 14 ноября / 56 дней × 15 оставшихся дней.
    assert (tiles["elapsed"], tiles["forecast"]) == ("50.0", "1421")
