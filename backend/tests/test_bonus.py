"""Сетки бонусов (S59, D-105): правила, ввод в работу директором, проверка на истории."""

from datetime import date, datetime, time
from decimal import Decimal
from importlib import import_module
from types import SimpleNamespace

from django.utils import timezone

from apps.audit.models import AuditLog
from apps.clients.models import Client
from apps.deals import service as deals
from apps.ledger.models import Counterparty, Sale, SaleLine
from apps.orders.models import Order
from apps.plans import service as plans
from apps.plans.models import Grid
from apps.reports import bonus

from . import test_channels as chat
from .test_channels import gateway_settings, gw, staff  # noqa: F401

URL = "/api/v1/plans"
NOV = date(2026, 11, 5)
D = Decimal


def who(user):
    return user.get_full_name() or user.email


def post(client, path, body=None):
    return client.post(path, body or {}, content_type="application/json")


def today(monkeypatch, day=date(2026, 12, 2)):
    moment = timezone.make_aware(datetime.combine(day, time(12, 0)))
    monkeypatch.setattr(timezone, "now", lambda: moment)


# --- Расчёт ------------------------------------------------------------------------------------


def row(owner, amount, client=1, doc=1, day=NOV, kind="c"):
    return {"owner_id": owner, "client": (kind, client), "doc": ("o", doc), "day": day,
            "amount": D(amount)}  # fmt: skip


def month(rows=None, *, targets=None, own=None, people=(1, 2, 3), first=None, seq=None):
    base = {"shipped": [], "paid": [], "settled": [], "revenue_1c": [], "margin_1c": []}
    base.update(rows or {})
    return {"rows": base, "first": {"crm": {}, "1c": {}, **(first or {})},
            "seq": {"crm": {}, "1c": {}, **(seq or {})}, "targets": targets or {},
            "own_shipped": own or {}, "people": set(people)}  # fmt: skip


def rule(kind, base="shipped", **extra):
    found = {"name": "", "kind": kind, "base": base, "who": "all", "people": [], "gate": D(0),
             "cap": D(0)}  # fmt: skip
    if kind == "percent":
        found.update(scope="own", rate=D(0), rates={}, threshold=D(0))
    elif kind == "steps":
        found.update(unit="month", value="percent", steps=[])
    else:
        found.update(event="new_client", amount=D(0))
    found.update(extra)
    return found


def totals(found):
    return {person: value["total"] for person, value in found.items()}


def test_company_profit_from_threshold_and_personal_rates():
    """Ответ 58: профит от 25 млн — всем 0,2 %; личный процент от профита по стажу."""
    rows = {"margin_1c": [row(1, "20000000"), row(2, "6000000"), row(None, "-500000")]}
    profit = rule("percent", "margin_1c", scope="company", rate=D("0.2"),
                  threshold=D(25000000))  # fmt: skip
    personal = rule("percent", "margin_1c", scope="company", rate=D("0.2"),
                    rates={"2": D("1.1")})  # fmt: skip
    found = bonus.month_bonus([profit, personal], month(rows))
    # Компания: 25 500 000 (строка без менеджера тоже профит компании).
    assert totals(found) == {1: D("102000.00"), 2: D("331500.00"), 3: D("102000.00")}
    assert found[2]["parts"][1]["rate"] == D("1.1")
    low = month({"margin_1c": [row(1, "24999999.99")]})
    part = bonus.month_bonus([profit], low)[1]["parts"][0]
    assert (part["amount"], part["note"]) == (D("0.00"), "threshold")


def test_own_percent_cap_negative_base_and_people_list():
    rows = {"shipped": [row(1, "10000"), row(2, "300")], "margin_1c": [row(3, "-500")]}
    # Ушедший сотрудник (2) не в списке работающих, но его продажи — его бонус.
    capped = rule("percent", rate=D(10), cap=D(700))
    only = rule("percent", rate=D(1), who="people", people=[2])
    minus = rule("percent", "margin_1c", rate=D(50))
    found = bonus.month_bonus([capped, only, minus], month(rows, people=(1, 3)))
    assert found[1]["parts"][0]["note"] == "cap"
    assert totals(found) == {1: D("700.00"), 2: D("33.00"), 3: D("0.00")}
    assert [part["rule"] for part in found[1]["parts"]] == [1, 3]  # правило 2 — только Алие
    alone = bonus.month_bonus([capped], month(rows, people=(1, 3)))
    assert totals(alone)[2] == D("30.00")  # бонус по своим продажам, хотя не в списке


