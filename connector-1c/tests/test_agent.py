"""Коннектор 1С → CRM: адреса OData, страницы, правила нагрузки, режимы dump и replay."""

import io
import json
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agent  # noqa: E402


class FakeOneC:
    """1С в памяти: отдаёт страницы по $top и $skip и помнит адреса запросов."""

    def __init__(self, tables, seconds=0.1):
        self.tables, self.seconds, self.paths = tables, seconds, []

    def get_json(self, path):
        self.paths.append(path)
        name, _, query = path.partition("?")
        pairs = dict(pair.split("=", 1) for pair in query.split("&"))
        rows = self.tables.get(agent.urllib.parse.unquote(name), [])
        skip, top = int(pairs.get("$skip", 0)), int(pairs.get("$top", len(rows) + 1))
        return {"value": rows[skip : skip + top]}, self.seconds

    def close(self):
        pass


def goods(count):
    return [
        {"Ref_Key": f"r{n:04d}", "Description": f"Товар {n}", "x@navigationLinkUrl": "y"}
        for n in range(count)
    ]


class AddressTest(unittest.TestCase):
    def test_address_is_ascii_and_ordered_by_key(self):
        path = agent.page_path("Catalog_Номенклатура", ["Ref_Key", "Артикул"], ["Ref_Key"], 500)
        self.assertTrue(path.isascii())
        self.assertIn("$top=500&$skip=500&$orderby=Ref_Key", path)
        self.assertIn("$select=Ref_Key,%D0%90", path)
        self.assertTrue(path.startswith("Catalog_%D0%9D"))

    def test_slice_path_keeps_brackets(self):
        path = agent.page_path("Регистр_RecordType/SliceLast()", [], ["А", "Б"], 0)
        self.assertIn("_RecordType/SliceLast()?", path)
        self.assertNotIn("$select", path)

    def test_every_entity_path_is_ascii(self):
        onec = FakeOneC({})
        agent.run_read(onec, lambda *page: None, sleep=lambda s: None, log=lambda t: None)
        # Сущности, склады и план счетов — для остатков и для долгов. Счетов нет — нет и среза.
        self.assertEqual(len(onec.paths), 1 + len(agent.ENTITIES) + 3)
        self.assertTrue(all(path.isascii() for path in onec.paths))

    def test_window_reads_documents_from_a_day(self):
        onec, pages = FakeOneC({}), []
        done, windows = agent.run_read(
            onec, lambda *page: pages.append(page), full=[], today=agent.date(2026, 12, 2),
            sleep=lambda s: None, log=lambda t: None,
        )  # fmt: skip
        dated = [entity for entity, *_, day in agent.ENTITIES if day]
        self.assertEqual(windows, {entity: "2026-10-01" for entity in dated})  # 62 дня назад
        # Каждая сущность прочитана 1 раз: окно 1 документа не читает остальные.
        self.assertEqual(len(onec.paths), 1 + len(agent.ENTITIES) + 3)
        self.assertEqual(
            done, [*(entity for entity, *_, day in agent.ENTITIES if not day), "Catalog_Склады"]
        )
        sales = [path for path in onec.paths if path.startswith("Document_%D0%A0")][0]
        self.assertIn("$filter=Date%20ge%20datetime%272026-10-01T00%3A00%3A00%27", sales)
        catalog = [path for path in onec.paths if path.startswith("Catalog_%D0%9D")][0]
        self.assertNotIn("$filter", catalog)
        self.assertEqual(agent.window_filter("Period", agent.date(2026, 1, 5)),
                         "Period ge datetime'2026-01-05T00:00:00'")  # fmt: skip


