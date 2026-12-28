"""Раздел «Клиенты»: права, поиск, карточка и 3 шага загрузки из файла."""

from datetime import date
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.clients import service
from apps.clients.models import Client, Contact, ImportBatch
from apps.deals.models import Deal, Rhythm

from .conftest import do_login, post_json
from .test_clients_importer import HEADER, xlsx

URL = "/api/v1/clients"
IMPORTS = f"{URL}/imports"
BOOK = {
    "Алматы": [
        HEADER,
        [
            1, 'ТОО "Ромашка"', "Айгуль - технолог", "8 701 000 00 01 Серик, ул. Абая 5",
            "кондитерский цех", "Работаем", "06 июня 2024 г.", "10.07.24 выслать прайс",
            "Отработать", "Зульфира", "дозвон",
        ],
        [
            2, "Ромашка (склад)", "Олег", "87010000001, 8 777 000 00 02", "склад", "Отказ",
            None, None, None, "Тимур", "второй номер",
        ],
        [3, "Пекарня", None, None, "пекарня"],
        [4],
        [5, "Пекарня", "Асель", "952266", "пекарня"],
    ],
    "Астана": [
        HEADER,
        [1, "Лютик", "Марат 87010000003", "000001, ф. 000002", None, "В обработке"],
    ],
}  # fmt: skip


def upload(client, book=BOOK, name="clients.xlsx"):
    return client.post(IMPORTS, {"file": SimpleUploadedFile(name, xlsx(book))})


def commit(client, batch_id):
    return post_json(client, f"{IMPORTS}/{batch_id}/commit")


@pytest.fixture
def head(client, make_user):
    user = make_user(role=Role.SALES_HEAD)
    do_login(client)
    return user


def test_anonymous_gets_401(client, db):
    assert client.get(URL).status_code == 401
    assert upload(client).status_code == 401


@pytest.mark.parametrize("role", [Role.ACCOUNTANT, Role.STOREKEEPER, Role.TECHNOLOGIST])
def test_role_without_the_section_gets_403(client, make_user, role):
    make_user(role=role)
    do_login(client)
    assert client.get(URL).json() == {"error": "forbidden"}
    assert client.get(f"{URL}/1").status_code == 403
    assert upload(client).status_code == 403


def test_manager_reads_clients_but_cannot_import(client, make_user):
    make_user(role=Role.MANAGER)
    do_login(client)
    assert client.get(URL).status_code == 200
    response = upload(client)
    assert (response.status_code, response.json()) == (403, {"error": "forbidden"})
    assert client.get(f"{IMPORTS}/1").status_code == 403
    assert commit(client, 1).status_code == 403
    assert ImportBatch.objects.count() == 0
    assert client.get("/api/v1/me").json()["actions"] == [
        "chat.work",
        "claims.create",
        "clients.act",
        "clients.edit",
        "clients.pairs",
        "deals.work",
        "orders.onec_sale",
        "orders.ship_mark",
        "orders.work",
        "payments.check",
        "prices.history",
        "prices.send",
        "prospects.touch",
        "samples.request",
        "samples.result",
    ]


def test_me_lists_the_import_action_for_the_sales_head(client, head):
    assert client.get("/api/v1/me").json()["actions"] == [
        "agent.review",
        "agent.skills",
        "agent.stop",
        "campaigns.approve",
        "campaigns.work",
        "catalog.cost",
        "catalog.substitutes",
        "chat.all",
        "chat.numbers",
        "chat.work",
        "claims.all",
        "claims.create",
        "claims.decide",
        "clients.act",
        "clients.edit",
        "clients.import",
        "clients.manager",
        "clients.merge",
        "clients.pairs",
        "deals.all",
        "deals.approve",
        "deals.settings",
        "deals.work",
        "orders.all",
        "orders.approve",
        "orders.onec_sale",
        "orders.purchase",
        "orders.settings",
        "orders.ship_mark",
        "orders.terms",
        "orders.work",
        "payments.all",
        "payments.check",
        "plans.bonus",
        "plans.edit",
        "plans.view",
        "prices.discount",
        "prices.edit",
        "prices.history",
        "prices.send",
        "prospects.manage",
        "prospects.touch",
        "reports.export",
        "samples.all",
        "samples.request",
        "samples.result",
    ]


