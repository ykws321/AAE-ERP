"""Печатная форма документа 1С в PDF через COM-соединение (S90, A-043).

Нужны 1С на этом ПК и пакет pywin32. Без них печати нет: коннектор пишет документы, а CRM
просит печать ещё сутки (PRINT_HOURS в CRM). Форма по умолчанию — З-2 «Накладная на отпуск
запасов на сторону»: команда печати «НакладнаяЗ2» конфигурации «Бухгалтерия для Казахстана 3.0»
(проба 04.12). Печать идёт через менеджер документа и подсистему печати 1С, код в 1С не ставится.

Строка соединения — ONEC_COM без пароля, например File="C:\\1C\\Base"; или
Srvr="server";Ref="base";. Имя — ONEC_USER, пароль — ONEC_PASSWORD.
"""

import os
import re
import tempfile
from pathlib import Path

FORMS = "НакладнаяЗ2"
GUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


class Unavailable(Exception):
    """Печать на этом ПК невозможна: нет pywin32, 1С или строки соединения."""


def quoted(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def connection(base: str, user: str, password: str) -> str:
    """Строка COM-соединения: база из ONEC_COM, имя и пароль в кавычках."""
    text = base.strip().rstrip(";")
    if not text:
        raise Unavailable("ONEC_COM не задан")
    text += f";Usr={quoted(user)}"
    if password:
        text += f";Pwd={quoted(password)}"
    return text + ";"


class Printer:
    """COM-соединение с 1С и печать документа реализации в PDF."""

    def __init__(self, conn):
        self.conn = conn

    @classmethod
    def connect(cls, base: str, user: str, password: str) -> "Printer":
        try:
            import win32com.client  # только на ПК с 1С
        except ImportError as problem:
            raise Unavailable("нет пакета pywin32") from problem
        try:
            com = win32com.client.Dispatch("V83.COMConnector")
            return cls(com.Connect(connection(base, user, password)))
        except Unavailable:
            raise
        except Exception as problem:  # COM отдаёт свои исключения; текст без строки соединения
            raise Unavailable(f"1С не открыла COM-соединение: {type(problem).__name__}") from None

    def closed_until(self):
        """Дата запрета изменения 1С (S91, A-034) или None, если запрета нет.

        Берётся самая поздняя дата запрета из всех строк: строгий выбор, без разбора разделов
        и пользователей. OData регистр не отдаёт, а 1С отвечает на запись в закрытый период
        только «Ошибка … ПередЗаписью» (проба 04.12)."""
        conn = self.conn
        if not conn.Константы.ИспользоватьДатыЗапретаИзменения.Получить():
            return None
        query = conn.NewObject("Запрос")
        query.Текст = ("ВЫБРАТЬ МАКСИМУМ(ДатаЗапрета) КАК Дата "
                       "ИЗ РегистрСведений.ДатыЗапретаИзменения")  # fmt: skip
        table = query.Выполнить().Выгрузить()
        value = table.Получить(0).Дата if table.Количество() else None
        return value.date() if hasattr(value, "date") and value.year > 1980 else None

    def pdf(self, ref: str, forms: str = FORMS) -> bytes:
        """PDF первой непустой формы документа. Пустой печати — исключение ValueError."""
        if not GUID.match(str(ref)):
            raise ValueError("ссылка документа не похожа на GUID")
        conn = self.conn
        manager = conn.Документы.РеализацияТоваровУслуг
        document = manager.ПолучитьСсылку(conn.NewObject("УникальныйИдентификатор", ref))
        if document.Пустая():
            raise ValueError("документа нет в 1С")
        objects = conn.NewObject("Массив")
        objects.Добавить(document)
        collection = conn.УправлениеПечатью.ПодготовитьКоллекциюПечатныхФорм(forms)
        output = conn.УправлениеПечатью.ПодготовитьСтруктуруПараметровВывода()
        manager.Печать(objects, conn.NewObject("Структура"), collection,
                       conn.NewObject("СписокЗначений"), output)  # fmt: skip
        for index in range(collection.Количество()):
            sheet = collection.Получить(index).ТабличныйДокумент
            if sheet is not None and sheet.ВысотаТаблицы:
                return self._save(sheet)
        raise ValueError(f"1С не дала форму {forms}")

    def _save(self, sheet) -> bytes:
        handle, name = tempfile.mkstemp(prefix=f"aae-{os.getpid()}-", suffix=".pdf")
        os.close(handle)
        path = Path(name)
        # Форма шире листа (З-2 — альбомная): без подгонки 1С режет её на 2 страницы (проба 04.12).
        sheet.АвтоМасштаб = True
        try:
            sheet.Записать(str(path), self.conn.ТипФайлаТабличногоДокумента.PDF)
            return path.read_bytes()
        finally:
            path.unlink(missing_ok=True)