def test_plan_gate_compares_the_exact_completion():
    gate = rule("percent", rate=D(1), gate=D("80.01"))
    rows = {"shipped": [row(1, "8001"), row(2, "8000"), row(3, "8000")]}
    data = month(rows, targets={1: D(10000), 2: D(10000)},
                 own={1: D(8001), 2: D(8000), 3: D(8000)})  # fmt: skip
    found = bonus.month_bonus([gate], data)
    # 80,01 % проходит порог 80,01 %; 80,00 % — нет; без плана — нет.
    assert totals(found) == {1: D("80.01"), 2: D("0.00"), 3: D("0.00")}
    assert found[3]["parts"][0]["note"] == "gate"


def test_new_client_steps_by_month_and_by_purchase():
    """Ответ 58: 25 % / 25 % / 10 % по каждому новому клиенту — по месяцам или по покупкам."""
    first = {"1c": {("c", 1): date(2026, 9, 15), ("c", 2): date(2026, 11, 3),
                    ("c", 3): date(2026, 6, 1), ("c", 4): date(2026, 10, 20)}}  # fmt: skip
    seq = {"1c": {("o", 10): 4, ("o", 20): 1, ("o", 21): 2, ("o", 30): 9}}
    rows = {"margin_1c": [row(1, "1000", client=1, doc=10), row(1, "2000", client=2, doc=20),
                          row(1, "1000", client=2, doc=21), row(1, "5000", client=3, doc=30),
                          row(1, "-500", client=4, doc=40)]}  # fmt: skip
    data = month(rows, first=first, seq=seq)
    steps = [D(25), D(25), D(10)]
    by_month = rule("steps", "margin_1c", steps=steps)
    part = bonus.month_bonus([by_month], data)[1]["parts"][0]
    # Клиент 1 — 3-й месяц: 10 % от 1000; клиент 2 — 1-й месяц: 25 % от 3000; клиент 4 —
    # 2-й месяц, только возврат: −125. Клиент 3 — 6-й месяц: вне ступеней.
    assert (part["amount"], part["count"], part["base_value"]) == (D("725.00"), 3, D("3500"))
    by_order = rule("steps", "margin_1c", unit="order", steps=steps)
    # Покупка 1 клиента 2 — 25 % от 2000, покупка 2 — 25 % от 1000. Возврат не покупка.
    assert totals(bonus.month_bonus([by_order], data))[1] == D("750.00")
    amounts = rule("steps", "margin_1c", value="amount", steps=[D(5000), D(3000)])
    # Сумма за ступень: клиент 2 — 1-й месяц (5000); клиент 4 — 2-й месяц, но только возврат.
    assert totals(bonus.month_bonus([amounts], data))[1] == D("5000.00")
    per_order = rule("steps", "margin_1c", unit="order", value="amount", steps=[D(700), D(300)])
    assert totals(bonus.month_bonus([per_order], data))[1] == D("1000.00")
    # Только возврат за месяц: ступени не дают минус. Возврат до первой покупки (ступень 0) —
    # не ступень, а не последняя ступень.
    back = month({"margin_1c": [row(1, "-500", client=4, doc=40)]}, first=first, seq=seq)
    assert totals(bonus.month_bonus([by_month], back))[1] == D("0.00")
    early = month({"margin_1c": [row(1, "1000", client=7, doc=70, day=date(2026, 10, 25))]},
                  first={"1c": {("c", 7): date(2026, 11, 3)}})  # fmt: skip
    assert totals(bonus.month_bonus([by_month], early))[1] == D("0.00")


def test_fixed_amount_for_new_client_and_for_each_purchase():
    first = {"crm": {("c", 1): NOV, ("c", 2): date(2026, 10, 1)}}
    seq = {"crm": {("o", 1): 1, ("o", 2): 2, ("o", 3): 3}}
    rows = {"shipped": [row(1, "100", client=1, doc=1), row(1, "100", client=1, doc=2,
                                                          day=date(2026, 11, 9)),
                        row(1, "100", client=2, doc=3, day=date(2026, 11, 7)),
                        row(2, "100", client=2, doc=4, day=date(2026, 11, 8))]}  # fmt: skip
    seq["crm"][("o", 4)] = 2
    data = month(rows, first=first, seq=seq)
    new = rule("fixed", amount=D(1000))
    each = rule("fixed", event="order", amount=D(50))
    found = bonus.month_bonus([new, each], data)[1]["parts"]
    assert [(part["count"], part["amount"]) for part in found] == [(1, D("1000.00")),
                                                                   (3, D("150.00"))]  # fmt: skip


