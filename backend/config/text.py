"""Текст людей: цифры и заметки. Одна реализация для всех модулей.

str.isdigit() и re «\\d» берут не только 0–9: «１２» (полная ширина, клавиатура Китая),
«١٢» (арабские) и «²» (степень). int("²") падает, а цифры полной ширины в номере телефона
ломают поиск дублей.
Здесь цифры приводятся к 0–9, знаки без десятичного значения («²», «½») отбрасываются.
"""

import re
import unicodedata

from django.db.models import CharField, Q, TextField
from django.db.models.lookups import Contains

from config.errors import ApiProblem

# 18 цифр всегда меньше предела bigint в Postgres (19 цифр): номер не даёт ошибку базы.
LONGEST_NUMBER = 18


# Невидимые знаки: WhatsApp ставит их вокруг номера, Word и сайты — внутри слов. Глаз их не видит,
# а поиск и проверка поля спотыкаются (T62). Знак склейки эмодзи (200D) остаётся.
HIDDEN = dict.fromkeys(
    [0xAD, 0x200B, 0x200E, 0x200F, *range(0x202A, 0x202F), 0x2060, *range(0x2066, 0x206A), 0xFEFF]
)


def one_line(value) -> str:
    """Текст в 1 строку, как его видит человек: без невидимых знаков и лишних пробелов."""
    return " ".join(str(value or "").translate(HIDDEN).split())


# Казахские буквы набирают русскими: на русской раскладке «ұ» и «қ» нет (T62). Поиск видит
# «Нан үйі» и «нан уйи» одинаково. «i» латиницей ставят вместо «і». Хранится имя как есть.
KAZAKH = ("әғқңөұүһіёi", "агкноуухиеи")
_FOLD = str.maketrans(*KAZAKH)


def fold(text) -> str:
    """Текст для сравнения: без регистра и разницы казахских букв. На экран не идёт."""
    return str(text or "").lower().translate(_FOLD)


@CharField.register_lookup
@TextField.register_lookup
class Folded(Contains):
    """«Содержит» без разницы регистра и казахских букв: client__name_key__folded="уйи"."""

    lookup_name = "folded"

    def get_prep_lookup(self):
        return fold(self.rhs)

    def process_lhs(self, compiler, connection, lhs=None):
        sql, params = super().process_lhs(compiler, connection, lhs)
        return f"TRANSLATE(LOWER({sql}), %s, %s)", [*params, *KAZAKH]

    def get_rhs_op(self, connection, rhs):
        return f"LIKE {rhs}"


def all_words(field: str, text: str) -> Q:
    """Условие поиска: в поле есть каждое слово текста, порядок слов любой. Нет слов — ничего."""
    words = text.split()
    if not words:
        return Q(pk__in=[])
    found = Q()
    for word in words:
        found &= Q(**{f"{field}__folded": word})
    return found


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
