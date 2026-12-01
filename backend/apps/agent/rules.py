"""Жёсткие правила агента. Они работают до модели ИИ и после неё и не зависят от её ответа.

Источник: governance/standards/limits.md и скилл aae-rules. Лишняя передача человеку безопасна:
правило лучше сработает зря, чем пропустит тему денег, документов или вопрос «это бот?».
"""

import re
from decimal import Decimal, InvalidOperation

# Причина передачи диалога человеку -> слова в сообщении клиента (русский и казахский).
HANDOFF = (
    (
        "asks_bot",
        r"\b(бот|бота|ботом|робот|робота|роботом|нейросет\w*|chatgpt|gpt|ии)\b"
        r"|искусственн\w+ интеллект"
        r"|человек (ли|или)\b|живой человек|с кем я (говорю|общаюсь|переписываюсь)|бот па|адам ба",
    ),
    (
        "asks_human",
        r"(позов\w+|соедин\w+|переключ\w+|дайте|нужен|нужна|хочу|можно)\W+(\w+\W+){0,3}"
        r"(человек\w*|оператор\w*|менеджер\w*|руководител\w*|директор\w*|начальник\w*)",
    ),
    (
        "documents",
        r"без (документ\w*|накладн\w*|сч[её]т\w*|чек\w*|ндс|эсф|снт|договор\w*)"
        r"|с документ\w+ или без|неофициальн\w*|мимо касс\w*|в ч[её]рную|құжатсыз",
    ),
    (
        "money",
        r"скидк\w*|скидочк\w*|дешевле|уступ\w+|отсрочк\w*|рассрочк\w*|в долг\b|долг\w*|предоплат\w*"
        r"|возврат\w*|верн\w+ деньг\w*|жеңілдік\w*|арзан\w*|қарыз\w*",
    ),
    (
        "complaint",
        r"претензи\w*|жалоб\w*|жалу\w+|брак\w*|испорчен\w*|плесен\w*|просроч\w*|некачествен\w*"
        r"|верните|суд\b|шағым\w*",
    ),
)
# Слова, которых не может быть в черновике: агент не пишет, что он человек.
HUMAN_CLAIM = (
    r"я (не бот|не робот|человек|живой)|это не бот|не бот\b|с вами (говорит|общается) человек"
)
# Цена в черновике: сумма с денежной единицей.
PRICE = r"(\d[\d\s.,]*)\s?(тг|тенге|₸|kzt|руб\w*|\$|usd|сом\w*)"


def handoff_reason(text: str) -> str:
    """Причина, по которой на это сообщение клиента отвечает только человек. Нет причины — ''."""
    low = text.lower()
    for reason, pattern in HANDOFF:
        if re.search(pattern, low):
            return reason
    return ""


def _amount(text: str) -> Decimal | None:
    digits = re.sub(r"[\s ]", "", text).replace(",", ".").rstrip(".")
    try:
        return Decimal(digits)
    except InvalidOperation:
        return None


# Отказы контролёра: ответ назвал агента человеком, назвал цену вне каталога, тронул документы.
VERDICTS = ("human_claim", "price", "documents")


def check(draft: str, prices: tuple = ()) -> str:
    """Контролёр: правило, которое нарушает ответ агента. Нет нарушения — пустая строка.

    prices — цены из каталога, которые агенту можно назвать. Другая сумма — придуманная цена.
    """
    low = draft.lower()
    if re.search(HUMAN_CLAIM, low):
        return "human_claim"
    allowed = {Decimal(str(value)) for value in prices}
    for match in re.finditer(PRICE, low):
        if _amount(match.group(1)) not in allowed:
            return "price"
    if any(re.search(pattern, low) for reason, pattern in HANDOFF if reason == "documents"):
        return "documents"
    return ""


def unsafe(draft: str) -> bool:
    """Черновик нарушает правило: «я человек», сумма денег или режим документов."""
    return bool(check(draft))
