"""Текст людей: цифры и заметки. Одна реализация для всех модулей.

str.isdigit() и re «\\d» берут не только 0–9: «１２» (полная ширина, клавиатура Китая),
«١٢» (арабские) и «²» (степень). int("²") падает, а цифры полной ширины в номере телефона
ломают поиск дублей.
Здесь цифры приводятся к 0–9, знаки без десятичного значения («²», «½») отбрасываются.
"""

import re
import unicodedata

from django.db.models import Q

from config.errors import ApiProblem

# 18 цифр всегда меньше предела bigint в Postgres (19 цифр): номер не даёт ошибку базы.
LONGEST_NUMBER = 18


def ascii_digits(text: str) -> str:
    """Все цифры текста подряд, как 0–9. «+7 (701) １２３» → «7701123»."""
    out = []
    for sign in str(text or ""):
        value = unicodedata.decimal(sign, None)
        if value is not None:
            out.append(str(value))
    return "".join(out)


def number_text(text: str, longest: int = LONGEST_NUMBER) -> str | None:
    """Текст целиком — целое число без знака, не длиннее longest цифр: цифры 0–9. Иначе None."""
    clean = str(text or "").strip()
    if not clean or len(clean) > longest:
        return None
    digits = ascii_digits(clean)
    return digits if len(digits) == len(clean) else None


def phone_like(field: str, text: str, least: int = 4) -> Q | None:
    """Условие поиска по телефону. Номер в базе — «+77010000001», а человек пишет его и «8 701…»,
    и «701 000», и с пробелами. Цифр меньше least — None: это не телефон."""
    digits = ascii_digits(text)
    if len(digits) < least:
        return None
    found = Q(**{f"{field}__contains": digits})
    if digits[0] == "8":
        found |= Q(**{f"{field}__contains": f"7{digits[1:]}"})
    return found


def note_text(value, limit: int) -> str:
    """Заметка человека: лишние пробелы прочь, строки остаются строками.

    Адрес, подъезд и телефон пишут с новой строки. Раньше заметка склеивалась в 1 строку (T62)."""
    lines = (" ".join(line.split()) for line in str(value or "").splitlines())
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    if len(text) > limit:
        raise ApiProblem(422, "too_long")
    return text
