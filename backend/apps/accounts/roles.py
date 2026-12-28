"""Разделы меню для каждой роли.

Версия 0. Список нужно сверить с вкладкой «Роли и экраны» перед срезом 7.
Сервер отдаёт только ключи разделов. Подписи хранит веб-приложение.
"""

from .models import Role

# Порядок разделов (S62, D-110): от частой работы к редкой. Работа с клиентом, товар, сервис,
# рост, справочник, управление. Меню роли = главный экран роли, затем разделы в этом порядке.
ALL_SECTIONS = [
    "my_day",
    "chat",
    "clients",
    "orders",
    "payments",
    "products",
    "prices",
    "stock",
    "samples",
    "claims",
    "documents",
    "campaigns",
    "site",
    "reports",
    "catalog_queue",
    "agent",
    "console",
    "access",
    "audit",
]

# Главный экран и разделы роли по вкладке «Роли и экраны» (T06, S47).
HOME: dict[str, str] = {
    Role.MANAGER: "my_day",
    Role.TEAM_LEAD: "my_day",
    Role.SALES_HEAD: "my_day",
    Role.DIRECTOR: "my_day",  # «Компания»
    Role.MARKETER: "campaigns",
    Role.TECHNOLOGIST: "samples",  # «Образцы и претензии»
    Role.ACCOUNTANT: "my_day",  # «Документы и оплаты»
    Role.STOREKEEPER: "stock",  # «Сборка и отгрузка»
    Role.CATALOG_KEEPER: "catalog_queue",  # «Очередь справочника»
    Role.PURCHASER: "my_day",  # «Закуп»
    Role.CASHIER: "payments",  # «Проверка оплат»
    Role.PLATFORM_OWNER: "console",  # «Консоль платформы»
}
SECTIONS: dict[str, set[str]] = {
    # Документы, свои показатели, свой журнал (T06).
    Role.MANAGER: {
        "my_day", "chat", "clients", "orders", "payments", "products", "prices", "samples",
        "claims", "documents", "reports", "audit",
    },
    Role.TEAM_LEAD: {
        "my_day", "chat", "clients", "orders", "payments", "products", "prices", "samples",
        "claims", "documents", "reports", "audit",
    },
    # Права менеджеров и закупа (T37, D-172): РОП видит «Доступы», но сотрудников не заводит.
    Role.SALES_HEAD: {
        "my_day", "chat", "clients", "orders", "payments", "products", "prices", "samples",
        "claims", "documents", "campaigns", "reports", "agent", "access", "audit",
    },
    Role.DIRECTOR: {
        "my_day", "clients", "orders", "payments", "products", "prices", "claims", "documents",
        "site", "reports", "agent", "access", "audit",
    },
    # Сайт компании (W05, D-144): содержание ведут маркетолог и директор.
    Role.MARKETER: {"campaigns", "clients", "prices", "site", "reports"},
    # Технолог: товары, образцы, претензии, база знаний. Диалогов клиентов у него нет.
    Role.TECHNOLOGIST: {"samples", "claims", "products", "prices", "documents"},
    # Претензии (S45): бухгалтерия оформляет возврат в 1С, склад проверяет партию.
    Role.ACCOUNTANT: {"my_day", "orders", "payments", "claims", "documents", "reports"},
    Role.STOREKEEPER: {"stock", "orders", "claims"},
    Role.CATALOG_KEEPER: {"catalog_queue", "products", "prices", "documents"},
    # Закуп (S65, D-147): задачи «Товара нет», заказы, товары, отчёты «Товары» и «Закуп».
    Role.PURCHASER: {"my_day", "orders", "products", "reports", "audit"},
    # Касса (T32): только проверка оплат и свой журнал.
    Role.CASHIER: {"payments", "audit"},
    Role.PLATFORM_OWNER: set(ALL_SECTIONS),
}  # fmt: skip


def menu_from(role: str, sections) -> list[str]:
    """Меню роли из набора разделов: главный экран роли, затем разделы в порядке ALL_SECTIONS.
    Главный экран выключен в правах роли (T37) — меню начинается со следующего раздела."""
    if role not in HOME:
        return []
    home = HOME[role]
    rest = [code for code in ALL_SECTIONS if code in sections and code != home]
    return [home, *rest] if home in sections else rest


def _menu(role: str) -> list[str]:
    return menu_from(role, SECTIONS.get(role, set()))


MENU: dict[str, list[str]] = {role: _menu(role) for role in Role.values}


