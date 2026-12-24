"""Воронки отдела продаж. Источник: вкладка «Процессы и воронки» документа проекта.

Этап — пара (код, срок в минутах). Срок — стартовое значение из документа.
Тексты этапов для экрана лежат в web/src/strings.ts.
"""

from itertools import pairwise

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
    # Воронка 4. Цель — следующий заказ клиента, который нарушил свой ритм (S24, D-073).
    # Сделку создаёт система по сигналу. Менеджер закрывает сигнал 1 из 3 результатов.
    "return": [("signal", DAY), ("waiting", None)],
}
# Воронка 2 «Заказ» — раздел «Заказы» (модуль orders, D-072).

# Образцы (S44): этап заявки и этап теста. Выдача образцов ведёт сделку с 1-го на 2-й.
SAMPLE_STAGES = {"new_client": ("samples", "trial"), "growth": ("sample", "trial")}
# Задача «получить отзыв об образцах»: через 5 дней после выдачи (вкладка, «Автоматика»).
SAMPLE_FEEDBACK = "sample_feedback"
SAMPLE_FEEDBACK_DAYS = 5
# Задача менеджеру: склад не нашёл образец, решите, что делать (D-309).
SAMPLE_MISSING = "sample_missing"
SAMPLE_MISSING_HOURS = 2  # клиенту образцы уже обещали: задача стоит в сегодняшнем дне

# Этап, с которого менеджер идёт вперёд через этапы: клиенту не нужны образцы.
SKIPS = {("new_client", "offer"): "terms"}
# Поля квалификации. Без них сделка не уходит с этапа «Квалификация».
FACTS = ("production", "volume", "groups", "supplier")
FACTS_STAGE = ("new_client", "qualify")
# Вход в этап требует право руководителя: «РОП утвердил условия».
APPROVAL = {("new_client", "first_order")}
# Этап, на котором сделка ждёт это право, и этап за ним.
APPROVAL_WAIT = {
    (funnel, stage): after
    for funnel, order in FUNNELS.items()
    for (stage, _), (after, _) in pairwise(order)
    if (funnel, after) in APPROVAL
}
LOST_REASONS = (
    "price",
    "quality",
    "no_product",
    "no_documents",
    "stayed_with_supplier",
    "no_contact",
    "not_target",
)
SOURCES = (
    "whatsapp", "instagram", "email", "call", "site", "referral", "exhibition", "base", "other",
    "search",  # поиск компаний (S78)
)  # fmt: skip


# Сделку воронки «Возврат клиента» создаёт только система.
# Сделку воронки «Рекламация» создаёт и ведёт раздел «Претензии» (S45): этап, решение и
# закрытие идут через данные претензии.
CLAIM_FUNNEL = "complaint"
SYSTEM_FUNNELS = ("return", CLAIM_FUNNEL)
# Шаг менеджера в претензии. Дальше её ведут технолог со складом, РОП и бухгалтерия (D-257).
CLAIM_OWN = "accepted"
# Ритм заказов: стартовые значения из документа проекта. РОП меняет их в настройках.
RHYTHM = {
    "factor": "1.5",  # порог = ритм × множитель
    "min_days": 7,  # порог не меньше
    "max_days": 90,  # порог не больше
    "new_days": 30,  # порог клиента с 1–2 заказами
    "lost_days": 180,  # столько дней без заказа — клиент потерян
    "window": 6,  # ритм — медиана интервалов между последними заказами
    "drop_percent": 30,  # сумма 3 последних заказов ниже обычной на столько процентов
}
# Статусы ритма: доля «дни без заказа ÷ порог». Названия — вкладка «Процессы и воронки».
RHYTHM_STATUSES = ("active", "risk", "high", "sleeping", "lost")
# Сигналы воронки «Возврат клиента».
SIGNALS = ("rhythm", "drop", "group")
# Результат сигнала: «заказ будет», «отложить до даты», «клиент ушёл» с причиной.
OUTCOMES = ("will_order", "postpone", "left")


def stages(funnel: str) -> list[str]:
    return [code for code, _ in FUNNELS[funnel]]


def reach(funnel: str, stage: str) -> list[str]:
    """Этапы, на которые человек переводит сделку: прошлые, следующий и разрешённый через этапы.

    Этап сделки «Возврат клиента» и «Рекламация» меняет система, а не кнопка этапа.
    """
    if funnel in SYSTEM_FUNNELS:
        return []
    order = stages(funnel)
    at, skip = order.index(stage), SKIPS.get((funnel, stage))
    return [code for i, code in enumerate(order) if i != at and (i <= at + 1 or code == skip)]


def minutes(funnel: str, stage: str) -> int | None:
    return dict(FUNNELS[funnel])[stage]