def test_upload_reads_every_sheet_and_plans_rows(client, head):
    body = upload(client).json()
    assert body["status"] == "preview"
    assert body["sheets"] == [
        {"name": "Алматы", "rows": 4, "header": True},
        {"name": "Астана", "rows": 1, "header": True},
    ]
    assert body["options"] == {"city_from_sheet": True}
    assert (body["mapping"]["name"], body["mapping"]["phone"], body["mapping"]["city"]) == (
        1,
        3,
        None,
    )
    assert body["columns"][1] == {
        "index": 1,
        "title": "Организация",
        "samples": ['ТОО "Ромашка"', "Ромашка (склад)", "Пекарня"],
    }
    assert body["stats"] == {
        "rows": 5, "new": 4, "merge_existing": 0, "merge_file": 1, "skip": 0, "phones": 6,
        "problems": {"unknown_manager": 2, "no_phone": 2, "bad_phone": 1, "possible_duplicate": 1},
    }  # fmt: skip
    rows = body["rows"]
    assert [(row["sheet"], row["number"], row["action"]) for row in rows] == [
        ("Алматы", 2, "new"),
        ("Алматы", 3, "merge_file"),
        ("Алматы", 4, "new"),
        ("Алматы", 6, "new"),
        ("Астана", 2, "new"),
    ]
    assert (rows[1]["matched_by"], rows[1]["parsed"]["target_text"]) == (
        "phone",
        "Алматы, строка 2",
    )
    assert (rows[3]["problems"], rows[3]["parsed"]["target_text"]) == (
        ["bad_phone", "no_phone", "possible_duplicate"],
        "Алматы, строка 4",
    )
    assert rows[4]["parsed"]["city"] == "Астана"
    assert Client.objects.count() == 0  # проверка не пишет клиентов


def test_commit_creates_clients_and_keeps_every_text(client, head):
    body = commit(client, upload(client).json()["id"]).json()
    assert body["status"] == "committed"
    assert body["stats"]["result"] == {
        "created": 4, "updated": 0, "unchanged": 0, "skipped": 0, "merged": 0, "pairs": 1,
    }  # fmt: skip
    daisy = Client.objects.get(name='ТОО "Ромашка"')
    assert (daisy.city, daisy.status, daisy.status_text) == ("Алматы", "active", "Работаем")
    assert (daisy.contact_person, daisy.address) == ("Айгуль - технолог", "ул. Абая 5")
    assert (daisy.activity, daisy.manager_name) == ("кондитерский цех", "Зульфира")
    assert (str(daisy.last_contact_on), str(daisy.next_contact_on)) == ("2024-06-06", "2024-07-10")
    assert (daisy.next_step, daisy.task_status) == ("выслать прайс", "Отработать")
    assert list(daisy.contacts.values_list("phone", "kind", "name", "is_primary")) == [
        ("+77010000001", "mobile", "Серик", True),
        ("+77770000002", "mobile", "", False),
    ]
    # Вторая строка этого клиента не теряет свои значения: они идут в заметку.
    assert daisy.note.split("\n") == [
        "дозвон",
        "второй номер",
        "Из файла (Алматы, строка 3): название «Ромашка (склад)»; деятельность «склад»; "
        "статус «Отказ»; контакт «Олег»; менеджер «Тимур»",
    ]
    lily = Client.objects.get(name="Лютик")
    assert (lily.city, lily.status, lily.contact_person) == ("Астана", "in_progress", "Марат")
    assert list(lily.contacts.values_list("phone", "kind", "name")) == [
        ("+77010000003", "mobile", "Марат"),
        ("+77172000001", "landline", ""),
        ("+77172000002", "landline", "факс"),
    ]
    bakeries = Client.objects.filter(name="Пекарня").order_by("id")
    assert bakeries.count() == 2  # одинаковое название не сливает клиентов
    assert bakeries[1].note == "Номер не разобран: 952266"
    assert all(bakery.source_key for bakery in bakeries)
    log = AuditLog.objects.get(action="clients.import_committed")
    assert (log.actor_email, log.data["created"]) == (head.email, 4)


