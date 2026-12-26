"""Инструкция по обслуживанию называет то, что стоит на экране (T62, круг 139).

Человек ищет кнопку по слову из `docs/runbook.md`. Кнопку переименовали, а инструкция звала её
по-старому: так разошлись 12 мест. Каждое название в «ёлочках» — текст экрана, сервера или
скрипта. Чужие слова (1С, телефон, Cloudflare, пример) стоят в списках ниже.
"""

import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANUAL = (ROOT / "docs/runbook.md").read_text(encoding="utf-8")
CODE = (".py", ".ps1", ".psm1", ".sh", ".js", ".html", ".mjs", ".yml")
PLACES = ["ops", "connector-1c", "backend/apps", "backend/config", "site/public", "site/worker"]

ONEC = """Реализацию товаров и услуг | Ответственные лица организаций |
Ответственные лица | Отпустил |
Публиковать стандартный интерфейс OData | Настройка стандартного интерфейса OData |
Платёжное поручение входящее | Приходный кассовый ордер | Оплата от покупателя платёжной картой |
Платёжные поручения входящие | Оплаты платёжными картами | Возврат товаров от покупателя |
Приходная | Оптовая | Розничная | Дилерская"""
PHONE = """Добавить на главный экран | Не удаётся установить безопасное соединение |
Подключение не защищено | Профиль загружен | Основные | Об этом устройстве |
Доверие сертификатам | Caddy Local Authority | Безопасность | Шифрование и учётные данные |
Установить сертификат | Сертификат ЦС | Не беспокоить"""
SERVICES = """DNS & Zones | Policies | Token Summary | No expiration |
Сообщения и ответы на истории |
Управление сообщениями | Подключённые инструменты | Разрешить доступ к сообщениям |
Системные пользователи"""
EXAMPLES = """березка пекарня | Берёзка |
(3) Заказы — CRM | короче, спроси объём |
товар — цена за единицу | Сертификат кокосовая стружка.pdf | взрывом |
агент предложил → менеджер отправил | Стакан (50 шт) | Мак мешок 25 кг |
Сухое молоко 1 кг (мешок 25 кг) | 1,5 % от своих отгрузок |
Профит компании от 25 млн — всем 0,2 % | Свой процент от профита по стажу |
25/25/10 по новому клиенту | 1350 / 1450 | 70 г | молочная заменяет белую | Демо: номер |
кондитерский цех | товар есть только во второй базе | клиент ответил или нет | ›"""
# Название в другом падеже или собранное кодом: справа то, что есть в коде.
CASES = {
    "Остатки не прочитаны": "{what} не прочитаны",
    "Долги не прочитаны": "{what} не прочитаны",
    "CRM заказ №… [crm-task-…]": "[crm-task-",
    "Прогонах": "Прогоны",
    "Файлах заказа": "Файлы заказа",
    "Файлами заказа": "Файлы заказа",
    "Покупателях 1С без карточки": "Покупатели 1С без карточки",
    "Отделе продаж": "Отдел продаж",
    "потерянными": "Клиент потерян через, дней",
    "Белых пятнах": "Белые пятна",
}


# С чего начинается путь «A» → «B», если это не раздел меню.
STARTS = """+ | Реализация | Связанные устройства | Переделать | Номера | Отключить номер | Версии |
Текст скилла | Задача пробы | Консоль | Настройки | Без менеджера | Правка карточки | Ещё |
Отчётах | Изменить | Мой профиль"""


def plain(text: str) -> str:
    text = text.replace("\\u00a0", " ").replace("\u00a0", " ").replace("„", "«").replace("“", "»")
    return re.sub(r"\s+", " ", text).strip().lower().replace("ё", "е")


def listed(names: str) -> set[str]:
    return {plain(name) for name in names.split("|")}


def sources() -> list[str]:
    done = subprocess.run(["git", "ls-files", "--", *PLACES, ".github"], cwd=ROOT, check=True,
                          capture_output=True, text=True, encoding="utf-8")  # fmt: skip
    # Тест сам пишет чужие и неверные названия: он не источник.
    names = [name for name in done.stdout.splitlines() if "tests/" not in name]
    files = [ROOT / name for name in names if name.endswith(CODE)]
    return [(ROOT / "web/src/strings.ts").read_text(encoding="utf-8")] + [
        path.read_text(encoding="utf-8") for path in files if path.exists()
    ]


def pieces(name: str) -> list[str]:
    """Название с местом для числа и имени: «Утверждено: …» — кусок «утверждено»."""
    cut = r"\b[nxym]\b|(?: с)? …|…|\.\.\.|\d+[\d.,: ]*|(?:дд\.)?мм\.гггг|<[^>]+>| · |[→]"
    parts = (part.strip(" .,:;·-—()%№") for part in re.split(cut, plain(name)))
    return [part for part in parts if len(part) > 2]


def lost(manual: str, texts: list[str]) -> list[str]:
    """Названия, которых нет ни на экране, ни в списках. Кусок ищется рядом: в 3 строках кода."""
    lines = [plain(line) for text in texts for line in text.split("\n")]
    near = [" ".join(lines[at : at + 3]) for at in range(len(lines))]
    whole = " ".join(lines)
    known = set().union(*map(listed, (ONEC, PHONE, SERVICES, EXAMPLES)))
    heads = {plain(head) for head in re.findall(r"^#+ (.+)$", manual, re.M)}
    out = []
    for name in dict.fromkeys(re.findall(r"«([^«»]+)»", manual)):
        shown = plain(CASES.get(name, name)).rstrip(".:…,")
        if shown in whole or plain(name) in known or plain(name) in heads:
            continue
        parts = pieces(name)
        if len(parts) and parts != [shown] and any(all(p in row for p in parts) for row in near):
            continue
        out.append(name)
    return out


class ManualTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.texts = sources()

    def test_every_name_is_on_the_screen(self):
        self.assertGreater(len(re.findall(r"«([^«»]+)»", MANUAL)), 1400)
        self.assertEqual(lost(MANUAL, self.texts), [])

    def test_a_wrong_name_is_found(self):
        wrong = "Нажмите «Приложить файлы». «Прикрепить файлы». «Загрузка истории чатов: N%»."
        self.assertEqual(lost(wrong, self.texts), ["Приложить файлы", "Загрузка истории чатов: N%"])

    def test_a_section_is_called_as_in_the_menu(self):
        menu = re.search(r"\n  menu: \{(.*?)\n  \}", self.texts[0], re.S)[1]
        names = set(re.findall(r': "([^"]+)"', menu.replace("\\u00a0", " ")))
        self.assertGreater(len(names), 15)
        first = set(re.findall(r"(?<!→ )«([^«»]+)» → «", MANUAL))
        self.assertGreater(len(first & names), 10)
        self.assertEqual(
            {name for name in first - names if plain(name) not in listed(STARTS)}, set()
        )

    def test_every_part_exists(self):
        parts = {int(n) for n in re.findall(r"^## Часть (\d+)\.", MANUAL, re.M)}
        self.assertEqual(parts, set(range(1, len(parts) + 1)))
        named = {int(n) for n in re.findall(r"[Чч]аст\w* (\d+)", MANUAL)}
        self.assertEqual(named - parts, set())


if __name__ == "__main__":
    unittest.main()
