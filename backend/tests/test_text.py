"""Текст людей (config.text): цифры для поиска, номеров, БИН и кода входа; строки заметок."""

from decimal import Decimal

import pytest

from config.errors import ApiProblem
from config.text import (
    ascii_digits,
    cents,
    money_text,
    note_text,
    number_text,
    phone_like,
    record_code,
    record_number,
)


def test_ascii_digits_keeps_only_decimal_digits():
    assert ascii_digits("+7 (701) １２３-٤٥ ²½") == "770112345"
    assert ascii_digits("") == "" and ascii_digits(None) == ""


@pytest.mark.parametrize(
    ("text", "longest", "wanted"),
    [
        ("123", 18, "123"),
        ("  42 ", 18, "42"),
        ("１２", 18, "12"),
        ("٣", 18, "3"),
        ("²", 18, None),  # isdigit() — да, int() — ошибка
        ("12a", 18, None),
        ("-5", 18, None),
        ("", 18, None),
        ("9" * 18, 18, "9" * 18),
        ("9" * 19, 18, None),  # больше bigint: ошибка базы
        ("1234567", 6, None),
    ],
)
def test_number_text(text, longest, wanted):
    assert number_text(text, longest) == wanted


@pytest.mark.parametrize(
    ("text", "code", "number"),
    [
        ("327", "", "327"),
        ("№327", "327", "327"),
        ("Заказ №\u00a0327", "327", "327"),
        ("заказа 327", "327", "327"),
        ("Заказ №\u00a0327 · ТОО «Нан»", "327", "327"),
        ("Накладная 1С №\u00a04773", "4773", "4773"),
        ("Накладная 1C № ААЕ-85", "ААЕ-85", None),  # «C» здесь латинская
        ("Счёт 1С №\u00a02", "2", "2"),
        ("накладная 1С 4773", "4773", "4773"),
        ("накладная 1c 4773", "4773", "4773"),  # и здесь латинская
        (" Заказ  №\u00a0 327 ", "327", "327"),
        ("Оплата по счету №15 от 25.12.2026г.", "15", "15"),
        ("Претензия № 1", "1", "1"),
        ("Детсад № 5 Алматы", "", None),  # имя клиента, а не номер
        ("Счётчик 5", "", None),
        ("подзаказ 5", "", None),
        ("заказ", "", None),
        ("№", "", None),
    ],
)
def test_a_copied_record_name_gives_its_number(text, code, number):
    assert (record_code(text), record_number(text)) == (code, number)


def test_phone_like_needs_enough_digits():
    assert phone_like("phone", "кафе") is None and phone_like("phone", "12") is None
    assert phone_like("phone", "123") is None and phone_like("phone", "123", 3) is not None


def test_note_keeps_the_lines_of_a_person():
    """Адрес, подъезд и телефон с новой строки: раньше заметка склеивалась в 1 строку (T62)."""
    typed = "  ул. Абая  4 \r\n подъезд 2\n\n\n\nзвонить\tза час \n"
    assert note_text(typed, 100) == "ул. Абая 4\nподъезд 2\n\nзвонить за час"
    assert note_text(None, 5) == "" and note_text(" \n ", 5) == ""
    assert note_text("12345", 5) == "12345"
    with pytest.raises(ApiProblem) as caught:
        note_text("123456", 5)
    assert (caught.value.status, caught.value.code) == (422, "too_long")


@pytest.mark.parametrize(
    ("text", "wanted"),
    [("423 550", "423550"), ("423550,00", "423550.00"), ("423\u00a0550 ₸", "423550"),
     ("423.550 тг", "423550"), ("1.234.567,50", "1234567.50"), ("1,234,567 KZT", "1234567"),
     ("12.50", "12.50"), ("0.500", None), ("1.500.00", None), ("1.2.3", None), ("дорого", None),
     ("", None)],
)  # fmt: skip
def test_money_text_reads_a_sum_as_people_write_it(text, wanted):
    assert money_text(text) == (wanted and Decimal(wanted))


@pytest.mark.parametrize(
    ("number", "wanted"),
    [("500", True), ("500.5", True), ("500.00", True), ("5E+2", True), ("500.000", False),
     ("0.001", False), ("NaN", False), ("Infinity", False)],
)  # fmt: skip
def test_cents(number, wanted):
    assert cents(Decimal(number)) is wanted
