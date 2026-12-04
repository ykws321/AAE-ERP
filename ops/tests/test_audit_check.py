"""Счёт реестра проверок: открытые строки дают код 1, пустой реестр — тоже."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import audit_check  # noqa: E402
import check_order  # noqa: E402

HEAD = ",".join(check_order.AUDIT_HEADER)
DONE = "A-001,1С,Требование,владелец,способ,совпало,имя теста,,2026-12-02\n"
WAIT = "A-002,Склад,Требование,владелец,способ,ждёт владельца,Туннель или VPN?,,\n"


class AuditCheckTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "registry").mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def report(self, rows: str | None):
        if rows is not None:
            (self.root / "registry/audit.csv").write_text(f"{HEAD}\n{rows}", encoding="utf-8")
        return audit_check.report(self.root)

    def test_missing_or_empty_registry_is_not_a_zero(self):
        self.assertEqual(self.report(None)[1], 1)
        lines, opened = self.report("")
        self.assertEqual(opened, 1)
        self.assertIn("ничего не проверено", lines[0])

    def test_closed_rows_give_zero_and_waiting_rows_stay_visible(self):
        lines, opened = self.report(DONE + WAIT)
        self.assertEqual(opened, 0)
        self.assertEqual(lines[0], "1С — совпало: 1")
        self.assertEqual(lines[1], "Склад — ждёт владельца: 1")
        self.assertEqual(
            lines[-1],
            "Проверок: 2. Вне CRM: 0. Ждёт владельца: 1. Не проверено: 0. Расхождение: 0. "
            "Совпало: 1.",
        )

    def test_open_rows_are_counted(self):
        rows = DONE + (
            "A-003,1С,Требование,владелец,способ,расхождение,нет раздела,S01,\n"
            "A-004,1С,Требование,владелец,способ,не проверено,,,\n"
            "A-005,Склад,Требование,владелец,способ,не проверено,,,\n"
        )
        lines, opened = self.report(rows)
        self.assertEqual(opened, 3)
        self.assertEqual(lines[0], "1С — не проверено: 1, расхождение: 1, совпало: 1")


if __name__ == "__main__":
    unittest.main()
