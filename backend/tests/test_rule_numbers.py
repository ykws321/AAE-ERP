"""Числа правил в текстах экрана (T62, круг 128, D-355). Экран писал «до 50 мегапикселей», сервер
пускал 40; отчёт «Закуп» обещал срок 3 дня для Омска, расчёт брал 9 для всех. Правило сменят в
коде — тест назовёт текст, который остался прежним."""

import re
from datetime import time, timedelta
from pathlib import Path

import pytest
from django.conf import settings

from apps.accounts import viewing
from apps.agent import service as agent
from apps.agent import skillset
from apps.alerts import service as alerts
from apps.campaigns import service as campaigns
from apps.catalog import service as catalog
from apps.channels import instagram, mail, openers
from apps.channels import service as channels
from apps.claims import service as claims
from apps.clients import importer
from apps.clients import service as clients
from apps.deals import funnels
from apps.deals import service as deals
from apps.library import service as library
from apps.orders import service as orders
from apps.plans import service as plans
from apps.pricelists import service as prices
from apps.prospects import source as prospects
from apps.reports import forecast, metrics
from apps.reports import service as reports
from apps.samples import service as samples
from apps.summary import service as summary
from apps.website import service as website

MB = 1024 * 1024
STRINGS = Path(__file__).resolve().parents[2] / "web" / "src" / "strings.ts"
BACKUPS = (STRINGS.parents[2] / "ops" / "backups.sh").read_text(encoding="utf-8")


def _backup(name: str) -> int:
    return int(re.search(rf"\{{BACKUP_{name}:-(\d+)\}}", BACKUPS).group(1))