def test_return_is_not_a_purchase_and_a_gone_seller_keeps_the_bonus():
    each = rule("fixed", "revenue_1c", event="order", amount=D(50))
    rows = {"revenue_1c": [row(1, "100", doc=1), row(1, "-100", doc=2)]}  # № 2 — возврат 1С
    assert totals(bonus.month_bonus([each], month(rows, seq={"1c": {("o", 1): 1}})))[1] == D("50")
    # Уволенного нет в списке сотрудников: бонус от оплат ему даёт его заказ.
    paid = rule("fixed", "paid", event="order", amount=D(50))
    data = month({"settled": [row(9, "100", doc=3)]}, seq={"crm": {("o", 3): 1}})
    assert totals(bonus.month_bonus([paid], data))[9] == D("50.00")


def test_new_client_is_paid_once_even_with_two_orders_on_the_first_day():
    """2 менеджера отгрузили новому клиенту в 1 день: бонус — у того, чья покупка первая."""
    rows = {"shipped": [row(1, "100", client=1, doc=1), row(2, "100", client=1, doc=2)]}
    data = month(rows, first={"crm": {("c", 1): NOV}},
                 seq={"crm": {("o", 1): 1, ("o", 2): 2}})  # fmt: skip
    found = totals(bonus.month_bonus([rule("fixed", amount=D(1000))], data))
    assert (found[1], found[2]) == (D("1000.00"), D("0.00"))


# --- Правила и права ---------------------------------------------------------------------------


def percent_rule(**extra):
    return {"name": "Доля отгрузок", "kind": "percent", "base": "shipped", "scope": "own",
            "who": "all", "rate": "1", **extra}  # fmt: skip


def test_bad_rules_are_refused(client, staff, monkeypatch):  # noqa: F811
    today(monkeypatch)
    chat.login(client, staff["head"])
    nobody = max(user.pk for user in staff.values()) + 100
    for bad in ([{"kind": "percent"}], [percent_rule(base="profit")], [percent_rule(rate="101")],
                [percent_rule(rate="-1")], [percent_rule(who="people", people=[])],
                [percent_rule(who="people", people=[nobody])],
                [percent_rule(rates={str(nobody): "1"})], [percent_rule(scope="team")],
                [percent_rule(threshold="x")],
                # «500.000» — это 500 тысяч, а не 500 ₸: сумма с 3 знаками не проходит (D-337).
                [percent_rule(threshold="500.000")], [percent_rule(cap="500.000")],
                [{**percent_rule(), "kind": "steps", "unit": "month", "value": "amount",
                  "steps": ["5.000"]}],
                [{**percent_rule(), "kind": "fixed", "event": "order", "amount": "5.000"}],
                [{**percent_rule(), "kind": "steps", "unit": "month", "value": "percent",
                  "steps": []}],
                [{**percent_rule(), "kind": "steps", "unit": "month", "value": "percent",
                  "steps": ["1"] * 13}],
                [{**percent_rule(), "kind": "steps", "unit": "week", "value": "percent",
                  "steps": ["25"]}],
                [{**percent_rule(), "kind": "fixed", "event": "call", "amount": "1"}],
                [percent_rule()] * 21, ["rule"]):  # fmt: skip
        answer = post(client, f"{URL}/grids", {"name": "Проба", "rules": bad})
        assert (answer.status_code, answer.json()) == (422, {"error": "bad_bonus"}), bad
    # Те же правила с суммой без лишней точки проходят: отказ выше — именно из-за неё.
    fine = [percent_rule(threshold="500000", cap="500.50"),
            {**percent_rule(), "kind": "steps", "unit": "month", "value": "amount",
             "steps": ["5000"]},
            {**percent_rule(), "kind": "steps", "unit": "month", "value": "percent",
             "steps": ["0.125"]},
            {**percent_rule(), "kind": "fixed", "event": "order", "amount": "5000"}]  # fmt: skip
    assert len(plans.clean_rules(fine)) == 4
    long = post(client, f"{URL}/grids", {"name": "я" * 121, "rules": []}).json()
    assert long == {"error": "bad_grid_name"}
    assert post(client, f"{URL}/grids", {"name": " ", "rules": []}).json() == {
        "error": "bad_grid_name"}  # fmt: skip
    assert not Grid.objects.exists()


