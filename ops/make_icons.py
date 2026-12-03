"""Создаёт значки приложения web/public/icon-192.png и icon-512.png из логотипа компании.

Запуск из корня репозитория: python ops/make_icons.py
Нужен пакет Pillow.

Источник — логотип AlmatyAgroExport из Instagram (@almaty_agro_export), 150 × 150 px:
ops/brand/logo-instagram.jpg. Владелец попросил взять логотип оттуда (D-122).
Значок: зелёное поле, светлый лист, белая ладонь и буквы «aae». Мелкая подпись
«AlmatyAgroExport» на значке не читается: значок её не берёт, буквы «aae» стоят по центру
свободного места. Формы обведены по исходнику: увеличение, сглаживание, порог.
Нужен исходный файл логотипа в большом размере: тогда значок строится из него.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "ops" / "brand" / "logo-instagram.jpg"
OUT = ROOT / "web" / "public"
SIZES = (192, 512)

# Цвета логотипа, средние по точкам исходника: фон, светлый лист, белый.
GREEN = (83, 142, 6)
PALE = (194, 220, 112)
WHITE = (253, 254, 249)

# Полосы строк исходника 150 px: лист и ладонь 0–60, «aae» 77–112, подпись 120–130.
AAE_ROWS = (77, 113)
CAPTION_FROM = 113
AAE_SHIFT = 10


def luminance(pixel: tuple[int, int, int]) -> float:
    return 0.299 * pixel[0] + 0.587 * pixel[1] + 0.114 * pixel[2]


def masks(source):
    """Маски исходника: светлое (лист, ладонь, буквы) и светлый лист."""
    from PIL import Image

    width, height = source.size
    low, high = luminance(GREEN), luminance(PALE)
    light = Image.new("L", (width, height))
    pale = Image.new("L", (width, height))
    for y in range(height):
        for x in range(width):
            pixel = source.getpixel((x, y))
            level = (luminance(pixel) - low) / (high - low)
            light.putpixel((x, y), max(0, min(255, round(level * 255))))
            yellow = level > 0.5 and pixel[2] < (PALE[2] + WHITE[2]) / 2
            pale.putpixel((x, y), 255 if yellow else 0)
    return light, pale


def layout(mask):
    """Убирает подпись и опускает «aae» к центру свободного места."""
    from PIL import Image

    width, height = mask.size
    out = Image.new("L", (width, height))
    out.paste(mask.crop((0, 0, width, AAE_ROWS[0])), (0, 0))
    band = mask.crop((0, AAE_ROWS[0], width, AAE_ROWS[1]))
    out.paste(band, (0, AAE_ROWS[0] + AAE_SHIFT))
    return out


def smooth(mask, work: int, scale: float):
    """Увеличение, размытие и порог: ровный край вместо ступенек исходника."""
    from PIL import Image, ImageFilter

    big = mask.resize((work, work), Image.BICUBIC)
    big = big.filter(ImageFilter.GaussianBlur(scale * 0.55))
    return big.point(lambda value: 255 if value >= 128 else 0)


def make(size: int) -> Path:
    from PIL import Image, ImageChops, ImageFilter

    source = Image.open(SOURCE).convert("RGB")
    width, height = source.size
    # Правый столбец исходника — след уменьшения: берём соседний столбец.
    for y in range(height):
        source.putpixel((width - 1, y), source.getpixel((width - 2, y)))
    light, pale = (layout(mask) for mask in masks(source))
    work = size * 4
    scale = work / width
    light_big = smooth(light, work, scale)
    pale_big = smooth(pale, work, scale)
    # Открытие убирает тонкий светлый ободок вокруг белых форм.
    kernel = int(scale * 1.6) | 1
    pale_big = pale_big.filter(ImageFilter.MinFilter(kernel)).filter(ImageFilter.MaxFilter(kernel))
    white_big = ImageChops.subtract(light_big, pale_big)
    image = Image.new("RGB", (work, work), GREEN)
    image.paste(Image.new("RGB", (work, work), PALE), (0, 0), pale_big)
    image.paste(Image.new("RGB", (work, work), WHITE), (0, 0), white_big)
    path = OUT / f"icon-{size}.png"
    image.resize((size, size), Image.LANCZOS).save(path, optimize=True)
    return path


if __name__ == "__main__":
    for size in SIZES:
        print(make(size))