def test_second_upload_of_the_same_file_changes_nothing(client, head):
    commit(client, upload(client).json()["id"])
    before = (Client.objects.count(), Contact.objects.count())
    notes = list(Client.objects.order_by("id").values_list("note", flat=True))
    second = upload(client).json()
    assert (second["stats"]["new"], second["stats"]["merge_existing"]) == (0, 5)
    result = commit(client, second["id"]).json()["stats"]["result"]
    # Вопрос о похожих уже стоит с первой загрузки: вторая его не повторяет.
    assert result == {
        "created": 0, "updated": 0, "unchanged": 4, "skipped": 0, "merged": 0, "pairs": 0,
    }  # fmt: skip
    assert (Client.objects.count(), Contact.objects.count()) == before
    assert list(Client.objects.order_by("id").values_list("note", flat=True)) == notes


def test_commit_fills_empty_fields_and_keeps_filled_ones(client, head):
    old = Client.objects.create(
        name="Ромашка", name_key="ромашка", city="Астана", note="старое", status="waiting",
        last_contact_on="2024-01-01",
    )  # fmt: skip
    Contact.objects.create(client=old, phone="+77010000001", is_primary=True)
    body = upload(client).json()
    assert body["stats"]["merge_existing"] == 2
    assert body["rows"][0]["parsed"]["target_text"] == "Ромашка"
    result = commit(client, body["id"]).json()["stats"]["result"]
    assert result == {
        "created": 3, "updated": 1, "unchanged": 0, "skipped": 0, "merged": 0, "pairs": 1,
    }  # fmt: skip
    old.refresh_from_db()
    assert (old.name, old.city, old.status) == ("Ромашка", "Астана", "waiting")  # не меняем
    assert (old.activity, old.address) == ("кондитерский цех", "ул. Абая 5")  # заполняем
    assert str(old.last_contact_on) == "2024-06-06"  # берём более позднюю дату
    assert "старое" in old.note and "город «Алматы»" in old.note
    assert sorted(old.contacts.values_list("phone", flat=True)) == ["+77010000001", "+77770000002"]


def test_phone_of_another_client_is_not_moved(client, head):
    first = Client.objects.create(name="А", name_key="а")
    second = Client.objects.create(name="Б", name_key="б")
    Contact.objects.create(client=first, phone="+77010000001")
    Contact.objects.create(client=second, phone="+77770000002")
    body = upload(client).json()
    assert body["stats"]["problems"]["phone_conflict"] == 1
    commit(client, body["id"])
    assert list(first.contacts.values_list("phone", flat=True)) == ["+77010000001"]
    assert list(second.contacts.values_list("phone", flat=True)) == ["+77770000002"]


def test_mapping_can_be_changed_before_commit(client, head):
    # Слова заголовка незнакомы: система берёт строку без чисел как заголовок и ждёт человека.
    rows = [["Кто", "Куда звонить"], ["Ромашка", "87010000001"]]
    body = upload(client, rows).json()
    assert [column["title"] for column in body["columns"]] == ["Кто", "Куда звонить"]
    assert (body["mapping"]["name"], body["mapping"]["phone"]) == (None, None)
    refused = commit(client, body["id"])
    assert (refused.status_code, refused.json()) == (422, {"error": "bad_mapping"})
    assert Client.objects.count() == 0
    fixed = post_json(
        client, f"{IMPORTS}/{body['id']}/mapping", {"mapping": {"name": 0, "phone": 1}}
    )
    assert fixed.json()["stats"]["new"] == 1
    assert fixed.json()["rows"][0]["parsed"]["phones"][0]["number"] == "+77010000001"