def test_head_drafts_and_director_puts_the_grid_to_work(client, staff, monkeypatch):  # noqa: F811
    today(monkeypatch)
    chat.login(client, staff["head"])
    draft = post(client, f"{URL}/grids", {"name": "Сетка 2027", "rules": [
        percent_rule(rates={str(staff["m1"].pk): "1.5"}),
        {"kind": "steps", "base": "margin_1c", "who": "all", "unit": "month", "value": "percent",
         "steps": ["25", "25", "10"], "name": "Новый клиент"}]}).json()  # fmt: skip
    assert draft["status"] == "draft" and draft["rules"][1]["steps"] == ["25.00", "25.00", "10.00"]
    assert draft["rules"][0]["rates"] == {str(staff["m1"].pk): "1.50"}
    assert post(client, f"{URL}/grids/{draft['id']}/activate", {"since": "2026-12-01"}).json() == {
        "error": "forbidden"}  # fmt: skip
    chat.login(client, staff["director"])
    for since in ("2026-11-01", "2026-12-15"):  # прошлый месяц и не 1-е число
        answer = post(client, f"{URL}/grids/{draft['id']}/activate", {"since": since})
        assert answer.json() == {"error": "bad_since"}, since
    first = post(client, f"{URL}/grids/{draft['id']}/activate", {"since": "2026-12-01"}).json()
    assert (first["status"], first["since"], first["activated_by"]) == (
        "active", "2026-12-01", who(staff["director"]))  # fmt: skip
    # Сетку в работе нельзя менять и удалять: только копия.
    edit = post(client, f"{URL}/grids/{draft['id']}", {"name": "Правка", "rules": []})
    assert (edit.status_code, edit.json()) == (409, {"error": "grid_not_draft"})
    assert post(client, f"{URL}/grids/{draft['id']}/delete").json() == {"error": "grid_not_draft"}
    copy = post(client, f"{URL}/grids/{draft['id']}/copy").json()
    assert (copy["status"], copy["rules"]) == ("draft", first["rules"])
    second = post(client, f"{URL}/grids/{copy['id']}/activate", {"since": "2027-01-01"}).json()
    assert second["status"] == "active"
    old = Grid.objects.get(pk=draft["id"])
    assert (old.status, old.until) == ("archive", date(2026, 12, 1))
    assert plans.grid_for(date(2026, 12, 1))["id"] == draft["id"]
    assert plans.grid_for(date(2027, 3, 1))["id"] == copy["id"]
    assert plans.grid_for(date(2026, 11, 1)) is None
    spare = post(client, f"{URL}/grids/{copy['id']}/copy").json()
    assert post(client, f"{URL}/grids/{spare['id']}/delete").json() == {"ok": True}
    # Новая сетка с декабря раньше той, что ждёт января: январская уходит в архив, не начавшись.
    late = plans.copy_grid(staff["director"], copy["id"])
    plans.activate(staff["director"], late["id"], date(2026, 12, 1))
    assert plans.grid_for(date(2027, 2, 1))["id"] == late["id"]
    actions = set(AuditLog.objects.values_list("action", flat=True))
    assert {"plans.grid_saved", "plans.grid_activated", "plans.grid_copied",
            "plans.grid_deleted"} <= actions  # fmt: skip
    # Менеджер видит только сетку в работе, без списка людей и без правки.
    chat.login(client, staff["m1"])
    seen = client.get(f"{URL}/grids").json()
    assert [grid["id"] for grid in seen["grids"]] == [late["id"]]
    assert (seen["people"], seen["can_edit"], seen["can_activate"]) == ([], False, False)
    assert seen["own"] is True
    assert post(client, f"{URL}/grids", {"name": "Моя", "rules": []}).json() == {
        "error": "forbidden"}  # fmt: skip


