"""Сверка товаров с прайсом Excel (T16, D-106): разбор файла, связь с товарами 1С, фасовка."""

import io
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from openpyxl import Workbook

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.catalog import service
from apps.catalog.models import PriceLink, PriceRow, Product

from .conftest import do_login

URL = "/api/v1/products/price-check"
D = Decimal


def book(rows, header=("№", "Наименование", "Цена за кг")) -> bytes:
    """Прайс в форме файла компании: шапка, заголовок со 2-й колонки, группы и строки."""
    sheet_book = Workbook()
    sheet = sheet_book.active
    sheet.append([None, None, None, 'Компания ТОО "Проба"'])
    if header:
        sheet.append([None, None, *header])
    for row in rows:
        sheet.append([None, None, *row])
    data = io.BytesIO()
    sheet_book.save(data)
    return data.getvalue()


ROWS = [
    ["Конфитюры (полимерное ведро)"],
    [1, 'Конфитюр "Вишня" (6 кг)', 815],
    [2, "кунжут белый  Индия (25кг)", "1350 / 1450"],
    [3, "кремовая черника со сливками (13кг)", None],
    ["Специи"],
    [1, "каркаде Нигерия (25кг)", "1890/2000"],
    [2, "начинка фр.абрикос серии Оптима (28кг)", 755],
    [3, "повидло яблоко ГОСТ (фасовка БКН) (30кг)  термо", 820],
    [4, "мраморная говядина", 9000],
    [5, "орех кешью (10кг)", "звоните"],
]


def product(name, code):
    size, unit = service.parse_pack(name)
    return Product.objects.create(onec_ref=f"ref-{code}", code=code, name=name,
                                  name_key=service.name_key(name), pack_size=size,
                                  pack_unit=unit, synced_at=timezone.now())  # fmt: skip


@pytest.fixture
def goods(db):
    return {
        "cherry": product('Конфитюр "Вишня" 6кг', "1"),
        "sesame25": product("Кунжут белый Индия (25кг)", "2"),
        "sesame1": product("Кунжут белый Индия (1кг)", "3"),
        "hibiscus": product("Каркаде Нигерия", "4"),
        "apricot": product("Начинка абрикос Оптима", "5"),
        "jam": product("Повидло яблоко ГОСТ термостабильное", "6"),
    }


@pytest.fixture
def keeper(client, make_user):
    user = make_user(email="keeper@example.kz", role=Role.CATALOG_KEEPER)
    do_login(client, "keeper@example.kz")
    return user


def upload(client, data, name="ПРАЙС НОЯБРЬ.xlsx"):
    file = SimpleUploadedFile(name, data, content_type="application/octet-stream")
    return client.post(URL, {"file": file})


def rows_of(answer):
    return {row["name"]: row for row in answer["rows"]}


def test_sheet_rows_groups_prices_and_packs():
    extra = [[None, "Восточные сладости", None], [1, "халва (5кг)", "100/200/300"]]
    found = service.read_price_sheet(book(ROWS + extra))
    assert [(row["group"], row["name"]) for row in found][:2] == [
        ("Конфитюры (полимерное ведро)", 'Конфитюр "Вишня" (6 кг)'),
        ("Конфитюры (полимерное ведро)", "кунжут белый Индия (25кг)")]  # fmt: skip
    prices = {row["name"]: (row["price"], row["price_docs"]) for row in found}
    # 1 цена — для обоих режимов; через дробь — без документов и с документами; пусто — нет.
    assert prices['Конфитюр "Вишня" (6 кг)'] == (D("815.00"), D("815.00"))
    assert prices["кунжут белый Индия (25кг)"] == (D("1350.00"), D("1450.00"))
    assert prices["кремовая черника со сливками (13кг)"] == (None, None)
    assert prices["орех кешью (10кг)"] == (None, None)  # текст вместо цены — цены нет
    assert prices["халва (5кг)"] == (None, None)  # 3 цены через дробь — плохая цена
    packs = {row["name"]: (row["pack_size"], row["pack_unit"]) for row in found}
    assert packs["повидло яблоко ГОСТ (фасовка БКН) (30кг) термо"] == (D(30), "кг")
    assert packs["мраморная говядина"] == (None, "")
    assert found[3]["group"] == "Специи"
    # Группа в колонке названия, без номера и цены, — тоже группа, а не товар.
    assert found[-1]["group"] == "Восточные сладости"
    assert len(found) == 9