class ReadTest(unittest.TestCase):
    def read(self, onec, **extra):
        pages, pauses = [], []
        for page in agent.read_entity(
            onec.get_json, "Catalog_Номенклатура", ["Ref_Key"], [], sleep=pauses.append,
            log=lambda text: None, **extra,
        ):  # fmt: skip
            pages.append(page)
        return pages, pauses

    def test_pages_of_500_with_a_pause_between_pages(self):
        pages, pauses = self.read(FakeOneC({"Catalog_Номенклатура": goods(1200)}))
        self.assertEqual([len(page) for page in pages], [500, 500, 200])
        self.assertEqual(pauses, [agent.PAUSE_SECONDS] * 2)
        self.assertEqual(
            pages[0][0], {"key": "r0000", "data": {"Ref_Key": "r0000", "Description": "Товар 0"}}
        )

    def test_exact_page_needs_1_more_request(self):
        onec = FakeOneC({"Catalog_Номенклатура": goods(500)})
        pages, _ = self.read(onec)
        self.assertEqual(([len(page) for page in pages], len(onec.paths)), ([500], 2))

    def test_empty_table_gives_no_pages(self):
        self.assertEqual(self.read(FakeOneC({}))[0], [])

    def test_slow_answer_stops_the_read(self):
        with self.assertRaises(agent.Stop) as caught:
            self.read(FakeOneC({"Catalog_Номенклатура": goods(3)}, seconds=5.1))
        self.assertIn("остановлено", str(caught.exception))
        self.read(FakeOneC({"Catalog_Номенклатура": goods(3)}, seconds=5.0))  # предел не превышен

    def test_first_request_may_be_slow(self):
        onec = FakeOneC({})
        answers = iter([9.0] + [0.1] * 20)
        real = onec.get_json
        onec.get_json = lambda path: (real(path)[0], next(answers))
        done, windows = agent.run_read(onec, lambda *page: None, sleep=lambda s: None,
                                       log=lambda t: None)  # fmt: skip
        everything = [*(entity for entity, *_ in agent.ENTITIES), "Catalog_Склады"]
        self.assertEqual((done, windows), (everything, {}))

    def test_documents_come_with_their_currency_and_rate(self):
        """Без курса CRM приняла бы рубли поставщика за тенге (D-353)."""
        need = {"ВалютаДокумента_Key", "КурсВзаиморасчетов", "КратностьВзаиморасчетов"}
        docs = {entity: set(fields) for entity, _, _, fields, _ in agent.ENTITIES
                if "Товаров" in entity}  # fmt: skip
        self.assertEqual(len(docs), 3)  # реализация, возврат, поступление
        for entity, fields in docs.items():
            self.assertLessEqual(need, fields, entity)

    def test_register_key_joins_its_fields(self):
        item = {"Организация_Key": "o", "Номенклатура_Key": "n", "ТипЦен_Key": "t", "Цена": 1}
        prices = dict((entity, keys) for entity, _, keys, *_ in agent.ENTITIES)
        self.assertEqual(agent.record_key(item, prices["InformationRegister_ЦеныНоменклатуры"]),
                         "o|n|t")  # fmt: skip
        sale = {"Recorder": "r1", "LineNumber": 2, "Сумма": 5}
        self.assertEqual(agent.record_key(sale, prices["AccumulationRegister_РеализацияТМЗ"]),
                         "r1|2")  # fmt: skip


class LinkTest(unittest.TestCase):
    """T28: 1С и CRM на 1 ПК, адрес у обоих localhost. Текст ошибки называет сторону."""

    def closed_port(self):
        import socket

        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            return probe.getsockname()[1]

    def stop_text(self, make):
        with mock.patch.object(agent.time, "sleep"), self.assertRaises(agent.Stop) as caught:
            make(f"http://127.0.0.1:{self.closed_port()}")
        return str(caught.exception)

    def test_onec_down_names_1c(self):
        text = self.stop_text(lambda url: agent.OneC(url, "u", "p").get_json("x"))
        self.assertTrue(text.startswith("Нет связи с 1С (127.0.0.1)"), text)

    def test_crm_down_names_crm(self):
        text = self.stop_text(lambda url: agent.Crm(url, "t").post("x", {}))
        self.assertTrue(text.startswith("Нет связи с CRM (127.0.0.1)"), text)

    def test_the_answer_code_of_1c_reaches_the_caller(self):
        """Объекта нет в публикации (400, 404) — отказ счёта; занятая 1С (500) — повтор позже."""
        for code in (400, 404, 500):
            onec = agent.OneC("http://127.0.0.1", "u", "p")
            with mock.patch.object(onec.http, "request", return_value=(code, {}, b"")):
                with self.assertRaises(agent.Stop) as caught:
                    onec.get_json("Document")
            self.assertEqual(caught.exception.status, code)
        self.assertEqual(agent.Stop("x").status, 0)

    def refusal(self, status, raw):
        crm = agent.Crm("http://127.0.0.1", "t")
        with mock.patch.object(crm.http, "request", return_value=(status, {}, raw)):
            with self.assertRaises(agent.Stop) as stop:
                crm.post("finish", {})
        return str(stop.exception)

    def test_empty_1c_is_named_in_words(self):
        """D-245: журнал коннектора говорит, что проверить, а не код ответа CRM."""
        text = self.refusal(409, b'{"error": "onec_empty"}')
        self.assertIn("права пользователя 1С", text)
        self.assertNotIn("409", text)
        self.assertIn("409", self.refusal(409, b'{"error": "other"}'))


