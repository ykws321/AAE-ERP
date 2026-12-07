"""Акт сверки по запросу менеджера (A-031): задание act, печать акта 1С, ответ CRM."""

import base64
import datetime
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import printer  # noqa: E402
import writer  # noqa: E402

CLIENT = "d6ebc096-ee57-11f1-9c1a-b047e9c3b29c"


class FakeCrm:
    def __init__(self, tasks):
        self.tasks, self.posts = tasks, []

    def get(self, path):
        assert path == "tasks"
        return {"tasks": self.tasks}

    def post(self, path, body):
        self.posts.append((path, body))
        return {}


class FakeActs:
    """Печать актов: отдаёт номер и PDF или отказ 1С."""

    def __init__(self, *, refuse=None, fail=None):
        self.refuse, self.fail, self.calls = refuse, fail, []

    def act(self, client, start, end, marker, *, today):
        self.calls.append((client, start, end, marker))
        if self.refuse:
            raise printer.ActRefused(*self.refuse)
        if self.fail:
            raise RuntimeError(self.fail)
        return "00000000007", b"%PDF-1.4 act"


def act_task(act_id=3):
    return {"id": act_id, "kind": "act", "client": CLIENT, "start": "2026-01-01",
            "end": "2026-12-04"}  # fmt: skip


def run(tasks, acts):
    crm = FakeCrm(tasks)
    writer.run_writes(None, crm, log=lambda *_: None, printer=acts)
    return crm.posts


class RunAct(unittest.TestCase):
    def test_act_pdf_goes_to_the_act_route_with_the_marker_of_the_task(self):
        acts = FakeActs()
        posts = run([act_task()], acts)
        self.assertEqual(posts, [("acts/3", {
            "number": "00000000007", "name": "Акт сверки 00000000007.pdf",
            "data": base64.b64encode(b"%PDF-1.4 act").decode()})])  # fmt: skip
        self.assertEqual(acts.calls, [(CLIENT, datetime.date(2026, 1, 1),
                                       datetime.date(2026, 12, 4), "[crm-act-3]")])  # fmt: skip

    def test_refusal_is_answered_with_its_code_and_a_failure_waits_for_the_next_run(self):
        refused = run([act_task()], FakeActs(refuse=("client_not_in_onec", "клиента нет в 1С")))
        self.assertEqual(refused, [("acts/3", {"error": "client_not_in_onec",
                                               "text": "клиента нет в 1С"})])  # fmt: skip
        self.assertEqual(run([act_task(), act_task(4)], FakeActs(fail="1С занята")), [])
        self.assertEqual(run([act_task()], None), [])


class Ref:
    def __init__(self, empty):
        self.empty = empty

    def Пустая(self):
        return self.empty


class ClientCom:
    """COM 1С, где известен только справочник контрагентов."""

    def __init__(self, empty):
        self.empty, self.calls = empty, []
        com = self

        class Catalog:
            def ПолучитьСсылку(self, uid):
                com.calls.append(uid)
                return Ref(com.empty)

        self.Справочники = type("Cat", (), {"Контрагенты": Catalog()})()

    def NewObject(self, kind, *args):
        return (kind, *args)


class PrinterAct(unittest.TestCase):
    def act(self, com, client=CLIENT):
        day = datetime.date(2026, 12, 4)
        return printer.Printer(com).act(client, day, day, "[crm-act-1]", today=day)

    def test_bad_client_ref_is_not_sent_to_1c(self):
        com = ClientCom(empty=False)
        with self.assertRaises(ValueError):
            self.act(com, client="x') or (1")
        self.assertEqual(com.calls, [])

    def test_unknown_client_is_a_refusal_with_its_code(self):
        with self.assertRaises(printer.ActRefused) as caught:
            self.act(ClientCom(empty=True))
        self.assertEqual(caught.exception.code, "client_not_in_onec")

    def test_dates_go_to_1c_with_utc_so_the_day_does_not_shift(self):
        moment = printer.onec_moment(datetime.date(2026, 1, 1))
        self.assertEqual((moment.isoformat(), moment.tzinfo), ("2026-01-01T00:00:00+00:00",
                                                                datetime.UTC))  # fmt: skip
        self.assertEqual(printer.onec_moment(datetime.date(2026, 12, 4), end=True).time(),
                         datetime.time(23, 59, 59))  # fmt: skip

    def test_repeat_looks_for_the_marker_literally_and_only_at_this_client(self):
        # В ПОДОБНО 1С «[crm-act-1]» без экранирования — набор символов: находит чужой акт.
        self.assertEqual(printer.like_pattern("[crm-act-1]"), "%~[crm-act-1~]%")
        self.assertEqual(printer.like_pattern("50%_^~"), "%50~%~_~^~~%")
        asked = []

        class Seen(printer.Printer):
            def _query(self, text, **params):
                asked.append((text, params))
                return type("Empty", (), {"Количество": lambda self: 0})()

        self.assertIsNone(Seen(None)._act_by_marker("[crm-act-1]", "контрагент"))
        text, params = asked[0]
        self.assertIn('СПЕЦСИМВОЛ "~"', text)
        self.assertIn("А.Контрагент = &Контрагент", text)
        self.assertEqual(params, {"Метка": "%~[crm-act-1~]%", "Контрагент": "контрагент"})


if __name__ == "__main__":
    unittest.main()
