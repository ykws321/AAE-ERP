"""1 запись правят 2 человека или 2 окна (T62, D-236): чужая правка не стирается молча."""

from datetime import date, timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.campaigns.models import AutoMessage, Campaign
from apps.catalog.models import PriceType, Product
from apps.channels.models import Channel
from apps.clients.models import Client
from apps.library import service as library
from apps.library.models import LibraryFile
from apps.orders.models import Order, Terms
from apps.plans.models import Grid, Plan
from apps.pricelists.models import Industry, PriceList, TechCard
from apps.website.models import Site, Version
from config.edits import merged, need_seen, stamp
from config.errors import ApiProblem

from .conftest import do_login, post_json
from .test_website import site  # noqa: F401

API = "/api/v1"
MONTH = "2026-11-01"
CHAIN = {"name": "Проба", "trigger": "return", "steps": [
    {"day": 0, "if": "always", "do": "task", "to": "owner", "text": "Позвоните"}]}  # fmt: skip


@pytest.fixture
def boss(client, make_user):
    make_user(email="boss@example.kz", role=Role.PLATFORM_OWNER)
    do_login(client, email="boss@example.kz")
    return client


@pytest.fixture
def base(db):
    """Товар, клиент и номер, на которых стоят все записи."""
    return {
        "client": Client.objects.create(name="Проба", name_key="проба"),
        "salt": Product.objects.create(onec_ref="r1", code="1", name="Соль", name_key="соль",
                                       group_name="Сырьё", unit="кг",
                                       synced_at=timezone.now()),
        "kind": PriceType.objects.create(use="sale", onec_ref="pt", name="Опт", currency="KZT"),
        "line": Channel.objects.create(code="wa1", title="Проба", state="working", mode="send"),
    }  # fmt: skip


def save(client, path, body, seen=None):
    extra = {} if seen is None else {"HTTP_X_SEEN": seen}
    return post_json(client, f"{API}{path}", body, **extra)


def find(rows, pk):
    return next(row for row in rows if row["id"] == pk)


def order_case(client, base):
    pk = save(client, "/orders", {"client_id": base["client"].pk}).json()["id"]
    lines = [{"product_id": base["salt"].pk, "quantity": "5", "price": "100"}]
    return (f"/orders/{pk}", {"note": "моя", "lines": []}, {"note": "чужая", "lines": lines},
            lambda: client.get(f"{API}/orders/{pk}").json()["updated_at"],
            lambda: Order.objects.values_list("note", "lines__quantity").get(pk=pk))  # fmt: skip


def terms_case(client, base):
    Terms.objects.create(client=base["client"])
    path = f"/orders/clients/{base['client'].pk}"
    return (f"{path}/terms", {"deferral_days": 5}, {"deferral_days": 30},
            lambda: client.get(f"{API}{path}").json()["terms"]["updated_at"],
            lambda: Terms.objects.get().deferral_days)  # fmt: skip


def list_case(client, base):
    body = {"spec": {"price_types": [base["kind"].pk], "groups": ["Сырьё"]}}
    pk = save(client, "/prices/lists", {"title": "Проба", **body}).json()["id"]
    return (f"/prices/lists/{pk}", {"title": "Мой", **body}, {"title": "Чужой", **body},
            lambda: find(client.get(f"{API}/prices/lists").json(), pk)["updated_at"],
            lambda: PriceList.objects.get(pk=pk).title)  # fmt: skip


def industry_case(client, base):
    pk = Industry.objects.create(name="Проба").pk
    return (f"/prices/industries/{pk}", {"name": "Моя"}, {"name": "Чужая"},
            lambda: find(client.get(f"{API}/prices/setup").json()["industries"], pk)["updated_at"],
            lambda: Industry.objects.get(pk=pk).name)  # fmt: skip


def card_case(client, base):
    body = {"sale_price": "100", "units_per_day": "1",
            "lines": [{"product_id": base["salt"].pk, "qty": "1"}]}  # fmt: skip
    save(client, "/prices/cards", {"name": "Проба", **body})
    pk = TechCard.objects.get().pk
    return (f"/prices/cards/{pk}", {"name": "Моя", **body}, {"name": "Чужая", **body},
            lambda: find(client.get(f"{API}/prices/cards").json()["items"], pk)["updated_at"],
            lambda: TechCard.objects.get().name)  # fmt: skip


