"""Печатная форма документа 1С в PDF через COM-соединение (S90, A-043).

Нужны 1С на этом ПК и пакет pywin32. Без них печати нет: коннектор пишет документы, а CRM
просит печать ещё сутки (PRINT_HOURS в CRM). Форма по умолчанию — З-2 «Накладная на отпуск
запасов на сторону»: команда печати «НакладнаяЗ2» конфигурации «Бухгалтерия для Казахстана 3.0»
(проба 04.12). Печать идёт через менеджер документа и подсистему печати 1С, код в 1С не ставится.

Строка соединения — ONEC_COM без пароля, например File="C:\\1C\\Base"; или
Srvr="server";Ref="base";. Имя — ONEC_USER, пароль — ONEC_PASSWORD.
"""

import datetime
import os
import re
import tempfile
from pathlib import Path

FORMS = "НакладнаяЗ2"
GUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


class Unavailable(Exception):
    """Печать на этом ПК невозможна: нет pywin32, 1С или строки соединения."""


class ActRefused(Exception):
    """1С не может сформировать акт сверки: код для CRM и текст для журнала."""

    def __init__(self, code: str, text: str):
        super().__init__(text)
        self.code, self.text = code, text


# Акт сверки (A-031): счета расчётов с покупателями плана счетов «Типовой» БУ для Казахстана 3.0.
# 1210 — дебиторская задолженность покупателей, 3510 — авансы полученные (проба 04.12).
ACT_ACCOUNTS = ("1210", "3510")
ACT_FORM = "АктСверки"


def like_pattern(text: str) -> str:
    """Шаблон ПОДОБНО 1С «содержит text»: служебные символы % _ [ ] ^ ~ экранированы знаком ~."""
    return "%" + re.sub(r"([%_\[\]^~])", r"~\1", text) + "%"


