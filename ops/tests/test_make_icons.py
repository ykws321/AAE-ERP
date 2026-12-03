"""Тесты значков приложения: цвет значка берётся из токенов темы (D-116).

Запуск из корня репозитория: python -m unittest discover -s ops/tests
Тест читает PNG без Pillow: в задаче «order» пакета Pillow нет.
"""

import struct
import sys
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import make_icons  # noqa: E402

CSS = """
:root {
  --rail-ink: #a1a1aa;
  --rail: #18181b;
  --rail-ink-on: #ffffff;
}
@media (prefers-color-scheme: dark) {
  :root {
    --rail: #08080a;
  }
}
"""


def first_pixel(path: Path) -> tuple[int, int, int]:
    """Первая точка первой строки PNG (RGB, 8 бит). У первой точки первой строки
    фильтр строки не меняет байты: слева и сверху от неё нули."""
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", path
    offset, chunks = 8, b""
    width = depth = color = None
    while offset < len(data):
        length, kind = struct.unpack(">I4s", data[offset : offset + 8])
        body = data[offset + 8 : offset + 8 + length]
        if kind == b"IHDR":
            width, _, depth, color = struct.unpack(">IIBB", body[:10])
        elif kind == b"IDAT":
            chunks += body
        offset += 12 + length
    assert (depth, color) == (8, 2), f"{path}: нужен RGB 8 бит, а не {depth}/{color}"
    raw = zlib.decompress(chunks)
    assert width
    return (raw[1], raw[2], raw[3])


class TokenTest(unittest.TestCase):
    def test_name_is_matched_whole_and_light_theme_wins(self):
        self.assertEqual(make_icons.token("rail", CSS), (0x18, 0x18, 0x1B))
        self.assertEqual(make_icons.token("rail-ink", CSS), (0xA1, 0xA1, 0xAA))

    def test_missing_token_is_an_error(self):
        with self.assertRaises(ValueError):
            make_icons.token("accent", CSS)


class IconTest(unittest.TestCase):
    def test_committed_icons_take_the_rail_color_of_the_theme(self):
        rail = make_icons.token("rail")
        for size in make_icons.SIZES:
            path = make_icons.OUT / f"icon-{size}.png"
            self.assertEqual(first_pixel(path), rail, path.name)


if __name__ == "__main__":
    unittest.main()
