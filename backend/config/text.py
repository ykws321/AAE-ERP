"""Текст людей: цифры и заметки. Одна реализация для всех модулей.

str.isdigit() и re «\\d» берут не только 0–9: «１２» (полная ширина, клавиатура Китая),
«١٢» (арабские) и «²» (степень). int("²") падает, а цифры полной ширины в номере телефона
ломают поиск дублей.
Здесь цифры приводятся к 0–9, знаки без десятичного значения («²», «½») отбрасываются.
"""

import re
import unicodedata
from decimal import Decimal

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


def alphabet(text) -> tuple[str, str]:
    """Ключ сортировки списка на экране: «Ә» стоит у «А», а не после «Я», регистр не важен.
    Списки из базы так сортирует она сама."""
    return fold(text), str(text or "")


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


# Набрали, не переключив раскладку: «vfrf» — это «мака», «ЫФМФЕ» — «savat» (D-356). Знаки «[», «;»,
# «,» на русской раскладке — буквы. То же правило держит экран: web/src/format.ts, otherLayout.
KEYS = ("qwertyuiop[]asdfghjkl;'zxcvbnm,.`", "йцукенгшщзхъфывапролджэячсмитьбюё")
_SHIFTED = str.maketrans('{}:"<>~', "[];',.`")
_TO_RUSSIAN, _TO_LATIN = str.maketrans(*KEYS), str.maketrans(*reversed(KEYS))


def other_layout(text) -> str:
    """Тот же набор клавиш в другой раскладке. Буквы обоих видов — пусто. Вышло меньше 4 букв —
    тоже: «gel» стал бы «пуд» и нашёл бы пудру."""
    typed = str(text or "").lower()
    latin, russian = re.search("[a-z]", typed), re.search("[а-яё]", typed)
    if bool(latin) == bool(russian):
        return ""
    other = (
        typed.translate(_SHIFTED).translate(_TO_RUSSIAN) if latin else typed.translate(_TO_LATIN)
    )
    return other if len(re.findall("[a-zа-яё]", other)) >= 4 else ""


def either(text: str, condition) -> Q:
    """Условие поиска человека: для текста и для него же в другой раскладке. condition(text) — Q."""
    other = one_line(other_layout(text))
    return condition(text) | condition(other) if other else condition(text)


def all_words(field: str, text: str) -> Q:
    """Условие поиска: в поле есть каждое слово текста, порядок слов любой. Нет слов — ничего."""
    words = text.split()
    if not words:
        return Q(pk__in=[])
    found = Q()
    for word in words:
        found &= Q(**{f"{field}__folded": word})
    return found


# Управляющие знаки. Excel их не принимает: 1 такой знак в имени ронял весь отчёт (T62, круг 111).
# Перенос строки Word (0B) и страницы (0C) становится переносом строки, остальные не нужны никому.
CONTROL = {**dict.fromkeys(set(range(0x20)) - {0x09, 0x0A, 0x0D}), 0x0B: "\n", 0x0C: "\n"}


def storable(value):
    """То же значение без знаков, которые не хранит Postgres (нулевой байт, половина эмодзи) или
    не принимает Excel (управляющие).

    1 такое письмо останавливало чтение ящика: запись падала, место чтения не сдвигалось (T62)."""
    if isinstance(value, str):
        return value.translate(CONTROL).encode("utf-8", "replace").decode()
    if isinstance(value, dict):
        return {key: storable(item) for key, item in value.items()}
    if isinstance(value, list):
        return [storable(item) for item in value]
    return value


def file_text(data: bytes) -> str | None:
    """Текст файла .csv и .txt. Excel пишет его в UTF-8, cp1251 и UTF-16 («Текст Юникод»).

    Кодировка не подошла — None."""
    wide = data[:2] in (b"\xff\xfe", b"\xfe\xff")
    for encoding in ("utf-16",) if wide else ("utf-8-sig", "cp1251"):
        try:
            return storable(data.decode(encoding))
        except UnicodeDecodeError:
            continue
    return None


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


# Имя записи на экране и на бумаге: «Заказ № 327 · ТОО «Нан»», «Накладная 1С № 85-162», «Оплата по
# счёту № 15 от 25.12.2026». Берётся номер. «Детсад № 5 Алматы» — имя клиента, а не номер.
RECORD = re.compile(
    r"(?:\b(?:заказ(?:а|у)?|сч[её]т(?:а|у)?|накладн(?:ая|ой|ую)|претензи(?:я|и|ю))\s"
    r"(?:1[сc]\s)?(?:№\s?)?|№\s?)([^\s№]+)(?:\s(?:·|от)\s.*)?$",
    re.IGNORECASE,
)


def record_code(text) -> str:
    """Номер из скопированного имени записи (T62, круг 113). Имени записи в тексте нет — «»."""
    found = RECORD.search(one_line(text))
    return found[1] if found else ""


def record_number(text: str) -> str | None:
    """Номер записи, как его набирают и копируют с экрана: «327», «№ 327», «Заказ № 327»."""
    return number_text(record_code(text) or text)


# Точка или запятая между разрядами суммы: «1.234.567,50». На экране — cleanMoney (format.ts).
GROUPED_SUM = re.compile(
    r"([1-9][0-9]{0,2}(?:([.,])[0-9]{3})(?:\2[0-9]{3})*)((?!\2)[.,][0-9]{1,2})?"
)


def cents(number: Decimal) -> bool:
    """У суммы не больше 2 знаков после точки. «500.000» — это 500 тысяч с точкой между разрядами,
    а не 500 тенге: такую сумму раздел не принимает (T62, круг 110)."""
    return number.is_finite() and number.as_tuple().exponent >= -2


def money_text(text: str) -> Decimal | None:
    """Сумма, как её говорят и копируют: «423 550», «423550,00», «423.550 тг». Иначе None."""
    clean = re.sub(r"\s", "", str(text or ""))
    clean = re.sub(r"(₸|тг\.?|тенге|kzt)$", "", clean, flags=re.IGNORECASE)
    if grouped := GROUPED_SUM.fullmatch(clean):
        clean = grouped[1].replace(grouped[2], "") + (grouped[3] or "")
    clean = clean.replace(",", ".")
    if not re.fullmatch(r"[0-9]{1,12}(\.[0-9]{1,2})?", clean):
        return None
    return Decimal(clean)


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