def test_city_from_the_sheet_name_can_be_turned_off(client, head):
    body = upload(client).json()
    mapping = {name: index for name, index in body["mapping"].items() if index is not None}
    off = post_json(
        client, f"{IMPORTS}/{body['id']}/mapping", {"mapping": mapping, "city_from_sheet": False}
    ).json()
    assert off["options"] == {"city_from_sheet": False}
    assert off["rows"][0]["parsed"]["city"] == ""
    # Без города местный номер нельзя дополнить кодом.
    assert off["stats"]["problems"]["bad_phone"] == 2


@pytest.mark.parametrize(
    "mapping",
    [
        {"name": 99},
        {"name": 0, "phone": 0},
        {"unknown": 0},
        {"city": 0},
        {"name": -1},
    ],
)
def test_bad_mapping_is_refused(client, head, mapping):
    batch_id = upload(client).json()["id"]
    response = post_json(client, f"{IMPORTS}/{batch_id}/mapping", {"mapping": mapping})
    assert (response.status_code, response.json()) == (422, {"error": "bad_mapping"})
    assert ImportBatch.objects.get(id=batch_id).mapping["name"] == 1


def test_committed_import_is_closed(client, head):
    batch_id = upload(client).json()["id"]
    commit(client, batch_id)
    again = commit(client, batch_id)
    assert (again.status_code, again.json()) == (409, {"error": "import_closed"})
    change = post_json(client, f"{IMPORTS}/{batch_id}/mapping", {"mapping": {"name": 1}})
    assert change.status_code == 409
    assert Client.objects.count() == 4


def test_another_user_does_not_see_the_import(client, make_user, head):
    batch_id = upload(client).json()["id"]
    make_user(email="director@example.kz", role=Role.DIRECTOR)
    client.logout()
    do_login(client, email="director@example.kz")
    assert client.get(f"{IMPORTS}/{batch_id}").json() == {"error": "not_found"}
    assert commit(client, batch_id).status_code == 404
    assert (
        post_json(client, f"{IMPORTS}/{batch_id}/mapping", {"mapping": {"name": 1}}).status_code
        == 404
    )
    assert Client.objects.count() == 0


def test_platform_owner_sees_the_import_of_another_user(client, make_user, head):
    batch_id = upload(client).json()["id"]
    make_user(email="owner@example.kz", role=Role.PLATFORM_OWNER)
    client.logout()
    do_login(client, email="owner@example.kz")
    assert client.get(f"{IMPORTS}/{batch_id}").status_code == 200


@pytest.mark.parametrize(
    ("name", "data", "code"),
    [
        ("clients.xls", b"x", "xls_not_supported"),
        ("clients.txt", b"x", "bad_file_type"),
        ("clients.xlsx", b"broken", "bad_file"),
        ("clients.csv", "Название\n".encode(), "empty_file"),
    ],
)
def test_bad_file_is_refused(client, head, name, data, code):
    response = client.post(IMPORTS, {"file": SimpleUploadedFile(name, data)})
    assert (response.status_code, response.json()) == (422, {"error": code})
    assert ImportBatch.objects.count() == 0


def test_large_file_is_refused(client, head, monkeypatch):
    monkeypatch.setattr(service, "MAX_FILE_BYTES", 10)
    response = upload(client)
    assert (response.status_code, response.json()) == (413, {"error": "file_too_large"})


def test_only_problem_rows_can_be_read(client, head):
    batch_id = upload(client).json()["id"]
    rows = client.get(f"{IMPORTS}/{batch_id}", {"only_problems": "true"}).json()["rows"]
    # Строки 2 и 3: менеджера из файла среди сотрудников нет.
    places = [("Алматы", number) for number in (2, 3, 4, 6)]
    assert [(row["sheet"], row["number"]) for row in rows] == places


