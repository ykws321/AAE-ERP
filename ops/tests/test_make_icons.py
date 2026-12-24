"""Тесты значков: знак построен из логотипа-ярлыка компании целиком, с полями (D-122, D-170).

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


def pixels(path: Path) -> list[list[tuple[int, int, int]]]:
    """Точки PNG (RGB, 8 бит, без чересстрочности) по строкам: распаковка и 5 фильтров строк."""
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", path
    offset, chunks = 8, b""
    width = height = depth = color = None
    while offset < len(data):
        length, kind = struct.unpack(">I4s", data[offset : offset + 8])
        body = data[offset + 8 : offset + 8 + length]
        if kind == b"IHDR":
            width, height, depth, color = struct.unpack(">IIBB", body[:10])
        elif kind == b"IDAT":
            chunks += body
        offset += 12 + length
    assert (depth, color) == (8, 2), f"{path}: нужен RGB 8 бит, а не {depth}/{color}"
    assert width and height
    raw, stride, rows, prev = zlib.decompress(chunks), width * 3, [], bytearray(width * 3)
    for y in range(height):
        start = y * (stride + 1)
        kind, line = raw[start], bytearray(raw[start + 1 : start + 1 + stride])
        for i in range(stride):
            left = line[i - 3] if i >= 3 else 0
            up, corner = prev[i], (prev[i - 3] if i >= 3 else 0)
            if kind == 1:
                line[i] = (line[i] + left) & 255
            elif kind == 2:
                line[i] = (line[i] + up) & 255
            elif kind == 3:
                line[i] = (line[i] + (left + up) // 2) & 255
            elif kind == 4:
                guess = left + up - corner
                pa, pb, pc = abs(guess - left), abs(guess - up), abs(guess - corner)
                near = left if pa <= pb and pa <= pc else (up if pb <= pc else corner)
                line[i] = (line[i] + near) & 255
        rows.append([tuple(line[i : i + 3]) for i in range(0, stride, 3)])
        prev = line
    return rows


def first_pixel(path: Path) -> tuple[int, int, int]:
    return pixels(path)[0][0]


class IconTest(unittest.TestCase):
    def test_source_logo_is_in_the_repository(self):
        self.assertTrue(
            make_icons.LABEL.read_bytes().startswith(b"\x89PNG"), "ярлык компании — PNG"
        )

    def test_mark_is_whole_with_green_margins(self):
        # Лист не срезан краем (снимок владельца 07.12):
        # кольцо 8% по краю знака — только зелёный фон.
        site_mark = make_icons.SITE_OUT / "aae-mark.png"
        for path in (make_icons.OUT / "icon-192.png", site_mark):
            rows = pixels(path)
            side, ring = len(rows), round(len(rows) * 0.08)
            edge = [
                rows[y][x]
                for y in range(side)
                for x in range(side)
                if min(x, y, side - 1 - x, side - 1 - y) < ring
            ]
            green = make_icons.GREEN
            off = [p for p in edge if max(abs(a - b) for a, b in zip(p, green, strict=True)) > 6]
            self.assertTrue(edge, path.name)
            self.assertEqual(off, [], f"{path.name}: знак касается края")
            light = sum(1 for row in rows for p in row if p[0] > 150)
            self.assertGreater(light, side * side * 0.12, f"{path.name}: лист, ладонь и «aae»")

    def test_committed_icons_are_built_from_the_logo(self):
        files = [(make_icons.OUT / f"icon-{size}.png", size) for size in make_icons.SIZES]
        for path, size in [*files, (make_icons.MARK, 1024)]:
            self.assertEqual(first_pixel(path), make_icons.GREEN, path.name)
            width = struct.unpack(">I", path.read_bytes()[16:20])[0]
            self.assertEqual(width, size, path.name)

    def test_android_circle_does_not_cut_the_mark(self):
        # Android оставляет от значка круг: видна середина в 80 % стороны.
        rows = pixels(make_icons.OUT / "icon-maskable-512.png")
        side, middle = len(rows), (len(rows) - 1) / 2
        far = [
            ((x - middle) ** 2 + (y - middle) ** 2) ** 0.5
            for y, row in enumerate(rows)
            for x, point in enumerate(row)
            if max(abs(a - b) for a, b in zip(point, make_icons.GREEN, strict=True)) > 6
        ]
        self.assertEqual(side, 512)
        self.assertEqual(rows[0][0], make_icons.GREEN)
        self.assertLessEqual(max(far), side * 0.4, "знак выходит за круг")
        self.assertGreater(max(far), side * 0.36, "знак мельче, чем позволяет круг")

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
