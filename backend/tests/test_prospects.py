"""Поиск компаний (S78, D-139): файл 2ГИС, оценка, дубли с базой, история критериев,
первое касание в лимит номера и запрет второго касания без ответа (D-129)."""

import io
from datetime import time, timedelta
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from openpyxl import Workbook

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.channels import service as channels
from apps.channels.models import Channel, Member, Message
from apps.clients.models import Client, Contact
from apps.deals.models import Deal
from apps.orders.models import Order
from apps.prospects import service as prospects
from apps.prospects.models import CriteriaVersion, Prospect

from .conftest import do_login, post_json

URL = "/api/v1/prospects"
HEAD = ["Название", "Категория", "Рубрика 2ГИС", "Индустрия", "Телефон", "Доп. телефоны",
        "WhatsApp", "Instagram", "Отзывов", "Рейтинг", "Филиалов", "Адрес", "2ГИС"]  # fmt: skip
ROWS = [
    ["Кондитерская Мёд", "Еда", "Кондитерские", "", "+7 701 111 22 33", "",
     "https://wa.me/77011112233", "https://instagram.com/med_kz", 120, 4.8, 1, "ул. Ленина 1",
     "https://2gis.kz/k/firm/1"],
    ["Пекарня Хлеб", "Еда", "Пекарни", "", "+7 701 111 22 44", "", "https://wa.me/77011112244",
     "", 80, 3.9, 2, "ул. Мира 2", "https://2gis.kz/k/firm/2"],
    ["Кафе Без Ватсапа", "Еда", "Кондитерские", "", "+7 701 111 22 55", "", "", "", 90, 4.9, 1,
     "ул. Гоголя 3", "https://2gis.kz/k/firm/3"],
    ["Кондитерская Наша", "Еда", "Кондитерские", "", "+7 701 999 00 01", "",
     "https://wa.me/77019990001", "", 300, 4.7, 1, "ул. Абая 4", "https://2gis.kz/k/firm/4"],
    ["Пекарня Вторая", "Еда", "Пекарни", "", "+7 701 111 22 66", "",
     "https://wa.me/77011112266", "", 60, 4.6, 1, "ул. Сатпаева 5", "https://2gis.kz/k/firm/5"],
]  # fmt: skip
RULES = {"name": "Кондитерские Караганды", "cities": "Караганда", "rubrics": "кондитер, пекарн",
         "min_rating": 4.5, "min_reviews": 50, "max_branches": 3,
         "need_whatsapp": True}  # fmt: skip


def book() -> bytes:
    """Выгрузка 2ГИС: лист «Все» и лист рубрики с повтором первой строки."""
    made = Workbook()
    every = made.active
    every.title = "Все"
    every.append(HEAD)
    for row in ROWS:
        every.append(row)
    sweet = made.create_sheet("Кондитерские")
    sweet.append(HEAD)
    sweet.append(ROWS[0])
    out = io.BytesIO()
    made.save(out)
    return out.getvalue()


@pytest.fixture
def people(make_user):
    return {
        "head": make_user(email="head@example.kz", role=Role.SALES_HEAD),
        "manager": make_user(email="mgr@example.kz", role=Role.MANAGER),
        "marketer": make_user(email="mark@example.kz", role=Role.MARKETER),
    }


@pytest.fixture
def number(people):
    line = Channel.objects.create(code="wa1", title="Номер Тимура", state="working", mode="send",
                                  hours_from=time(9, 0), hours_to=time(20, 0),
                                  send_days="1234567", mailing_new_limit=2)  # fmt: skip
    Member.objects.create(channel=line, user=people["manager"])
    return line


def login(client, user):
    client.logout()
    do_login(client, user.email)


def found(client, criteria_id, **query) -> dict:
    rows = client.get(f"{URL}/criteria/{criteria_id}/items", query).json()["items"]
    return {row["name"]: row for row in rows}


@pytest.fixture
def listed(client, people, number):
    """Клиент «Наша» уже в базе. РОП создаёт критерии и загружает файл 2ГИС Караганды."""
    ours = Client.objects.create(name="Кондитерская Наша", name_key="кондитерская наша",
                                 city="Караганда")  # fmt: skip
    Contact.objects.create(client=ours, phone="+77019990001", is_primary=True)
    login(client, people["head"])
    criteria = post_json(client, f"{URL}/criteria", RULES).json()
    answer = client.post(f"{URL}/criteria/{criteria['id']}/import",
                         {"file": SimpleUploadedFile("Караганда.xlsx", book()),
                          "city": "Караганда"})  # fmt: skip
    assert answer.status_code == 200, answer.content
    return {"criteria": criteria["id"], "counts": answer.json(), "ours": ours}