def test_manager_of_the_file_is_a_person_of_the_crm(client, head, make_user):
    """«Дана» в файле — Дана Ким в CRM: в карточке её полное имя. Кого CRM не нашла, она называет
    до загрузки (T62, круг 77)."""
    make_user("dana@aae.kz", role=Role.MANAGER, first_name="Дана", last_name="Ким")
    make_user("off@aae.kz", role=Role.MANAGER, first_name="Асхат", last_name="Юсупов",
              is_active=False)  # fmt: skip
    for number in (1, 2):
        make_user(
            f"r{number}@aae.kz", role=Role.MANAGER, first_name="Руслан", last_name=f"Р{number}"
        )
    titles = ["Название", "Телефон", "Менеджер", "Дата последнего контакта",
              "Дата следующего контакта"]  # fmt: skip
    book = {"Алматы": [
        titles,
        ["Первая", "87010000011", "дана", "12.11.2026", "05.01.2027 позвонить"],
        ["Вторая", "87010000012", "Ким Дана", "31.02.2026", None],
        ["Третья", "87010000013", "Асхат", "не берёт трубку", None],
        ["Четвёртая", "87010000014", "Руслан", None, "30.02.2027 позвонить"],
        ["Пятая", "87010000015", None, None, "позвонить"],
    ]}  # fmt: skip
    body = upload(client, book).json()
    found = {row["parsed"]["name"]: (row["parsed"]["manager"], row["problems"])
             for row in body["rows"]}  # fmt: skip
    assert found == {
        "Первая": ("Дана Ким", []),
        "Вторая": ("Дана Ким", ["bad_date"]),  # такой даты нет: текст ушёл в заметку
        "Третья": ("Асхат", ["unknown_manager"]),  # отключён
        "Четвёртая": ("Руслан", ["bad_date", "unknown_manager"]),  # Русланов двое
        "Пятая": ("", []),
    }
    commit(client, body["id"])
    saved = Client.objects.get(name="Вторая")
    assert (saved.manager_name, saved.last_contact_on, saved.note) == (
        "Дана Ким", None, "Последний контакт: 31.02.2026")  # fmt: skip


def test_file_and_crm_may_spell_kazakh_letters_differently(client, head, make_user):
    """Файл набирали русскими буквами: «Асем» — это Әсем из CRM, а «Нан уйи» — «Нан Үйі»,
    о котором загрузка предупреждает (T62, круг 108)."""
    asem = make_user("asem@aae.kz", role=Role.MANAGER, first_name="Әсем", last_name="Ким")
    old = Client.objects.create(name="Нан Үйі", name_key="нан үйі", city="Алматы",
                                manager_name="Асем")  # fmt: skip
    book = {"Алматы": [
        ["Название", "Телефон", "Менеджер"],
        ["Нан уйи", "87010000021", "Асем"],
        ["Таңғы нан", "87010000022", None],
        ["ТАНГЫ НАН", "87010000023", None],
        ["Нан", "87010000024", None],
        ["Кофе Үйі", "87010000025", None],
    ]}  # fmt: skip
    Client.objects.create(name="Кофе уйи", name_key="кофе уйи", city="алматы")
    rows = upload(client, book).json()["rows"]
    found = {row["parsed"]["name"]: (row["action"], row["parsed"]["manager"], row["problems"])
             for row in rows}  # fmt: skip
    assert found == {
        "Нан уйи": ("new", "Әсем Ким", ["possible_duplicate"]),
        "Таңғы нан": ("new", "", []),
        "ТАНГЫ НАН": ("new", "", ["possible_duplicate"]),
        "Нан": ("new", "", []),
        "Кофе Үйі": ("new", "", ["possible_duplicate"]),
    }
    # Список клиентов Әсем берёт и карточку, где её имя набрали русскими буквами.
    assert service.managed_ids(asem.pk) == [old.pk]


def test_import_says_what_it_merged(client, head):
    """Загрузка ищет одинаковых и сливает их: окно молчало, и клиент «пропадал» (T62, круг 77)."""
    for name in ("Астра", "Астра Плюс"):
        Client.objects.create(name=name, name_key=name.lower(), email="astra@example.kz")
    body = upload(client).json()
    result = commit(client, body["id"]).json()["stats"]["result"]
    assert (result["merged"], result["pairs"]) == (1, 1)
    # Окно открыли заново: итог тот же.
    assert client.get(f"{URL}/imports/{body['id']}").json()["stats"]["result"] == result


