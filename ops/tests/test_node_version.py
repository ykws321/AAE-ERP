"""Версия Node записана в 1 месте (T14): строка FROM в ops/Dockerfile.web."""

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

OPS = Path(__file__).resolve().parents[1]
ROOT = OPS.parent


def version(folder: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["sh", str(folder / "node_version.sh")], capture_output=True, text=True, check=False
    )


class NodeVersionTest(unittest.TestCase):
    def test_script_reads_the_from_line(self):
        answer = version(OPS)
        self.assertEqual(answer.returncode, 0, answer.stderr)
        dockerfile = (OPS / "Dockerfile.web").read_text(encoding="utf-8")
        wanted = re.search(r"^FROM node:(\d+)-alpine", dockerfile, re.M)
        self.assertEqual(answer.stdout.strip(), wanted.group(1))

    def test_no_from_line_is_an_error(self):
        with tempfile.TemporaryDirectory() as folder:
            place = Path(folder)
            shutil.copy(OPS / "node_version.sh", place / "node_version.sh")
            (place / "Dockerfile.web").write_text(
                "FROM node:lts-alpine AS build\n", encoding="utf-8", newline="\n"
            )
            answer = version(place)
        self.assertEqual((answer.returncode, answer.stdout), (1, ""))

    def test_no_second_place_names_the_version(self):
        workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        self.assertNotRegex(workflow, r"node-version:\s*['\"]?\d")
        # Задания web, compose и site (W05): версия везде из шага ops/node_version.sh.
        self.assertEqual(workflow.count("node-version: ${{ steps.node.outputs.version }}"), 3)
        self.assertFalse((ROOT / "web/.nvmrc").exists())
        package = (ROOT / "web/package.json").read_text(encoding="utf-8")
        self.assertNotIn('"engines"', package)


if __name__ == "__main__":
    unittest.main()