class CrmRootTest(unittest.TestCase):
    """D-185: CRM в сети офиса по HTTPS со своим центром Caddy. Коннектор верит его корню."""

    ROOT = str(Path(__file__).with_name("crm-test-root.crt"))

    def connect(self, url, ca_file=""):
        answer = mock.Mock(status=200, read=lambda: b"{}", getheaders=lambda: [])
        with mock.patch.object(agent.http.client, "HTTPSConnection") as https, \
                mock.patch.object(agent.http.client, "HTTPConnection") as plain:  # fmt: skip
            for kind in (https, plain):
                kind.return_value.getresponse.return_value = answer
            agent.Crm(url, "t", ca_file).post("ingest", {})
        return https, plain

    def test_root_file_goes_to_the_https_connection(self):
        https, plain = self.connect("https://localhost:8443", self.ROOT)
        context = https.call_args.kwargs["context"]
        names = [dict(item[0] for item in cert["subject"])["commonName"]
                 for cert in context.get_ca_certs()]  # fmt: skip
        self.assertEqual(names, ["AAE CRM test root (D-185)"])
        self.assertEqual(context.verify_mode, agent.ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)
        plain.assert_not_called()

    def test_without_root_the_system_store_is_used(self):
        https, _ = self.connect("https://crm.example.kz")
        self.assertIsNone(https.call_args.kwargs["context"])

    def test_missing_root_file_stops_before_any_request(self):
        with mock.patch.object(agent.http.client, "HTTPSConnection") as https, \
                self.assertRaises(agent.Stop) as caught:  # fmt: skip
            agent.Crm("https://localhost:8443", "t", self.ROOT + ".missing")
        self.assertIn("Нет файла корня сертификата CRM", str(caught.exception))
        https.assert_not_called()


ACCOUNT = "e2dc403b-aa9b-11e8-b48e-7446a0a7d5c0"


def balance(product, store, quantity, amount, *, kind="Catalog_Номенклатура", account=ACCOUNT):
    return {"Account_Key": account, "ExtDimension1": product,
            "ExtDimension1_Type": f"StandardODATA.{kind}", "ExtDimension2": store,
            "ExtDimension2_Type": "StandardODATA.Catalog_Склады",
            "КоличествоBalance": quantity, "СуммаBalance": amount}  # fmt: skip


DEBT_ACCOUNT = "0b1c2d3e-0000-11e4-80c2-0cc47a000121"


def owed(party, amount, *, kind="Catalog_Контрагенты"):
    return {**balance(party, "contract-1", 0, amount, kind=kind, account=DEBT_ACCOUNT),
            "ExtDimension2_Type": "StandardODATA.Catalog_ДоговорыКонтрагентов"}  # fmt: skip


class StockOneC(FakeOneC):
    """1С в памяти со срезами регистра «Типовой»: остатки (S03) и долги покупателей (T71)."""

    def __init__(self, rows, accounts=(ACCOUNT,), seconds=0.1, debts=None):
        super().__init__({"ChartOfAccounts_Типовой": [{"Ref_Key": key, "Code": "1330"}
                                                      for key in accounts],
                          "Catalog_Склады": [{"Ref_Key": "s1", "Description": "Склад"}]},
                         seconds)  # fmt: skip
        self.rows = rows
        self.debts = debts

    def get_json(self, path):
        name, _, query = agent.urllib.parse.unquote(path).partition("?")
        if name == "ChartOfAccounts_Типовой" and "1210" in query:
            self.paths.append(path)
            found = [] if self.debts is None else [{"Ref_Key": DEBT_ACCOUNT, "Code": "1210"}]
            return {"value": found}, self.seconds
        if name.startswith("AccountingRegister_Типовой/Balance("):
            self.paths.append(path)
            return {"value": self.debts if DEBT_ACCOUNT in name else self.rows}, self.seconds
        return super().get_json(path)