def test_empty_name_is_nobody():
    assert service._same_person("", {1: "Дана Ким"}) is None


def test_list_is_picked_by_manager(client, head, make_user):
    """Клиенты 1 менеджера, свои и без менеджера: так, как менеджер стоит в колонке (круг 77)."""
    dana = make_user("dana@aae.kz", role=Role.MANAGER, first_name="Дана", last_name="Ким")
    timur = make_user("timur@aae.kz", role=Role.MANAGER, first_name="Тимур", last_name="Ли")
    rows = {}
    for name, text, owner in (
        ("По имени", "Дана", None), ("По сделке", "", dana), ("Чужая", "Тимур Ли", dana),
        ("Ничья", "", None), ("Бывший", "Асхат", None), ("Тимура", "", timur),
    ):  # fmt: skip
        rows[name] = Client.objects.create(name=name, name_key=name.lower(), manager_name=text)
        if owner:
            Deal.objects.create(client=rows[name], funnel="new_client", stage="offer", owner=owner,
                                stage_at=timezone.now())  # fmt: skip

    def picked(**query):
        page = client.get(URL, query).json()
        assert page["total"] == len(page["items"])
        return {row["name"] for row in page["items"]}

    page = client.get(URL).json()
    assert page["managers"] == [{"id": dana.pk, "name": "Дана Ким"},
                                {"id": timur.pk, "name": "Тимур Ли"}]  # fmt: skip
    assert picked(owner=dana.pk) == {"По имени", "По сделке"}
    assert picked(owner=timur.pk) == {"Чужая", "Тимура"}
    assert picked(owner="none") == {"Ничья"}
    assert picked(owner=dana.pk, q="сделке") == {"По сделке"}
    assert picked(q="асхат") == {"Бывший"}  # имя в колонке ищется
    # «Под риском» и менеджер вместе: оба отбора, а не последний.
    for name in ("По сделке", "Тимура"):
        Rhythm.objects.create(client=rows[name], orders=3, last_order_on=date(2026, 1, 5),
                              threshold_days=15, expected_on=date(2026, 2, 5), days=40,
                              ratio=Decimal("2.5"), status="risk")  # fmt: skip
    assert picked(kind="risk") == {"По сделке", "Тимура"}
    assert picked(kind="risk", owner=dana.pk) == {"По сделке"}
    assert client.get(URL, {"owner": head.pk + 1000}).status_code == 403
    # Менеджер выбирает только своих и чужих имён от списка не узнаёт.
    do_login(client, "dana@aae.kz")
    assert client.get(URL).json()["managers"] == [{"id": dana.pk, "name": "Дана Ким"}]
    assert picked(owner=dana.pk) == {"По имени", "По сделке"}
    for other in (timur.pk, "none", "abc"):
        assert client.get(URL, {"owner": other}).status_code == 403
    # Кто сделок не ведёт, выбора не видит.
    make_user("mark@aae.kz", role=Role.MARKETER)
    do_login(client, "mark@aae.kz")
    assert client.get(URL).json()["managers"] == []
    assert client.get(URL, {"owner": dana.pk}).status_code == 403