def test_2gis_file_is_read_scored_and_checked_against_the_base(client, people, listed):
    # 6 строк: 5 компаний и повтор первой на листе рубрики. «Наша» уже в базе.
    assert listed["counts"] == {"rows": 6, "added": 5, "again": 1, "in_base": 1, "fit": 2}
    rows = found(client, listed["criteria"])
    med = rows["Кондитерская Мёд"]
    assert (med["fit"], med["reasons"], med["whatsapp"], med["instagram"]) == (
        True, [], "+77011112233", "med_kz")  # fmt: skip
    assert med["score"] > rows["Пекарня Вторая"]["score"] > 0
    assert rows["Пекарня Хлеб"]["reasons"] == ["rating"]
    assert rows["Кафе Без Ватсапа"]["reasons"] == ["no_whatsapp"]
    assert (rows["Кондитерская Наша"]["state"], rows["Кондитерская Наша"]["client_id"]) == (
        "in_base", listed["ours"].pk)  # fmt: skip
    # Отбор: «подходит» первыми, неподходящие отдельно.
    assert set(found(client, listed["criteria"], fit="yes")) == {
        "Кондитерская Мёд", "Пекарня Вторая", "Кондитерская Наша"}  # fmt: skip
    # Телефон ищут так, как его пишут люди: через 8, со скобками, частью (T62, круг 52).
    for query in ("8 701 111 22 44", "+7 (701) 111-22-44", "1112244", "87011112244"):
        assert set(found(client, listed["criteria"], q=query)) == {"Пекарня Хлеб"}, query
    assert found(client, listed["criteria"], q="244") == {}
    # Компания ищется тем, что видно на карточке: город, адрес, имя в Instagram (T62, круг 65).
    whole = set(found(client, listed["criteria"]))
    for query in ("@med_kz", "med_kz", "ленина"):
        assert set(found(client, listed["criteria"], q=query)) == {"Кондитерская Мёд"}, query
    cities = {row["city"] for row in found(client, listed["criteria"]).values()}
    city = next(name for name in cities if name)
    assert set(found(client, listed["criteria"], q=city.lower())) == {
        name for name, row in found(client, listed["criteria"]).items() if row["city"] == city
    }
    assert set(found(client, listed["criteria"], q="@")) != whole
    # Права: файл загружает РОП, список видит раздел «Клиенты».
    login(client, people["manager"])
    blocked = client.post(f"{URL}/criteria/{listed['criteria']}/import",
                          {"file": SimpleUploadedFile("x.xlsx", book())})  # fmt: skip
    assert blocked.status_code == 403
    login(client, people["marketer"])
    assert len(found(client, listed["criteria"])) == 5
    assert AuditLog.objects.filter(action="prospects.imported").count() == 1


def test_the_city_may_be_written_in_kazakh(client, people, listed):
    """«Қарағанды» в критериях, «караганды» у файла: это Караганда, и клиент базы узнан."""
    rules = {**RULES, "name": "Проба 2", "cities": "Қарағанды"}
    criteria = post_json(client, f"{URL}/criteria", rules).json()["id"]
    file = SimpleUploadedFile("Караганда.xlsx", book())
    answer = client.post(f"{URL}/criteria/{criteria}/import", {"file": file, "city": "караганды"})
    assert answer.json() == listed["counts"]
    rows = found(client, criteria)
    assert {row["city"] for row in rows.values()} == {"Караганда"}
    assert found(client, criteria, q="Қарағанды") == rows
    # Город критериев «—» пуст: компания без города под него не подходит.
    row = {"name": "Проба", "city": "", "rubric": "", "rating": None, "reviews": None,
           "followers": None, "branches": None, "whatsapp": "", "phone": ""}  # fmt: skip
    assert "city" in prospects.evaluate(row, CriteriaVersion(cities="—"))[2]
    # Компанию загрузили раньше, с казахским именем города: новая версия критериев её узнаёт.
    Prospect.objects.filter(criteria=criteria).update(city="Қарағанды")
    again = {**rules, "cities": "Караганда", "note": "Город по-русски"}
    post_json(client, f"{URL}/criteria/{criteria}", again)
    assert set(found(client, criteria, fit="yes")) == {
        "Кондитерская Мёд", "Пекарня Вторая", "Кондитерская Наша"}  # fmt: skip


def test_long_lists_of_places_are_not_cut(client, people):
    """Список городов резался на 500 знаках и на 30 словах молча: часть городов не искалась
    (D-352)."""
    login(client, people["head"])
    towns = [f"Г{index:02d}" for index in range(60)]
    rules = {**RULES, "name": "Много городов", "cities": ",".join(towns)}
    assert post_json(client, f"{URL}/criteria", rules).status_code == 200
    saved = CriteriaVersion.objects.latest("id")
    assert saved.cities == ", ".join(towns)
    row = {"name": "Проба", "city": "Г59", "rubric": "", "rating": None, "reviews": None,
           "followers": None, "branches": None, "whatsapp": "", "phone": ""}  # fmt: skip
    assert "city" not in prospects.evaluate(row, CriteriaVersion(cities=saved.cities))[2]
    for field, size in (("cities", 501), ("rubrics", 501), ("note", 301)):
        long = {**RULES, "name": "Длинно", field: "я" * size}
        answer = post_json(client, f"{URL}/criteria", long)
        assert (answer.status_code, answer.json()) == (422, {"error": "too_long"}), field


