"""Журнал действий: запись, админка и раздел «Журнал действий» с фильтрами."""

from datetime import timedelta

from django.contrib import admin
from django.utils import timezone

from apps.accounts.models import Role, SectionOff, User
from apps.accounts.roles import ALL_SECTIONS
from apps.audit import api, service
from apps.audit.admin import AuditLogAdmin
from apps.audit.models import AuditLog
from apps.audit.service import client_ip, record
from apps.catalog.models import Product
from apps.channels.models import Channel, Dialog
from apps.claims.models import Claim
from apps.clients.models import Client
from apps.deals.models import Deal, Task
from apps.orders.models import Order
from apps.payments.models import Check
from apps.plans.models import Grid
from apps.samples.models import SampleRequest

from .conftest import do_login


def test_audit_admin_is_read_only(rf, admin_user):
    model_admin = AuditLogAdmin(AuditLog, admin.site)
    request = rf.get("/")
    request.user = admin_user
    assert model_admin.has_add_permission(request) is False
    assert model_admin.has_change_permission(request) is False
    assert model_admin.has_delete_permission(request) is False


def test_admin_pages_open(admin_client):
    record("test.event")
    for url in [
        "/admin/",
        "/admin/accounts/user/",
        "/admin/accounts/user/add/",
        "/admin/audit/auditlog/",
    ]:
        assert admin_client.get(url).status_code == 200, url


def test_admin_user_creation_writes_audit_without_password(admin_client, admin_user):
    response = admin_client.post(
        "/admin/accounts/user/add/",
        {
            "email": "New.Manager@Example.kz",
            "role": "manager",
            "usable_password": "true",
            "password1": "Long-Secret-77",
            "password2": "Long-Secret-77",
        },
    )
    assert response.status_code == 302, response.content.decode()[:500]
    user = User.objects.get(email="new.manager@example.kz")
    log = AuditLog.objects.get(action="user.created")
    assert log.actor == admin_user
    assert log.object_type == "accounts.user"
    assert log.object_id == str(user.pk)
    assert "Long-Secret-77" not in str(log.data)


def test_forwarded_header_is_used_only_behind_the_proxy(rf, settings):
    request = rf.get("/", HTTP_X_FORWARDED_FOR="203.0.113.9, 10.0.0.2", REMOTE_ADDR="10.0.0.1")
    settings.TRUST_PROXY_HEADERS = False
    assert client_ip(request) == "10.0.0.1"
    settings.TRUST_PROXY_HEADERS = True
    assert client_ip(request) == "203.0.113.9"


def test_bad_address_becomes_none(rf, settings):
    settings.TRUST_PROXY_HEADERS = True
    request = rf.get("/", HTTP_X_FORWARDED_FOR="not-an-address", REMOTE_ADDR="10.0.0.1")
    assert client_ip(request) is None


def test_record_stores_actor_and_object(make_user):
    user = make_user()
    log = record("user.checked", actor=user, obj=user, data={"k": 1})
    assert (log.actor_email, log.object_type, log.object_id) == (
        user.email,
        "accounts.user",
        str(user.pk),
    )
    assert log.ip is None


URL = "/api/v1/audit"


def actions(client, **query):
    answer = client.get(URL, query)
    assert answer.status_code == 200, answer.json()
    return [row["action"] for row in answer.json()]


def test_owner_filters_the_journal(client, make_user):
    owner = make_user(role=Role.PLATFORM_OWNER, first_name="Ерасыл")
    manager = make_user(email="mgr@example.kz", role=Role.MANAGER, first_name="Тимур")
    do_login(client)
    AuditLog.objects.all().delete()
    # Записи идут по порядку номера: старая запись создана первой.
    old = record("clients.updated", actor=owner)
    AuditLog.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=10))
    record("orders.created", actor=manager, data={"client": "Проба кафе"})
    record("chat.message_sent", actor=manager)
    record("auth.login", actor=owner)

    assert actions(client) == ["auth.login", "chat.message_sent", "orders.created",
                               "clients.updated"]  # fmt: skip
    # Группа — несколько модулей через запятую. Чужой модуль с тем же началом не входит.
    record("ordersx.fake", actor=owner)
    assert actions(client, groups="orders,chat") == ["chat.message_sent", "orders.created"]
    assert actions(client, actor="mgr@example.kz") == ["chat.message_sent", "orders.created"]
    # Поиск: код действия, почта или данные записи.
    assert actions(client, q="кафе") == ["orders.created"]
    today = timezone.localdate().isoformat()
    assert "clients.updated" not in actions(client, day_from=today)
    before = (timezone.localdate() - timedelta(days=5)).isoformat()
    assert actions(client, day_to=before) == ["clients.updated"]
    # Границы периода входят в него: день записи и «с», и «по».
    old_day = timezone.localtime(AuditLog.objects.get(pk=old.pk).created_at).date().isoformat()
    assert actions(client, day_from=old_day, day_to=old_day) == ["clients.updated"]
    row = client.get(URL, {"actor": "mgr@example.kz", "limit": 1}).json()[0]
    assert row["actor_name"] == "Тимур"
    assert client.get(URL, {"day_from": "вчера"}).json() == {"error": "bad_request"}


