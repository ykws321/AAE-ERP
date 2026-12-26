"""Запись реализации в 1С (S10): тело документа по образцу, отказы, повтор задания."""

import re
import sys
import unittest
import urllib.parse
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agent  # noqa: E402
import writer  # noqa: E402

CLIENT = "d6ebc096-ee57-11f1-9c1a-b047e9c3b29c"
OTHER = "aaaaaaaa-ee57-11f1-9c1a-b047e9c3b29c"
CONTRACT = "d6ebc097-ee57-11f1-9c1a-b047e9c3b29c"
OTHER_CONTRACT = "cccccccc-ee57-11f1-9c1a-b047e9c3b29c"
GOOD_A = "fe869a53-ee57-11f1-9c1a-b047e9c3b29c"
GOOD_B = "bbbbbbbb-ee57-11f1-9c1a-b047e9c3b29c"
UNIT = "8f5adb56-3191-11f1-9be1-b047e9c3b29c"
VAT = "e2dc3ff7-aa9b-11e8-b48e-7446a0a7d5c0"
VAT_16 = "16161616-aa9b-11e8-b48e-7446a0a7d5c0"
NEW_CLIENT = "99999999-ee57-11f1-9c1a-b047e9c3b29c"
NEW_CONTRACT = "98989898-ee57-11f1-9c1a-b047e9c3b29c"
BIN = "160440007161"
KZT = "e2dc4012-aa9b-11e8-b48e-7446a0a7d5c0"
USD = "84084084-aa9b-11e8-b48e-7446a0a7d5c0"
NOW = datetime(2026, 12, 4, 15, 30)


def sample(client=CLIENT):
    return {
        "Ref_Key": "c958d2af-ee5a-11f1-9c1a-b047e9c3b29c", "Number": "00000004761",
        "Date": "2026-12-02T14:19:43", "Posted": True, "DataVersion": "AAA=",
        "Организация_Key": "e2dc4013-aa9b-11e8-b48e-7446a0a7d5c0",
        "Склад_Key": "e93fae4c-aa9b-11e8-b48e-7446a0a7d5c0", "ВидОперации": "Товары",
        "Контрагент_Key": client, "ДоговорКонтрагента_Key": CONTRACT,
        "Грузополучатель_Key": client, "СуммаВключаетНДС": True, "СуммаДокумента": 251500,
        "Комментарий": "старый", "Склад@navigationLinkUrl": "x",
        "ВалютаДокумента_Key": KZT, "КурсВзаиморасчетов": 1, "КратностьВзаиморасчетов": "1",
        "Товары": [{
            "Ref_Key": "c958d2af-ee5a-11f1-9c1a-b047e9c3b29c", "LineNumber": "1",
            "Номенклатура_Key": GOOD_A, "ЕдиницаИзмерения_Key": UNIT, "Количество": 10,
            "Цена": 25150, "Сумма": 251500, "СтавкаНДС_Key": VAT, "СуммаНДС": 26946.43,
            "СчетУчетаБУ_Key": "e2dc403b-aa9b-11e8-b48e-7446a0a7d5c0",
            "СубконтоДоходовНУ2": GOOD_A, "КлючСвязи": "1"}],
    }  # fmt: skip


def task(**extra):
    lines = [
        {"product": GOOD_A, "quantity": "26.000", "price": "1000.00"},
        {"product": GOOD_B, "quantity": "1.5", "price": "333.33"},
    ]
    body = {"id": 7, "kind": "sale", "order": 41, "client": CLIENT, "comment": "CRM заказ №41"}
    return {**body, "lines": lines, **extra}