def campaign_case(client, base):
    body = {"segment": "all", "channel_id": base["line"].pk, "text": "Проба"}
    pk = save(client, "/campaigns", {"name": "Проба", **body}).json()["id"]
    return (f"/campaigns/{pk}", {"name": "Моя", **body}, {"name": "Чужая", **body},
            lambda: client.get(f"{API}/campaigns/{pk}").json()["updated_at"],
            lambda: Campaign.objects.get().name)  # fmt: skip


def chain_case(client, base):
    pk = save(client, "/campaigns/chains", CHAIN).json()["items"][0]["id"]
    rows = lambda: client.get(f"{API}/campaigns/chains").json()["items"]  # noqa: E731
    return (f"/campaigns/chains/{pk}", {**CHAIN, "name": "Моя"}, {**CHAIN, "name": "Чужая"},
            lambda: find(rows(), pk)["updated_at"], lambda: rows()[0]["name"])  # fmt: skip


def grid_case(client, base):
    rule = {"name": "Бонус", "kind": "percent", "percent": "1", "base": "shipped",
            "scope": "own", "who": "all", "people": [], "groups": []}  # fmt: skip
    pk = save(client, "/plans/grids", {"name": "Проба", "rules": [rule]}).json()["id"]
    return (f"/plans/grids/{pk}", {"name": "Моя", "rules": []}, {"name": "Чужая", "rules": [rule]},
            lambda: find(client.get(f"{API}/plans/grids").json()["grids"], pk)["updated_at"],
            lambda: Grid.objects.get().name)  # fmt: skip


def plan_case(client, base):
    goal = lambda target: {"lines": [{"group": "Сырьё", "metric": "shipped_sum", "target": target}]}  # noqa: E731
    path = f"/plans/{MONTH}"
    save(client, path, goal("100"))
    return (path, goal("200"), goal("500"),
            lambda: client.get(f"{API}{path}").json()["updated_at"],
            lambda: [int(row.target) for row in Plan.objects.get().lines.all()])  # fmt: skip


def site_case(client, base):
    draft = client.get(f"{API}/site").json()["draft"]
    save(client, "/site/draft", {"draft": draft})
    named = lambda name: {"draft": {**draft, "company": {**draft["company"], "name": name}}}  # noqa: E731
    return ("/site/draft", named("Моя"), named("Чужая"),
            lambda: client.get(f"{API}/site").json()["draft_at"],
            lambda: Site.objects.get().draft["company"]["name"])  # fmt: skip


CASES = [order_case, terms_case, list_case, industry_case, card_case, campaign_case, chain_case,
         grid_case, plan_case, site_case]  # fmt: skip


@pytest.mark.parametrize("case", CASES)
def test_a_form_does_not_erase_what_somebody_else_saved(boss, base, case, request):
    if case is site_case:
        request.getfixturevalue("site")
    path, mine, theirs, version, kept = case(boss, base)
    opened = version()
    answer = save(boss, path, theirs, seen=opened)
    assert answer.status_code == 200, answer.json()
    now = kept()
    late = save(boss, path, mine, seen=opened)
    assert (late.status_code, late.json()) == (409, {"error": "changed_elsewhere"})
    assert kept() == now  # чужая правка цела
    # Открыли заново — правка проходит. Вкладка без заголовка (старый код) тоже пишет.
    assert version() != opened
    assert save(boss, path, mine, seen=version()).status_code == 200
    assert kept() != now
    assert save(boss, path, theirs).status_code == 200