def test_owner_sees_the_people_of_the_journal(client, make_user):
    owner = make_user(role=Role.PLATFORM_OWNER)
    manager = make_user(email="mgr@example.kz", role=Role.MANAGER)
    do_login(client)
    record("chat.message_sent", actor=manager)
    record("chat.message_sent", actor=manager)
    record("jobs.done")  # запись системы: без сотрудника
    # Имя — как в строке журнала. Имени нет — почта.
    User.objects.filter(pk=manager.pk).update(first_name="Тимур", last_name="Абаев")
    assert client.get(f"{URL}/people").json() == [
        {"email": owner.email, "name": owner.email},
        {"email": "mgr@example.kz", "name": "Тимур Абаев"},
    ]
    # По алфавиту: «Әсем» и «анна» — в начале, а не после «Я».
    for email, name in (
        ("a@example.kz", "Яна"),
        ("b@example.kz", "Әсем"),
        ("c@example.kz", "анна"),
    ):
        record("chat.message_sent", actor=make_user(email=email, first_name=name))
    listed = [row["name"] for row in client.get(f"{URL}/people").json()]
    assert listed == [owner.email, "анна", "Әсем", "Тимур Абаев", "Яна"]
    # Сотрудника удалили, а почту дали новому: имя — у того, кто есть.
    AuditLog.objects.filter(actor=manager).first()
    record("chat.message_sent", actor=manager)
    AuditLog.objects.filter(pk=AuditLog.objects.filter(actor=manager).first().pk).update(actor=None)
    names = {row["email"]: row["name"] for row in client.get(f"{URL}/people").json()}
    assert names["mgr@example.kz"] == "Тимур Абаев"


def test_journal_scope_follows_the_role(client, make_user):
    manager = make_user(role=Role.MANAGER)
    other = make_user(email="m2@example.kz", role=Role.MANAGER)
    head = make_user(email="head@example.kz", role=Role.SALES_HEAD)
    store = make_user(email="store@example.kz", role=Role.STOREKEEPER)
    director = make_user(email="boss@example.kz", role=Role.DIRECTOR)
    cashier = make_user(email="cash@example.kz", role=Role.CASHIER)
    buyer = make_user(email="buy@example.kz", role=Role.PURCHASER)
    for actor in (manager, other, head, store, cashier, buyer):
        record("test.event", actor=actor)
    record("test.event")  # система

    def emails(user):
        do_login(client, user.email)
        return sorted(row["actor_email"] for row in client.get(URL, {"groups": "test"}).json())

    # Менеджер — свои действия, РОП — отдел продаж, директор — все (вкладка «Роли и экраны»).
    assert emails(manager) == ["manager@example.kz"]
    assert emails(head) == ["head@example.kz", "m2@example.kz", "manager@example.kz"]
    assert len(emails(director)) == 7
    assert emails(cashier) == ["cash@example.kz"]  # касса — только свои отметки (T32)
    assert emails(buyer) == ["buy@example.kz"]  # закуп — только свои действия (T37)
    do_login(client, manager.email)
    assert [row["email"] for row in client.get(f"{URL}/people").json()] == ["manager@example.kz"]
    do_login(client, store.email)
    assert client.get(URL).status_code == 403


def test_journal_pages_back_by_id(client, make_user):
    make_user(role=Role.PLATFORM_OWNER)
    for number in range(3):
        record("test.event", data={"n": number})
    do_login(client)
    page = client.get("/api/v1/audit", {"limit": 2, "groups": "test"}).json()
    assert [row["data"]["n"] for row in page] == [2, 1]
    older = client.get("/api/v1/audit", {"limit": 2, "groups": "test", "before": page[-1]["id"]})
    assert [row["data"]["n"] for row in older.json()] == [0]