class BuildSale(unittest.TestCase):
    def build(self, **extra):
        return writer.build_sale(task(**extra), sample=sample(), contract=CONTRACT,
                                 units={GOOD_A: UNIT, GOOD_B: UNIT}, rates={VAT: 12},
                                 now=NOW)  # fmt: skip

    def test_head_comes_from_the_sample_and_the_task(self):
        doc = self.build()
        self.assertEqual(doc["Контрагент_Key"], CLIENT)
        self.assertEqual(doc["ДоговорКонтрагента_Key"], CONTRACT)
        self.assertEqual(doc["Склад_Key"], sample()["Склад_Key"])
        self.assertEqual(doc["Date"], "2026-12-04T15:30:00")
        self.assertIs(doc["Posted"], False)
        self.assertEqual(doc["Комментарий"], "CRM заказ №41 [crm-task-7]")
        for gone in ("Ref_Key", "Number", "DataVersion", "Склад@navigationLinkUrl"):
            self.assertNotIn(gone, doc)

    def test_lines_take_quantity_and_price_from_the_order_and_accounts_from_the_sample(self):
        doc = self.build()
        first, second = doc["Товары"]
        self.assertEqual((first["LineNumber"], first["Количество"], first["Цена"], first["Сумма"]),
                         ("1", 26.0, 1000.0, 26000.0))  # fmt: skip
        self.assertEqual(first["СуммаНДС"], 2785.71)  # 26000 × 12 / 112
        self.assertEqual(second["Сумма"], 500.0)  # 1,5 × 333,33 = 499,995 → 500,00
        self.assertEqual(second["Номенклатура_Key"], GOOD_B)
        self.assertEqual(second["СубконтоДоходовНУ2"], GOOD_B)  # субконто «товар» сменилось
        self.assertEqual(second["СчетУчетаБУ_Key"], sample()["Товары"][0]["СчетУчетаБУ_Key"])
        self.assertNotIn("Ref_Key", second)
        self.assertEqual(doc["СуммаДокумента"], 26500.0)

    def test_field_the_sample_does_not_have_is_not_invented(self):
        """Поля, которого нет в 1С, документ не шлёт: 1С отказала бы всему документу."""
        base = {k: v for k, v in sample().items() if "Взаиморасчетов" not in k}
        doc = writer.build_sale(task(), sample=base, contract=CONTRACT,
                                units={GOOD_A: UNIT, GOOD_B: UNIT}, rates={VAT: 12},
                                now=NOW)  # fmt: skip
        self.assertFalse([key for key in doc if "Взаиморасчетов" in key])

    def test_total_is_the_order_total_whatever_the_sample_says(self):
        """Клиент согласился на 100 ₸. Образец «НДС сверху» дал бы счёт на 112 ₸ (D-354)."""
        lines = [{"product": GOOD_A, "quantity": "1", "price": "100"}]
        for vat, sums in ((True, (True, 10.71)), (False, (False, 0.0))):
            base = {**sample(), "СуммаВключаетНДС": False, "УчитыватьНДС": vat}
            doc = writer.build_sale(task(lines=lines), sample=base, contract=CONTRACT,
                                    units={GOOD_A: UNIT}, rates={VAT: 12}, now=NOW)  # fmt: skip
            self.assertEqual((doc["СуммаДокумента"], doc["Товары"][0]["Сумма"]), (100.0, 100.0))
            self.assertEqual((doc["СуммаВключаетНДС"], doc["Товары"][0]["СуммаНДС"]), sums)
        # Отметки нет в образце: 1С ответит отказом на поле, которого не знает.
        base = {key: value for key, value in sample().items() if key != "СуммаВключаетНДС"}
        doc = writer.build_sale(task(lines=lines), sample=base, contract=CONTRACT,
                                units={GOOD_A: UNIT}, rates={VAT: 12}, now=NOW)  # fmt: skip
        self.assertNotIn("СуммаВключаетНДС", doc)


class FakeOneC:
    """1С в памяти: отвечает на чтения по имени сущности и запоминает созданные объекты."""

    def __init__(self, *, found=(), clients=(CLIENT,), goods=(GOOD_A, GOOD_B), samples=None,
                 contracts=None, refuse=None, bins=None, bin_filter_ignored=False,
                 base_contract=True, users=(), money=(("398", KZT), ("840", USD))):  # fmt: skip
        self.found, self.clients, self.goods = list(found), clients, goods
        self.samples = [sample()] if samples is None else samples
        self.contracts = ([{"Ref_Key": OTHER_CONTRACT, "Owner": CLIENT, "ВидДоговора": "Прочее"}]
                          if contracts is None else list(contracts))  # fmt: skip
        self.bins, self.bin_filter_ignored = dict(bins or {}), bin_filter_ignored
        self.base_contract, self.users, self.money = base_contract, users, money
        self.refuse, self.created, self.paths, self.entities = refuse, [], [], []
        self.parties, self.new_contracts = [], []
        self.posted, self.refuse_post = [], None

    def get_json(self, path):
        name, _, query = path.partition("?")
        name, query = urllib.parse.unquote(name), urllib.parse.unquote(query)
        self.paths.append((name, query))
        if name == writer.SALE and "Комментарий" in query:
            # Как 1С: условие по контрагенту работает, по тексту комментария — нет.
            rows = [row for row in self.found if row.get("client", CLIENT) in query]
        elif name == writer.PARTY and "ИдентификационныйКодЛичности eq" in query:
            rows = [{"Ref_Key": ref, "ИдентификационныйКодЛичности": code, "DeletionMark": False}
                    for code, ref in self.bins.items()
                    if self.bin_filter_ignored or f"'{code}'" in query]  # fmt: skip
        elif name == writer.PARTY:
            rows = [{"Ref_Key": c, "DeletionMark": False} for c in self.clients if c in query]
        elif name == "Catalog_Номенклатура":
            rows = [{"Ref_Key": g, "БазоваяЕдиницаИзмерения_Key": UNIT} for g in self.goods
                    if g in query]  # fmt: skip
        elif name == writer.SALE:
            rows = [
                s
                for s in self.samples
                if ("Контрагент_Key" not in query or s["Контрагент_Key"] in query)
                and ("ВалютаДокумента_Key" not in query or s["ВалютаДокумента_Key"] in query)
            ][:1]
        elif name == writer.CONTRACTS and "Owner_Key" in query:
            rows = [row for row in self.contracts if row["Owner"] in query]
        elif name == writer.CONTRACTS:
            rows = [
                {
                    "Ref_Key": CONTRACT,
                    "Description": "Договор образца",
                    "ВидДоговора": "Прочее",
                    "Организация_Key": sample()["Организация_Key"],
                    "DataVersion": "AAA=",
                    "ВалютаВзаиморасчетов_Key": USD if self.samples[0].get("usd_contract") else KZT,
                    "ВедениеВзаиморасчетов": "ПоДоговоруВЦелом",
                    "Owner_Key": OTHER,
                }
            ]
            rows = rows if self.base_contract and CONTRACT in query else []  # fmt: skip
        elif name == writer.CURRENCIES:
            rows = [{"Ref_Key": ref, "Code": code} for code, ref in self.money]
        elif name == "Catalog_СтавкиНДС":
            rows = [{"Ref_Key": key, "Ставка": rate} for key, rate in ((VAT, 12), (VAT_16, 16))
                    if key in query]  # fmt: skip
        elif name == writer.USERS:
            if self.users is None:
                raise agent.Stop("1С ответила кодом 404")
            rows = [{"Ref_Key": f"user-{i}", "Description": user[0],
                     "DeletionMark": user[1:] == (1,), "Недействителен": user[1:] == (2,)}
                    for i, user in enumerate(self.users)]  # fmt: skip
        else:
            raise AssertionError(name)
        return {"value": rows}, 0.01

    def post_json(self, path, body):
        name = urllib.parse.unquote(path).partition("?")[0]
        if "/Post()" in name:
            self.posted.append(urllib.parse.unquote(path))
            if self.refuse_post:
                raise writer.Refused("onec_refused", self.refuse_post)
            return {}
        if self.refuse:
            raise writer.Refused("onec_refused", self.refuse)
        if name == writer.PARTY:
            self.parties.append(body)
            self.bins[body["ИдентификационныйКодЛичности"]] = NEW_CLIENT
            return {"Ref_Key": NEW_CLIENT}
        if name == writer.CONTRACTS:
            self.new_contracts.append(body)
            self.contracts.append({"Ref_Key": NEW_CONTRACT, "Owner": body["Owner_Key"],
                                   "ВидДоговора": body["ВидДоговора"]})  # fmt: skip
            return {"Ref_Key": NEW_CONTRACT}
        assert name in writer.DOCS.values(), name
        self.entities.append(name)
        self.created.append(body)
        return {"Ref_Key": "11111111-2222-3333-4444-555555555555", "Number": "00000004762"}


