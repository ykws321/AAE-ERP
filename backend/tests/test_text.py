"""Цифры в тексте людей (config.text): одна реализация для поиска, номеров, БИН и кода входа."""

import pytest

from config.text import ascii_digits, number_text, phone_like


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


def test_phone_like_needs_enough_digits():
    assert phone_like("phone", "кафе") is None and phone_like("phone", "12") is None
    assert phone_like("phone", "123") is None and phone_like("phone", "123", 3) is not None