def test_manager_gets_only_own_rules_and_the_lead_gets_names(client, staff, monkeypatch):  # noqa: F811
    """Менеджер видел личные ставки всех под номерами сотрудников, руководитель группы — тоже
    номера вместо имён (T62, круг 117)."""
    today(monkeypatch)
    m1, m2 = staff["m1"].pk, staff["m2"].pk
    rules = [rule("percent", rate="1", rates={str(m1): "1.5", str(m2): "2"}),
             rule("percent", "margin_1c", scope="company", rate="0.2", who="people", people=[m2]),
             rule("fixed", amount="100", who="people", people=[m1, m2])]  # fmt: skip
    chat.login(client, staff["head"])
    made = post(client, f"{URL}/grids", {"name": "Сетка", "rules": rules}).json()["id"]
    plans.activate(staff["director"], made, date(2026, 12, 1))

    def seen(person):
        chat.login(client, staff[person])
        found = client.get(f"{URL}/grids").json()
        rows = [(item["people"], item.get("rates")) for item in found["grids"][0]["rules"]]
        return rows, {row["id"] for row in found["people"]}, found["own"]

    assert seen("m1") == ([([], {str(m1): "1.50"}), ([m1], None)], set(), True)
    whole = [([], {str(m1): "1.50", str(m2): "2.00"}), ([m2], {}), ([m1, m2], None)]
    assert seen("lead") == (whole, {m1, m2}, False)  # имена только тех, кто назван
    rows, people, own = seen("head")
    assert (rows, own) == (whole, False) and people > {m1, m2}


def test_small_rate_is_kept_exactly(client, staff, monkeypatch):  # noqa: F811
    today(monkeypatch)
    chat.login(client, staff["head"])

    def saved(rate):
        own = {str(staff["m1"].pk): rate}
        body = {"name": "Сетка", "rules": [percent_rule(rate=rate, rates=own),
                {**percent_rule(), "kind": "steps", "unit": "month", "value": "percent",
                 "steps": [rate]}]}  # fmt: skip
        answer = post(client, f"{URL}/grids", body).json()
        if "error" in answer:
            return answer
        percent, steps = answer["rules"]
        return [percent["rate"], *percent["rates"].values(), *steps["steps"]]

    assert saved("0.125") == ["0.125"] * 3  # раньше — 0,12
    assert saved("0.2") == ["0.20"] * 3
    assert saved("0.00001") == {"error": "bad_bonus"}
    assert saved("100.001") == {"error": "bad_bonus"}


def test_history_check_names_months_without_a_plan(client, staff, monkeypatch):  # noqa: F811
    """Порог плана в месяце без плана даёт 0. Проверка на истории молчала о причине."""
    today(monkeypatch)
    cafe = Client.objects.create(name="Проба кафе", name_key="проба кафе")
    shipped(cafe, staff["m1"], "1000", date(2026, 10, 10))
    shipped(cafe, staff["m1"], "1000", date(2026, 11, 10))
    plans.save_plan(staff["head"], date(2026, 11, 1),
                    [{"owner_id": staff["m1"].pk, "group": "", "metric": "shipped_sum",
                      "target": D(1000)}])  # fmt: skip
    chat.login(client, staff["head"])

    def check(**extra):
        body = {"rules": [percent_rule(**extra)], "month_from": "2026-10-01",
                "month_to": "2026-11-01"}  # fmt: skip
        found = post(client, f"{URL}/simulate", body).json()
        return found["no_plan"], [row["bonus"] for row in found["rows"]]

    assert check(gate="80") == (["2026-10-01"], ["10.00"])
    assert check() == ([], ["10.00", "10.00"])


def test_the_list_marks_the_grid_that_waits_for_the_director(client, staff, monkeypatch):  # noqa: F811
    """Плитка дня говорит «Сетка бонусов ждёт ввода: 1», а в списке черновик РОП ничем не отличался
    от остальных (T62, круг 105). Правило у плитки и списка одно."""
    today(monkeypatch)
    chat.login(client, staff["head"])
    body = {"name": "Январь", "rules": [rule("percent", rate="3")]}
    made = post(client, f"{URL}/grids", body).json()["id"]
    post(client, f"{URL}/grids", {"name": "Пустая", "rules": []})

    def waits():
        rows = client.get(f"{URL}/grids").json()["grids"]
        return [row["id"] for row in rows if row["waits"]]

    assert waits() == []  # РОП в работу не вводит
    chat.login(client, staff["director"])
    assert waits() == [made]
    assert plans.grids_waiting(staff["director"]) == 1
    # Директор сохранил черновик сам: он его видел, ждать нечего.
    assert post(client, f"{URL}/grids/{made}", body).status_code == 200
    assert (waits(), plans.grids_waiting(staff["director"])) == ([], 0)


