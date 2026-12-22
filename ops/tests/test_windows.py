"""Сценарии установки на Windows (T20): кодировка для Windows PowerShell 5.1 и секреты.

Сами функции и разбор сценариев проверяет ops/windows/tests.ps1 в CI на windows-latest:
в PowerShell 7 и в Windows PowerShell 5.1.
"""

import re
import unittest
from pathlib import Path

WINDOWS = Path(__file__).resolve().parents[1] / "windows"
SCRIPTS = sorted([*WINDOWS.glob("*.ps1"), *WINDOWS.glob("*.psm1")])


class WindowsScripts(unittest.TestCase):
    def test_scripts_exist(self):
        names = {path.name for path in SCRIPTS}
        wanted = {
            "install.ps1",
            "update.ps1",
            "start.ps1",
            "staff.ps1",
            "crm-name.ps1",
            "tests.ps1",
            "AaeCrm.psm1",
        }
        self.assertTrue(wanted <= names, wanted - names)

    def test_utf8_with_bom(self):
        # Без BOM Windows PowerShell 5.1 читает файл в кодировке ANSI: русский текст ломается.
        for path in SCRIPTS:
            with self.subTest(path=path.name):
                data = path.read_bytes()
                self.assertTrue(data.startswith(b"\xef\xbb\xbf"), "нет BOM")
                data[3:].decode("utf-8")

    def test_secrets_never_printed(self):
        # Значения ключей уходят только в файл .env: строки вывода их не называют.
        text = (WINDOWS / "install.ps1").read_text(encoding="utf-8-sig")
        lines = [line for line in text.splitlines() if re.search(r"Write-Host|\bSay\b", line)]
        self.assertTrue(lines)
        for line in lines:
            self.assertNotRegex(line, r"\$values\[|\$old\[|SECRET|PASSWORD|_KEY")

    def test_dns_key_never_printed(self):
        # crm-name.ps1 (T59): строки вывода и ошибок не называют переменную с ключом.
        text = (WINDOWS / "crm-name.ps1").read_text(encoding="utf-8-sig")
        lines = [line for line in text.splitlines() if re.search(r"Write-Host|\bthrow\b", line)]
        self.assertTrue(lines)
        for line in lines:
            said = re.sub(r"if \(-not \(Test-DnsToken -Token \$token\)\)", "", line)
            self.assertNotRegex(said, r"(?i)\$token|\$secure|CF_DNS_TOKEN|\$text|\$before")


if __name__ == "__main__":
    unittest.main()
