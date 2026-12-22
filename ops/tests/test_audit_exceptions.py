"""Исключения проверки библиотек (D-192): уязвимую функцию CRM не вызывает."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FOLDERS = ("backend/apps", "backend/config", "connector-1c", "transcriber")


def callers(texts: dict[str, str]) -> list[str]:
    return [name for name, text in texts.items() if re.search(r"\bImageMath\b", text)]


class AuditExceptions(unittest.TestCase):
    def test_crm_never_uses_imagemath(self):
        files = [path for folder in FOLDERS for path in (ROOT / folder).rglob("*.py")]
        self.assertGreater(len(files), 100)
        texts = {str(path): path.read_text(encoding="utf-8") for path in files}
        self.assertEqual(callers(texts), [])

    def test_check_sees_a_caller(self):
        texts = {"a.py": "from PIL import Image, ImageMath", "b.py": "x"}
        self.assertEqual(callers(texts), ["a.py"])

    def test_only_the_known_exception_is_allowed(self):
        ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"--ignore-vuln[ =](\S+)", ci), ["GHSA-rr9w-vmjp-9cg9"])


if __name__ == "__main__":
    unittest.main()