def test_grid_stays_editable_after_its_employee_is_gone(client, staff, monkeypatch):  # noqa: F811
    """Сетка называет человека поимённо и личной ставкой. Его отключили — сетку можно менять,
    его видно, и его можно убрать (T62, круг 59)."""
    today(monkeypatch)
    rules = [
        rule("percent", rate="3", rates={str(staff["m1"].pk): "5"}),
        rule("fixed", who="people", people=[staff["m1"].pk, staff["m2"].pk], event="order",
             amount="1000"),
    ]  # fmt: skip
    chat.login(client, staff["head"])
    made = post(client, f"{URL}/grids", {"name": "Сетка", "rules": rules})
    assert made.status_code == 200, made.content
    staff["m1"].is_active = False
    staff["m1"].save()
    shown = client.get(f"{URL}/grids").json()
    active = {person["id"]: person["active"] for person in shown["people"]}
    assert active[staff["m1"].pk] is False and active[staff["m2"].pk] is True

    path = f"{URL}/grids/{shown['grids'][0]['id']}"
    saved = post(client, path, {"name": "Сетка 2", "rules": shown["grids"][0]["rules"]})
    assert saved.status_code == 200, saved.content
    named = lambda: {row["id"] for row in client.get(f"{URL}/grids").json()["people"]}  # noqa: E731
    both, alone, rates = [staff["m1"].pk, staff["m2"].pk], [staff["m2"].pk], rules[0]["rates"]
    # Человека видно, пока его называет хоть 1 правило: поимённо или личной ставкой.
    for own, people, seen in ((rates, alone, True), ({}, both, True), ({}, alone, False)):
        rules[0]["rates"], rules[1]["people"] = own, people
        assert post(client, path, {"name": "Сетка 2", "rules": rules}).status_code == 200
        assert (staff["m1"].pk in named()) is seen


def test_old_rules_become_the_grid_in_work(db):
    """Миграция: правила бонуса S53 становятся сеткой в работе с января 2026, тот же расчёт."""
    migration = import_module("apps.plans.migrations.0002_bonus_grids")
    old = SimpleNamespace(sum_percent=D("1.5"), paid_percent=D(0), new_client_amount=D(100),
                          threshold_percent=D(80), updated_by_id=None)  # fmt: skip
    rules = SimpleNamespace(objects=SimpleNamespace(
        order_by=lambda *_: SimpleNamespace(first=lambda: old)))  # fmt: skip
    models = {"BonusRule": rules, "Grid": Grid}
    migration.rules_to_grid(SimpleNamespace(get_model=lambda app, name: models[name]), None)
    grid = plans.grid_for(date(2026, 11, 1))
    assert [(item["kind"], item["base"], item.get("rate"), item.get("amount"), item["gate"])
            for item in grid["rules"]] == [("percent", "shipped", D("1.5"), None, D(80)),
                                           ("fixed", "shipped", None, D(100), D(80))]  # fmt: skip
    plans.clean_rules(Grid.objects.get().rules)  # форма правил та же, что у новой сетки
    old.sum_percent = old.new_client_amount = D(0)
    Grid.objects.all().delete()
    migration.rules_to_grid(SimpleNamespace(get_model=lambda app, name: models[name]), None)
    assert not Grid.objects.exists()  # правил нет — сетки нет


# --- Проверка на истории -----------------------------------------------------------------------


def shipped(buyer, owner, total, day):
    moment = timezone.make_aware(datetime.combine(day, time(11, 0)))
    return Order.objects.create(client=buyer, owner=owner, stage="payment", stage_at=moment,
                                total=D(total), shipped_at=moment)  # fmt: skip


