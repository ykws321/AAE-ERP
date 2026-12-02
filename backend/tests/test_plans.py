"""План месяца, утверждение директором, правила бонуса и выполнение плана (S53)."""

from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone

from apps.audit.models import AuditLog
from apps.catalog.models import Product
from apps.clients.models import Client
from apps.orders.models import Order
from apps.plans.models import Plan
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


def test_elapsed_and_bonus_gate():
    month = date(2026, 11, 1)
    assert m.elapsed(month, date(2026, 10, 15)) == Decimal("0.0")
    assert m.elapsed(month, month) == Decimal("3.3")  # 1 день из 30
    assert m.elapsed(month, date(2026, 11, 30)) == Decimal("100.0")
    assert m.elapsed(month, date(2027, 1, 5)) == Decimal("100.0")
    rule = {"sum_percent": Decimal("1.5"), "paid_percent": Decimal(2),
            "new_client_amount": Decimal(1000), "threshold_percent": Decimal(80)}  # fmt: skip
    found = m.bonus(rule, Decimal(10000), Decimal(5000), 2, Decimal(12500))  # ровно 80%
    assert (found["bonus_sum"], found["bonus_paid"], found["bonus_new"]) == (
        Decimal("150.00"), Decimal("100.00"), Decimal("2000.00"))  # fmt: skip
    assert found["total"] == Decimal("2250.00") and not found["gated"]
    assert m.bonus(rule, Decimal(10000), Decimal(0), 0, Decimal(12516))["total"] == 0  # 79,9%
    # Порог 80,01%: факт 8001 из 10000 — ровно 80,01%. Округлённые 80,0% порог бы не прошли.
    exact = {**rule, "threshold_percent": Decimal("80.01")}
    assert not m.bonus(exact, Decimal(8001), Decimal(0), 0, Decimal(10000))["gated"]
    assert m.bonus(exact, Decimal(8000), Decimal(0), 0, Decimal(10000))["gated"]
    assert m.bonus(rule, Decimal(10000), Decimal(0), 0, None)["gated"]  # нет плана — порог
    free = {**rule, "threshold_percent": Decimal(0)}
    assert m.bonus(free, Decimal(100), Decimal(0), 0, None)["total"] == Decimal("1.50")


# --- План и правила ---------------------------------------------------------------------------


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
    assert event.data == {"month": MONTH, "lines": 3}

    chat.login(client, staff["director"])
    seen = client.get(f"{URL}/{MONTH}").json()
    assert seen["can_approve"] and not seen["can_edit"]
    assert post(client, f"{URL}/{MONTH}", {"lines": []}).json() == {"error": "forbidden"}
    done = post(client, f"{URL}/{MONTH}/approve").json()
    assert done["status"] == "approved" and done["approved_by"] and not done["can_approve"]
    assert AuditLog.objects.get(action="plans.approved").data == {"month": MONTH}
    assert post(client, f"{URL}/{MONTH}/approve").json() == {"error": "bad_status"}
    assert post(client, f"{URL}/2026-12-01/approve").json() == {"error": "not_found"}

    chat.login(client, staff["head"])
    again = post(client, f"{URL}/{MONTH}", {"lines": people_lines(staff, "2000")}).json()
    # Любая правка снова ждёт директора.
    assert again["status"] == "approval" and again["approved_by"] == ""
    assert Plan.objects.get().approved_at is None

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
    assert "Тимур" in {row["name"] for row in plan["people"]}
    assert post(client, "/api/v1/plans/2026-12-01", {"lines": people_lines(staff)}).json() == {
        "error": "bad_line"}  # в новом плане его нет  # fmt: skip


def test_director_sets_bonus_rules(client, staff):  # noqa: F811
    rules = {"sum_percent": "1.5", "paid_percent": "2", "new_client_amount": "1000",
             "threshold_percent": "80"}  # fmt: skip
    chat.login(client, staff["head"])
    assert client.get(f"{URL}/rules").json()["sum_percent"] == "0.00"
    assert post(client, f"{URL}/rules", rules).json() == {"error": "forbidden"}
    chat.login(client, staff["director"])
    assert post(client, f"{URL}/rules", rules).json() == {
        "sum_percent": "1.50", "paid_percent": "2.00", "new_client_amount": "1000.00",
        "threshold_percent": "80.00"}  # fmt: skip
    for bad in ({"sum_percent": "101"}, {"paid_percent": "-1"},
                {"new_client_amount": "1000000000"}):  # fmt: skip
        assert post(client, f"{URL}/rules", {**rules, **bad}).json() == {"error": "bad_bonus"}
    event = AuditLog.objects.get(action="plans.rule_saved")
    assert event.data["threshold_percent"] == "80.00"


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
    chat.login(client, staff["director"])
    rules = {"sum_percent": "1", "paid_percent": "2", "new_client_amount": "100",
             "threshold_percent": "50"}  # fmt: skip
    post(client, f"{URL}/rules", rules)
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
    rows = {row["part"]: row for row in mine["tables"][0]["rows"]}
    assert (rows["bonus_sum"]["base"], rows["bonus_sum"]["rate"]) == ("800.00", "1.00")
    assert (rows["bonus_paid"]["base"], rows["bonus_new"]["new_count"]) == ("600.00", 1)
    assert rows["bonus_total"]["amount"] == "120.00"

    chat.login(client, staff["m2"])
    mine = client.get("/api/v1/reports/mine", period).json()
    rows = {row["part"]: row for row in mine["tables"][0]["rows"]}
    assert rows["bonus_gated"]["amount"] == "0.00" and rows["bonus_gated"]["rate"] == "50.00"

    # 15 ноября: факт и прогноз — по сегодня, не по конец периода.
    monkeypatch.setattr(timezone, "now", lambda: at(date(2026, 11, 15), 18))
    chat.login(client, staff["head"])
    tiles = {tile["key"]: tile["value"]
             for tile in client.get("/api/v1/reports/plan", period).json()["tiles"]}  # fmt: skip
    # Прогноз: факт 1100 + 1200 за 8 недель по 14 ноября / 56 дней × 15 оставшихся дней.
    assert (tiles["elapsed"], tiles["forecast"]) == ("50.0", "1421.43")