class StockTest(unittest.TestCase):
    """Склады и остатки товаров (S03, D-112)."""

    def read(self, onec):
        pages, lines = [], []
        done = agent.read_stock(onec.get_json, lambda *page: pages.append(page),
                                sleep=lambda s: None, log=lines.append)  # fmt: skip
        return done, pages, lines

    def test_path_is_ascii_and_the_condition_doubles_quotes(self):
        path = agent.balance_path([ACCOUNT])
        self.assertTrue(path.isascii())
        self.assertIn(f"Balance(AccountCondition='Account_Key%20eq%20guid''{ACCOUNT}''')?", path)
        with self.assertRaises(agent.Stop):
            agent.balance_path(["1330' or 1 eq 1"])

    def test_parties_are_summed_and_other_subconto_skipped(self):
        records = agent.stock_records([
            balance("p1", "s1", 2.5, 100), balance("p1", "s1", 1, 50.5), balance("p2", "s1", 3, 9),
            balance("x", "s1", 7, 7, kind="Catalog_Контрагенты"),
        ])  # fmt: skip
        self.assertEqual(
            [(r["key"], r["data"]["Количество"], r["data"]["Сумма"]) for r in records],
            [(f"p1|s1|{ACCOUNT}", 3.5, 150.5), (f"p2|s1|{ACCOUNT}", 3, 9)],
        )

    def test_warehouses_and_stock_are_read_whole_in_pages(self):
        rows = [balance(f"p{n}", "s1", 1, 10) for n in range(1201)]
        done, pages, lines = self.read(StockOneC(rows))
        self.assertEqual(done, ["Catalog_Склады", agent.STOCK])
        stock = [len(records) for entity, records, _ in pages if entity == agent.STOCK]
        self.assertEqual(stock, [500, 500, 201])
        self.assertIn(f"  {agent.STOCK}: записи 1201, 0.10 с", lines)

    def test_no_stock_accounts_is_said_and_stock_is_not_complete(self):
        done, pages, lines = self.read(StockOneC([balance("p1", "s1", 1, 1)], accounts=()))
        self.assertEqual(done, ["Catalog_Склады"])
        self.assertFalse(any(entity == agent.STOCK for entity, *_ in pages))
        self.assertTrue(any("нет счетов 1310, 1320, 1330" in line for line in lines))

    def test_debts_of_buyers_are_read_whole_and_an_advance_makes_them_less(self):
        """T71: договоры покупателя складываются, аванс (минус) уменьшает долг, чужое субконто
        мимо. Нулевое сальдо остаётся записью: клиент в расчёте, а не «неизвестно»."""
        debts = [owed("c1", 1500.4), owed("c1", 200.2), owed("c1", -700), owed("c2", -65750),
                 owed("c3", 10), owed("c3", -10), owed("e1", 99, kind="Catalog_ФизическиеЛица"),
                 *(owed(f"many-{n}", 1) for n in range(500))]  # fmt: skip
        done, pages, lines = self.read(StockOneC([balance("p1", "s1", 1, 1)], debts=debts))
        self.assertEqual(done, ["Catalog_Склады", agent.STOCK, agent.DEBTS])
        sent = [records for entity, records, _ in pages if entity == agent.DEBTS]
        self.assertEqual([len(records) for records in sent], [500, 3])
        self.assertEqual(sent[0][:3], [
            {"key": "c1", "data": {"Контрагент_Key": "c1", "Сумма": 1000.6}},
            {"key": "c2", "data": {"Контрагент_Key": "c2", "Сумма": -65750}},
            {"key": "c3", "data": {"Контрагент_Key": "c3", "Сумма": 0}},
        ])  # fmt: skip
        self.assertIn(f"  {agent.DEBTS}: записи 503, 0.10 с", lines)

    def test_no_debt_accounts_is_said_and_stock_is_still_read(self):
        done, pages, lines = self.read(StockOneC([balance("p1", "s1", 1, 1)]))
        self.assertEqual(done, ["Catalog_Склады", agent.STOCK])
        said = "  Долги: в плане счетов 1С нет счетов 1210, 3510. Долги не прочитаны."
        self.assertIn(said, lines)

    def test_no_stock_accounts_do_not_hide_the_debts(self):
        done, _, lines = self.read(StockOneC([], accounts=(), debts=[owed("c1", 5)]))
        self.assertEqual(done, ["Catalog_Склады", agent.DEBTS])
        self.assertTrue(any("Остатки не прочитаны." in line for line in lines))

    def test_slow_stock_answer_stops_the_read(self):
        with self.assertRaises(agent.Stop) as caught:
            self.read(StockOneC([], seconds=6.0))
        self.assertIn("Чтение остановлено", str(caught.exception))


class WorkHoursTest(unittest.TestCase):
    def test_office_hours(self):
        cases = [
            ("2026-11-30 08:29", False), ("2026-11-30 08:30", True), ("2026-11-30 17:29", True),
            ("2026-11-30 17:30", False), ("2026-12-05 09:00", True), ("2026-12-05 13:00", False),
            ("2026-12-06 11:00", False),
        ]  # fmt: skip
        for text, expected in cases:
            self.assertEqual(agent.in_work_hours(datetime.fromisoformat(text)), expected, text)


class MainTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.state = str(Path(self.folder.name) / "state.json")
        self.dump = str(Path(self.folder.name) / "dump")
        self.onec = FakeOneC(
            {"Catalog_Номенклатура": goods(3), "Catalog_Валюты": [{"Ref_Key": "kzt"}]}
        )
        self.env = {
            "ONEC_ODATA_URL": "http://localhost/base/odata/standard.odata",
            "ONEC_USER": "u",
            "ONEC_PASSWORD": "secret-password",
        }

    def run_main(self, argv, env=None, now="2026-11-30 19:00"):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(agent.os.environ, self.env if env is None else env, clear=True), \
                mock.patch.object(agent, "OneC", lambda url, user, password: self.onec), \
                mock.patch.object(agent.time, "sleep", lambda seconds: None), \
                redirect_stdout(out), redirect_stderr(err):  # fmt: skip
            code = agent.main([*argv, "--state", self.state], now=datetime.fromisoformat(now))
        return code, out.getvalue(), err.getvalue()

    def test_dump_writes_pages_and_never_the_password(self):
        code, out, _ = self.run_main(["--dump", self.dump])
        self.assertEqual(code, 0)
        files = sorted(Path(self.dump).glob("*.json"))
        pages = [json.loads(file.read_text(encoding="utf-8")) for file in files]
        self.assertEqual(
            [page["entity"] for page in pages], ["Catalog_Валюты", "Catalog_Номенклатура"]
        )
        self.assertEqual(len(pages[1]["records"]), 3)
        everything = out + "".join(file.read_text(encoding="utf-8") for file in files)
        everything += Path(self.state).read_text(encoding="utf-8")
        self.assertNotIn("secret-password", everything)
        self.assertTrue(json.loads(Path(self.state).read_text(encoding="utf-8"))["full_read_done"])

    def test_first_full_read_waits_for_the_evening(self):
        code, _, err = self.run_main(["--dump", self.dump], now="2026-11-30 11:00")
        self.assertEqual(code, 1)
        self.assertIn("вне рабочего времени", err)
        self.assertEqual(self.onec.paths, [])  # 1С не получила ни 1 запроса
        self.assertEqual(
            self.run_main(["--dump", self.dump, "--allow-work-hours"], now="2026-11-30 11:00")[0], 0
        )
        # Первое чтение сделано: следующее чтение идёт и в рабочее время.
        self.assertEqual(self.run_main(["--dump", self.dump], now="2026-12-01 11:00")[0], 0)

    def test_documents_read_in_full_once_and_in_the_evening(self):
        dated = [entity for entity, *_, day in agent.ENTITIES if day]
        Path(self.state).write_text(json.dumps({"full_read_done": True}), encoding="utf-8")
        code, out, _ = self.run_main(["--dump", self.dump], now="2026-12-02 11:00")
        self.assertEqual(code, 0)
        self.assertIn("полное чтение пройдёт вне рабочего времени", out)
        state = json.loads(Path(self.state).read_text(encoding="utf-8"))
        self.assertEqual(state["full_on"], {})  # днём — только окно
        self.assertTrue(all("$filter" in path for path in self.onec.paths
                            if path.startswith("Document_")))  # fmt: skip
        self.onec.paths.clear()
        self.assertEqual(self.run_main(["--dump", self.dump], now="2026-12-02 19:00")[0], 0)
        state = json.loads(Path(self.state).read_text(encoding="utf-8"))
        self.assertEqual(state["full_on"], dict.fromkeys(dated, "2026-12-02"))
        self.assertFalse(any("$filter" in path for path in self.onec.paths
                             if not path.startswith("ChartOfAccounts_")))  # fmt: skip
        for day in ("2026-12-03 11:00", "2026-12-08 19:00"):  # днём и вечером через 6 дней
            self.onec.paths.clear()
            self.run_main(["--dump", self.dump], now=day)
            self.assertTrue(all("$filter" in path for path in self.onec.paths
                                if path.startswith("Document_")), day)  # fmt: skip
        # Через 7 дней вечером — снова целиком: правка старого документа не теряется.
        self.onec.paths.clear()
        self.run_main(["--dump", self.dump], now="2026-12-09 19:00")
        self.assertFalse(any("$filter" in path for path in self.onec.paths
                             if not path.startswith("ChartOfAccounts_")))  # fmt: skip
        state = json.loads(Path(self.state).read_text(encoding="utf-8"))
        self.assertEqual(state["full_on"], dict.fromkeys(dated, "2026-12-09"))

    def test_old_state_list_reads_documents_in_full_again(self):
        old = {"full_read_done": True, "full": ["Document_РеализацияТоваровУслуг"]}
        Path(self.state).write_text(json.dumps(old), encoding="utf-8")
        self.run_main(["--dump", self.dump], now="2026-12-02 19:00")
        self.assertFalse(any("$filter" in path for path in self.onec.paths
                             if not path.startswith("ChartOfAccounts_")))  # fmt: skip
        state = json.loads(Path(self.state).read_text(encoding="utf-8"))
        self.assertNotIn("full", state)

    def test_replay_keeps_the_window_of_a_page(self):
        Path(self.state).write_text(json.dumps({"full_read_done": True}), encoding="utf-8")
        self.onec.tables["Document_РеализацияТоваровУслуг"] = [{"Ref_Key": "d1"}]
        self.run_main(["--dump", self.dump], now="2026-12-02 11:00")
        calls = []

        roots = []

        class FakeCrm:
            def __init__(self, url, token, ca_file=""):
                roots.append(ca_file)

            def post(self, path, body):
                calls.append((path, body))
                return {}

            def get(self, path):  # задания записи в 1С (S10): их нет
                return {"tasks": []}

        env = {"CRM_URL": "https://localhost:8443", "CRM_TOKEN": "crm-key",
               "CRM_CA": "C:/CRM/data/staff/crm-root.crt"}  # fmt: skip
        with mock.patch.object(agent, "Crm", FakeCrm):
            self.run_main(["--replay", self.dump], env=env)
        # Корень сертификата CRM из окружения доходит до клиента CRM (D-185).
        self.assertEqual(roots, ["C:/CRM/data/staff/crm-root.crt"])
        finish = calls[-1][1]
        self.assertEqual(finish["windows"], {"Document_РеализацияТоваровУслуг": "2026-10-01"})
        self.assertNotIn("Document_РеализацияТоваровУслуг", finish["complete"])

    def test_missing_settings_stop_the_run(self):
        code, _, err = self.run_main(["--dump", self.dump], env={})
        self.assertEqual((code, "ONEC_ODATA_URL" in err), (1, True))
        code, _, err = self.run_main([], env=self.env)
        self.assertEqual((code, "CRM_TOKEN" in err), (1, True))

    def test_replay_sends_pages_then_finish(self):
        self.run_main(["--dump", self.dump])
        calls = []

        class FakeCrm:
            def __init__(self, url, token, ca_file=""):
                calls.append(("init", url, token))

            def post(self, path, body):
                calls.append((path, body))
                return {"ok": True}

        env = {"CRM_URL": "http://crm.test", "CRM_TOKEN": "crm-key"}
        with mock.patch.object(agent, "Crm", FakeCrm):
            code, out, _ = self.run_main(["--replay", self.dump], env=env)
        self.assertEqual(code, 0)
        self.assertEqual([call[0] for call in calls], ["init", "ingest", "ingest", "finish"])
        run = calls[1][1]["run"]
        self.assertRegex(run, r"^\d{8}-\d{6}-[0-9a-f]{8}$")
        complete = [entity for entity, *_ in agent.ENTITIES]
        self.assertEqual(calls[3][1]["windows"], {})
        self.assertEqual(calls[3][1]["run"], run)
        self.assertEqual(calls[3][1]["complete"], ["Catalog_Валюты", "Catalog_Номенклатура"])
        # Повтор страниц 1С не читает: запросов 0, записи — со страниц.
        read = calls[3][1]["read"]
        self.assertEqual((read["mode"], read["requests"], read["slowest"]), ("replay", 0, 0.0))
        sent = sum(len(call[1]["records"]) for call in calls if call[0] == "ingest")
        self.assertEqual(read["records"], sent)
        self.assertLess(set(calls[3][1]["complete"]), set(complete))
        self.assertNotIn("crm-key", out)

    def test_replay_of_an_empty_folder_stops(self):
        env = {"CRM_URL": "http://crm.test", "CRM_TOKEN": "crm-key"}
        code, _, err = self.run_main(["--replay", self.folder.name], env=env)
        self.assertEqual((code, "нет страниц" in err), (1, True))


