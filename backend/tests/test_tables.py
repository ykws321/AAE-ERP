"""Чтение таблиц, которые присылают люди (T62, круг 112): 1 код на клиентов, компании и прайс."""

import io
import re
import zipfile
from pathlib import Path

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from openpyxl import Workbook

from apps.accounts.models import Role
from apps.prospects import source
from config import tables
from config.errors import ApiProblem

from .conftest import do_login, post_json

APPS = Path(__file__).resolve().parent.parent
HEAD = ["Название", "Телефон"]
OLD = bytes.fromhex("D0CF11E0A1B11AE1") + b"\0" * 504


def book(*rows) -> bytes:
    made = Workbook()
    for row in rows:
        made.active.append(row)
    out = io.BytesIO()
    made.save(out)
    return out.getvalue()


def torn(data: bytes) -> bytes:
    """Книга открывается, а лист внутри оборван: видно только при чтении строк."""
    old, out = zipfile.ZipFile(io.BytesIO(data)), io.BytesIO()
    with zipfile.ZipFile(out, "w") as new:
        for name in old.namelist():
            body = old.read(name)
            new.writestr(name, body[:-60] if "sheet1" in name else body)
    return out.getvalue()


BAD = [
    (OLD + "EncryptedPackage".encode("utf-16-le"), "file_locked"),
    (OLD + "Workbook".encode("utf-16-le"), "xls_not_supported"),
    (torn(book(HEAD, ["Проба", "1"])), "bad_file"),
    (b"PK\x03\x04 not a zip", "bad_file"),
    (b"", "empty_file"),
]


@pytest.fixture
def places(client, make_user):
    """3 места, куда человек грузит Excel: клиенты, поиск компаний, прайс."""
    make_user(email="head@example.kz", role=Role.SALES_HEAD)
    make_user(email="keeper@example.kz", role=Role.CATALOG_KEEPER)
    do_login(client, "head@example.kz")
    rules = {"name": "Проба", "cities": "Алматы", "rubrics": "кафе", "min_rating": 4,
             "min_reviews": 0, "max_branches": 3, "need_whatsapp": False}  # fmt: skip
    found = post_json(client, "/api/v1/prospects/criteria", rules).json()
    return [
        ("head@example.kz", "/api/v1/clients/imports"),
        ("head@example.kz", f"/api/v1/prospects/criteria/{found['id']}/import"),
        ("keeper@example.kz", "/api/v1/products/price-check"),
    ]


def test_every_upload_names_what_is_wrong_with_the_book(client, places):
    for email, url in places:
        client.logout()
        do_login(client, email)
        for data, code in BAD:
            answer = client.post(url, {"file": SimpleUploadedFile("файл.xlsx", data)})
            assert (answer.status_code, answer.json()) == (422, {"error": code}), (url, code)


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "cp1251", "utf-16"])
def test_company_csv_is_read_the_way_excel_saves_it(encoding):
    """Русский Excel пишет CSV в cp1251: CRM отвечала «нет колонки «Название»»."""
    data = "Название;Телефон;Город\r\nКафе «Ән»;8 701 000 00 01;Алматы\r\n"
    data = data.replace("Ән", "Арай") if encoding == "cp1251" else data
    rows = source.read("компании.csv", data.encode(encoding))
    name = "Кафе «Арай»" if encoding == "cp1251" else "Кафе «Ән»"
    assert [(row["name"], row["city"]) for row in rows] == [(name, "Алматы")]


def test_company_header_may_stand_below_a_title():
    rows = [["Выгрузка 25.12.2026"], [], HEAD, ["Проба", "8 701 000 00 01"]]
    assert [row["name"] for row in source.read("а.xlsx", book(*rows))] == ["Проба"]
    # Заголовок ищем в 10 первых строках: дальше стоят данные чужой таблицы.
    late = [[f"строка {n}"] for n in range(9)]
    assert len(source.read("а.xlsx", book(*late, HEAD, ["Проба", "1"]))) == 1
    with pytest.raises(source.FileError) as caught:
        source.read("а.xlsx", book(["строка"], *late, HEAD, ["Проба", "1"]))
    assert caught.value.code == "prospect_no_name"


def test_csv_that_is_not_text_is_refused():
    with pytest.raises(ApiProblem) as caught:
        list(tables.comma(b"\x98\x00\xff"))
    assert caught.value.code == "bad_file"


def test_books_are_opened_in_one_place():
    """Второе чтение Excel забывает то, чему научили первое. Текст документа — своё чтение."""
    files = [path for name in ("apps", "config") for path in (APPS / name).rglob("*.py")]
    assert len(files) > 150
    openers = {path.relative_to(APPS).as_posix() for path in files
               if re.search(r"load_workbook\(|csv\.reader\(", path.read_text("utf-8"))}  # fmt: skip
    assert openers == {"config/tables.py", "apps/library/text.py"}