def test_search_filters_and_paging(client, head):
    commit(client, upload(client).json()["id"])

    def names(**query):
        return [item["name"] for item in client.get(URL, query).json()["items"]]

    assert names(q="ромашка") == ['ТОО "Ромашка"']
    assert names(q="ТОО Ромашка") == ['ТОО "Ромашка"']
    assert names(q="8 777 000-00-02") == ['ТОО "Ромашка"']
    assert names(q="8 777 000") == names(q="+7 777 000") != []  # номер ещё не набран до конца
    assert names(q="айгуль") == ['ТОО "Ромашка"']
    assert names(q="нет такого") == []
    assert names(city="Астана") == ["Лютик"]
    assert names(status="in_progress") == ["Лютик"]
    assert names(status="") == ["Пекарня", "Пекарня"]
    # Название из цифр идёт после названий с буквы.
    Client.objects.create(name="1000 мелочей", name_key="1000 мелочей")
    assert names()[-1] == "1000 мелочей"
    Client.objects.filter(name="1000 мелочей").delete()
    page = client.get(URL, {"limit": 3}).json()
    assert (page["total"], len(page["items"]), page["cities"]) == (4, 3, ["Алматы", "Астана"])
    assert client.get(URL, {"limit": 101}).json() == {"error": "bad_request"}


def test_client_card_and_unknown_client(client, head):
    commit(client, upload(client).json()["id"])
    daisy = Client.objects.get(name='ТОО "Ромашка"')
    body = client.get(f"{URL}/{daisy.id}").json()
    assert (body["name"], len(body["contacts"]), body["last_contact_on"]) == (
        'ТОО "Ромашка"',
        2,
        "2024-06-06",
    )
    assert client.get(f"{URL}/999999").json() == {"error": "not_found"}


def test_import_rows_older_than_30_days_are_deleted(client, head, django_assert_max_num_queries):
    """Строки загрузки — копия файла с именами и телефонами: через 30 дней их нет (T17)."""
    from datetime import timedelta

    from django.core.management import call_command

    from apps.clients.models import ClientAlias, ImportRow
    from apps.jobs import service as jobs

    done_id = upload(client).json()["id"]
    commit(client, done_id)
    open_id = upload(client).json()["id"]
    fresh_id = upload(client).json()["id"]
    rows = ImportRow.objects.filter(batch_id=open_id).count()
    assert rows > 0
    aliases = ClientAlias.objects.count()
    old = timezone.now() - timedelta(days=30, hours=1)  # чуть старше 30 дней: удаляются
    ImportBatch.objects.filter(id__in=[done_id, open_id]).update(created_at=old)
    edge = timezone.now() - timedelta(days=30, minutes=-1)  # 29 дней 23 часа 59 минут: остаются
    ImportBatch.objects.filter(id=fresh_id).update(created_at=edge)

    assert service.prune_import_rows() == {"batches": 2, "rows": 2 * rows}
    assert not ImportRow.objects.filter(batch_id__in=[done_id, open_id]).exists()
    assert ImportRow.objects.filter(batch_id=fresh_id).count() == rows
    kept = ImportBatch.objects.get(id=done_id)
    assert kept.rows_pruned_at is not None and kept.stats and kept.file_name == "clients.xlsx"
    # Клиенты и отпечатки строк остаются: дубли следующего файла находятся как раньше.
    assert Client.objects.count() == 4 and ClientAlias.objects.count() == aliases
    log = AuditLog.objects.get(action="clients.import_rows_pruned")
    assert (log.actor, log.data) == (None, {"batches": 2, "rows": 2 * rows})

    # Незаконченную загрузку без строк закончить нельзя: файл загружают заново.
    again = commit(client, open_id)
    assert (again.status_code, again.json()) == (409, {"error": "import_closed"})
    change = post_json(client, f"{IMPORTS}/{open_id}/mapping", {"mapping": {"name": 1}})
    assert change.json() == {"error": "import_closed"}
    assert Client.objects.count() == 4

    # Второй проход не трогает очищенные загрузки (1 запрос) и журнал не пишет.
    with django_assert_max_num_queries(1):
        assert service.prune_import_rows() == {"batches": 0, "rows": 0}
    call_command("prune_import_rows")  # команда сервера зовёт то же правило
    assert AuditLog.objects.filter(action="clients.import_rows_pruned").count() == 1
    assert jobs.HANDLERS["clients.prune_import_rows"].every == 24 * 3600