def test_bad_file_says_why(client, people, listed):
    login(client, people["head"])
    for name, data, code in (
        ("list.pdf", b"%PDF", "bad_file_type"),
        ("list.xlsx", b"not a book", "bad_file"),
        ("list.csv", "Город;Телефон\nАлматы;1\n".encode(), "prospect_no_name"),
        ("list.csv", "Название;Телефон\n".encode(), "empty_file"),
    ):
        answer = client.post(f"{URL}/criteria/{listed['criteria']}/import",
                             {"file": SimpleUploadedFile(name, data)})  # fmt: skip
        assert (answer.status_code, answer.json()) == (422, {"error": code})  # fmt: skip


def test_new_version_keeps_history_and_rescores_only_untouched(client, people, listed, number):
    login(client, people["manager"])
    med = found(client, listed["criteria"])["Кондитерская Мёд"]
    sent = post_json(
        client,
        f"{URL}/touch",
        {"ids": [med["id"]], "channel_id": number.pk, "text": "Здравствуйте, {название}!"},
    ).json()
    assert sent == {"sent": 1, "skipped": {}}
    login(client, people["head"])
    looser = post_json(
        client,
        f"{URL}/criteria/{listed['criteria']}",
        {**RULES, "min_rating": 3.5, "note": "Рейтинг от 3,5"},
    ).json()
    assert looser["version"] == 2
    rows = found(client, listed["criteria"])
    assert (rows["Пекарня Хлеб"]["fit"], rows["Пекарня Хлеб"]["version"]) == (True, 2)
    assert rows["Кондитерская Мёд"]["version"] == 1  # касание осталось за версией 1
    history = {row["version"]: row for row in looser["history"]}
    assert (history[1]["sent"], history[1]["rules"]["min_rating"]) == (1, 4.5)
    # Версия 2 оценила 2 нетронутые компании; «Наша» в базе и «Мёд» после касания — версия 1.
    assert (history[2]["fit"], history[2]["rules"]["note"]) == (2, "Рейтинг от 3,5")
    bad = post_json(client, f"{URL}/criteria/{listed['criteria']}", {**RULES, "min_rating": 7})
    assert (bad.status_code, bad.json()) == (422, {"error": "bad_criteria"})