def test_simulation_on_history_compares_with_the_grid_in_work(client, staff, monkeypatch):  # noqa: F811
    today(monkeypatch)
    cafe = Client.objects.create(name="Проба кафе", name_key="проба кафе")
    bakery = Client.objects.create(name="Проба пекарня", name_key="проба пекарня")
    m1 = staff["m1"]
    shipped(cafe, m1, "1000", date(2026, 9, 10))
    shipped(cafe, m1, "2000", date(2026, 10, 12))
    shipped(bakery, m1, "500", date(2026, 11, 5))
    Grid.objects.create(name="Сейчас", status="active", since=date(2026, 1, 1),
                        rules=[{**percent_rule(), "rates": {}, "threshold": "0", "gate": "0",
                                "cap": "0", "people": []}])  # fmt: skip
    rules = [{"name": "Новый клиент", "kind": "steps", "base": "shipped", "who": "all",
              "unit": "month", "value": "percent", "steps": ["25", "25", "10"]},
             {"name": "За нового", "kind": "fixed", "base": "shipped", "who": "all",
              "event": "new_client", "amount": "1000"}]  # fmt: skip
    body = {"rules": rules, "month_from": "2026-09-01", "month_to": "2026-12-01"}
    chat.login(client, m1)
    assert post(client, f"{URL}/simulate", body).json() == {"error": "forbidden"}
    chat.login(client, staff["head"])
    found = post(client, f"{URL}/simulate", body).json()
    months = [(row["month"], row["owner"], row["bonus"], row["current"]) for row in found["rows"]]
    assert months == [("2026-09-01", "Тимур", "1250.00", "10.00"),
                      ("2026-10-01", "Тимур", "500.00", "20.00"),
                      ("2026-11-01", "Тимур", "1125.00", "5.00")]  # fmt: skip
    assert found["people"] == [{"owner_id": m1.pk, "owner": "Тимур", "bonus": "2875.00",
                                "current": "35.00"}]  # fmt: skip
    assert found["total"] == {"bonus": "2875.00", "current": "35.00"}
    assert found["rows"][0]["grid"] == "Сейчас"
    assert not Grid.objects.filter(name="Новый клиент").exists()  # проверка ничего не пишет
    for period in (("2026-09-01", "2027-01-01"), ("2026-10-01", "2026-09-01"),
                   ("2024-11-01", "2026-12-01"), ("2026-09-05", "2026-12-01")):  # fmt: skip
        answer = post(client, f"{URL}/simulate",
                      {"rules": rules, "month_from": period[0], "month_to": period[1]})  # fmt: skip
        assert answer.json() == {"error": "bad_period"}, period


def test_purchase_counts_from_payments_when_it_is_shipped_and_paid(client, staff, monkeypatch):  # noqa: F811
    """Новый клиент от оплат (T62, круг 117): отсрочка, предоплата и оплата в день отгрузки дают
    1 бонус в месяц, когда заказ и отгружен, и оплачен. Раньше платила только оплата в тот же
    день, а предоплата прошлого месяца терялась совсем."""
    today(monkeypatch)
    m1 = staff["m1"]
    days = {"отсрочка": (date(2026, 9, 25), date(2026, 10, 20)),
            "предоплата": (date(2026, 10, 5), date(2026, 9, 28)),
            "в тот же день": (date(2026, 10, 7), date(2026, 10, 7)),
            "не оплачен": (date(2026, 10, 8), None),
            "не отгружен": (None, date(2026, 10, 9))}  # fmt: skip
    for name, (sent, paid) in days.items():
        buyer = Client.objects.create(name=f"Проба {name}", name_key=f"проба {name}")
        order = shipped(buyer, m1, "1000", sent or paid)
        order.shipped_at = order.shipped_at if sent else None
        order.paid_at = paid and timezone.make_aware(datetime.combine(paid, time(11, 0)))
        order.save()
    # У этого клиента есть отгрузка без оплаты. Номер реализации 1С совпал с номером его
    # неотгруженного заказа: это не отгрузка заказа.
    shipped(order.client, m1, "1000", date(2026, 10, 2))
    old = Client.objects.create(name="Проба до CRM", name_key="проба до crm")
    party = Counterparty.objects.create(onec_ref="party-1", name="ТОО Проба", client=old)
    Sale.objects.create(pk=order.pk, onec_ref="s1", kind="sale", number="1", total=100, digest="x",
                        day=date(2026, 8, 3), counterparty=party)  # fmt: skip
    common = {"base": "paid", "who": "all"}
    chat.login(client, staff["head"])

    def bonus_of(rule, since="2026-09-01"):
        answer = post(client, f"{URL}/simulate", {"rules": [{**common, **rule}],
                      "month_from": since, "month_to": "2026-12-01"})  # fmt: skip
        return {row["month"]: row["bonus"] for row in answer.json()["rows"]}

    fixed = {"kind": "fixed", "amount": "1000"}
    steps = {"kind": "steps", "value": "percent", "steps": ["25", "10"]}
    october = "2026-10-01"
    assert bonus_of({**fixed, "event": "new_client"}) == {october: "3000.00"}
    assert bonus_of({**fixed, "event": "order"}) == {october: "3000.00"}
    # Предоплата пришла до начала проверки: заказ отгружен в ней и засчитан.
    assert bonus_of({**fixed, "event": "order"}, since=october) == {october: "3000.00"}
    # Отсрочка: первая покупка в сентябре, оплата в октябре — 2-й месяц клиента, 10 %.
    assert bonus_of({**steps, "unit": "month"}) == {october: "600.00"}
    assert bonus_of({**steps, "unit": "order"}) == {october: "750.00"}
    # Процент от оплат идёт по дню оплаты: предоплата — в сентябре.
    percent = {"kind": "percent", "scope": "own", "rate": "1"}
    assert bonus_of(percent) == {"2026-09-01": "10.00", october: "30.00"}


