"""Тесты частей пробы, которым не нужна 1С.

Запуск из корня репозитория: python -m unittest discover -s connector-1c/tests
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import probe_com  # noqa: E402


class ConnectionStringTest(unittest.TestCase):
    def test_base_and_user(self):
        text = probe_com.connection_string(r"C:\1C\TestBase", "Бухгалтер")
        self.assertEqual(text, 'File="C:\\1C\\TestBase";Usr="Бухгалтер";')

    def test_empty_password_adds_no_field(self):
        self.assertNotIn("Pwd", probe_com.connection_string("C:\\b", "u", ""))

    def test_password_and_quote_are_escaped(self):
        text = probe_com.connection_string('C:\\b "x"', "u", 'se"cret')
        self.assertEqual(text, 'File="C:\\b ""x""";Usr="u";Pwd="se""cret";')

    def test_safe_text_hides_the_password(self):
        text = probe_com.safe_text(probe_com.connection_string("C:\\b", "u", "secret-value"))
        self.assertNotIn("secret-value", text)
        self.assertTrue(text.endswith("Pwd=***;"))

    def test_safe_text_keeps_a_string_without_password(self):
        text = probe_com.connection_string("C:\\b", "u")
        self.assertEqual(probe_com.safe_text(text), text)

    def test_test_goods_have_unique_names_and_articles(self):
        names = [name for name, _ in probe_com.TEST_GOODS]
        articles = [article for _, article in probe_com.TEST_GOODS]
        self.assertEqual(len(set(names)), 3)
        self.assertEqual(len(set(articles)), 3)

    def test_every_test_good_has_a_price(self):
        self.assertEqual(
            {article for _, article in probe_com.TEST_GOODS}, set(probe_com.TEST_PRICES)
        )


if __name__ == "__main__":
    unittest.main()