# ---------- Имена вместо номеров и поиск по словам (D-238) ----------
NOW = timezone.now()


def rows_of(client, **query) -> dict:
    return {row["action"]: row for row in client.get(URL, query).json()}


def test_journal_calls_records_by_name(client, make_user):
    owner = make_user(role=Role.PLATFORM_OWNER, first_name="Айгуль")
    cafe = Client.objects.create(name="Кафе «Арай»")
    sweet = Client.objects.create(name="Сладкий дом")
    deal = Deal.objects.create(client=cafe, funnel="new_client", stage="new", stage_at=NOW)
    task = Task.objects.create(deal=deal, title="Отправить прайс", due_at=NOW)
    order = Order.objects.create(client=sweet, stage_at=NOW)
    glaze = Product.objects.create(name="Глазурь белая", code="1", synced_at=NOW)
    do_login(client)
    AuditLog.objects.all().delete()
    record("deals.created", obj=deal, data={"client": cafe.pk, "owner": owner.pk, "funnel": "new"})
    record("deals.reassigned", obj=deal, data={"from": None, "to": owner.pk})
    record("deals.task_done", obj=deal, data={"task": task.pk})
    # Задача этапа без своих слов: код «воронка_этап», слово для него знает экран.
    plain = Task.objects.create(deal=deal, kind="new", due_at=NOW)
    record("deals.task_added", data={"task": plain.pk})
    record("orders.returned", obj=order, data={"from": "check", "line": owner.pk})
    record("clients.pair_different", data={"low": cafe.pk, "high": sweet.pk, "count": cafe.pk})
    record("catalog.substitutes_set", obj=glaze, data={"before": [], "after": [glaze.pk, 10**6]})
    record("orders.terms_changed", data={"before": None, "after": {"client": cafe.pk, "docs": ""}})
    record("clients.merged", data={"absorbed": 10**6, "auto": True})
    grid = Grid.objects.create(name="Сетка декабря")
    record("plans.grid_copied", obj=grid, data={"from": grid.pk})

    rows = rows_of(client)
    named = {action: (row["object_name"], row["names"]) for action, row in rows.items()}
    assert named == {
        "deals.created": ("Кафе «Арай»", {"client": "Кафе «Арай»", "owner": "Айгуль"}),
        # У сделки «кому» — сотрудник, у заказа «откуда» — этап: он остаётся кодом.
        "deals.reassigned": ("Кафе «Арай»", {"to": "Айгуль"}),
        "deals.task_done": ("Кафе «Арай»", {"task": "Отправить прайс"}),
        "deals.task_added": ("", {"task": "new_client_new"}),
        "orders.returned": ("Сладкий дом", {}),
        "clients.pair_different": ("", {"low": "Кафе «Арай»", "high": "Сладкий дом"}),
        # Товара уже нет: в списке имён стоит его номер.
        "catalog.substitutes_set": ("Глазурь белая", {"after": "Глазурь белая, 1000000"}),
        "orders.terms_changed": ("", {"after.client": "Кафе «Арай»"}),
        "clients.merged": ("", {}),
        "plans.grid_copied": ("Сетка декабря", {"from": "Сетка декабря"}),
    }
    # Сами данные записи не меняются: журнал хранит номер.
    assert rows["deals.created"]["data"]["client"] == cafe.pk


def test_journal_names_take_one_query_for_a_kind(client, make_user, django_assert_max_num_queries):
    make_user(role=Role.PLATFORM_OWNER)
    do_login(client)
    for number in range(20):
        cafe = Client.objects.create(name=f"Кафе {number}")
        record("clients.updated", obj=cafe, data={"client": cafe.pk})
    with django_assert_max_num_queries(12):
        assert len(client.get(URL, {"groups": "clients"}).json()) == 20


def test_long_text_is_cut_in_the_name(client, make_user):
    make_user(role=Role.PLATFORM_OWNER)
    deal = Deal.objects.create(client=Client.objects.create(name="А"), stage_at=NOW)
    task = Task.objects.create(deal=deal, title="б" * 200, due_at=NOW)
    do_login(client)
    record("deals.task_done", data={"task": task.pk})
    assert rows_of(client)["deals.task_done"]["names"]["task"] == "б" * 119 + "…"