class ChangeOneC(FakeOneC):
    """1С в памяти с $select и $filter «Ref_Key eq guid'…' or …»."""

    def get_json(self, path):
        self.paths.append(path)
        name, _, query = path.partition("?")
        pairs = {key: agent.urllib.parse.unquote(value)
                 for key, value in (pair.split("=", 1) for pair in query.split("&"))}  # fmt: skip
        rows = self.tables.get(agent.urllib.parse.unquote(name), [])
        if "$filter" in pairs:
            wanted = set(re.findall(r"guid'([^']+)'", pairs["$filter"]))
            since = re.search(r"^(\w+) ge datetime'([^']+)'$", pairs["$filter"])
            if since:
                rows = [row for row in rows if row[since[1]] >= since[2]]
            else:
                rows = [row for row in rows if row["Ref_Key"] in wanted]
        if "$select" in pairs:
            fields = pairs["$select"].split(",")
            rows = [{field: row[field] for field in fields if field in row} for row in rows]
        skip, top = int(pairs.get("$skip", 0)), int(pairs.get("$top", len(rows) + 1))
        return {"value": rows[skip : skip + top]}, self.seconds


def guid(n):
    return f"00000000-0000-0000-0000-{n:012d}"


def items(count, version="v1"):
    return [{"Ref_Key": guid(n), "DataVersion": version, "Description": f"Товар {n}"}
            for n in range(count)]  # fmt: skip