def menu_for(role: str) -> list[str]:
    return list(MENU.get(role, []))


# Действия, которые внутри раздела доступны не каждой роли.
ACTIONS: dict[str, set[str]] = {
    # Загрузка клиентов из файла меняет базу для всего отдела.
    "clients.import": {Role.SALES_HEAD, Role.DIRECTOR, Role.PLATFORM_OWNER},
    # Акт сверки (A-031): менеджер просит его из карточки клиента, 1С печатает форму.
    "clients.act": {
        Role.MANAGER,
        Role.TEAM_LEAD,
        Role.SALES_HEAD,
        Role.DIRECTOR,
        Role.PLATFORM_OWNER,
    },
    # Карточку клиента создаёт и правит отдел продаж.
    "clients.edit": {
        Role.MANAGER,
        Role.TEAM_LEAD,
        Role.SALES_HEAD,
        Role.DIRECTOR,
        Role.PLATFORM_OWNER,
    },
    # Сделки и задачи ведёт отдел продаж. Менеджер видит свои сделки.
    "deals.work": {
        Role.MANAGER,
        Role.TEAM_LEAD,
        Role.SALES_HEAD,
        Role.DIRECTOR,
        Role.PLATFORM_OWNER,
    },
    # Все сделки отдела и передача сделки другому сотруднику.
    "deals.all": {Role.TEAM_LEAD, Role.SALES_HEAD, Role.DIRECTOR, Role.PLATFORM_OWNER},
    # «РОП утвердил условия»: переход к первому заказу.
    "deals.approve": {Role.SALES_HEAD, Role.DIRECTOR, Role.PLATFORM_OWNER},
    # Настройка воронок без программиста: сроки этапов и параметры ритма (S24).
    "deals.settings": {Role.SALES_HEAD, Role.DIRECTOR, Role.PLATFORM_OWNER},
    # Раздел «Кампании» (S40): маркетолог готовит и запускает, РОП утверждает от 100 контактов.
    "campaigns.work": {Role.MARKETER, Role.SALES_HEAD, Role.PLATFORM_OWNER},
    "campaigns.approve": {Role.SALES_HEAD, Role.PLATFORM_OWNER},
    # Сайт (W05, D-146): черновик и предпросмотр — весь раздел. На сайте цены и обещания
    # компании: публикует директор. Адрес сайта и тип цен — владелец платформы.
    "site.publish": {Role.DIRECTOR, Role.PLATFORM_OWNER},
    "site.settings": {Role.PLATFORM_OWNER},
    # База файлов: загрузка, правка, архив. Окно сообщений и агент файлы только читают.
    "library.edit": {Role.CATALOG_KEEPER, Role.TECHNOLOGIST, Role.PLATFORM_OWNER},
    # Замены товара задаёт закуп: ответственный за справочник и РОП (S35, D-141).
    "catalog.substitutes": {
        Role.CATALOG_KEEPER,
        Role.SALES_HEAD,
        Role.PURCHASER,
        Role.PLATFORM_OWNER,
    },
    # Закупочная цена 1С в разделе «Товары» (T93): слово владельца от 26.12.2026.
    "catalog.cost": {Role.DIRECTOR, Role.SALES_HEAD, Role.PURCHASER, Role.PLATFORM_OWNER},
    # Раздел «Прайс» (S34). Прайс клиенту шлёт отдел продаж: отправка идёт через диалог.
    "prices.send": {Role.MANAGER, Role.TEAM_LEAD, Role.SALES_HEAD, Role.PLATFORM_OWNER},
    # История отправок прайса: кому, кто, когда, какой прайс.
    "prices.history": {
        Role.MANAGER,
        Role.TEAM_LEAD,
        Role.SALES_HEAD,
        Role.DIRECTOR,
        Role.PLATFORM_OWNER,
    },
    # Индустрии, рубрики и общие шаблоны прайса ведут те, кто знает товар и рынок.
    "prices.edit": {
        Role.SALES_HEAD,
        Role.MARKETER,
        Role.TECHNOLOGIST,
        Role.CATALOG_KEEPER,
        Role.PLATFORM_OWNER,
    },
    # Скидка в прайсе — деньги: её задаёт РОП или директор (limits.md, пункт 6).
    "prices.discount": {Role.SALES_HEAD, Role.DIRECTOR},
    # Заказы (S09, D-072). Заказ собирает и ведёт отдел продаж. Менеджер видит свои заказы.
    "orders.work": {Role.MANAGER, Role.TEAM_LEAD, Role.SALES_HEAD, Role.PLATFORM_OWNER},
    # Все заказы: руководители, директор, бухгалтерия и закуп. Оба режима документов видны им.
    "orders.all": {
        Role.TEAM_LEAD,
        Role.SALES_HEAD,
        Role.DIRECTOR,
        Role.ACCOUNTANT,
        Role.PURCHASER,
        Role.PLATFORM_OWNER,
    },
    # Закуп по отметке «Товара нет» (S65, D-147): РОП и менеджеры по закупу. Бухгалтер
    # оприходует товар в 1С; CRM видит поступление сама.
    "orders.purchase": {Role.SALES_HEAD, Role.PURCHASER, Role.PLATFORM_OWNER},
    # Заказ вне условий клиента: цена вне прайса, отсрочка, лимит — решает РОП (limits.md, п. 6).
    "orders.approve": {Role.SALES_HEAD, Role.DIRECTOR, Role.PLATFORM_OWNER},
    # Условия клиента: тип цены, отсрочка, кредитный лимит, отметка о документах.
    "orders.terms": {Role.SALES_HEAD, Role.DIRECTOR, Role.PLATFORM_OWNER},
    # Накладная в 1С из заказа (S10, D-121, D-156): менеджер своего заказа, руководители отдела
    # продаж и бухгалтерия. 1С получает непроведённый документ; проводит бухгалтерия.
    "orders.onec_sale": {
        Role.MANAGER,
        Role.TEAM_LEAD,
        Role.SALES_HEAD,
        Role.ACCOUNTANT,
        Role.PLATFORM_OWNER,
    },
    # Режим накладной в 1С (A-022): черновик или CRM проводит. Выбирает бухгалтерия.
    "orders.onec_post": {Role.ACCOUNTANT, Role.PLATFORM_OWNER},
    # Документ 1С в заказе и отметка оплаты — бухгалтерия.
    "orders.documents": {Role.ACCOUNTANT, Role.PLATFORM_OWNER},
    "orders.pay": {Role.ACCOUNTANT, Role.PLATFORM_OWNER},
    # Проверка оплат (T32, D-168): отметку ставят касса, бухгалтерия, отдел продаж и
    # руководство. Менеджер — только своих клиентов; «all» видит и отмечает все строки.
    "payments.check": {
        Role.CASHIER,
        Role.ACCOUNTANT,
        Role.MANAGER,
        Role.TEAM_LEAD,
        Role.SALES_HEAD,
        Role.DIRECTOR,
        Role.PLATFORM_OWNER,
    },
    "payments.all": {
        Role.CASHIER,
        Role.ACCOUNTANT,
        Role.TEAM_LEAD,
        Role.SALES_HEAD,
        Role.DIRECTOR,
        Role.PLATFORM_OWNER,
    },
    # Лист сборки и отметка отгрузки — склад.
    "orders.ship": {Role.STOREKEEPER, Role.PLATFORM_OWNER},
    # «Отгружен» и «Товара нет» (S65, D-148): склад; пока склад не работает в CRM — отдел
    # продаж по своим заказам. Сервис сужает право по настройке orders.warehouse_active().
    "orders.ship_mark": {
        Role.STOREKEEPER,
        Role.MANAGER,
        Role.TEAM_LEAD,
        Role.SALES_HEAD,
        Role.PLATFORM_OWNER,
    },
    # Настройки заказов: «Склад работает в CRM» (S65, D-148).
    "orders.settings": {Role.SALES_HEAD, Role.DIRECTOR, Role.PLATFORM_OWNER},
    # Диалоги с клиентами читает и ведёт отдел продаж. Менеджер видит диалоги своего номера.
    "chat.work": {Role.MANAGER, Role.TEAM_LEAD, Role.SALES_HEAD, Role.PLATFORM_OWNER},
    # Образцы (S44): заявку создаёт менеджер из сделки, выдаёт склад, отзыв пишет менеджер
    # или технолог, заметку о тесте — технолог.
    "samples.request": {Role.MANAGER, Role.TEAM_LEAD, Role.SALES_HEAD, Role.PLATFORM_OWNER},
    "samples.all": {
        Role.TEAM_LEAD,
        Role.SALES_HEAD,
        Role.TECHNOLOGIST,
        Role.STOREKEEPER,
        Role.PLATFORM_OWNER,
    },
    "samples.issue": {Role.STOREKEEPER, Role.PLATFORM_OWNER},
    "samples.result": {
        Role.MANAGER,
        Role.TEAM_LEAD,
        Role.SALES_HEAD,
        Role.TECHNOLOGIST,
        Role.PLATFORM_OWNER,
    },
    "samples.tech": {Role.TECHNOLOGIST, Role.PLATFORM_OWNER},
    # Претензии (S45, воронка 5): менеджер принимает, технолог и склад проверяют партию,
    # РОП решает, бухгалтерия исполняет. Менеджер видит свои претензии, остальные — все.
    "claims.create": {Role.MANAGER, Role.TEAM_LEAD, Role.SALES_HEAD, Role.PLATFORM_OWNER},
    "claims.all": {
        Role.TEAM_LEAD,
        Role.SALES_HEAD,
        Role.DIRECTOR,
        Role.TECHNOLOGIST,
        Role.STOREKEEPER,
        Role.ACCOUNTANT,
        Role.PLATFORM_OWNER,
    },
    "claims.check": {Role.TECHNOLOGIST, Role.STOREKEEPER, Role.PLATFORM_OWNER},
    "claims.decide": {Role.SALES_HEAD, Role.DIRECTOR, Role.PLATFORM_OWNER},
    "claims.execute": {Role.ACCOUNTANT, Role.PLATFORM_OWNER},
    # Диалоги всех номеров.
    "chat.all": {Role.TEAM_LEAD, Role.SALES_HEAD, Role.PLATFORM_OWNER},
    # Номера: подключение по QR-коду и сотрудник номера. QR-код сканирует РОП.
    "chat.numbers": {Role.SALES_HEAD, Role.PLATFORM_OWNER},
    # Режим номера: «зеркало» или отправка. Отправку включает владелец платформы.
    "chat.mode": {Role.PLATFORM_OWNER},
    # Лимит рассылки на новые номера выше 20 в день (до 30) ставит владелец платформы.
    "chat.limit": {Role.PLATFORM_OWNER},
    # Паузу номера по сигналу риска снимает владелец платформы.
    "chat.resume": {Role.PLATFORM_OWNER},
    # Ключи и токены внешних служб вводит и меняет владелец платформы.
    "console.secrets": {Role.PLATFORM_OWNER},
    # Настройку агента общения меняет владелец платформы.
    "console.agent": {Role.PLATFORM_OWNER},
    # Агентов настраивает владелец платформы: запуск работает без утверждения (решение D-060).
    "agent.launch": {Role.PLATFORM_OWNER},
    # Разбор ответов агента после запуска ведёт РОП: совпадает, отличается, критичная ошибка.
    "agent.review": {Role.SALES_HEAD, Role.PLATFORM_OWNER},
    # Скиллы агента (S73, D-137): свой скилл, новая версия текста и проба на 20 диалогах.
    # Тексты продаж ведёт РОП. Рабочей версию делает владелец платформы (agent.launch).
    "agent.skills": {Role.SALES_HEAD, Role.PLATFORM_OWNER},
    # Уроки агента и изучение переписки: правка, включение, выключение (решение D-063).
    "agent.lessons": {Role.PLATFORM_OWNER},
    # Пауза запуска и кнопка «Стоп»: РОП, директор, владелец платформы.
    "agent.stop": {Role.SALES_HEAD, Role.DIRECTOR, Role.PLATFORM_OWNER},
    # Остановку агента снимает владелец платформы.
    "agent.resume": {Role.PLATFORM_OWNER},
    # Способ расшифровки голосовых: своя служба или ElevenLabs. Решает, куда идёт звук клиента.
    "console.voice": {Role.PLATFORM_OWNER},
    # На вопрос о похожих клиентах отвечает отдел продаж.
    "clients.pairs": {
        Role.MANAGER,
        Role.TEAM_LEAD,
        Role.SALES_HEAD,
        Role.DIRECTOR,
        Role.PLATFORM_OWNER,
    },
    # Пару с 2 разными менеджерами и новый поиск решает руководитель.
    "clients.merge": {Role.SALES_HEAD, Role.DIRECTOR, Role.PLATFORM_OWNER},
    # Менеджер у чужого клиента (T63, D-373). Своего клиента менеджер передаёт сам.
    "clients.manager": {Role.SALES_HEAD, Role.DIRECTOR, Role.PLATFORM_OWNER},
    # Поиск компаний (S78, D-139): критерии, файл 2ГИС и «Не подходит» — РОП.
    "prospects.manage": {Role.SALES_HEAD, Role.DIRECTOR, Role.PLATFORM_OWNER},
    # Первое касание найденной компании пишет отдел продаж в лимит своего номера.
    "prospects.touch": {Role.MANAGER, Role.TEAM_LEAD, Role.SALES_HEAD, Role.PLATFORM_OWNER},
    # Выгрузка списков в Excel — право высокого риска (вкладка «Роли и экраны»). Менеджер
    # и руководитель группы списки не выгружают (S50, D-093).
    "reports.export": {Role.SALES_HEAD, Role.DIRECTOR, Role.ACCOUNTANT, Role.PLATFORM_OWNER},
    # План месяца ставит РОП, утверждает директор; правила бонуса — директор (S53, D-096).
    # Цели всех продавцов видит руководитель; менеджер видит свой план в «Мои показатели».
    "plans.view": {Role.TEAM_LEAD, Role.SALES_HEAD, Role.DIRECTOR, Role.PLATFORM_OWNER},
    "plans.edit": {Role.SALES_HEAD, Role.PLATFORM_OWNER},
    "plans.approve": {Role.DIRECTOR, Role.PLATFORM_OWNER},
    "plans.rules": {Role.DIRECTOR, Role.PLATFORM_OWNER},
    # Сетки бонусов (S59, D-105): черновик и проверку на истории ведёт РОП; ввод в работу —
    # директор (право plans.rules): деньги подтверждает человек с правом на них.
    "plans.bonus": {Role.SALES_HEAD, Role.DIRECTOR, Role.PLATFORM_OWNER},
    # Утренняя сводка в Telegram и WhatsApp выключена (D-098, D-100). Получателей, их наборы
    # чисел и переключатели ведёт только владелец платформы.
    "console.summary": {Role.PLATFORM_OWNER},
    # Ключ коннектора 1С выдаёт и отключает владелец платформы (S63).
    "console.onec": {Role.PLATFORM_OWNER},
}