def test_journal_search_knows_words_names_and_numbers(client, make_user):
    make_user(role=Role.PLATFORM_OWNER)
    timur = make_user(email="tim@example.kz", role=Role.MANAGER, first_name="Тимур",
                      last_name="Абаев")  # fmt: skip
    cafe = Client.objects.create(name="Нан үйі")
    order = Order.objects.create(client=cafe, pk=327, stage_at=NOW)
    do_login(client)
    AuditLog.objects.all().delete()
    record("orders.paid", obj=order)
    record("library.uploaded", data={"size": 132700})
    record("claims.created", data={"order": 327})
    record("chat.message_sent", actor=timur)
    record("auth.login")

    # Слова действий знает экран: он присылает коды. Чужой код поиск не расширяет.
    assert actions(client, q="вход", actions="auth.login,auth.logout") == ["auth.login"]
    assert actions(client, q="вход") == []
    # Сотрудник — имя и фамилия в любом порядке, клиент — без казахских букв.
    assert actions(client, q="абаев тимур") == ["chat.message_sent"]
    assert actions(client, q="уйи нан") == ["orders.paid"]
    # Раскладку не переключили (D-356): «f,ftd nbveh» — «абаев тимур».
    assert actions(client, q="f,ftd nbveh") == ["chat.message_sent"]
    # Номер товара равен номеру клиента: журнал их не путает.
    twin = Product.objects.create(pk=cafe.pk, onec_ref="r-t", code="t", name="Мак", name_key="мак",
                                  synced_at=NOW)  # fmt: skip
    record("catalog.product_group_set", obj=twin)
    assert actions(client, q="уйи нан") == ["orders.paid"]
    # Все слова сразу: «Нан» без «Тимура» не подходит.
    assert actions(client, q="нан тимур") == []
    # Номер ищется целиком: «327» не находит файл размером 132700.
    assert actions(client, q="327") == ["claims.created", "orders.paid"]
    assert actions(client, q="№ 327") == ["claims.created", "orders.paid"]
    assert actions(client, q="Заказ № 327") == ["claims.created", "orders.paid"]
    assert actions(client, q="32") == []


def test_search_does_not_widen_the_scope(client, make_user):
    manager = make_user(role=Role.MANAGER)
    other = make_user(email="m2@example.kz", role=Role.MANAGER, first_name="Дана")
    cafe = Client.objects.create(name="Кафе «Арай»")
    record("clients.updated", actor=other, obj=cafe)
    record("clients.created", actor=manager, obj=cafe)
    do_login(client, manager.email)
    assert actions(client, q="арай") == ["clients.created"]
    assert actions(client, q="дана") == []
    assert actions(client, q="правка", actions="clients.updated") == []


def test_journal_hides_names_of_closed_records(client, make_user):
    """Имя видит тот, кому открыта сама запись (D-238). Остальным журнал оставляет номер."""
    manager = make_user(role=Role.MANAGER)
    other = make_user(email="m2@example.kz", role=Role.MANAGER)
    cafe = Client.objects.create(name="Кафе «Арай»")
    mine = Channel.objects.create(title="Мой номер", code="mine")
    mine.members.create(user=manager)
    alien = Channel.objects.create(title="Номер директора", code="alien")
    near = Dialog.objects.create(channel=mine, chat_id="1", title="Асель")
    far = Dialog.objects.create(channel=alien, chat_id="2", title="Арай Личная")
    deal = Deal.objects.create(client=cafe, stage_at=NOW, owner=other)
    order = Order.objects.create(client=cafe, stage_at=NOW, owner=other)
    do_login(client, manager.email)
    AuditLog.objects.all().delete()
    # Свои прошлые действия: сделку и заказ потом передали, на чужой номер доступ сняли.
    record("deals.closed", actor=manager, obj=deal)
    record("orders.created", actor=manager, obj=order)
    record("chat.linked", actor=manager, obj=far, data={"channel": alien.pk, "dialog": far.pk})
    record("chat.created", actor=manager, obj=near, data={"channel": mine.pk})
    record("clients.updated", actor=manager, obj=cafe)

    named = {code: (row["object_name"], row["names"]) for code, row in rows_of(client).items()}
    assert named == {
        "deals.closed": ("", {}),
        "orders.created": ("", {}),
        "chat.linked": ("", {}),
        "chat.created": ("Асель", {"channel": "Мой номер"}),
        "clients.updated": ("Кафе «Арай»", {}),
    }
    # Поиском закрытое имя тоже не подобрать.
    assert actions(client, q="арай") == ["clients.updated"]
    # Раздел «Клиенты» у человека убран: имени клиента в журнале нет.
    SectionOff.objects.create(user=manager, code="clients")
    assert rows_of(client)["clients.updated"]["object_name"] == ""
    assert actions(client, q="арай") == []