class WriteSale(unittest.TestCase):
    def write(self, onec, **extra):
        return writer.write_document(onec, task(**extra), now=NOW, log=lambda *_: None)

    def test_creates_an_unposted_document_with_the_sample_contract(self):
        onec = FakeOneC()
        result = self.write(onec)
        self.assertEqual(result, {"ref": "11111111-2222-3333-4444-555555555555",
                                  "number": "00000004762", "posted": False})  # fmt: skip
        self.assertEqual(len(onec.created), 1)
        self.assertEqual(onec.created[0]["ДоговорКонтрагента_Key"], CONTRACT)
        self.assertIs(onec.created[0]["Posted"], False)

    def test_repeat_of_the_task_finds_the_document_and_creates_nothing(self):
        onec = FakeOneC(found=[
            {"Ref_Key": "r0", "Number": "1", "Комментарий": "Нагрузка T28", "DeletionMark": False},
            {"Ref_Key": "r1", "Number": "00000004762", "Комментарий": "CRM [crm-task-7]",
             "DeletionMark": False}])  # fmt: skip
        self.assertEqual(self.write(onec), {"ref": "r1", "number": "00000004762",
                                            "posted": False})  # fmt: skip
        self.assertEqual(onec.created, [])

    def test_document_of_another_task_does_not_count(self):
        onec = FakeOneC(found=[{"Ref_Key": "r9", "Number": "9", "Комментарий": "[crm-task-77]",
                                "DeletionMark": False}])  # fmt: skip
        self.write(onec)
        self.assertEqual(len(onec.created), 1)

    def test_document_marked_for_deletion_does_not_count_as_done(self):
        onec = FakeOneC(found=[{"Ref_Key": "r1", "Number": "1", "Комментарий": "[crm-task-7]",
                                "DeletionMark": True}])  # fmt: skip
        self.write(onec)
        self.assertEqual(len(onec.created), 1)

    def test_sample_in_dollars_never_makes_a_dollar_document(self):
        """Последняя реализация — экспорт в долларах: заказ в тенге стал бы долларовым (D-353)."""
        export = {**sample(OTHER), "ВалютаДокумента_Key": USD, "КурсВзаиморасчетов": 520}
        onec = FakeOneC(samples=[export, sample(OTHER)])
        self.write(onec)
        doc = onec.created[0]
        self.assertEqual((doc["ВалютаДокумента_Key"], doc["КурсВзаиморасчетов"],
                          doc["КратностьВзаиморасчетов"]), (KZT, 1, "1"))  # fmt: skip
        with self.assertRaises(writer.Refused) as refused:
            self.write(FakeOneC(samples=[export]))
        self.assertEqual(refused.exception.code, "no_sample")
        with self.assertRaises(writer.Refused) as refused:
            self.write(FakeOneC(money=[("840", USD)]))
        self.assertIn("398", refused.exception.text)

    def test_document_in_tenge_with_a_dollar_contract_is_not_a_sample(self):
        """Документ в тенге, договор в долларах: курс образца устарел, договор берём в тенге."""
        own = {**sample(), "КурсВзаиморасчетов": 520, "usd_contract": True}
        contracts = [
            {"Ref_Key": NEW_CONTRACT, "Owner": CLIENT, "ВидДоговора": "СПокупателем",
             "ВалютаВзаиморасчетов_Key": USD},
            {"Ref_Key": OTHER_CONTRACT, "Owner": CLIENT, "ВидДоговора": "Прочее",
             "ВалютаВзаиморасчетов_Key": KZT},
        ]  # fmt: skip
        onec = FakeOneC(samples=[own], contracts=contracts)
        self.write(onec)
        self.assertEqual(onec.created[0]["ДоговорКонтрагента_Key"], OTHER_CONTRACT)
        self.assertEqual(onec.created[0]["КурсВзаиморасчетов"], 1)
        onec = FakeOneC(samples=[own], contracts=contracts[:1])  # договор только в долларах
        self.write(onec)
        self.assertEqual(onec.new_contracts[0]["ВалютаВзаиморасчетов_Key"], KZT)

    def test_sample_of_another_client_takes_the_client_contract(self):
        onec = FakeOneC(samples=[sample(client=OTHER)])
        self.write(onec)
        self.assertEqual(onec.created[0]["ДоговорКонтрагента_Key"], OTHER_CONTRACT)
        self.assertEqual(onec.created[0]["Контрагент_Key"], CLIENT)

    def test_papers_of_the_last_sale_stay_with_it(self):
        old = sample()
        papers = {"ДоверенностьНомер": "15", "ДоверенностьДата": "2026-11-01T00:00:00",
                  "ДоверенностьВыдана": "ТОО «Кафе»", "ДоверенностьЛицо": "Ким А.",
                  "АдресДоставки": "Абая 1", "НомерДокументаГЗ": "7",
                  "ДатаДокументаГЗ": "2026-11-01T00:00:00", "ПереченьДокументации": "сертификат",
                  "ДатаНачалаОтчетногоПериода": "2026-11-01T00:00:00",
                  "ДатаОкончанияОтчетногоПериода": "2026-11-30T00:00:00",
                  "РучнаяКорректировка": True, "Автор_Key": "кто-то"}  # fmt: skip
        onec = FakeOneC(samples=[{**old, **papers}])
        self.write(onec)
        self.assertEqual(set(papers) & set(onec.created[0]), set())
        self.assertEqual(onec.created[0]["Склад_Key"], old["Склад_Key"])

    def test_vat_of_last_year_gives_way_to_the_rate_of_today(self):
        # Клиент брал в 2025 году с 12 %. С 2026 года ставка 16 %: так продают остальным.
        old = {**sample(), "Date": "2025-12-20T10:00:00", "УчитыватьНДС": False}
        now = sample(client=OTHER)
        now["Товары"] = [{**now["Товары"][0], "Номенклатура_Key": good, "СтавкаНДС_Key": rate,
                          "СчетУчетаБУ_Key": "чужой счёт"}
                         for good, rate in ((GOOD_B, VAT), (GOOD_A, VAT_16))]  # fmt: skip
        now["УчитыватьНДС"] = True
        lines = [{"product": GOOD_A, "quantity": "1", "price": "116"}]
        onec = FakeOneC(samples=[now, old])
        self.write(onec, lines=lines)
        made = onec.created[0]
        self.assertEqual(made["Товары"][0]["СтавкаНДС_Key"], VAT_16)
        self.assertEqual(made["Товары"][0]["СуммаНДС"], 16.0)
        self.assertIs(made["УчитыватьНДС"], True)
        # Остальное — от прошлой накладной этого клиента: договор и счета.
        self.assertEqual(made["ДоговорКонтрагента_Key"], CONTRACT)
        self.assertEqual(made["Товары"][0]["СчетУчетаБУ_Key"],
                         old["Товары"][0]["СчетУчетаБУ_Key"])  # fmt: skip
        # Прошлая накладная клиента этого года — его ставка остаётся.
        onec = FakeOneC(samples=[now, sample()])
        self.write(onec, lines=lines)
        self.assertEqual(onec.created[0]["Товары"][0]["СтавкаНДС_Key"], VAT)

    def test_vat_of_a_new_good_is_the_first_line_of_the_latest_sale(self):
        old = {**sample(), "Date": "2025-12-20T10:00:00"}
        now = sample(client=OTHER)
        now["Товары"] = [{**now["Товары"][0], "Номенклатура_Key": GOOD_B, "СтавкаНДС_Key": VAT_16}]
        onec = FakeOneC(samples=[now, old])
        self.write(onec)
        self.assertEqual({row["СтавкаНДС_Key"] for row in onec.created[0]["Товары"]}, {VAT_16})

    def test_responsible_is_the_manager_of_the_order(self):
        old = {**sample(), "Ответственный_Key": "прошлый"}
        cases = [
            ((("Пак Анна",), ("Ким Олег",)), "Анна Пак", "user-0"),
            ((("Ким О.",), ("Пак А.",)), "Анна Пак", "user-1"),
            ((("Анна",), ("Бухгалтер",)), "Анна Пак", "user-0"),
            ((("Семён Пак",),), "Семен Пак", "user-0"),
            ((("Пак Асем",),), "Әсем Пак", "user-0"),  # в 1С имя набрано русскими буквами
            ((("Айнұр Қим",),), "Айнур Ким", "user-0"),
            ((("Пак Анна", 1), ("Анна Пак", 2), ("Пак Анна",)), "Анна Пак", "user-2"),
            ((("Анна",), ("Пак Анна",)), "Анна Пак", "user-1"),  # полное имя сильнее
            ((("Анна Пак",), ("Пак Анна",)), "Анна Пак", "прошлый"),  # двое: не угадываем
            ((("Анна Ким",), ("А.",), ("",)), "Анна Пак", "прошлый"),
            ((("Ким Олег",),), "Анна Пак", "прошлый"),  # один пользователь — ещё не менеджер
            ((("Пак Анна",),), "", "прошлый"),
            (None, "Анна Пак", "прошлый"),  # справочника нет в публикации OData
        ]
        for users, name, wanted in cases:
            with self.subTest(users=users, name=name):
                onec = FakeOneC(samples=[old], users=users)
                self.write(onec, manager=name)
                self.assertEqual(onec.created[0]["Ответственный_Key"], wanted)

    def test_letters_are_the_same_as_on_the_server(self):
        """Коннектор стоит отдельно и держит свою копию таблицы букв: она равна серверной."""
        text = Path(__file__).resolve().parents[2] / "backend" / "config" / "text.py"
        pair = re.search(r'KAZAKH = \("(.+?)", "(.+?)"\)', text.read_text(encoding="utf-8"))
        self.assertEqual(writer.FOLD, str.maketrans(*pair.groups()))

    def test_refusals_name_the_reason(self):
        cases = [
            (FakeOneC(clients=()), "client_not_in_onec"),
            (FakeOneC(goods=(GOOD_A,)), "product_not_in_onec"),
            (FakeOneC(samples=[]), "no_sample"),
            (
                FakeOneC(samples=[sample(client=OTHER)], contracts=(), base_contract=False),
                "no_contract",
            ),
            (FakeOneC(refuse="Период закрыт"), "onec_refused"),
        ]
        for onec, code in cases:
            with self.subTest(code=code), self.assertRaises(writer.Refused) as caught:
                self.write(onec)
            self.assertEqual(caught.exception.code, code)
            self.assertEqual(onec.created, [])

    def test_not_a_guid_never_reaches_the_address(self):
        with self.assertRaises(writer.Refused):
            self.write(FakeOneC(), client="x' or 1 eq 1")