class ChangesTest(unittest.TestCase):
    PRICES = "InformationRegister_ЦеныНоменклатуры_RecordType/SliceLast()"

    def read(self, onec, versions):
        pages = []
        found = agent.read_changes(onec, lambda entity, records, since: pages.append(
            (entity, [record["key"] for record in records], since)), versions,
            sleep=lambda s: None, log=lambda t: None)  # fmt: skip
        return found, pages

    def test_keys_filter_takes_only_guids(self):
        self.assertEqual(agent.keys_filter([guid(1), guid(2)]),
                         f"Ref_Key eq guid'{guid(1)}' or Ref_Key eq guid'{guid(2)}'")  # fmt: skip
        for bad in ("x' or 1 eq 1 or Ref_Key eq guid'", "A" + guid(1)[1:], ""):
            with self.assertRaises(agent.Stop):
                agent.keys_filter([guid(1), bad])

    def test_only_changed_and_new_records_are_fetched(self):
        products = items(45)
        products[3]["DataVersion"] = "v2"  # изменён в 1С
        products[30]["DataVersion"] = "v2"
        onec = ChangeOneC({"Catalog_Номенклатура": products,
                           self.PRICES: [{"Организация_Key": "o", "Номенклатура_Key":
                                                        guid(3), "ТипЦен_Key": "t"}]})  # fmt: skip
        known = {row["Ref_Key"]: "v1" for row in items(44)}  # 45-й товар — новый
        found, pages = self.read(onec, {"Catalog_Номенклатура": known,
                                        "Catalog_Контрагенты": {}})  # fmt: skip
        goods_pages = [keys for entity, keys, _ in pages if entity == "Catalog_Номенклатура"]
        self.assertEqual(goods_pages, [[guid(3), guid(30), guid(44)]])
        self.assertEqual(found["Catalog_Номенклатура"][guid(3)], "v2")
        self.assertEqual(len(found["Catalog_Номенклатура"]), 45)
        self.assertEqual(found["Catalog_Контрагенты"], {})
        # Срез цен — целиком, без окна; ничего не помечено как прочитанное целиком.
        self.assertEqual([page for page in pages if page[0] == agent.CHANGE_PRICES],
                         [(agent.CHANGE_PRICES, [f"o|{guid(3)}|t"], "")])  # fmt: skip
        fetch = [path for path in onec.paths if "%24filter" in path or "$filter" in path]
        self.assertEqual(len(fetch), 1)
        self.assertTrue(all(path.isascii() for path in onec.paths))

    def test_unknown_versions_or_many_changes_read_the_whole_table(self):
        products = items(agent.CHANGE_LIMIT + 1, "v2")
        onec = ChangeOneC({"Catalog_Номенклатура": products})
        known = {row["Ref_Key"]: "v1" for row in products}
        _, pages = self.read(onec, {"Catalog_Номенклатура": known})
        whole = [keys for entity, keys, _ in pages if entity == "Catalog_Номенклатура"]
        self.assertEqual(sum(len(keys) for keys in whole), agent.CHANGE_LIMIT + 1)
        self.assertFalse(any("guid" in agent.urllib.parse.unquote(path) for path in onec.paths))
        # Ровно CHANGE_LIMIT изменений — ещё по ключам.
        known[guid(0)] = "v2"
        onec.paths.clear()
        _, pages = self.read(onec, {"Catalog_Номенклатура": known})
        whole = [keys for entity, keys, _ in pages if entity == "Catalog_Номенклатура"]
        self.assertEqual(sum(len(keys) for keys in whole), agent.CHANGE_LIMIT)
        batches = [path for path in onec.paths if "guid" in agent.urllib.parse.unquote(path)]
        self.assertEqual(len(batches), agent.CHANGE_LIMIT // agent.BATCH)

    def test_slow_batch_stops_the_read(self):
        onec = ChangeOneC({"Catalog_Номенклатура": items(3, "v2")}, seconds=0.1)
        known = {guid(n): "v1" for n in range(3)}
        original = onec.get_json

        def slow(path):
            data, seconds = original(path)
            return data, (9.0 if "guid" in agent.urllib.parse.unquote(path) else seconds)

        onec.get_json = slow
        with self.assertRaises(agent.Stop):
            self.read(onec, {"Catalog_Номенклатура": known})


class ChangesMainTest(unittest.TestCase):
    setUp = MainTest.setUp
    run_main = MainTest.run_main

    def test_changes_need_the_first_full_read(self):
        code, _, err = self.run_main(["--changes"], env={**self.env, "CRM_URL": "http://crm.test",
                                                         "CRM_TOKEN": "k"})  # fmt: skip
        self.assertEqual((code, "Сначала полное чтение" in err), (1, True))
        self.assertEqual(self.onec.paths, [])
        code, _, err = self.run_main(["--changes", "--dump", self.dump])
        self.assertEqual((code, "--dump" in err), (1, True))

    def test_full_read_keeps_versions_and_changes_complete_only_stock(self):
        self.onec = ChangeOneC({"Catalog_Номенклатура": items(3)})
        self.assertEqual(self.run_main(["--dump", self.dump])[0], 0)
        state = json.loads(Path(self.state).read_text(encoding="utf-8"))
        self.assertEqual(
            state["versions"]["Catalog_Номенклатура"], {guid(n): "v1" for n in range(3)}
        )
        self.onec.tables["Catalog_Номенклатура"][1]["DataVersion"] = "v2"
        calls = []

        class FakeCrm:
            def __init__(self, url, token, ca_file=""):
                pass

            def post(self, path, body):
                calls.append((path, body))
                return {}

            def get(self, path):  # задания записи в 1С (S10): их нет
                return {"tasks": []}

        env = {**self.env, "CRM_URL": "http://crm.test", "CRM_TOKEN": "crm-key"}
        before = len(self.onec.paths)
        with mock.patch.object(agent, "Crm", FakeCrm):
            # Днём через 7 дней: обычный запуск ждал бы вечера для документов.
            code, out, _ = self.run_main(["--changes"], env=env, now="2026-12-09 11:00")
        self.assertEqual(code, 0)
        self.assertNotIn("полное чтение пройдёт", out)  # целиком документы этот режим не читает
        sent = [(body["entity"], [record["key"] for record in body["records"]])
                for path, body in calls if path == "ingest"]  # fmt: skip
        self.assertEqual(sent, [("Catalog_Номенклатура", [guid(1)])])
        finish = calls[-1][1]
        self.assertEqual(calls[-1][0], "finish")
        # Целиком в режиме изменений — только склады (и остатки, если есть счета товаров).
        self.assertEqual((finish["run"], finish["complete"]),
                         (calls[0][1]["run"], ["Catalog_Склады"]))  # fmt: skip
        # Нагрузка на 1С за прогон (S63): каждый запрос посчитан, время — из ответов 1С.
        self.assertEqual(finish["read"], {
            "mode": "changes", "requests": len(self.onec.paths) - before,
            "seconds": round(0.1 * (len(self.onec.paths) - before), 2), "slowest": 0.1,
            "limit": agent.SLOW_SECONDS, "records": 1,
        })  # fmt: skip
        state = json.loads(Path(self.state).read_text(encoding="utf-8"))
        self.assertEqual(state["versions"]["Catalog_Номенклатура"][guid(1)], "v2")
        self.assertEqual(state["last_changes"], calls[0][1]["run"])
        self.assertNotIn("crm-key", out)

    def changes(self, now="2026-12-15 11:00"):
        """Запуск изменений: что ушло в CRM, итог прогона и текст ошибок."""
        Path(self.state).write_text(json.dumps({"full_read_done": True}), encoding="utf-8")
        calls = []

        class FakeCrm:
            def __init__(self, url, token, ca_file=""):
                pass

            def post(self, path, body):
                calls.append((path, body))
                return {}

            def get(self, path):
                return {"tasks": []}

        env = {**self.env, "CRM_URL": "http://crm.test", "CRM_TOKEN": "crm-key"}
        with mock.patch.object(agent, "Crm", FakeCrm):
            code, _, err = self.run_main(["--changes"], env=env, now=now)
        sent = {body["entity"]: [record["key"] for record in body["records"]]
                for path, body in calls if path == "ingest"}  # fmt: skip
        return code, sent, dict(calls)["finish"], err

    def test_changes_read_documents_of_the_last_days(self):
        """Оплата, проводка и возврат видны в CRM днём (D-318), а не после ночного чтения."""
        pay, sale = "Document_ПлатежноеПоручениеВходящее", "Document_РеализацияТоваровУслуг"
        self.onec = ChangeOneC({
            pay: [{"Ref_Key": guid(1), "Date": "2026-12-15T10:20:00"}],
            sale: [{"Ref_Key": guid(2), "Date": "2026-12-04T23:59:59"},
                   {"Ref_Key": guid(3), "Date": "2026-12-05T00:00:00"}],
        })  # fmt: skip
        code, sent, finish, _ = self.changes()
        self.assertEqual((code, sent), (0, {pay: [guid(1)], sale: [guid(3)]}))
        dated = [entity for entity, *_, day in agent.ENTITIES if day]
        self.assertEqual(len(dated), 7)
        self.assertEqual(finish["windows"], dict.fromkeys(dated, "2026-12-05"))
        self.assertEqual(finish["complete"], ["Catalog_Склады"])

    def test_slow_documents_do_not_stop_goods_and_stock(self):
        """1С отдала документы медленно: товары и остатки доходят, документы ждут ночи."""
        self.onec = ChangeOneC({"Catalog_Склады": [{"Ref_Key": guid(7)}]})
        original = self.onec.get_json

        def slow(path):
            data, seconds = original(path)
            name = agent.urllib.parse.unquote(path)
            return data, (9.0 if name.startswith("Document_Возврат") else seconds)

        self.onec.get_json = slow
        code, sent, finish, err = self.changes()
        self.assertEqual((code, sent), (0, {"Catalog_Склады": [guid(7)]}))
        # Прочитано не всё: ни один документ CRM удалённым не считает.
        self.assertEqual((finish["complete"], finish["windows"]), (["Catalog_Склады"], {}))
        self.assertIn("придут ночью", err)


if __name__ == "__main__":
    unittest.main()