def test_two_people_fill_a_record_that_did_not_exist(boss, base):
    """Условий, плана и правки автосообщения не было у обоих: второй видит отказ, а не стирает."""
    line = {"group": "Сырьё", "metric": "shipped_sum", "target": "500"}
    terms = f"/orders/clients/{base['client'].pk}/terms"
    row = boss.get(f"{API}/campaigns/auto").json()["items"][0]
    auto = f"/campaigns/auto/{row['kind']}"
    assert row["updated_at"] is None  # текст по умолчанию никто не правил
    for path, body in (
        (f"/plans/{MONTH}", {"lines": [line]}),
        (terms, {"deferral_days": 30}),
        (auto, {"text": "Проба"}),
    ):
        assert save(boss, path, body, seen="none").status_code == 200, path
        late = save(boss, path, body, seen="none")
        assert late.json() == {"error": "changed_elsewhere"}, path
    # Правка 1 сообщения заводит строки всех видов: у остальных правки по-прежнему нет.
    other = boss.get(f"{API}/campaigns/auto").json()["items"][1]
    assert AutoMessage.objects.filter(kind=other["kind"]).exists() and other["updated_at"] is None
    path = f"/campaigns/auto/{other['kind']}"
    assert save(boss, path, {"text": "Проба"}, seen="none").status_code == 200


def test_a_step_applies_to_what_the_person_sees(boss, base, site):  # noqa: F811
    """Отправка заказа, утверждение плана, сетка в работу, запуск кампании, публикация сайта."""
    month = timezone.localdate().replace(day=1)
    for case, step, body, done in (
        (order_case, "/submit", {}, lambda: Order.objects.get().stage != "draft"),
        (plan_case, "/approve", {}, lambda: Plan.objects.get().status == "approved"),
        (grid_case, "/activate", {"since": str(month)},
         lambda: Grid.objects.get().status == "active"),
        (campaign_case, "/launch", {}, lambda: Campaign.objects.get().status != "draft"),
        (site_case, "", {}, lambda: Version.objects.exists()),
    ):  # fmt: skip
        path, _, theirs, version, _ = case(boss, base)
        step = f"{path}{step}" if step else "/site/publish"
        opened = version()
        assert save(boss, path, theirs, seen=opened).status_code == 200
        late = save(boss, step, body, seen=opened)
        assert late.json() == {"error": "changed_elsewhere"}, step
        assert not done(), step
        if case is campaign_case:  # получателей нет: шаг дошёл до своей проверки
            assert save(boss, step, body, seen=version()).json() == {"error": "no_recipients"}
            continue
        answer = save(boss, step, body, seen=version())
        assert answer.status_code == 200, (step, answer.json())
        assert done(), step


def test_merged_changes_only_what_the_person_changed():
    """Список: было [1, 2, 3]. Человек убрал 2 и добавил 5, коллега за это время убрал 3 и
    добавил 4 (D-351). Без «было» пишет старая вкладка: список заменяет прежний целиком."""
    assert merged([1, 2, 4], [3, 1, 5], [1, 2, 3]) == [1, 5, 4]
    assert merged([1, 2, 4], [3, 1, 5, 1]) == [3, 1, 5]
    assert merged([1, 2], [], [1, 2]) == []
    assert merged([1, 2], [3], []) == [3, 1, 2]
    assert merged([1, 3], [3, 1], [1]) == [3, 1]  # оба добавили 1 и то же


def phones_of(pk):
    rows = Client.objects.get(pk=pk).contacts.all()
    return [(row.phone[-2:], row.name, row.is_primary) for row in rows]


def test_client_phones_added_by_somebody_else_stay(boss, base):
    """Форма карточки открыта, коллега добавил телефон: запись формы его не стирает (D-351)."""
    path, pk = f"/clients/{base['client'].pk}", base["client"].pk
    one, two, new, other = ({"phone": f"+7701000009{n}", "name": ""} for n in range(1, 5))
    was = [one, two]
    save(boss, path, {"contacts": was})
    save(boss, path, {"contacts": [one, {**two, "name": "Бухгалтер"}, other], "contacts_was": was})
    # Первая форма: второй телефон убрать не просили, подпись его не трогали, добавили третий.
    body = {"contacts": [one, two, new], "contacts_was": was}
    assert save(boss, path, body).status_code == 200
    assert phones_of(pk) == [
        ("91", "", True), ("92", "Бухгалтер", False), ("94", "", False), ("93", "", False)
    ]  # fmt: skip
    # Коллега назвал основным другой телефон, форма основной не меняла: выбор коллеги цел.
    save(boss, path, {"contacts": [other, one, two, new]})
    body = {"contacts": [{**one, "name": "Директор"}, two, new, other],
            "contacts_was": [one, two, new, other]}  # fmt: skip
    save(boss, path, body)
    assert phones_of(pk)[0] == ("94", "", True)
    assert ("91", "Директор", False) in phones_of(pk)
    # Основной меняет сам человек: его слово последнее.
    seen = [other, one, two, new]
    save(boss, path, {"contacts": [two, other, one, new], "contacts_was": seen})
    assert phones_of(pk)[0][0] == "92"
    # Убрал телефон: он уходит. Телефон, который за это время убрал коллега, не возвращается.
    Client.objects.get(pk=pk).contacts.filter(phone=new["phone"]).delete()
    save(boss, path, {"contacts": [two, one, new], "contacts_was": [two, other, one, new]})
    assert sorted(row[0] for row in phones_of(pk)) == ["91", "92"]
    # Старая вкладка пишет список целиком, как раньше.
    save(boss, path, {"contacts": [one]})
    assert phones_of(pk) == [("91", "", True)]
    # Форма открылась без телефонов, первым номер вписал коллега: основной — его.
    save(boss, path, {"contacts": [two], "contacts_was": []})
    assert phones_of(pk) == [("91", "", True), ("92", "", False)]