def test_match_key_drops_pack_and_signs():
    assert service.match_key('Конфитюр "Вишня" (6 кг)') == service.match_key("Конфитюр Вишня 6кг")
    assert service.match_key("сгущёнка варёная (1,5кг/12кг)") == "сгущенка вареная"
    # Число без веса — часть названия: «30%» и «10-10мм» остаются.
    assert service.match_key("абрикос с кусочками 30% 10-10мм") == "абрикос с кусочками 30 10 10мм"


def test_load_links_rows_and_gives_packs(client, goods, keeper):
    answer = upload(client, book(ROWS))
    assert answer.status_code == 200, answer.content
    found = rows_of(answer.json())
    assert found['Конфитюр "Вишня" (6 кг)']["product"]["id"] == goods["cherry"].pk
    # 2 товара с 1 ключом: строка берёт товар с той же фасовкой.
    assert found["кунжут белый Индия (25кг)"]["product"]["id"] == goods["sesame25"].pk
    assert found["кунжут белый Индия (25кг)"]["status"] == "auto"
    apricot = found["начинка фр.абрикос серии Оптима (28кг)"]
    assert (apricot["status"], apricot["product"]) == ("question", None)
    assert goods["apricot"].pk in [item["id"] for item in apricot["candidates"]]
    assert found["мраморная говядина"]["candidates"] == []
    # Фасовка из прайса: у «Каркаде Нигерия» в названии веса нет.
    hibiscus = Product.objects.get(pk=goods["hibiscus"].pk)
    assert (hibiscus.pack_size, hibiscus.pack_unit, hibiscus.pack_from_price) == (D(25), "кг", True)
    assert found["каркаде Нигерия (25кг)"]["product"]["pack_from_price"] is True
    counts = answer.json()["counts"]
    assert (counts["rows"], counts["auto"], counts["question"], counts["no_price"],
            counts["two_prices"], counts["packs_from_price"]) == (8, 3, 5, 2, 2, 1)  # fmt: skip
    # Фасовка у 4 из 6 товаров: Повидло и Абрикос без веса и без связи; Каркаде — из прайса.
    assert counts["pack_share"] == 66.7
    assert AuditLog.objects.filter(action="catalog.price_sheet_loaded").count() == 1


def test_person_decides_and_the_decision_survives_a_new_sheet(client, goods, keeper):
    # Строка «мраморная говядина» стоит в прайсе 2 раза: решение идёт обеим.
    found = rows_of(upload(client, book([*ROWS, [6, "мраморная говядина", 9000]])).json())
    apricot = found["начинка фр.абрикос серии Оптима (28кг)"]
    done = client.post(f"{URL}/{apricot['id']}", {"product_id": goods["apricot"].pk},
                       content_type="application/json").json()  # fmt: skip
    assert (done["status"], done["product"]["id"], done["product"]["pack"]) == (
        "linked", goods["apricot"].pk, "28 кг")  # fmt: skip
    beef = found["мраморная говядина"]
    absent = client.post(f"{URL}/{beef['id']}", {"product_id": None},
                         content_type="application/json").json()  # fmt: skip
    assert (absent["status"], absent["product"]) == ("absent", None)
    assert set(PriceRow.objects.filter(name="мраморная говядина").values_list("status",
                                                                              flat=True)) == {
        "absent"}  # fmt: skip
    for bad, code in ((goods["sesame1"].pk + 999, 422), (None, 404)):
        target = beef["id"] if bad else 999999
        answer = client.post(f"{URL}/{target}", {"product_id": bad},
                             content_type="application/json")  # fmt: skip
        assert answer.status_code == code
    assert PriceLink.objects.count() == 2
    # Новый прайс: решения человека остаются, старые строки заменены.
    again = rows_of(upload(client, book(ROWS[:7] + [[9, "мраморная говядина", 9100]])).json())
    assert again["начинка фр.абрикос серии Оптима (28кг)"]["status"] == "linked"
    assert again["мраморная говядина"]["status"] == "absent"
    assert PriceRow.objects.count() == 6
    # Человек перевязал строку на другой товар: фасовка из прайса уходит со старого товара.
    row = again["начинка фр.абрикос серии Оптима (28кг)"]["id"]
    client.post(f"{URL}/{row}", {"product_id": goods["jam"].pk}, content_type="application/json")
    apricot_now = Product.objects.get(pk=goods["apricot"].pk)
    assert (apricot_now.pack_size, apricot_now.pack_from_price) == (None, False)
    assert AuditLog.objects.filter(action="catalog.price_row_decided").count() == 3
    assert client.get(URL, {"status": "absent"}).json()["counts"]["absent"] == 1
    assert len(client.get(URL, {"status": "absent"}).json()["rows"]) == 1
    assert client.get(URL, {"status": "wrong"}).json() == {"error": "bad_status"}


