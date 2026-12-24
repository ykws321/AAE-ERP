"""Сценарий порч не начинает портить код от лишнего ключа (уроки 141 и 406)."""

import contextlib
import importlib.util
import io
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parent.parent / "mutation_check.py"


def load():
    spec = importlib.util.spec_from_file_location("mutation_check", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Arguments(unittest.TestCase):
    def run_with(self, args, green=False):
        module = load()
        module.MUTATIONS = []
        shown = io.StringIO()
        with (
            mock.patch.object(module, "run_tests", return_value=green) as tests,
            contextlib.redirect_stdout(shown),
        ):
            code = module.main(args)
        return code, tests.called, shown.getvalue()

    def test_help_and_unknown_key_only_show_the_text(self):
        for key, expected in (("--help", 0), ("-h", 0), ("--fast", 2)):
            code, started, shown = self.run_with([key])
            self.assertEqual((code, started), (expected, False), key)
            self.assertIn("Запуск из корня репозитория", shown)

    def test_without_keys_the_check_starts(self):
        self.assertEqual(self.run_with([])[:2], (2, True))
        self.assertEqual(self.run_with([], green=True)[:2], (0, True))


if __name__ == "__main__":
    unittest.main()
