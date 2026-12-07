"""Тесты значков приложения: значок построен из логотипа компании (D-122).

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


class IconTest(unittest.TestCase):
    def test_source_logo_is_in_the_repository(self):
        data = make_icons.SOURCE.read_bytes()
        self.assertEqual(data[:3], b"\xff\xd8\xff", "логотип — файл JPEG")

    def test_committed_icons_are_built_from_the_logo(self):
        files = [(make_icons.OUT / f"icon-{size}.png", size) for size in make_icons.SIZES]
        for path, size in [*files, (make_icons.MARK, 1024)]:
            self.assertEqual(first_pixel(path), make_icons.GREEN, path.name)
            width = struct.unpack(">I", path.read_bytes()[16:20])[0]
            self.assertEqual(width, size, path.name)

    def test_crm_brand_files_come_from_the_logo(self):
        # Знак колонки разделов: зелёный фон логотипа в углу (D-166).
        mark = make_icons.BRAND_OUT / "aae-mark.png"
        self.assertEqual(first_pixel(mark), make_icons.GREEN)
        self.assertEqual(struct.unpack(">I", mark.read_bytes()[16:20])[0], make_icons.BRAND_MARK)
        # Ярлык экрана входа: RGBA, угол вне ярлыка прозрачный, ширина из сценария.
        label = (make_icons.BRAND_OUT / "aae-label.png").read_bytes()
        width, _, depth, color = struct.unpack(">IIBB", label[16:26])
        self.assertEqual((width, depth, color), (make_icons.BRAND_LABEL, 8, 6))
        self.assertTrue(make_icons.LABEL.read_bytes().startswith(b"\x89PNG"), "исходник — PNG")


if __name__ == "__main__":
    unittest.main()