def actions_for(role: str) -> list[str]:
    return sorted(action for action, roles in ACTIONS.items() if role in roles)


# Настройка прав ролей (T37, D-172). Выше — умолчания; таблица RoleGrant включает и выключает
# разделы и действия роли поверх них.
# Опасные права меняет только владелец платформы: ключи служб, консоль, доступы, выгрузка
# в Excel, режим номера WhatsApp, запуск и уроки агента, адрес сайта, закупочная цена.
LOCKED_SECTIONS = frozenset({"console", "access"})
LOCKED_ACTIONS = frozenset(
    {action for action in ACTIONS if action.startswith("console.")}
    | {
        "chat.mode",
        "chat.limit",
        "chat.resume",
        "agent.launch",
        "agent.lessons",
        "agent.resume",
        "catalog.cost",
        "reports.export",
        "site.settings",
    }  # fmt: skip
)
# Отдел продаж: ведёт сделки, и его экран дня — со списками сделок и задач. Директор сделки
# видит, но не ведёт: у него день — числа компании.
SALES = frozenset({Role.MANAGER, Role.TEAM_LEAD, Role.SALES_HEAD, Role.PLATFORM_OWNER})
# Руководители (D-172): настраивают права менеджеров продаж и закупа, но не больше своих прав.
LEADS = frozenset({Role.DIRECTOR, Role.SALES_HEAD})
LED_ROLES = (Role.MANAGER, Role.TEAM_LEAD, Role.PURCHASER)


def editable_roles(role: str) -> list[str]:
    """Роли, права которых меняет человек этой роли. Свою роль и роль владельца — никто."""
    if role == Role.PLATFORM_OWNER:
        return [code for code in Role.values if code not in (Role.PLATFORM_OWNER, Role.AGENT)]
    if role in LEADS:
        return list(LED_ROLES)
    return []


# Раздел действия (S97): право работает, только пока у человека есть его раздел. Ключ — начало
# кода действия. Отдельная строка — действие, у которого раздел другой или их 2.
_AREA = {
    "catalog": "products", "deals": "clients", "library": "documents", "plans": "reports",
    "prospects": "clients",
}  # fmt: skip
_ACTION_SECTIONS = {
    "orders.ship": {"orders", "stock"},
    "samples.all": {"samples", "stock"},  # склад видит запросы образцов на своём экране
    "samples.issue": {"stock"},
}


def sections_for(action: str) -> set[str]:
    """Разделы, где работает действие. Хватает 1 из них."""
    area = action.split(".")[0]
    return _ACTION_SECTIONS.get(action) or {_AREA.get(area, area)}