# Правило сервера и кусок текста экрана, который его называет. {} — число.
RULES = {
    "новые копии базы": (_backup("LAST"), "Хранятся {} новых копий"),
    "дни копий базы": (_backup("KEEP"), "по 1 копии за каждый из {} дней."),
    "блокировка экрана": (settings.IDLE_LOCK_MINUTES // 60, "{} часа без действий. Введите"),
    "пауза входа": (settings.LOGIN_FAILURE_WINDOW_MINUTES, "Повторите вход через {} минут."),
    "«Смотреть как»": (viewing.MINUTES // 60, "экран сотрудника на {} час."),
    "проба скилла": (skillset.PROBE_DIALOGS, "Проба на {} диалогах"),
    "решение РОП": (campaigns.APPROVAL_FROM, "Рассылку больше чем на {} контактов"),
    "решение РОП, окно": (campaigns.APPROVAL_FROM, "Больше {} получателей: после запуска"),
    "вариант Б": (campaigns.CONTROL_FROM, "Только для сегмента от {} контактов."),
    "контрольная группа": (campaigns.CONTROL_SHARE, "{} % сегмента от 200 контактов"),
    "итог кампании": (campaigns.RESULT_DAYS, "заказы клиентов за {} дней после сообщения"),
    "сегмент товара": (campaigns.PRODUCT_DAYS, "Покупатели товара за {} дней"),
    "прайс поставщика": (catalog.MAX_PRICE_BYTES // MB, "Файл больше {} МБ. Разделите"),
    "загрузка клиентов": (clients.MAX_FILE_BYTES // MB, "Файл больше {} МБ. Разделите"),
    "загрузка компаний": (prospects.MAX_FILE // MB, "Файл больше {} МБ. Разделите"),
    "строк клиентов": (importer.MAX_ROWS, "В файле больше {} строк."),
    "строк прайса": (catalog.MAX_PRICE_ROWS, "В файле больше {} строк."),
    "строк компаний": (prospects.MAX_ROWS, "В файле больше {} строк."),
    "файл в чат": (channels.MAX_UPLOAD // MB, 'file_too_big: "Файл больше {} МБ."'),
    "голосовое": (channels.MAX_VOICE // MB, "Запись больше {} МБ."),
    "правка сообщения": (channels.EDIT_WINDOW // timedelta(minutes=1), "Изменить текст можно {} "),
    "удаление у всех": (channels.DELETE_WINDOW.days, "Удалить у всех можно {} дня"),
    "пересылка": (channels.MAX_FORWARD_MESSAGES, "Выберите до {} сообщений и до"),
    "пересылка, диалоги": (channels.MAX_FORWARD_DIALOGS, "Не больше {} диалогов."),
    "номера с перепиской": (openers.KNOWN_TOP, "с перепиской: от 1 до {} в день"),
    "пауза рассылки": (openers.PAUSE_MINUTES[1], "Пауза рассылки: от 1 до {} минут"),
    "часы рассылки": (openers.MAX_HOURS // timedelta(hours=1), "не больше {} часов в день"),
    "Instagram": (instagram.MAX_TEXT, "текст не длиннее {} знаков"),
    "вложение письма": (mail.MAX_ATTACHMENT // MB, "Вложение не сохранено: файл больше {} МБ"),
    "фото претензии": (claims.MAX_PHOTOS, "К претензии можно приложить до {} фото."),
    "товаров в заявке": (samples.MAX_LINES, "В заявке можно до {} товаров."),
    "отзыв об образцах": (funnels.SAMPLE_FEEDBACK_DAYS, "Через {} дней после выдачи менеджер"),
    "строк заказа": (orders.MAX_LINES, "В заказе можно до {} строк."),
    "первая отгрузка": (orders.AFTER_SHIPMENT["first_shipped"].days, "Через {} дня после первой"),
    "третья отгрузка": (orders.AFTER_SHIPMENT["third_shipped"].days, "Через {} дня после третьей"),
    "просрочка": (orders.OVERDUE_DAYS, "1–{} дня после срока оплаты."),
    "резерв": (orders.RESERVE_DAYS, "Снятие резерва заказов через {} дня"),
    "сверка": (orders.RECONCILE_DAYS, "Сверяются заказы «с документами» за {} дней."),
    "типов цен": (prices.MAX_PRICE_TYPES, "В прайсе можно показать до {} типов цен."),
    "техкарта": (prices.MAX_CARD_LINES, "В техкарте не больше {} товаров."),
    "рецепт": (prices.MAX_BATCH, "изделий в рецепте от 1 до {},"),
    "ступени бонуса": (plans.MAX_STEPS, "ступеней от 1 до {},"),
    "сетка бонусов": (plans.MAX_NAME, "Напишите название сетки: до {} знаков."),
    "срок задачи": (deals.TASK_DAYS // 365, "от сегодня до {} лет вперёд"),
    "отказы": (deals.CLOSED_DAYS, "Отказов за {} дней нет."),
    "товаров у файла": (library.MAX_PRODUCTS, "К файлу можно привязать до {} товаров."),
    "замена документа": (library.DUE_DAYS, "вышел или выйдет за {} дней."),
    "срок поставки": (forecast.LEAD_DAYS, "спрос на срок поставки {} дней"),
    "срок для всех": (forecast.LEAD_DAYS, "Срок {} дней — для всех поставщиков"),
    "запас": (forecast.COVER_DAYS // 7, "и {} недели запаса"),
    "XYZ": (metrics.XYZ_MONTHS, "ровность покупок за {} месяцев"),
    "быстрый ответ": (metrics.FAST_MINUTES, "с ответом за {} минут"),
    "без отгрузок": (reports.STILL_DAYS, "Без отгрузок {} дней"),
    "ждём заказ": (reports.EXPECT_DAYS, "Ждём заказов за {} дней"),
    "фото сайта, МБ": (website.MAX_PHOTO // MB, "Нужно до {} МБ и до"),
    "фото сайта, точки": (website.MAX_PIXELS // 10**6, "и до {} мегапикселей"),
    "заявки сайта": (website.LEADS_SHOWN, "Здесь последние {}, раньше"),
}


# Часы правил: «с 9:00 до 20:00».
HOURS = {
    "рассылка": ((campaigns.EARLIEST, campaigns.LATEST), "Не чаще 1 раза в 7 дней, с {} до {},"),
    "черновик по новинке": ((campaigns.EVENT_FROM,), "Новый товар пришёл из 1С: с {} CRM"),
    "уведомления": ([time(hour) for hour in alerts.HOURS], "без имени и текста. С {} до {}."),
    "утренняя сводка": ((summary.MORNING,), "Сводка за вчера приходит в {}. Каждый"),
    "сводка ждёт 1С": ((summary.ONEC_WAIT,), "сводка ждёт его до {}, а потом"),
    "сводка вечером": ((summary.EVENING,), "После {} сводка не уходит."),
}


def plain(text: str) -> str:
    return text.replace("\\u00a0", " ").replace("\u00a0", " ")


@pytest.fixture(scope="module")
def screen() -> str:
    return plain(STRINGS.read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", RULES)
def test_screen_names_the_number_the_server_keeps(name, screen):
    value, text = RULES[name]
    assert all(part in screen for part in text.split("{}")), f"текст «{name}» переписан"
    assert text.format(f"{value:,}".replace(",", " ")) in screen, f"{name}: на сервере {value}"


@pytest.mark.parametrize("name", HOURS)
def test_screen_names_the_hours_the_server_keeps(name, screen):
    hours, text = HOURS[name]
    assert text.format(*(f"{at.hour}:{at.minute:02}" for at in hours)) in screen


def test_password_length_is_the_same():
    rule = next(row for row in settings.AUTH_PASSWORD_VALIDATORS if "MinimumLength" in row["NAME"])
    found = re.findall(r"[Нн]е меньше (\d+) знаков", plain(STRINGS.read_text(encoding="utf-8")))
    assert found and set(found) == {str(rule["OPTIONS"]["min_length"])}


def test_voice_limits_agree_on_the_screen_the_server_and_the_transcriber(screen):
    root = STRINGS.parents[2]

    def number(path, pattern):
        return int(re.search(pattern, (root / path).read_text(encoding="utf-8")).group(1))

    seconds = number("web/src/voice.ts", r"MAX_SECONDS = (\d+)")
    heard = number("transcriber/server.py", r"MAX_SECONDS = (\d+)")
    assert seconds <= heard  # экран не даёт записать то, что служба не возьмёт
    assert f"сообщения до {heard // 60} минут" in screen
    # Safari пишет до 128 кбит/с: вся запись помещается в предел файла.
    assert seconds * 128_000 / 8 < channels.MAX_VOICE
    # Речь — до 15 знаков в секунду: вся правка голосом помещается в поле.
    assert seconds * 15 <= agent.INSTRUCTION_MAX
    assert number("web/src/sections/DraftPanel.tsx", r"limit=\{(\d+)\}") == agent.INSTRUCTION_MAX