def test_simulation_with_1c_margin_goes_to_the_client_manager(client, staff, monkeypatch):  # noqa: F811
    today(monkeypatch)
    cafe = Client.objects.create(name="Проба кафе", name_key="проба кафе")
    shipped(cafe, staff["m2"], "100", date(2026, 3, 1))
    shipped(cafe, staff["m1"], "100", date(2026, 4, 1))  # последний заказ — Тимур
    deals.open_lead(cafe, owner=staff["m2"])  # сделка Алии: заказ важнее сделки
    party = Counterparty.objects.create(onec_ref="party-1", name="ТОО Кафе", client=cafe)
    stranger = Counterparty.objects.create(onec_ref="party-2", name="ИП без карточки")
    for ref, buyer, day, revenue, cost in (("s1", party, date(2026, 9, 20), 10000, 7000),
                                         ("s2", stranger, date(2026, 9, 21), 5000, 1000),
                                         ("s3", party, date(2026, 10, 3), 4000, 3000)):  # fmt: skip
        sale = Sale.objects.create(onec_ref=ref, kind="sale", number=ref, day=day,
                                   counterparty=buyer, total=revenue, digest="x")  # fmt: skip
        SaleLine.objects.create(sale=sale, line=1, product_ref="p", quantity=1, revenue=revenue,
                                vat=0, cost=cost)  # fmt: skip
    rules = [{"kind": "steps", "base": "margin_1c", "who": "all", "unit": "month",
              "value": "percent", "steps": ["25", "25", "10"]},
             {"kind": "percent", "base": "margin_1c", "scope": "company", "who": "people",
              "people": [staff["director"].pk], "rate": "10"}]  # fmt: skip
    chat.login(client, staff["head"])
    found = post(
        client,
        f"{URL}/simulate",
        {"rules": rules, "month_from": "2026-09-01", "month_to": "2026-10-01"},
    ).json()
    rows = {(row["month"], row["owner"]): row["bonus"] for row in found["rows"]}
    # Сентябрь: маржа кафе 3000 (1-й месяц, 25 %) — Тимуру; маржа без карточки — никому, но
    # входит в маржу компании: директору 10 % от 7000. Октябрь: 25 % от 1000; директору 100.
    assert rows == {("2026-09-01", "Тимур"): "750.00", ("2026-10-01", "Тимур"): "250.00",
                    ("2026-09-01", who(staff["director"])): "700.00",
                    ("2026-10-01", who(staff["director"])): "100.00"}  # fmt: skip


def test_director_learns_that_a_grid_waits(client, staff, monkeypatch):  # noqa: F811
    """Черновик сетки ждёт того, кто вводит её в работу; автор о своём черновике знает сам."""
    today(monkeypatch)

    def waits(person):
        chat.login(client, staff[person])
        return (client.get("/api/v1/today").json()["approvals"] or {}).get("grids")

    assert waits("director") == 0
    chat.login(client, staff["head"])
    draft = post(client, f"{URL}/grids", {"name": "Сетка", "rules": [percent_rule()]}).json()
    empty = post(client, f"{URL}/grids", {"name": "Заготовка", "rules": []}).json()
    assert (draft["status"], empty["status"]) == ("draft", "draft")
    assert waits("director") == 1  # пустую заготовку вводить рано
    assert waits("head") is None  # РОП сетку в работу не вводит
    # Черновик поправил сам директор: он о нём знает.
    plans.save_grid(staff["director"], draft["id"], "Сетка", [percent_rule()])
    assert waits("director") == 0
    plans.save_grid(staff["head"], draft["id"], "Сетка", [percent_rule()])
    assert waits("director") == 1
    plans.activate(staff["director"], draft["id"], date(2026, 12, 1))
    assert waits("director") == 0