def test_a_wrong_decision_goes_back_to_what_the_crm_found(client, goods, keeper):
    """«Вернуть» (T62, круг 107): строка уходила из вопросов, и похожие товары терялись."""
    before = rows_of(upload(client, book([*ROWS, [6, "мраморная говядина", 9000]])).json())

    def post(path, body=None):
        return client.post(f"{URL}/{path}", body or {}, content_type="application/json")

    for name, wrong in (("начинка фр.абрикос серии Оптима (28кг)", goods["jam"].pk),
                        ("мраморная говядина", None),
                        ("каркаде Нигерия (25кг)", None)):  # fmt: skip
        row = before[name]
        assert post(row["id"], {"product_id": wrong}).json() != row
        assert post(f"{row['id']}/reopen").json() == row  # вопрос с похожими или пара CRM
    # Строка стоит в прайсе 2 раза: возвращаются обе. Следующий прайс решения не помнит.
    assert set(PriceRow.objects.filter(name="мраморная говядина").values_list(
        "status", flat=True)) == {"question"}  # fmt: skip
    assert PriceLink.objects.count() == 0
    # Фасовка из прайса уходит с ошибочного товара и возвращается своему.
    assert not Product.objects.get(pk=goods["jam"].pk).pack_from_price
    assert Product.objects.get(pk=goods["hibiscus"].pk).pack_size == D(25)
    assert AuditLog.objects.filter(action="catalog.price_row_reopened").count() == 3
    assert post("999999/reopen").status_code == 404


def test_rebuild_from_1c_keeps_the_pack_from_the_price(client, goods, keeper):
    upload(client, book(ROWS))
    raw = {"Ref_Key": "ref-4", "Description": "Каркаде Нигерия", "Code": "4", "IsFolder": False,
           "DeletionMark": False}  # fmt: skip
    # Записи только официальной базы: вторая база пуста (D-169).
    service.rebuild(
        lambda entity, base="main": [raw] if (entity, base) == (service.PRODUCTS, "main") else []
    )
    hibiscus = Product.objects.get(pk=goods["hibiscus"].pk)
    assert (hibiscus.pack_size, hibiscus.pack_from_price) == (D(25), True)
    # В 1С вес дописали в название: фасовка — из названия, не из прайса.
    service.rebuild(lambda entity, base="main": [{**raw, "Description": "Каркаде Нигерия 20 кг"}]
                    if (entity, base) == (service.PRODUCTS, "main") else [])  # fmt: skip
    hibiscus.refresh_from_db()
    assert (hibiscus.pack_size, hibiscus.pack_from_price) == (D(20), False)


def test_bad_files_and_rights(client, goods, make_user, keeper):
    assert upload(client, book(ROWS), "прайс.csv").json() == {"error": "price_xlsx_only"}
    assert upload(client, b"not a book").json() == {"error": "bad_file"}
    assert upload(client, book(ROWS, header=None)).json() == {"error": "price_no_header"}
    assert upload(client, book([["Только группа"]])).json() == {"error": "empty_file"}
    make_user(email="mgr@example.kz", role=Role.MANAGER)
    do_login(client, "mgr@example.kz")
    assert client.get(URL).json() == {"error": "forbidden"}
    assert upload(client, book(ROWS)).json() == {"error": "forbidden"}


def test_pack_reads_the_russian_way_on_every_screen(client, keeper):
    """«фасовка 0.9 кг» с точкой стояла в сверке и уходила агенту (T62, круг 77)."""
    halva = product("Халва подсолнечная 0,9кг", "7")
    row = rows_of(upload(client, book([*ROWS, [1, "Халва подсолнечная (0,9кг)", 900]])).json())[
        "Халва подсолнечная (0,9кг)"
    ]
    assert (row["pack"], row["product"]["id"], row["product"]["pack"]) == (
        "0,9 кг", halva.pk, "0,9 кг")  # fmt: skip
    assert service.match_products("халва")[0]["фасовка"] == "0,9 кг"