class NewClient(unittest.TestCase):
    """S92 (A-027): клиента нет в 1С — поиск по БИН, иначе новый контрагент без дублей."""

    def write(self, onec, task_id=7, **extra):
        body = task(id=task_id, client="", client_new={"bin": BIN, "name": " ТОО  Ромашка "})
        return writer.write_document(onec, {**body, **extra}, now=NOW, log=lambda *_: None)

    def test_new_client_gets_a_party_a_contract_and_the_document(self):
        onec = FakeOneC(samples=[sample(client=OTHER)], contracts=())
        result = self.write(onec)
        self.assertEqual(onec.parties, [{
            "Description": "ТОО Ромашка", "НаименованиеПолное": "ТОО Ромашка",
            "ИдентификационныйКодЛичности": BIN, "ЮрФизЛицо": "ЮрЛицо",
            "Комментарий": "Создан CRM [crm-task-7]"}])  # fmt: skip
        contract = onec.new_contracts[0]
        self.assertEqual((contract["Owner_Key"], contract["Description"], contract["ВидДоговора"]),
                         (NEW_CLIENT, "Без договора", "Прочее"))  # fmt: skip
        self.assertNotIn("DataVersion", contract)
        self.assertEqual(contract["Организация_Key"], sample()["Организация_Key"])
        doc = onec.created[0]
        self.assertEqual(
            (doc["Контрагент_Key"], doc["Грузополучатель_Key"], doc["ДоговорКонтрагента_Key"]),
            (NEW_CLIENT, NEW_CLIENT, NEW_CONTRACT),
        )
        self.assertEqual(result["client"], NEW_CLIENT)

    def test_sole_trader_is_a_person_in_1c(self):
        """ИИН, а не БИН: контрагент — физлицо, а «ИП» в имени ставит ему отметку ИП."""
        for name, mark in (("ИП Ахметов", {writer.SOLE_TRADER: True}), ("Ипполитов А.", {})):
            onec = FakeOneC(samples=[sample(client=OTHER)], contracts=())
            with self.subTest(name=name):
                self.write(onec, client_new={"bin": "901332300125", "name": name})
                self.assertEqual(onec.parties, [{
                    "Description": name, "НаименованиеПолное": name,
                    "ИдентификационныйКодЛичности": "901332300125", "ЮрФизЛицо": "ФизЛицо",
                    "Комментарий": "Создан CRM [crm-task-7]", **mark}])  # fmt: skip

    def test_two_tasks_of_one_bin_make_one_party(self):
        onec = FakeOneC(samples=[sample(client=OTHER)], contracts=())
        self.write(onec, task_id=7)
        second = self.write(onec, task_id=8)
        self.assertEqual((len(onec.parties), len(onec.new_contracts), len(onec.created)), (1, 1, 2))
        self.assertEqual(second["client"], NEW_CLIENT)

    def test_party_with_the_bin_is_found_and_nothing_is_created(self):
        onec = FakeOneC(bins={BIN: OTHER}, samples=[sample(client=OTHER)])
        result = self.write(onec)
        self.assertEqual((onec.parties, onec.new_contracts), ([], []))
        self.assertEqual(onec.created[0]["ДоговорКонтрагента_Key"], CONTRACT)
        self.assertEqual(result["client"], OTHER)

    def test_party_of_another_bin_does_not_count_when_1c_drops_the_filter(self):
        onec = FakeOneC(bins={"111111111111": OTHER}, bin_filter_ignored=True,
                        samples=[sample(client=OTHER)], contracts=())  # fmt: skip
        self.assertEqual(self.write(onec)["client"], NEW_CLIENT)
        self.assertEqual(len(onec.parties), 1)

    def test_client_without_a_good_bin_is_refused_before_any_query(self):
        for bad in ("", "12345", "16044000716x", "160440007161' or 1 eq 1"):
            onec = FakeOneC()
            with self.subTest(bin=bad), self.assertRaises(writer.Refused) as caught:
                self.write(onec, client_new={"bin": bad, "name": "ТОО"})
            self.assertEqual(caught.exception.code, "client_not_in_onec")
            self.assertEqual((onec.paths, onec.parties), ([], []))

    def test_known_client_result_has_no_client_field(self):
        self.assertNotIn("client", writer.write_document(FakeOneC(), task(), now=NOW,
                                                     log=lambda *_: None))  # fmt: skip