def test_products_of_a_file_added_by_somebody_else_stay(boss, base, monkeypatch):
    salt = base["salt"]
    names = ("Сахар", "Мука")
    sugar, flour = (
        Product.objects.create(onec_ref=f"r-{n}", code=n, name=n, name_key=n.lower(), unit="кг",
                               group_name="Сырьё", synced_at=timezone.now())
        for n in names
    )  # fmt: skip
    item = LibraryFile.objects.create(title="Сертификат", kind="quality", mime="application/pdf",
                                      size=1, path="x")  # fmt: skip
    item.products.set([salt, sugar])  # сахар добавил коллега, форма видела только соль
    body = {"product_ids": [salt.pk, flour.pk], "products_was": [salt.pk]}
    assert save(boss, f"/library/{item.pk}", body).status_code == 200
    assert set(item.products.all()) == {salt, sugar, flour}
    # Предел считается по итогу, вместе с чужими товарами.
    monkeypatch.setattr(library, "MAX_PRODUCTS", 2)
    body = {"product_ids": [salt.pk], "products_was": []}
    assert save(boss, f"/library/{item.pk}", body).json() == {"error": "too_many_products"}
    save(boss, f"/library/{item.pk}", {"product_ids": [salt.pk]})
    assert set(item.products.all()) == {salt}


def test_people_of_a_number_added_by_somebody_else_stay(boss, base, make_user):
    one, two, new = (make_user(email=f"m{n}@example.kz", role=Role.MANAGER) for n in range(3))
    line = base["line"]
    path = f"/chat/channels/{line.pk}"
    save(boss, path, {"member_ids": [one.pk, two.pk]})  # второго добавил коллега
    body = {"member_ids": [one.pk, new.pk], "members_was": [one.pk]}
    assert save(boss, path, body).status_code == 200
    people = lambda: set(line.members.values_list("user_id", flat=True))  # noqa: E731
    assert people() == {one.pk, two.pk, new.pk}
    # Коллега, которого форма не видела, уволен: правка номера всё равно записывается.
    type(two).objects.filter(pk=two.pk).update(is_active=False)
    body = {"member_ids": [one.pk], "members_was": [one.pk, new.pk]}
    assert save(boss, path, body).status_code == 200
    assert people() == {one.pk, two.pk}


def test_stamp_is_the_text_the_api_gives(boss, base, rf):
    """Заголовок сравнивается с ответом API буквально: микросекунды API не отдаёт."""
    moment = timezone.now().replace(microsecond=123456)
    assert stamp(moment).endswith(".123Z") and stamp(None) == "none"
    need_seen(rf.post("/"), moment)
    need_seen(None, moment)
    need_seen(rf.post("/", HTTP_X_SEEN=stamp(moment)), moment)
    later = moment + timedelta(milliseconds=1)
    pairs = [(stamp(moment), later), ("none", moment), (stamp(moment), None)]
    for seen, now in [*pairs, ("", moment), (str(date.today()), moment)]:
        with pytest.raises(ApiProblem) as caught:
            need_seen(rf.post("/", HTTP_X_SEEN=seen), now)
        assert (caught.value.status, caught.value.code) == (409, "changed_elsewhere")
