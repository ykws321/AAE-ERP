"""Тесты проверки порядка. Каждое правило проверено на хорошем и на плохом дереве.

Запуск из корня репозитория: python -m unittest discover -s ops/tests
"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import check_order  # noqa: E402

QUEUE = ",".join(check_order.QUEUE_HEADER)
DECISIONS = ",".join(check_order.DECISIONS_HEADER)
RISKS = ",".join(check_order.RISKS_HEADER)

GOOD = {
    "AGENTS.md": "# Правила\n",
    "CLAUDE.md": "@AGENTS.md\n",
    "NOW.md": "# Сейчас\n",
    "README.md": "# Проект\n",
    ".env.example": "SECRET_KEY=\n",
    ".gitignore": ".env\ndata/\n",
    "claude/README.md": "# claude\n",
    "claude/lessons.md": "# Уроки\n",
    "governance/README.md": "# governance\n",
    "governance/decisions.csv": (
        f"{DECISIONS}\nD-001,2026-11-30,Решение,Владелец,Причина,код,тест,\n"
    ),
    "registry/README.md": "# registry\n",
    "registry/queue.csv": (
        f"{QUEUE}\n"
        "S01,Каркас,КР1,Claude,активна,,Тесты зелёные,,2026-11-30\n"
        "S02,Шлюз,КР2,Claude,бэклог,S01,Сообщения видны,,\n"
        "S00,Проект,КР1,Claude,готово,,Документ готов,ссылка на документ,2026-11-27\n"
    ),
    "registry/risks.csv": f"{RISKS}\nРиск,средняя,ущерб,признак,ответ,Claude\n",
    "web/README.md": "# web\n",
    "web/src/App.tsx": (
        "// Комментарий на русском языке разрешён.\nexport const a = <p>{t.title}</p>;\n"
    ),
    "web/src/App.css": "/* цвет #fff в комментарии разрешён */\n.a { color: var(--ink); }\n",
    "web/src/theme.css": ":root { --ink: #1a1d21; }\n",
    "web/src/strings.ts": 'export const t = { title: "Заказы" };\n',
}


class CheckOrderTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        for name, text in GOOD.items():
            self.write(name, text)

    def tearDown(self):
        self.temp.cleanup()

    def write(self, name: str, text: str) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))  # байты: write_text на Windows пишет CRLF

    def problems(self) -> list[str]:
        return check_order.check(self.root)[0]

    def assert_problem(self, part: str) -> None:
        found = self.problems()
        self.assertTrue(any(part in problem for problem in found), f"{part!r} not in {found}")

    def test_good_tree_has_no_problems(self):
        problems, count = check_order.check(self.root)
        self.assertEqual(problems, [])
        self.assertEqual(count, len(GOOD))

    def test_stale_mutation_is_a_problem(self):
        self.write("ops/README.md", "# ops\n")
        self.write("backend/README.md", "# backend\n")
        self.write("backend/apps/x.py", "def f(a):\n    if a:\n        return 1\n")
        self.write(
            "ops/mutation_check.py",
            'MUTATIONS = [\n    ("apps/x.py", "    if a:", "    if False:"),\n'
            '    ("apps/x.py", "    if a"\n     ":", "    if True:"),\n]\n',
        )
        self.assertEqual(self.problems(), [])
        self.write("backend/apps/x.py", "def f(a):\n    if a and 1:\n        return 1\n")
        self.assert_problem("ops/mutation_check.py: порча не находит текст: apps/x.py: '    if a:'")
        self.write("ops/mutation_check.py", 'MUTATIONS = [("apps/y.py", "x", "y")]\n')
        self.assert_problem("порча не находит текст: apps/y.py")

    def test_missing_required_file(self):
        (self.root / "NOW.md").unlink()
        self.assert_problem("NOW.md: обязательный файл не найден")

    def test_size_limits(self):
        self.write("AGENTS.md", "я" * 1537)  # 3074 байта
        self.write("NOW.md", "я" * 1025)  # 2050 байт
        self.write("web/README.md", "я" * 513)  # 1026 байт
        for part in ("AGENTS.md: 3074 байт", "NOW.md: 2050 байт", "web/README.md: 1026 байт"):
            self.assert_problem(part)

    def test_size_at_the_limit_is_allowed(self):
        self.write("AGENTS.md", "я" * 1536)  # 3072 байта
        self.assertEqual(self.problems(), [])

    def test_claude_file_must_point_to_agents(self):
        self.write("CLAUDE.md", "# Правила\n")
        self.assert_problem("CLAUDE.md: нет строки @AGENTS.md")

    def test_folder_without_readme(self):
        self.write("scripts/run.py", "print(1)\n")
        self.assert_problem("scripts/: нет README.md")

    def test_hidden_and_data_folders_need_no_readme(self):
        self.write(".github/workflows/ci.yml", "name: ci\n")
        self.write("data/raw/x.csv", "a\n")
        self.write("node_modules/pkg/new/index.js", "x\n")
        self.assertEqual(self.problems(), [])

    def test_gitignore_lines(self):
        self.write(".gitignore", "node_modules/\n")
        self.assert_problem(".gitignore: нет строки .env")
        self.assert_problem(".gitignore: нет строки data/")

    def test_bad_names(self):
        for name in (
            "web/report_v2.md",
            "web/план финал.md",
            "web/App copy.tsx",
            "web/notes-new.md",
        ):
            with self.subTest(name=name):
                self.write(name, "x\n")
                self.assert_problem("запрещённое слово в имени")
                (self.root / name).unlink()

    def test_good_names_are_allowed(self):
        for name in (
            "web/newsletter.md",
            "web/renewal.md",
            "web/v1/index.md",
            "web/apps/migrations/0002_new_field.py",
            "web/oldest.md",
        ):
            self.write(name, "x\n")
        self.assertEqual(self.problems(), [])

    def test_queue_rules(self):
        cases = {
            "S03,Задача,КР1,Claude,в работе,,Критерий,,": "неизвестный статус",
            "S03,Задача,КР1,,активна,,Критерий,,": "без владельца",
            "S03,Задача,КР1,Claude,активна,,,,": "без критерия готовности",
            "S03,Задача,КР1,Claude,готово,,Критерий,,2026-11-30": "без доказательства",
            "S03,Задача,КР1,Claude,готово,,Критерий,тест,": "без даты",
            "S03,Задача,КР1,Claude,бэклог,S99,Критерий,,": "зависимость 'S99' не найдена",
            "S03,Задача,КР1,Claude,бэклог,,Критерий,,30.11.2026": "дата не в виде",
            "S01,Задача,КР1,Claude,бэклог,,Критерий,,": "id пустой или повторяется",
            "S03,Задача,КР1,Claude,бэклог,,Критерий": "в строке 7 полей",
            f"S03,{'я' * 301},КР1,Claude,бэклог,,Критерий,,": "длиннее 300 знаков",
        }
        for row, part in cases.items():
            with self.subTest(part=part):
                self.write("registry/queue.csv", GOOD["registry/queue.csv"] + row + "\n")
                self.assert_problem(part)

    def test_queue_limit_of_active_tasks(self):
        rows = "".join(f"A{n},Задача,КР1,Claude,активна,,Критерий,,\n" for n in range(7))
        self.write("registry/queue.csv", f"{QUEUE}\n{rows}")
        self.assertEqual(self.problems(), [])
        self.write(
            "registry/queue.csv", f"{QUEUE}\n{rows}A7,Задача,КР1,Claude,активна,,Критерий,,\n"
        )
        self.assert_problem("активных задач 8, предел 7")

    def test_audit_rules(self):
        head = ",".join(check_order.AUDIT_HEADER)
        good = (
            f"{head}\n"
            "A-001,1С,Требование,владелец,способ,совпало,имя теста,,2026-12-02\n"
            "A-002,1С,Требование,владелец,способ,расхождение,нет раздела,S02,\n"
            "A-003,Склад,Требование,владелец,способ,не проверено,,,\n"
            "A-004,Склад,Требование,владелец,способ,ждёт владельца,Туннель или VPN?,,\n"
            "A-006,1С,Требование,владелец,способ,вне CRM,Бухгалтерия вне CRM (D-162),,2026-12-04\n"
        )
        self.write("registry/audit.csv", good)
        self.assertEqual(self.problems(), [])
        self.assertEqual(
            check_order.audit_counts(self.root),
            {
                "1С": {
                    "вне CRM": 1,
                    "ждёт владельца": 0,
                    "не проверено": 0,
                    "расхождение": 1,
                    "совпало": 1,
                },
                "Склад": {
                    "вне CRM": 0,
                    "ждёт владельца": 1,
                    "не проверено": 1,
                    "расхождение": 0,
                    "совпало": 0,
                },
            },
        )
        cases = {
            "A-005,1С,Требование,владелец,способ,готово,,,": "неизвестный статус",
            "A-005,1С,Требование,владелец,способ,совпало,,,2026-12-02": "без доказательства",
            "A-005,1С,Требование,владелец,способ,совпало,тест,,": "без даты",
            "A-005,1С,Требование,владелец,способ,расхождение,факт,,": "расхождение без задачи",
            "A-005,1С,Требование,владелец,способ,расхождение,факт,S99,": "расхождение без задачи",
            "A-005,1С,Требование,владелец,способ,не проверено,,S99,": "задача 'S99' не найдена",
            "A-005,1С,Требование,владелец,способ,ждёт владельца,,,": "без вопроса",
            "A-005,1С,Требование,владелец,способ,вне CRM,Так решили,,2026-12-04": "без решения",
            "A-005,1С,Требование,владелец,способ,вне CRM,D-162,,": "без решения D-… или без даты",
            "A-005,1С,Требование,владелец,способ,вне CRM,BD-162,,2026-12-04": "без решения",
            "A-001,1С,Требование,владелец,способ,не проверено,,,": "id пустой или повторяется",
            "A-005,,Требование,владелец,способ,не проверено,,,": "пустая область",
            "A-005,1С,Требование,владелец,,не проверено,,,": "способ проверки",
            f"A-005,1С,{'я' * 301},владелец,способ,не проверено,,,": "длиннее 300 знаков",
            "A-005,1С,Требование,владелец,способ,не проверено,,,02.12.2026": "дата не в виде",
            "A-005,1С,Требование,владелец,способ": "в строке 5 полей",
        }
        for row, part in cases.items():
            with self.subTest(part=part):
                self.write("registry/audit.csv", good + row + "\n")
                self.assert_problem(part)
        self.write("registry/audit.csv", "id,область\nA-001,1С\n")
        self.assert_problem("audit.csv: заголовок не совпадает")

    def test_wrong_header(self):
        self.write("registry/queue.csv", "id,задача\nS01,Каркас\n")
        self.assert_problem("queue.csv: заголовок не совпадает")

    def test_decision_rules(self):
        cases = {
            "D-002,30.11.2026,Решение,Кто,Причина,код,тест,": "дата не в виде",
            "D-002,2026-11-30,Решение,,Причина,код,тест,": "пустое поле",
            f"D-002,2026-11-30,Решение,Кто,{'я' * 201},код,тест,": "длиннее 200 знаков",
            "D-002,2026-11-30,Решение,Кто,Причина,код,тест,D-099": "неизвестное решение",
            "D-001,2026-11-30,Решение,Кто,Причина,код,тест,": "id пустой или повторяется",
        }
        for row, part in cases.items():
            with self.subTest(part=part):
                self.write(
                    "governance/decisions.csv", GOOD["governance/decisions.csv"] + row + "\n"
                )
                self.assert_problem(part)

    def test_decision_may_replace_a_known_decision(self):
        row = "D-002,2026-12-01,Новое решение,Кто,Причина,код,тест,D-001\n"
        self.write("governance/decisions.csv", GOOD["governance/decisions.csv"] + row)
        self.assertEqual(self.problems(), [])

    def test_risk_with_an_empty_field(self):
        self.write("registry/risks.csv", f"{RISKS}\nРиск,средняя,,признак,ответ,Claude\n")
        self.assert_problem("risks.csv:2: пустое поле")

    def test_secrets(self):
        samples = [
            "-----BEGIN RSA " + "PRIVATE KEY-----",
            "sk-" + "ant-" + "a1B2" * 6,
            "gh" + "p_" + "a1B2" * 9,
            "AK" + "IA" + "ABCD1234" * 2,
        ]
        for sample in samples:
            with self.subTest(sample=sample[:8]):
                self.write("web/config.ts", f'const key = "{sample}";\n')
                self.assert_problem("web/config.ts: в файле лежит ключ или секрет")

    def test_env_file_and_short_prefix_are_not_secrets(self):
        self.write(".env", "ANTHROPIC_API_KEY=" + "sk-" + "ant-" + "a1B2" * 6 + "\n")
        self.write("web/notes.md", "Ключ начинается с sk-ant- и лежит в .env\n")
        self.assertEqual(self.problems(), [])

    def test_russian_text_in_a_component(self):
        self.write("web/src/App.tsx", "export const a = <p>Заказы</p>;\n")
        self.assert_problem("web/src/App.tsx:1: русский текст в компоненте")

    def test_russian_text_after_a_block_comment_gives_the_right_line(self):
        self.write(
            "web/src/App.tsx", "/* Блок\n   комментария */\nconst a = 1;\nconst b = 'Склад';\n"
        )
        self.assert_problem("web/src/App.tsx:4: русский текст в компоненте")

    def test_raw_colour_in_component_styles(self):
        for value in ("#1f6f43", "rgb(0 0 0 / 10%)", "hsl(10 10% 10%)"):
            with self.subTest(value=value):
                self.write("web/src/App.css", f".a {{ color: {value}; }}\n")
                self.assert_problem("web/src/App.css: цвет задан числом")

    def test_bad_transition(self):
        for value in ("all 200ms", "width 200ms ease", "opacity 1s,\n    height 1s"):
            with self.subTest(value=value):
                self.write("web/src/App.css", f".a {{ transition: {value}; }}\n")
                self.assert_problem("web/src/App.css: переход меняет")

    def test_crlf_line_ends(self):
        self.write("ops/README.md", "# ops\n")
        self.write("ops/x.py", "a = 1\r\nb = 2\r\n")
        self.assert_problem("ops/x.py: в файле перевод строки CRLF, нужен LF")
        self.write("ops/x.py", "a = 1\nb = 2\n")
        self.assertEqual(self.problems(), [])

    def test_text_file_without_encoding(self):
        bad = [
            "Path('a').read_text()",
            "Path('a').write_text('x')",
            "open('a')",
            "open('a', 'w')",
            "open('a', mode='rt')",
            "Path('a').open()",
            "Path('a').open('w')",
        ]
        for code in bad:
            with self.subTest(code=code):
                self.write("ops/x.py", f"{code}\n")
                self.assert_problem("ops/x.py:1: файл читается или пишется текстом без encoding")

    def test_text_file_with_encoding_or_bytes_is_allowed(self):
        good = [
            "Path('a').read_text(encoding='utf-8')",
            "Path('a').read_text('utf-8')",
            "Path('a').write_text('x', 'utf-8')",
            "Path('a').read_bytes()",
            "open('a', 'rb')",
            "open('a', 'w', encoding='utf-8')",
            "Path('a').open('rb')",
            "Image.open(data)",
            "zip.open('word/document.xml')",
            "urlopen('https://a')",
        ]
        self.write("ops/README.md", "# ops\n")
        self.write("ops/x.py", "\n".join(good) + "\n")
        self.write("ops/broken.py", "def (:\n")  # файл с ошибкой синтаксиса не роняет проверку
        self.assertEqual(self.problems(), [])

    def test_good_transition_is_allowed(self):
        self.write(
            "web/src/App.css",
            ".a { width: 10px; transition: transform 1s, opacity 1s; }\n.b { height: 2px; }\n",
        )
        self.assertEqual(self.problems(), [])


if __name__ == "__main__":
    unittest.main()