class Contract(unittest.TestCase):
    """Договор: покупателя, потом «Прочее»; договор поставщика не годится — новый договор."""

    def contract(self, kinds):
        rows = [{"Ref_Key": f"{n}0000000-ee57-11f1-9c1a-b047e9c3b29c", "Owner": CLIENT,
                 "ВидДоговора": kind} for n, kind in enumerate(kinds, start=1)]  # fmt: skip
        onec = FakeOneC(samples=[sample(client=OTHER)], contracts=rows)
        writer.write_document(onec, task(), now=NOW, log=lambda *_: None)
        return onec.created[0]["ДоговорКонтрагента_Key"][:1], onec.new_contracts

    def test_buyer_contract_wins_then_other_then_a_new_one(self):
        self.assertEqual(self.contract(["СПоставщиком", "Прочее", "СПокупателем"]), ("3", []))
        self.assertEqual(self.contract(["СПоставщиком", "Прочее"]), ("2", []))
        self.assertEqual(self.contract(["СПокупателем", "Прочее"]), ("1", []))
        first, made = self.contract(["СПоставщиком"])
        self.assertEqual((first, len(made)), ("9", 1))


class Guard:
    def __init__(self, until=None, fail=False):
        self.until, self.fail, self.calls = until, fail, 0

    def closed_until(self):
        self.calls += 1
        if self.fail:
            raise OSError("COM")
        return self.until


