"""Сверка номеров клиентов: номер в файле и в истории ветки найден, пустая база — не «чисто»."""

import ast
import re
import subprocess
import sys
import tempfile
import unittest
import warnings
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import client_leak  # noqa: E402

# Номер собран из частей: целиком его в файле нет, сверка настоящей базой его не ищет.
REAL = "701" + "5550123"
CARD = "705" + "5550166"
ABROAD = "4915" + "55501234"
ROWS = f"phone\t7{REAL}\nphone\t+7 (702) 555-0{'177'}\nname\tКондитерская Луна\nname\tДемо: Кафе\n"


class NumbersTest(unittest.TestCase):
    def found(self, text):
        return [digits for _, digits in client_leak.numbers(text, {REAL, ABROAD})]

    def test_every_way_to_write_a_number(self):
        a, b, c, d = REAL[:3], REAL[3:6], REAL[6:8], REAL[8:]
        for text in (
            f"+7{REAL}",
            f"8{REAL}",
            REAL,
            f"+7 {a} {b} {c} {d}",
            f"8 ({a}) {b}-{c}-{d}",
            f"7\u00a0{a}\u00a0{b}\u00a0{c}\u00a0{d}",
            f"+7.{a}.{b}.{c}.{d}",
            f"8/{a}/{b}{c}{d}",
            f"+7 {a} – {b} — {c}\u2011{d}",
            f"+7\t{a}\u202f{b}\u2009{c}{d}",
            f"7_{a}_{b}_{c}_{d}",
            f"+7\\u00a0{a}\\u202f{b}\\u00a0{c}{d}",
            f"wa.me/7%20{a}%20{b}%20{c}{d}",
            f"+7&nbsp;{a}&nbsp;{b}{c}{d}",
        ):
            self.assertEqual(self.found(f"тел: {text}, утром"), [REAL], text)

    def test_neighbour_numbers_do_not_hide_a_client(self):
        self.assertEqual(self.found(f"заказ 12, 7{REAL}, 10 шт"), [REAL])
        self.assertEqual(self.found(f"2026-12-22 7{REAL} 15"), [REAL])

    def test_number_of_another_country(self):
        self.assertEqual(self.found(f"+{ABROAD[:2]} {ABROAD[2:5]} {ABROAD[5:]}"), [ABROAD])

    def test_longer_codes_and_other_people_are_not_clients(self):
        self.assertEqual(self.found(f"1{REAL}"), [])
        self.assertEqual(self.found(f"{REAL}4"), [])
        self.assertEqual(self.found(f"{REAL[:3]} слово {REAL[3:]}"), [])
        self.assertEqual(self.found("+7 701 000 00 02, 77011112233, 77001234567"), [])

    def test_rows_of_the_base(self):
        phones, names, unread = client_leak.known(
            ROWS
            + f"phone\t7{REAL}@c.us\nphone\t{ABROAD}@s.whatsapp.net\nphone\t\n"
            + f"phone\t7{REAL}-1700000000@g.us\nphone\t{REAL}{REAL}@lid\n"
            + "phone\tann7015550@mail.kz\nphone\tАнна 5\nphone\t112\nname\tИра\n"
            + "phone\t+7 701 000 00 02\n"
            + f'card\t{{"contacts": [{{"phones": ["+7{CARD}"]}}]}}\n'
        )
        self.assertEqual(phones, {REAL, "7025550" + "177", ABROAD, CARD})
        self.assertEqual(names, {"Кондитерская Луна"})
        self.assertEqual(unread, 0)
        self.assertEqual(client_leak.known("phone\t701-555-0\n")[2], 1)

    def test_every_phone_field_of_the_models_is_read(self):
        # Поля, где лежит не номер клиента: чат Telegram сотрудника.
        others = {("telegram_link", "chat_id")}
        read = {
            (table, column.split("::")[0])
            for tables in (client_leak.PHONES, client_leak.CARDS)
            for table, columns in tables.items()
            for column in columns
        }
        found = set()
        for path in (client_leak.ROOT / "backend" / "apps").glob("*/models.py"):
            for model in ast.parse(path.read_text(encoding="utf-8")).body:
                if not isinstance(model, ast.ClassDef):
                    continue
                for line in model.body:
                    name = line.targets[0].id if isinstance(line, ast.Assign) else ""
                    kind = ast.unparse(line).partition("(")[0]
                    if re.search(r"phone|whatsapp|chat_id|^contact$|^card$", name) and re.search(
                        r"\.(Char|Text|JSON)Field$", kind
                    ):
                        found.add((f"{path.parent.name}_{model.name.lower()}", name))
        self.assertGreaterEqual(len(found), 9)
        self.assertEqual(found - others, read)


class CheckTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.git("init", "-q", "-b", "main")
        self.commit("a.txt", "нет номеров\n")
        self.git("branch", "base")

    def tearDown(self):
        self.temp.cleanup()

    def git(self, *args):
        who = ("-c", "user.name=t", "-c", "user.email=t@example.test")
        subprocess.run(["git", *who, *args], cwd=self.root, check=True, capture_output=True)

    def write(self, name, text):
        (self.root / name).write_text(text, encoding="utf-8", newline="")

    def commit(self, name, text):
        self.write(name, text)
        self.git("add", name)
        self.git("commit", "-q", "-m", "правка")

    def check(self, rows=ROWS):
        lines, code = client_leak.check(self.root, rows, "base")
        return "\n".join(lines), code

    def test_clean_repository_counts_what_it_saw(self):
        (self.root / "photo.png").write_bytes(b"\x89PNG\xff\xfe")
        report, code = self.check()
        self.assertEqual(code, 0)
        self.assertIn("Номеров в базе: 2, имён: 1. Файлов: 1, медиа: 1, не прочитано: 0.", report)

    def test_empty_base_is_not_a_zero(self):
        report, code = self.check("name\tКондитерская Луна\n")
        self.assertEqual(code, 1)
        self.assertIn("сверять не с чем", report)

    def test_number_in_a_file_fails_and_stays_hidden(self):
        self.write("новый.md", f"1\n2 +7{REAL}\n")
        report, code = self.check()
        self.assertEqual(code, 1)
        self.assertIn("НОМЕР новый.md:2 — 701…23", report)
        self.assertNotIn(REAL, report)

    def test_number_in_another_encoding_is_read(self):
        for name, data in (
            ("cp1251.csv", f"Луна;7{REAL}".encode("cp1251")),
            ("utf16.csv", f"Луна;7{REAL}".encode("utf-16")),
        ):
            (self.root / name).write_bytes(data)
            report, code = self.check()
            self.assertEqual(code, 1, name)
            self.assertIn(f"НОМЕР {name}:1", report)
            (self.root / name).unlink()

    def test_number_inside_a_workbook_is_read(self):
        with zipfile.ZipFile(self.root / "прайс.xlsx", "w") as box:
            box.writestr("xl/sharedStrings.xml", f"<si><t>7{REAL}</t></si>")
        report, code = self.check()
        self.assertEqual(code, 1)
        self.assertIn("НОМЕР прайс.xlsx", report)

    def test_number_cut_by_the_markup_of_a_document_is_read(self):
        a, b, c = REAL[:2], REAL[2:6], REAL[6:]
        run = '</w:t></w:r>\n  <w:r><w:rPr><w:b/></w:rPr><w:t xml:space="preserve">'
        with zipfile.ZipFile(self.root / "письмо.docx", "w") as box:
            box.writestr("word/document.xml", f"<w:p><w:r><w:t>+7{a}{run}{b}{run}{c}</w:t></w:p>")
        report, code = self.check()
        self.assertEqual(code, 1)
        self.assertIn("НОМЕР письмо.docx", report)

    def test_number_inside_a_tag_is_read(self):
        with zipfile.ZipFile(self.root / "письмо.docx", "w") as box:
            box.writestr("word/_rels/a.rels", f'<Relationship Target="https://wa.me/7{REAL}"/>')
        report, code = self.check()
        self.assertEqual(code, 1)
        self.assertIn("НОМЕР письмо.docx", report)

    def test_both_parts_with_the_same_name_are_read(self):
        with warnings.catch_warnings(), zipfile.ZipFile(self.root / "a.zip", "w") as box:
            warnings.simplefilter("ignore")
            box.writestr("a.txt", f"7{REAL}")
            box.writestr("a.txt", "чисто")
        report, code = self.check()
        self.assertEqual(code, 1)
        self.assertIn("НОМЕР a.zip", report)

    def test_name_of_a_removed_file_stays_in_the_history(self):
        name = f"скрин 7{REAL}.png"
        (self.root / name).write_bytes(b"\x89PNG\0")
        self.git("add", name)
        self.git("commit", "-q", "-m", "файл")
        self.git("rm", "-q", name)
        self.git("commit", "-q", "-m", "убрано")
        report, code = self.check()
        self.assertEqual(code, 1)
        self.assertIn("НОМЕР в имени файла — 701…23", report)
        self.assertNotIn(REAL, report)

    def test_unread_part_of_an_archive_is_not_clean(self):
        with zipfile.ZipFile(self.root / "копия.zip", "w") as box:
            box.writestr("папка/", "")
            box.writestr("readme.txt", "чисто")
            box.writestr("photo.png", b"\x89PNG\0")
        self.assertEqual(self.check()[1], 0)
        with zipfile.ZipFile(self.root / "копия.zip", "a") as box:
            box.writestr("база.dump", b"PG\0\x01")
        report, code = self.check()
        self.assertEqual(code, 1)
        self.assertIn("НЕ ПРОЧИТАН копия.zip", report)

    def book(self, name, text):
        with zipfile.ZipFile(self.root / name, "w") as box:
            box.writestr("xl/sharedStrings.xml", f"<si><t>{text}</t></si>")
        self.git("add", name)
        self.git("commit", "-q", "-m", "файл")

    def test_old_version_of_an_archive_stays_in_the_history(self):
        self.book("прайс.xlsx", f"7{REAL}")
        self.book("прайс.xlsx", "чисто")
        report, code = self.check()
        self.assertEqual(code, 1)
        self.assertIn("НОМЕР в истории, файл прайс.xlsx", report)

    def test_clean_archive_that_was_removed_is_clean(self):
        self.book("прайс.xlsx", "чисто")
        self.git("rm", "-q", "прайс.xlsx")
        self.git("commit", "-q", "-m", "убрано")
        self.assertEqual(self.check()[1], 0)

    def test_binary_file_that_was_removed_is_not_clean(self):
        for name, data in (
            ("база.dump", b"PG\0\x01"),
            ("счёт.pdf", b"%PDF-1.7 stream"),
            ("utf16.csv", f"Луна;7{REAL}".encode("utf-16")),
        ):
            (self.root / name).write_bytes(data)
            self.git("add", name)
            self.git("commit", "-q", "-m", "файл")
            self.git("rm", "-q", name)
            self.git("commit", "-q", "-m", "убрано")
        report, code = self.check()
        self.assertEqual(code, 1)
        self.assertIn("НЕ ПРОЧИТАН в истории база.dump", report)
        self.assertIn("НЕ ПРОЧИТАН в истории счёт.pdf", report)
        self.assertIn("НОМЕР в истории, файл utf16.csv", report)

    def test_file_that_cannot_be_read_is_not_clean(self):
        (self.root / "база.dump").write_bytes(b"PG\0\x01\x02")
        (self.root / "битый.xlsx").write_bytes(b"not a zip")
        report, code = self.check()
        self.assertEqual(code, 1)
        self.assertIn("НЕ ПРОЧИТАН база.dump", report)
        self.assertIn("НЕ ПРОЧИТАН битый.xlsx", report)

    def test_number_in_a_commit_message_is_found(self):
        self.write("d.txt", "1\n")
        self.git("add", "d.txt")
        self.git("commit", "-q", "-m", f"правка\n\nклиент +7 {REAL}")
        report, code = self.check()
        self.assertEqual(code, 1)
        self.assertIn("НОМЕР в истории", report)

    def test_number_added_by_a_merge_is_found(self):
        self.git("checkout", "-q", "-b", "side")
        self.commit("side.txt", "1\n")
        self.git("checkout", "-q", "main")
        self.commit("own.txt", "1\n")
        self.git("merge", "-q", "--no-commit", "side")
        self.write("side.txt", f"7{REAL}\n")
        self.git("add", "side.txt")
        self.git("commit", "-q", "-m", "слияние")
        self.commit("side.txt", "1\n")
        report, code = self.check()
        self.assertEqual(code, 1)
        self.assertIn("НОМЕР в истории", report)

    def test_number_in_a_file_name_is_found(self):
        self.write(f"чек 7{REAL}.txt", f"7{REAL}\n")
        report, code = self.check()
        self.assertEqual(code, 1)
        self.assertNotIn(REAL, report)

    def test_number_removed_later_stays_in_the_history(self):
        self.commit("b.txt", f"+7{REAL}\n")
        self.commit("b.txt", "убрано\n")
        report, code = self.check()
        self.assertEqual(code, 1)
        self.assertIn("НОМЕР в истории", report)
        self.assertIn("Коммитов ветки: 2. Совпадений номеров: 1.", report)

    def test_name_is_a_hint_only_in_changed_files(self):
        self.commit("c.txt", "Кондитерская Луна\n")
        report, code = self.check()
        self.assertEqual(code, 0)
        self.assertIn("имя, посмотрите c.txt:1 — Кон…", report)
        self.git("branch", "-f", "base")
        self.assertNotIn("имя", self.check()[0].replace("имён", ""))


if __name__ == "__main__":
    unittest.main()
