"""Печатная форма накладной из 1С в заказ (S90): COM-печать в PDF и задание print."""

import base64
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agent  # noqa: E402
import printer  # noqa: E402
import writer  # noqa: E402

REF = "ea811b9b-efbf-11f1-9c1c-b047e9c3b29c"


class Sheet:
    def __init__(self, height, body=b"%PDF-1.4 form"):
        self.ВысотаТаблицы, self.body, self.saved = height, body, []

    def Записать(self, path, kind):
        assert kind == "PDF"
        Path(path).write_bytes(self.body)
        self.saved.append(path)


class Row:
    def __init__(self, sheet):
        self.ТабличныйДокумент = sheet


class Made:
    """Ответ «СформироватьПечатныеФормы»: структура с коллекцией форм."""

    def __init__(self, collection):
        self.КоллекцияПечатныхФорм = collection


class Collection:
    def __init__(self, sheets):
        self.rows = [Row(sheet) for sheet in sheets]

    def Количество(self):
        return len(self.rows)

    def Получить(self, index):
        return self.rows[index]


class Ref:
    def __init__(self, empty):
        self.empty = empty

    def Пустая(self):
        return self.empty


class FakeCom:
    """COM-соединение 1С в памяти: менеджер документа, подсистема печати, типы файлов."""

    def __init__(self, sheets, *, missing=False):
        self.collection, self.missing, self.calls = Collection(sheets), missing, []
        com = self

        class Manager:
            def ПолучитьСсылку(self, uid):
                com.calls.append(("ref", uid))
                return Ref(com.missing)

        class Print:
            def СформироватьПечатныеФормы(self, manager, names, objects, params):
                com.calls.append(("forms", manager, names, len(objects)))
                return Made(com.collection)

        self.Документы = type("Docs", (), {"РеализацияТоваровУслуг": Manager()})()
        self.УправлениеПечатью = Print()
        self.ТипФайлаТабличногоДокумента = type("Kinds", (), {"PDF": "PDF"})()

    def NewObject(self, kind, *args):
        if kind == "Массив":
            return type("Arr", (list,), {"Добавить": list.append})()
        return (kind, *args)


class PrinterPdf(unittest.TestCase):
    def test_first_filled_form_becomes_pdf_and_the_temp_file_is_gone(self):
        empty, filled = Sheet(0), Sheet(24)
        com = FakeCom([None, empty, filled])
        data = printer.Printer(com).pdf(REF)
        self.assertEqual(data, b"%PDF-1.4 form")
        self.assertEqual(empty.saved, [])
        self.assertFalse(Path(filled.saved[0]).exists())
        self.assertIs(filled.АвтоМасштаб, True)  # З-2 шире листа: 1 страница, а не 2
        # Как окно печати 1С. Менеджер документа напрямую оставлял рамки пустых подписей (T87).
        self.assertIn(("forms", "Документ.РеализацияТоваровУслуг", "НакладнаяЗ2", 1), com.calls)
        self.assertIn(("ref", ("УникальныйИдентификатор", REF)), com.calls)

    def test_no_form_missing_document_and_bad_ref_are_errors(self):
        with self.assertRaises(ValueError):
            printer.Printer(FakeCom([Sheet(0)])).pdf(REF)
        with self.assertRaises(ValueError):
            printer.Printer(FakeCom([Sheet(5)], missing=True)).pdf(REF)
        com = FakeCom([Sheet(5)])
        with self.assertRaises(ValueError):
            printer.Printer(com).pdf("x') or (1")
        self.assertEqual(com.calls, [])

    def test_connection_string_quotes_values_and_keeps_the_base(self):
        self.assertEqual(printer.connection(r'File="C:\1C\Base";', 'Бух"галтер', "p;w"),
                         r'File="C:\1C\Base";Usr="Бух""галтер";Pwd="p;w";')  # fmt: skip
        self.assertEqual(
            printer.connection('Srvr="s";Ref="b"', "u", ""), 'Srvr="s";Ref="b";Usr="u";'
        )
        with self.assertRaises(printer.Unavailable):
            printer.connection("  ", "u", "p")

    def test_no_onec_com_means_no_printer(self):
        self.assertIsNone(agent.open_printer({}))


class Const:
    def __init__(self, value):
        self.value = value

    def Получить(self):
        return self.value


class BanCom:
    """COM 1С с регистром дат запрета: константа и МАКСИМУМ(ДатаЗапрета)."""

    def __init__(self, used, value):
        self.Константы = type("C", (), {"ИспользоватьДатыЗапретаИзменения": Const(used)})()
        self.value, self.texts = value, []

    def NewObject(self, kind):
        com = self

        class Query:
            Текст = ""

            def Выполнить(self):
                com.texts.append(self.Текст)
                row = type("Row", (), {"Дата": com.value})()
                table = type("T", (), {"Количество": lambda _: 1, "Получить": lambda _, i: row})()
                return type("R", (), {"Выгрузить": lambda _: table})()

        return Query()


class ClosedUntil(unittest.TestCase):
    def test_ban_date_comes_from_the_register_when_bans_are_on(self):
        from datetime import date, datetime

        com = BanCom(True, datetime(2026, 11, 30))
        self.assertEqual(printer.Printer(com).closed_until(), date(2026, 11, 30))
        self.assertIn("ДатыЗапретаИзменения", com.texts[0])

    def test_no_ban_when_bans_are_off_or_the_date_is_the_empty_default(self):
        from datetime import datetime

        self.assertIsNone(printer.Printer(BanCom(False, datetime(2026, 11, 30))).closed_until())
        self.assertIsNone(printer.Printer(BanCom(True, datetime(1979, 12, 31))).closed_until())


class FakeCrm:
    def __init__(self, tasks):
        self.tasks, self.posts = tasks, []

    def get(self, path):
        return {"tasks": self.tasks}

    def post(self, path, body):
        self.posts.append((path, body))
        return {}


class FakePrinter:
    def __init__(self, fail=None):
        self.fail, self.refs = fail, []

    def pdf(self, ref):
        self.refs.append(ref)
        if self.fail:
            raise ValueError(self.fail)
        return b"%PDF-1.4 x"


def print_task(task_id=5, number="00000004765"):
    return {"id": task_id, "kind": "print", "ref": REF, "number": number}


class RunPrint(unittest.TestCase):
    def run_writes(self, tasks, printer_):
        crm = FakeCrm(tasks)
        writer.run_writes(None, crm, log=lambda *_: None, printer=printer_)
        return crm.posts

    def test_form_goes_to_the_task_file_route(self):
        posts = self.run_writes([print_task()], FakePrinter())
        self.assertEqual(posts, [("tasks/5/file", {
            "name": "Накладная 00000004765.pdf",
            "data": base64.b64encode(b"%PDF-1.4 x").decode()})])  # fmt: skip

    def test_without_printer_or_with_a_failure_nothing_is_sent_and_the_rest_go_on(self):
        self.assertEqual(self.run_writes([print_task()], None), [])
        failing = FakePrinter(fail="1С занята")
        posts = self.run_writes([print_task(5), print_task(6)], failing)
        self.assertEqual((posts, failing.refs), ([], [REF, REF]))

    def test_number_cannot_break_the_file_name(self):
        posts = self.run_writes([print_task(number=r"../..\x 7")], FakePrinter())
        self.assertEqual(posts[0][1]["name"], "Накладная x7.pdf")


if __name__ == "__main__":
    unittest.main()
