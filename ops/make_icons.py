"""Создаёт значки приложения web/public/icon-192.png и icon-512.png.

Запуск из корня репозитория: python ops/make_icons.py
Нужен пакет Pillow. Значок: графитовый квадрат с белыми буквами AAE, как тёмная колонка
разделов. Цвета значок берёт из токенов светлой темы web/src/theme.css (D-116).
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
THEME = ROOT / "web" / "src" / "theme.css"
OUT = ROOT / "web" / "public"
TEXT = "AAE"
SIZES = (192, 512)
DARK = "@media (prefers-color-scheme: dark)"


def token(name: str, css: str | None = None) -> tuple[int, int, int]:
    """Цвет токена светлой темы как (r, g, b). Имя сравнивается целиком: rail не равно rail-ink."""
    text = THEME.read_text(encoding="utf-8") if css is None else css
    start = text.index(":root")
    end = text.find(DARK, start)
    light = text[start : end if end != -1 else len(text)]
    match = re.search(rf"--{re.escape(name)}:\s*#([0-9a-fA-F]{{6}})\s*;", light)
    if match is None:
        raise ValueError(f"theme.css: нет цвета --{name} в светлой теме")
    value = match.group(1)
    return (int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16))


def make(size: int) -> Path:
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (size, size), token("rail"))
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=round(size * 0.36))
    left, top, right, bottom = draw.textbbox((0, 0), TEXT, font=font)
    x = (size - (right - left)) / 2 - left
    y = (size - (bottom - top)) / 2 - top
    draw.text((x, y), TEXT, font=font, fill=token("rail-ink-on"))
    path = OUT / f"icon-{size}.png"
    image.save(path, optimize=True)
    return path


if __name__ == "__main__":
    for size in SIZES:
        print(make(size))