def test_section_taken_away_closes_own_records_too(client, make_user):
    """Своя сделка и свой заказ без раздела закрыты на экране — и в журнале имени у них нет."""
    manager = make_user(role=Role.MANAGER)
    cafe = Client.objects.create(name="Кафе «Арай»")
    line = Channel.objects.create(title="Мой номер", code="mine")
    line.members.create(user=manager)
    deal = Deal.objects.create(client=cafe, stage_at=NOW, owner=manager)
    own = {
        "deals.created": deal,
        "orders.created": Order.objects.create(client=cafe, stage_at=NOW, owner=manager),
        "payments.checked": Check.objects.create(
            key="a", day=NOW.date(), client=cafe, owner=manager, total=1
        ),
        "claims.created": Claim.objects.create(deal=deal),
        "samples.created": SampleRequest.objects.create(client=cafe, owner=manager),
        "chat.created": Dialog.objects.create(channel=line, chat_id="1", client=cafe),
    }
    do_login(client, manager.email)
    AuditLog.objects.all().delete()
    for action, row in own.items():
        record(action, actor=manager, obj=row)
    assert {row["object_name"] for row in rows_of(client).values()} == {"Кафе «Арай»"}
    assert set(actions(client, q="арай")) == set(own)
    for code in ("clients", "orders", "payments", "claims", "samples", "chat"):
        SectionOff.objects.create(user=manager, code=code)
    assert {row["object_name"] for row in rows_of(client).values()} == {""}
    assert actions(client, q="арай") == []


def test_every_kind_of_the_journal_has_a_name(make_user):
    """Номер в подробностях и в поиске знает свою модель: опечатка в виде молчала бы."""
    assert set(api.KEYS.values()) - set(service.KINDS) == set()
    everyone = [make_user(email=f"{role}@example.kz", role=role) for role in Role.values]
    for kind, (model, *_, (seen, _rows)) in service.KINDS.items():
        assert model._meta.label_lower == kind
        # Кому видно имя: всем или разделам с настоящими кодами.
        assert seen is service.EVERYONE or seen and seen <= set(ALL_SECTIONS), kind
        # Поля есть, и правило видимости работает для каждой роли.
        for person in everyone:
            assert service.names(kind, [10**6], person) == {}


def test_routine_exchange_stays_out_of_the_first_page(client, make_user):
    make_user(role=Role.PLATFORM_OWNER)
    do_login(client)
    AuditLog.objects.all().delete()
    record("orders.created")
    for _ in range(3):
        record("onec.sync_finished", data={"connector": "office-pc"})
    record("onec.tables_rebuilt")
    record("onec.sale_done")
    # Накладная в 1С — действие, а не ход обмена: она остаётся.
    assert actions(client) == ["onec.sale_done", "orders.created"]
    assert len(actions(client, groups="onec")) == 5
    assert actions(client, q="office") == ["onec.sync_finished"] * 3
    assert actions(client, q="обмен", actions="onec.tables_rebuilt") == ["onec.tables_rebuilt"]


def test_journal_finds_a_dialog_by_its_phone(client, make_user):
    """Диалог без имени назван телефоном: журнал находит его и цифрами, и как на экране."""
    make_user(role=Role.PLATFORM_OWNER)
    do_login(client)
    channel = Channel.objects.create(code="wa-journal", title="Номер")
    dialog = Dialog.objects.create(channel=channel, chat_id="77010000009", title="+77010000009",
                                   phone="+77010000009")  # fmt: skip
    AuditLog.objects.all().delete()
    record("chat.dialog_assigned", obj=dialog)
    product = Product.objects.create(onec_ref="r-7", code="7", name="Мешок 25000 г", name_key="м",
                                     synced_at=NOW)  # fmt: skip
    record("catalog.product_group_set", obj=product)
    nameless = Dialog.objects.create(channel=channel, chat_id="x@lid", phone="+77010000009")
    record("chat.voice_transcribed", obj=nameless)
    rows = client.get(URL, {"q": "+77010000009"}).json()
    assert [row["object_name"] for row in rows] == ["+77010000009"] * 2
    AuditLog.objects.filter(action="chat.voice_transcribed").delete()
    for text in ("77010000009", "7010000009", "+7 701 000 00 09"):
        assert actions(client, q=text) == ["chat.dialog_assigned"], text
    # Короткое число — номер записи, а не вес в названии товара.
    assert actions(client, q="25000") == []
