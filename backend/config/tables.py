"""Таблица, которую прислал человек: Excel и CSV. 1 чтение на все загрузки CRM (T62, круг 112)."""

import csv
import io

from config.errors import ApiProblem
from config.text import file_text

# Старый .xls и файл с паролем — не архив: оба начинаются одинаково, пароль выдаёт имя потока.
OLD_BOOK = bytes.fromhex("D0CF11E0A1B11AE1")
LOCKED = "EncryptedPackage".encode("utf-16-le")


def excel(data: bytes) -> list[tuple[str, object]]:
    """Листы книги .xlsx: название и строки. Строка — значения ячеек."""
    from openpyxl import load_workbook

    if not data:
        raise ApiProblem(422, "empty_file")
    if data.startswith(OLD_BOOK) and LOCKED in data:
        raise ApiProblem(422, "file_locked")
    if data.startswith(OLD_BOOK):
        raise ApiProblem(422, "xls_not_supported")
    try:
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as problem:  # любой сбой чтения значит плохой файл
        raise ApiProblem(422, "bad_file") from problem
    return [
        (sheet.title.strip(), _whole(sheet.iter_rows(values_only=True)))
        for sheet in book.worksheets
    ]


def comma(data: bytes):
    """Строки .csv в любой кодировке Excel. Разделитель — тот, которого больше в 1-й строке."""
    if not data:
        raise ApiProblem(422, "empty_file")
    text = file_text(data)
    if text is None:
        raise ApiProblem(422, "bad_file")
    delimiter = max(";,\t", key=text.split("\n", 1)[0].count)
    return _whole(csv.reader(io.StringIO(text), delimiter=delimiter))


def _whole(rows):
    """Лист и CSV читаются по ходу разбора: повреждение внутри видно не сразу."""
    try:
        yield from rows
    except Exception as problem:
        raise ApiProblem(422, "bad_file") from problem