def onec_moment(day: datetime.date, *, end: bool = False) -> datetime.datetime:
    """Дата для 1С через COM. Время без пояса pywin32 сдвигает на пояс ПК (проба 04.12:
    01.01 стало 31.12): значение передаётся с поясом UTC, 1С берёт его как есть."""
    clock = datetime.time(23, 59, 59) if end else datetime.time(0, 0)
    return datetime.datetime.combine(day, clock, tzinfo=datetime.UTC)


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

    def act(self, client: str, start: datetime.date, end: datetime.date, marker: str,
            *, today: datetime.date) -> tuple[str, bytes]:  # fmt: skip
        """Акт сверки взаиморасчетов клиента за период: номер документа 1С и PDF формы.

        Документ заполняется по проводкам счетов ACT_ACCOUNTS (субконто 1 — контрагент),
        записывается без проведения и печатается формой 1С. marker в комментарии — повтор задания
        печатает уже записанный акт, второго документа нет."""
        if not GUID.match(str(client)):
            raise ValueError("ссылка клиента не похожа на GUID")
        conn = self.conn
        counterparty = conn.Справочники.Контрагенты.ПолучитьСсылку(
            conn.NewObject("УникальныйИдентификатор", client)
        )
        if counterparty.Пустая():
            raise ActRefused("client_not_in_onec", "клиента нет в 1С")
        document = self._act_by_marker(marker, counterparty) or self._new_act(
            counterparty, start, end, marker, today)  # fmt: skip
        return str(document.Номер), self._print_act(document.Ссылка)

    def _query(self, text: str, **params):
        query = self.conn.NewObject("Запрос")
        query.Текст = text
        for name, value in params.items():
            query.УстановитьПараметр(name, value)
        return query.Выполнить().Выгрузить()

    def _act_by_marker(self, marker: str, counterparty):
        """Акт этого задания, уже записанный в 1С. В ПОДОБНО скобки [ ] — набор символов:
        метка «[crm-act-1]» без экранирования находит чужой акт (проба 04.12)."""
        rows = self._query("ВЫБРАТЬ ПЕРВЫЕ 1 А.Ссылка КАК Ссылка "
                           "ИЗ Документ.АктСверкиВзаиморасчетов КАК А "
                           "ГДЕ НЕ А.ПометкаУдаления И А.Контрагент = &Контрагент "
                           "И А.Комментарий ПОДОБНО &Метка СПЕЦСИМВОЛ \"~\"",
                           Метка=like_pattern(marker), Контрагент=counterparty)  # fmt: skip
        return rows.Получить(0).Ссылка.ПолучитьОбъект() if rows.Количество() else None

    def _new_act(self, counterparty, start, end, marker, today):
        conn = self.conn
        organizations = self._query(
            "ВЫБРАТЬ ПЕРВЫЕ 1 О.Ссылка КАК Ссылка "
            "ИЗ Справочник.Организации КАК О ГДЕ НЕ О.ПометкаУдаления"
        )
        if not organizations.Количество():
            raise ActRefused("no_organization", "в 1С нет организации")
        organization = organizations.Получить(0).Ссылка
        accounts = self._query("ВЫБРАТЬ С.Ссылка КАК Счет ИЗ ПланСчетов.Типовой КАК С "
                               "ГДЕ С.Код В (&Коды)", Коды=self._array(ACT_ACCOUNTS))  # fmt: skip
        refs = self._array(accounts.Получить(i).Счет for i in range(accounts.Количество()))
        since, until = onec_moment(start), onec_moment(end, end=True)
        balance = self._query(
            "ВЫБРАТЬ ЕСТЬNULL(СУММА(О.СуммаОстатокДт), 0) "
            "- ЕСТЬNULL(СУММА(О.СуммаОстатокКт), 0) КАК С "
            "ИЗ РегистрБухгалтерии.Типовой.Остатки(&Н, Счет В (&Счета), , "
            "Субконто1 = &Контрагент И Организация = &Организация) КАК О",
            Н=since, Счета=refs, Контрагент=counterparty, Организация=organization)  # fmt: skip
        moves = self._query(
            "ВЫБРАТЬ О.Период КАК Дата, О.Регистратор КАК Документ, О.Субконто2 КАК Договор, "
            "СУММА(О.СуммаОборотДт) КАК Дебет, СУММА(О.СуммаОборотКт) КАК Кредит "
            "ИЗ РегистрБухгалтерии.Типовой.Обороты(&Н, &К, Регистратор, Счет В (&Счета), , "
            "Субконто1 = &Контрагент И Организация = &Организация) КАК О "
            "СГРУППИРОВАТЬ ПО О.Период, О.Регистратор, О.Субконто2 УПОРЯДОЧИТЬ ПО Дата",
            Н=since, К=until, Счета=refs, Контрагент=counterparty,
            Организация=organization)  # fmt: skip
        document = conn.Документы.АктСверкиВзаиморасчетов.СоздатьДокумент()
        # Дата акта — сегодня: период может лежать в закрытом месяце, документ — нет.
        document.Дата = onec_moment(today, end=True)
        document.Организация, document.Контрагент = organization, counterparty
        document.ДатаНачала, document.ДатаОкончания = since, until
        document.ОстатокНаНачало = balance.Получить(0).С if balance.Количество() else 0
        document.Комментарий = f"Создан CRM {marker}"
        for index in range(accounts.Количество()):
            line = document.СписокСчетов.Добавить()
            line.Счет, line.УчаствуетВРасчетах = accounts.Получить(index).Счет, True
        for index in range(moves.Количество()):
            move, line = moves.Получить(index), document.ПоДаннымОрганизации.Добавить()
            line.Дата, line.Документ, line.Договор = move.Дата, move.Документ, move.Договор
            line.Дебет, line.Кредит = move.Дебет, move.Кредит
        try:
            document.Записать()
        except Exception as problem:  # COM: текст ошибки 1С без строки соединения
            raise ActRefused("onec_refused", f"1С не записала акт: {problem}"[:500]) from None
        return document

    def _array(self, values):
        array = self.conn.NewObject("Массив")
        for value in values:
            array.Добавить(value)
        return array

    def _print_act(self, ref) -> bytes:
        conn = self.conn
        collection = conn.УправлениеПечатью.ПодготовитьКоллекциюПечатныхФорм(ACT_FORM)
        output = conn.УправлениеПечатью.ПодготовитьСтруктуруПараметровВывода()
        conn.Документы.АктСверкиВзаиморасчетов.Печать(
            self._array([ref]), conn.NewObject("Структура"), collection,
            conn.NewObject("СписокЗначений"), output)  # fmt: skip
        for index in range(collection.Количество()):
            sheet = collection.Получить(index).ТабличныйДокумент
            if sheet is not None and sheet.ВысотаТаблицы:
                return self._save(sheet)
        raise ValueError(f"1С не дала форму {ACT_FORM}")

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
