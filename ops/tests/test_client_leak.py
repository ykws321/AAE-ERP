"""Сверка номеров клиентов: номер в файле и в истории ветки найден, пустая база — не «чисто»."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import client_leak  # noqa: E402

# Номер собран из частей: целиком его в файле нет, сверка настоящей базой его не ищет.
REAL = "701" + "5550123"
ROWS = f"phone\t7{REAL}\nphone\t+7 (702) 555-0{'177'}\nname\tКондитерская Луна\nname\tДемо: Кафе\n"


class NumbersTest(unittest.TestCase):
    def found(self, text):
        return [digits for _, digits in client_leak.numbers(text)]

    def test_every_way_to_write_a_number(self):
        a, b, c, d = REAL[:3], REAL[3:6], REAL[6:8], REAL[8:]
        for text in (
            f"+7{REAL}",
            f"8{REAL}",
            REAL,
            f"+7 {a} {b} {c} {d}",
            f"8 ({a}) {b}-{c}-{d}",
            f"7\u00a0{a}\u00a0{b}\u00a0{c}\u00a0{d}",
        ):
            self.assertEqual(self.found(f"тел: {text}, утром"), [REAL], text)

    def test_longer_codes_and_invented_numbers_are_not_clients(self):
        self.assertEqual(self.found(f"1{REAL}"), [])
        self.assertEqual(self.found(f"{REAL}4"), [])
        self.assertEqual(self.found("+7 701 000 00 02, 77011112233, 77001234567"), [])

    def test_rows_of_the_base(self):
        phones, names = client_leak.known(ROWS + f"phone\t7{REAL}@c.us\nname\tИра\nphone\t\n")
        self.assertEqual(phones, {REAL, "7025550" + "177"})
        self.assertEqual(names, {"Кондитерская Луна"})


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
        self.assertIn("Номеров в базе: 2, имён: 1. Файлов: 1, не текст: 1.", report)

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
