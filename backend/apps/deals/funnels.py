"""Воронки отдела продаж. Источник: вкладка «Процессы и воронки» документа проекта.

Этап — пара (код, срок в минутах). Срок — стартовое значение из документа.
Тексты этапов для экрана лежат в web/src/strings.ts.
"""

DAY = 24 * 60
DEFAULT_TASK_MINUTES = 3 * DAY  # срок задачи этапа, у которого в документе нет срока

FUNNELS: dict[str, list[tuple[str, int | None]]] = {
    # Воронка 1. Цель — первый оплаченный заказ.
    "new_client": [
        ("new", 15),
        ("qualify", DAY),
        ("offer", DAY),
        ("samples", 3 * DAY),
        ("trial", 7 * DAY),
        ("terms", 2 * DAY),
        ("first_order", None),
    ],
    # Воронка 3. Цель — новая группа товара в регулярной корзине клиента.
    "growth": [
        ("idea", None),
        ("offer", None),
        ("sample", None),
        ("trial", None),
        ("first_order", None),
        ("regular", None),
    ],
    # Воронка 5. Цель — решение по претензии за 3 дня.
    "complaint": [("accepted", DAY), ("check", DAY), ("decision", DAY), ("execution", None)],
    # Воронка 6. Цель — отгрузка зарубежному клиенту с полным пакетом документов.
    "export": [
        ("request", None),
        ("qualify", None),
        ("offer", None),
        ("contract", None),
        ("payment", None),
        ("documents", None),
        ("shipment", None),
        ("confirmation", None),
    ],
}
# Воронки 2 «Заказ» и 4 «Возврат клиента» запускает система: они ждут заказы и историю из 1С.

# Этап, с которого менеджер идёт вперёд через этапы: клиенту не нужны образцы.
SKIPS = {("new_client", "offer"): "terms"}
# Поля квалификации. Без них сделка не уходит с этапа «Квалификация».
FACTS = ("production", "volume", "groups", "supplier")
FACTS_STAGE = ("new_client", "qualify")
# Вход в этап требует право руководителя: «РОП утвердил условия».
APPROVAL = {("new_client", "first_order")}
LOST_REASONS = (
    "price",
    "quality",
    "no_product",
    "no_documents",
    "stayed_with_supplier",
    "no_contact",
    "not_target",
)
SOURCES = ("whatsapp", "instagram", "call", "site", "referral", "exhibition", "base", "other")


def stages(funnel: str) -> list[str]:
    return [code for code, _ in FUNNELS[funnel]]


def minutes(funnel: str, stage: str) -> int | None:
    return dict(FUNNELS[funnel])[stage]