class ClosedPeriod(unittest.TestCase):
    """S91 (A-034): документ на дату не позже даты запрета 1С не создаётся."""

    def write(self, onec, guard, **extra):
        return writer.write_document(onec, task(**extra), now=NOW, log=lambda *_: None, guard=guard)

    def test_date_inside_the_closed_period_is_refused_before_any_write(self):
        for until in (NOW.date(), NOW.date() + timedelta(days=3)):
            onec = FakeOneC()
            with self.subTest(until=until), self.assertRaises(writer.Refused) as caught:
                self.write(onec, Guard(until))
            self.assertEqual(caught.exception.code, "closed_period")
            self.assertIn(f"{until:%d.%m.%Y}", caught.exception.text)
            self.assertEqual((onec.created, onec.parties, onec.new_contracts), ([], [], []))

    def test_open_period_no_ban_or_a_com_failure_let_the_document_through(self):
        for guard in (Guard(NOW.date() - timedelta(days=1)), Guard(None), Guard(fail=True), None):
            onec = FakeOneC()
            with self.subTest(guard=guard):
                self.write(onec, guard)
                self.assertEqual(len(onec.created), 1)

    def test_repeat_finds_its_document_even_in_a_closed_period(self):
        onec = FakeOneC(found=[{"Ref_Key": "r1", "Number": "5", "Комментарий": "[crm-task-7]",
                                "DeletionMark": False}])  # fmt: skip
        guard = Guard(NOW.date())
        self.assertEqual(self.write(onec, guard)["ref"], "r1")
        self.assertEqual(guard.calls, 0)


class PostMode(unittest.TestCase):
    """Режим «CRM проводит» (A-022): документ проводится сразу; отказ — без проведения."""

    def write(self, onec, **extra):
        return writer.write_document(onec, task(post=True, **extra), now=NOW, log=lambda *_: None)

    def test_new_document_is_posted(self):
        onec = FakeOneC()
        self.assertIs(self.write(onec)["posted"], True)
        self.assertEqual(len(onec.posted), 1)
        self.assertIn("11111111-2222-3333-4444-555555555555", onec.posted[0])

    def test_refused_posting_keeps_the_document_and_names_the_reason(self):
        onec = FakeOneC()
        onec.refuse_post = "Недостаточно товара на складе"
        result = self.write(onec)
        self.assertEqual((result["posted"], result["text"]),
                         (False, "Недостаточно товара на складе"))  # fmt: skip
        self.assertEqual(len(onec.created), 1)

    def test_repeat_posts_an_unposted_document_once(self):
        draft = {"Ref_Key": "aaaaaaaa-1111-2222-3333-444444444444", "Number": "5",
                 "Комментарий": "[crm-task-7]", "Posted": False, "DeletionMark": False}  # fmt: skip
        onec = FakeOneC(found=[draft])
        self.assertIs(self.write(onec)["posted"], True)
        posted = FakeOneC(found=[{**draft, "Posted": True}])
        self.assertIs(self.write(posted)["posted"], True)
        self.assertEqual((onec.created, posted.posted), ([], []))

    def test_draft_mode_never_posts(self):
        onec = FakeOneC()
        writer.write_document(onec, task(), now=NOW, log=lambda *_: None)
        self.assertEqual(onec.posted, [])


BANK = "77777777-ee57-11f1-9c1a-b047e9c3b29c"
BANK_LAST = "66666666-ee57-11f1-9c1a-b047e9c3b29c"
EMPTY = "00000000-0000-0000-0000-000000000000"