def test_first_touch_goes_in_the_number_limit_and_never_twice(client, people, listed, number):
    number.mailing_new_limit = 1
    number.save()
    login(client, people["manager"])
    rows = found(client, listed["criteria"])
    ids = [rows[name]["id"] for name in ("Кондитерская Мёд", "Пекарня Вторая", "Пекарня Хлеб")]
    answer = post_json(
        client,
        f"{URL}/touch",
        {"ids": ids, "channel_id": number.pk, "text": "Здравствуйте, {название}!"},
    ).json()
    # Мёд — первым по оценке; «Вторая» — сверх лимита номера; «Хлеб» не подходит.
    assert answer == {"sent": 1, "skipped": {"new_limit": 1, "not_ready": 1}}
    med = Prospect.objects.get(name="Кондитерская Мёд")
    message = Message.objects.get(dialog_id=med.dialog_id)
    assert (message.text, message.opener, message.direction) == (
        "Здравствуйте, Кондитерская Мёд!", True, "out")  # fmt: skip
    lead = Deal.objects.get(client=med.client)
    assert (lead.funnel, lead.source, lead.owner) == ("new_client", "search", people["manager"])
    # Тот же телефон в других критериях, карточки с ним уже нет: компания не ответила на
    # первое сообщение — второго касания нет (D-129).
    number.mailing_new_limit = 5
    number.save()
    login(client, people["head"])
    other = post_json(client, f"{URL}/criteria", {**RULES, "name": "Повтор"}).json()
    Contact.objects.filter(client_id=med.client_id).delete()
    again = Prospect.objects.create(criteria_id=other["id"], name="Мёд, филиал", name_key="мёд",
                                    city="Караганда", whatsapp="+77011112233", source="file",
                                    source_ref="filial", fit=True)  # fmt: skip
    login(client, people["manager"])
    blocked = post_json(
        client, f"{URL}/touch", {"ids": [again.pk], "channel_id": number.pk, "text": "Ещё раз"}
    ).json()
    assert blocked == {"sent": 0, "skipped": {"no_second_touch": 1}}
    assert Message.objects.filter(direction="out").count() == 1

    def ends():
        """Чем кончилось касание — на карточке компании, а не только в истории (T62, круг 77)."""
        found_now = found(client, listed["criteria"])
        return {name: row["outcome"] for name, row in found_now.items() if row["outcome"]}

    assert ends() == {"Кондитерская Мёд": "silent"}
    # Ответ компании снимает запрет: это уже переписка, а не второе касание.
    Message.objects.create(
        dialog_id=med.dialog_id,
        remote_id="IN-1",
        direction="in",
        origin="client",
        text="Здравствуйте",
        sent_at=timezone.now(),
    )
    assert channels.never_answered("+77011112233") is False
    # Аналитика: касание, ответ и заказ после касания.
    Order.objects.create(
        client=Client.objects.create(name="x", name_key="x"),
        stage="closed",
        stage_at=timezone.now(),
        total=Decimal(1),
    )  # чужой заказ не в счёт
    login(client, people["head"])
    history = client.get(f"{URL}/criteria/{listed['criteria']}").json()["history"]
    assert (history[0]["sent"], history[0]["answered"], history[0]["ordered"]) == (1, 1, 0)
    assert ends() == {"Кондитерская Мёд": "answered"}
    Order.objects.create(client_id=med.client_id, stage="closed", stage_at=timezone.now(),
                         total=Decimal(1))  # fmt: skip
    history = client.get(f"{URL}/criteria/{listed['criteria']}").json()["history"]
    assert history[0]["ordered"] == 1  # «критерий → клиент»: заказ после первого касания
    assert ends() == {"Кондитерская Мёд": "ordered"}
    # Другой компании написали уже после этого заказа: заказ первой не пропадает.
    fresh = Client.objects.create(name="y", name_key="y")
    Prospect.objects.filter(name="Пекарня Вторая").update(
        state="sent", dialog=med.dialog_id, client=fresh, touched_at=timezone.now()
    )
    assert ends() == {"Кондитерская Мёд": "ordered", "Пекарня Вторая": "silent"}
    Prospect.objects.filter(name="Пекарня Вторая").update(dialog=None)  # диалог удалён
    assert ends() == {"Кондитерская Мёд": "ordered"}


def test_rejected_company_can_be_returned(client, people, listed):
    """«Не подходит» нажали по ошибке: компания возвращается в список (T62, круг 77)."""
    row = found(client, listed["criteria"])["Кондитерская Мёд"]
    assert post_json(client, f"{URL}/{row['id']}/restore").json() == {"error": "prospect_state"}
    assert post_json(client, f"{URL}/{row['id']}/reject").json()["state"] == "rejected"
    login(client, people["manager"])
    assert post_json(client, f"{URL}/{row['id']}/restore").status_code == 403
    login(client, people["head"])
    assert post_json(client, f"{URL}/{row['id']}/restore").json()["state"] == "new"
    assert AuditLog.objects.filter(action="prospects.restored").count() == 1


def test_touch_needs_text_a_known_number_and_the_right(client, people, listed, number, make_user):
    rows = found(client, listed["criteria"])
    login(client, people["marketer"])
    body = {"ids": [rows["Кондитерская Мёд"]["id"]], "channel_id": number.pk, "text": "Привет"}
    assert post_json(client, f"{URL}/touch", body).status_code == 403
    login(client, make_user(email="other@example.kz", role=Role.MANAGER))  # не сотрудник номера
    other = post_json(client, f"{URL}/touch", body)
    assert (other.status_code, other.json()) == (422, {"error": "bad_channel"})
    login(client, people["manager"])
    empty = post_json(client, f"{URL}/touch", {**body, "text": "  "})
    assert (empty.status_code, empty.json()) == (422, {"error": "text_required"})
    later = timezone.now() + timedelta(days=1)
    assert Prospect.objects.filter(touched_at__gte=later).count() == 0


def test_long_text_is_named_in_the_answer(client, people):
    """Заметка длиннее поля: «Текст длиннее, чем вмещает поле», а не «Проверьте поля» (T62)."""
    login(client, people["head"])
    long = post_json(client, f"{URL}/criteria", {**RULES, "note": "ш" * 1001})
    assert (long.status_code, long.json()) == (422, {"error": "too_long"})
    # Длинный список — не текст, другая ошибка поля — тоже: код прежний.
    many = post_json(client, f"{URL}/touch", {"ids": list(range(201)), "text": "ш"})
    assert (many.status_code, many.json()) == (422, {"error": "bad_request"})
    wrong = post_json(client, f"{URL}/criteria", {**RULES, "min_reviews": "много"})
    assert (wrong.status_code, wrong.json()) == (422, {"error": "bad_request"})