def test_clients_and_leads_are_split(client, head):
    """S70: вкладка «Лиды» — клиенты с открытой сделкой лида; «Клиенты» — остальные."""
    from apps.deals import service as deals

    lead = Client.objects.create(name="Проба лид", name_key="проба лид")
    Client.objects.create(name="Проба клиент", name_key="проба клиент")
    won = Client.objects.create(name="Проба бывший лид", name_key="проба бывший лид")
    deals.open_lead(lead)
    Deal.objects.filter(pk=deals.open_lead(won).pk).update(result=Deal.Result.WON)

    def names(kind):
        rows = client.get(URL, {"kind": kind}).json()["items"]
        return {row["name"]: row["lead"] for row in rows}

    assert names("leads") == {"Проба лид": True}
    assert names("clients") == {"Проба клиент": False, "Проба бывший лид": False}
    assert names("") == {"Проба лид": True, "Проба клиент": False, "Проба бывший лид": False}
    assert client.get(URL, {"kind": "all"}).status_code == 422
    # Карточка называет лида так же, как список (T62).
    assert client.get(f"{URL}/{lead.pk}").json()["lead"] is True
    assert client.get(f"{URL}/{won.pk}").json()["lead"] is False


def test_risk_view_lists_clients_out_of_rhythm_worst_first(client, head, make_user):
    """T62: плитка «Клиенты под риском» ведёт в список этих клиентов: худший ритм сверху."""
    for name, status, ratio, days in (
        ("Проба риск", "risk", "1.2", 18),
        ("Проба уснул", "sleeping", "3.1", 47),
        ("Проба в ритме", "active", "0.4", 6),
        ("Проба потерян", "lost", "9", 200),
    ):
        buyer = Client.objects.create(name=name, name_key=name.lower())
        Rhythm.objects.create(client=buyer, orders=3, last_order_on=date(2026, 1, 5),
                              threshold_days=15, expected_on=date(2026, 2, 5), days=days,
                              ratio=Decimal(ratio), status=status)  # fmt: skip
    Client.objects.create(name="Проба без заказов", name_key="проба без заказов")

    page = client.get(URL, {"kind": "risk"}).json()
    assert page["total"] == 2
    assert [(row["name"], row["rhythm"]) for row in page["items"]] == [
        ("Проба уснул", {"days": 47, "threshold": 15, "status": "sleeping", "agreed": None}),
        ("Проба риск", {"days": 18, "threshold": 15, "status": "risk", "agreed": None}),
    ]
    assert [
        row["name"] for row in client.get(URL, {"kind": "risk", "q": "риск"}).json()["items"]
    ] == ["Проба риск"]
    # Остальные списки ритм не несут: он нужен только здесь.
    assert {row["rhythm"] for row in client.get(URL).json()["items"]} == {None}

    # Менеджер видит только своих клиентов по ритму, как в «Моём дне».
    manager = make_user(email="own@example.test", role=Role.MANAGER)
    Rhythm.objects.filter(client__name="Проба риск").update(owner=manager)
    do_login(client, "own@example.test")
    page = client.get(URL, {"kind": "risk"}).json()
    assert (page["total"], [row["name"] for row in page["items"]]) == (1, ["Проба риск"])

    # Ритм — данные сделок: без права на сделки список закрыт.
    make_user(email="market@example.test", role=Role.MARKETER)
    do_login(client, "market@example.test")
    assert client.get(URL).status_code == 200
    answer = client.get(URL, {"kind": "risk"})
    assert (answer.status_code, answer.json()) == (403, {"error": "forbidden"})


def test_whatsapp_link_is_a_phone(client, head):
    """Клиент прислал ссылку wa.me: форма и поле «Телефон» берут из неё номер (T68)."""
    link = "https://wa.me/77010000001?text=10kg"
    made = post_json(client, URL, {"name": "Кафе", "contacts": [{"phone": link}]})
    assert made.status_code == 200, made.json()
    assert list(Contact.objects.values_list("phone", flat=True)) == ["+77010000001"]
    assert service.mobile_number(link) == "+77010000001"
    assert service.find_by_phone("wa.me/77010000001") == Client.objects.get()