class BillOneC(FakeOneC):
    """1С со счетами на оплату: прошлые счета, карточка организации и ответы «нет в публикации»."""

    def __init__(self, *, bills=(), main=BANK, hidden=(), status=404, **extra):
        super().__init__(**extra)
        self.bills, self.main, self.hidden, self.status = list(bills), main, hidden, status

    def get_json(self, path):
        name, _, query = path.partition("?")
        name, query = urllib.parse.unquote(name), urllib.parse.unquote(query)
        if name in self.hidden:
            raise agent.Stop(f"1С ответила кодом {self.status}", status=self.status)
        if name == writer.BILL:
            self.paths.append((name, query))
            tagged = "Комментарий" in query
            rows = [row for row in self.bills if (row.get("client", CLIENT) in query) or not tagged]
            return {"value": rows if tagged else rows[:1]}, 0.01
        if name == writer.COMPANIES:
            self.paths.append((name, query))
            return {"value": [{"Ref_Key": "o", "ОсновнойБанковскийСчет_Key": self.main}]}, 0.01
        return super().get_json(path)


class WriteBill(unittest.TestCase):
    """Счёт на оплату (T88): документ своего вида, банк компании, отказы не роняют обмен."""

    def write(self, onec, **extra):
        return writer.write_document(onec, task(kind="bill", **extra), now=NOW,
                                     log=lambda *_: None)  # fmt: skip

    def test_bill_goes_to_its_own_document_with_its_own_fields(self):
        onec = BillOneC()
        done = self.write(onec, manager="Анна Пак")
        doc = onec.created[0]
        self.assertEqual((onec.entities, done["posted"]), ([writer.BILL], False))
        self.assertEqual(set(doc) - set(writer.BILL_HEAD), {
            "Товары", "СтруктурнаяЕдиница", "СтруктурнаяЕдиница_Type", "КодНазначенияПлатежа",
        })  # fmt: skip
        self.assertLessEqual(set(doc["Товары"][0]), set(writer.BILL_LINE))
        self.assertEqual((doc["Контрагент_Key"], doc["СуммаДокумента"], doc["Комментарий"]),
                         (CLIENT, 26500.0, "CRM заказ №41 [crm-task-7]"))  # fmt: skip
        first = doc["Товары"][0]
        self.assertEqual((first["Количество"], first["Цена"], first["Сумма"], first["СуммаНДС"]),
                         (26.0, 1000.0, 26000.0, 2785.71))  # fmt: skip

    def test_bank_is_the_main_account_of_the_company(self):
        last = {"СтруктурнаяЕдиница": BANK_LAST, "СтруктурнаяЕдиница_Type": writer.BANK_TYPE,
                "КодНазначенияПлатежа": "710"}  # fmt: skip
        onec = BillOneC(bills=[last])
        self.write(onec)
        doc = onec.created[0]
        self.assertEqual((doc["СтруктурнаяЕдиница"], doc["СтруктурнаяЕдиница_Type"],
                          doc["КодНазначенияПлатежа"]),
                         (BANK, writer.BANK_TYPE, "710"))  # fmt: skip

    def test_without_the_main_account_the_bank_of_the_last_bill_is_used(self):
        last = {"СтруктурнаяЕдиница": BANK_LAST, "СтруктурнаяЕдиница_Type": writer.BANK_TYPE}
        onec = BillOneC(bills=[last], main=EMPTY)
        self.write(onec)
        self.assertEqual(onec.created[0]["СтруктурнаяЕдиница"], BANK_LAST)

    def test_no_account_at_all_is_a_refusal(self):
        cash = {"СтруктурнаяЕдиница": BANK_LAST,
                "СтруктурнаяЕдиница_Type": "StandardODATA.Catalog_Кассы"}  # fmt: skip
        for bills in ([], [cash]):
            onec = BillOneC(bills=bills, main=EMPTY)
            with self.assertRaises(writer.Refused) as caught:
                self.write(onec)
            self.assertEqual((caught.exception.code, onec.created), ("no_bank_account", []))

    def test_repeat_of_the_task_finds_its_bill(self):
        mine = {"Ref_Key": "r", "Number": "15", "Posted": False, "DeletionMark": False,
                "Комментарий": "CRM заказ №41 [crm-task-7]"}  # fmt: skip
        onec = BillOneC(bills=[mine])
        self.assertEqual(self.write(onec), {"ref": "r", "number": "15", "posted": False})
        self.assertEqual(onec.created, [])

    def test_a_waybill_of_the_same_task_number_is_not_the_bill(self):
        waybill = {"Ref_Key": "w", "Number": "9", "Комментарий": "[crm-task-7]"}
        onec = BillOneC(found=[waybill])
        self.assertNotEqual(self.write(onec)["ref"], "w")
        self.assertEqual(len(onec.created), 1)

    def test_unpublished_object_refuses_the_bill_and_the_exchange_goes_on(self):
        for name in (writer.BILL, writer.COMPANIES):
            for status in (400, 404):
                onec = BillOneC(hidden=(name,), status=status)
                crm = FakeCrm([task(id=1, kind="bill"), task(id=2)])
                writer.run_writes(onec, crm, log=lambda *_: None)
                self.assertEqual(crm.posts[0][1]["error"], "bill_not_published")
                self.assertIn(name, crm.posts[0][1]["text"])
                self.assertIn("ref", crm.posts[1][1])

    def test_lost_connection_is_not_a_refusal(self):
        onec = BillOneC(hidden=(writer.BILL,), status=0)
        crm = FakeCrm([task(kind="bill")])
        with self.assertRaises(agent.Stop):
            writer.run_writes(onec, crm, log=lambda *_: None)
        self.assertEqual(crm.posts, [])


