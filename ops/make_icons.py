"""Создаёт значки приложения web/public/icon-192.png и icon-512.png.

Запуск из корня репозитория: python ops/make_icons.py
Нужен пакет Pillow. Значок: зелёный квадрат с буквами AAE.
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

GREEN = (31, 111, 67)
WHITE = (255, 255, 255)
TEXT = "AAE"
OUT = Path(__file__).resolve().parent.parent / "web" / "public"


def make(size: int) -> Path:
    image = Image.new("RGB", (size, size), GREEN)
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=round(size * 0.36))
    left, top, right, bottom = draw.textbbox((0, 0), TEXT, font=font)
    x = (size - (right - left)) / 2 - left
    y = (size - (bottom - top)) / 2 - top
    draw.text((x, y), TEXT, font=font, fill=WHITE)
    path = OUT / f"icon-{size}.png"
    image.save(path, optimize=True)
    return path


if __name__ == "__main__":
    for size in (192, 512):
        print(make(size))