class FakeCrm:
    def __init__(self, tasks, more=()):
        self.passes, self.posts = [tasks, *more], []

    def get(self, path):
        assert path == "tasks"
        return {"tasks": self.passes.pop(0)}

    def post(self, path, body):
        self.posts.append((path, body))
        return {}


class RunWrites(unittest.TestCase):
    def test_each_task_gets_a_result_and_a_refusal_does_not_stop_the_rest(self):
        crm = FakeCrm([task(id=1, client=OTHER), task(id=2)])
        count = writer.run_writes(FakeOneC(), crm, log=lambda *_: None)
        self.assertEqual(count, 2)
        self.assertEqual(crm.posts[0][0], "tasks/1")
        self.assertEqual(crm.posts[0][1]["error"], "client_not_in_onec")
        self.assertEqual(crm.posts[1], ("tasks/2", {"ref": "11111111-2222-3333-4444-555555555555",
                                                    "number": "00000004762",
                                                    "posted": False}))  # fmt: skip

    def test_new_document_is_printed_in_the_same_run(self):
        class Machine:
            def closed_until(self):
                return None

            def pdf(self, ref, doc):
                return f"%PDF {ref} {doc}".encode()

        paper = {"id": 1, "kind": "print", "doc": "bill", "ref": "R", "number": "15"}
        crm = FakeCrm([task(id=1, kind="bill")], more=[[paper]])
        count = writer.run_writes(BillOneC(), crm, log=lambda *_: None, printer=Machine())
        self.assertEqual((count, [path for path, _ in crm.posts]), (2, ["tasks/1", "tasks/1/file"]))
        self.assertEqual(crm.posts[1][1]["name"], "Счёт на оплату 15.pdf")

    def test_nothing_new_or_no_printer_asks_the_crm_once(self):
        refused = [task(id=1, client=OTHER)]
        for tasks, printer in ((refused, object()), ([task(id=2)], None)):
            crm = FakeCrm(tasks)  # второй запрос заданий упал бы: ответов больше нет
            writer.run_writes(FakeOneC(), crm, log=lambda *_: None, printer=printer)
            self.assertEqual(len(crm.posts), 1)


class LookSale(unittest.TestCase):
    """Накладная, которую бухгалтерия исправляет в 1С (T82): состав уходит в CRM."""

    REF = "c958d2af-ee5a-11f1-9c1a-b047e9c3b29c"

    def look(self, doc, ref=REF):
        paths = []

        class Onec:
            def get_json(self, path):
                paths.append(urllib.parse.unquote(path))
                return {"value": [] if doc is None else [doc]}, 0.1

        crm = FakeCrm([{"id": 5, "kind": "look", "ref": ref}, task(id=6, client="нет")])
        writer.run_writes(Onec(), crm, log=lambda *_: None)
        self.assertEqual(crm.posts[-1][0], "tasks/6")  # следующее задание не ждёт
        return paths[0] if paths else "", crm.posts[:-1]

    def test_lines_go_in_base_units(self):
        """Бухгалтер набрал 2 мешка по 25 кг: для CRM это 50 кг по цене за кг."""
        doc = {"Ref_Key": self.REF, "DeletionMark": False, "Товары": [
            {"Номенклатура_Key": GOOD_A, "Количество": 2, "Коэффициент": 25, "Цена": 25150},
            {"Номенклатура_Key": GOOD_B, "Количество": 1.5, "Цена": 333.33}],
            "Услуги": []}  # fmt: skip
        path, posts = self.look(doc)
        self.assertIn(f"Ref_Key eq guid'{self.REF}'", path)
        self.assertEqual(posts, [("tasks/5/look", {"gone": False, "lines": [
            {"product": GOOD_A, "quantity": "50", "price": "1006.00"},
            {"product": GOOD_B, "quantity": "1.5", "price": "333.33"}]})])  # fmt: skip

    def test_a_service_is_a_line_too(self):
        doc = {"Ref_Key": self.REF, "Товары": None,
               "Услуги": [{"Номенклатура_Key": GOOD_B, "Количество": 1, "Цена": 5000}]}  # fmt: skip
        self.assertEqual(self.look(doc)[1][0][1]["lines"],
                         [{"product": GOOD_B, "quantity": "1", "price": "5000.00"}])  # fmt: skip

    def test_deleted_or_lost_document_is_gone(self):
        for doc in (None, {"Ref_Key": self.REF, "DeletionMark": True, "Товары": []}):
            self.assertEqual(self.look(doc)[1], [("tasks/5/look", {"gone": True})])

    def test_a_strange_ref_never_reaches_1c(self):
        path, posts = self.look({}, ref="x' or 1 eq 1 or Ref_Key eq guid'")
        self.assertEqual(posts, [])
        self.assertNotIn("1 eq 1", path)


class AgentPost(unittest.TestCase):
    def test_1c_error_text_reaches_the_refusal(self):
        onec = agent.OneC("http://localhost/InfoBase/odata/standard.odata", "u", "p")
        body = '{"odata.error":{"code":"-1","message":{"lang":"ru","value":"Ошибка проведения"}}}'
        onec.http.request = lambda *a, **k: (400, {}, body.encode())
        with self.assertRaises(writer.Refused) as caught:
            onec.post_json("x", {})
        self.assertIn("Ошибка проведения", caught.exception.text)


if __name__ == "__main__":
    unittest.main()
