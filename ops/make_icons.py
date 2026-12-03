"""Создаёт значки приложения из логотипа компании: web/public/icon-192.png, icon-512.png
и большой знак ops/brand/aae-mark-1024.png.

Запуск из корня репозитория: python ops/make_icons.py
Нужны пакеты Pillow, numpy, opencv-python-headless и scipy.

Источник (D-122):
- ops/brand/logo.png — большой исходный логотип от компании, квадрат от 512 px. Если файл
  есть, значки берут его как есть, только меняют размер.
- Иначе ops/brand/logo-instagram.jpg — логотип из Instagram @almaty_agro_export, 150 px.
  Сценарий увеличивает его обводкой: строит контуры форм, сглаживает их сплайнами и
  заливает 3 цветами логотипа. Мелкая подпись «AlmatyAgroExport» на значке не читается:
  значок её не берёт, буквы «aae» стоят по центру свободного места.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BRAND = ROOT / "ops" / "brand"
ORIGINAL = BRAND / "logo.png"
SOURCE = BRAND / "logo-instagram.jpg"
MARK = BRAND / "aae-mark-1024.png"
OUT = ROOT / "web" / "public"
SIZES = (192, 512)

# Цвета логотипа, средние по точкам исходника: фон, светлый лист, белый.
GREEN = (83, 142, 6)
PALE = (194, 220, 112)
WHITE = (253, 254, 249)

# Полосы строк исходника 150 px: лист и ладонь 0–60, «aae» 77–112, подпись 120–130.
AAE_ROWS = (77, 113)
AAE_SHIFT = 10
# Сглаживание контура: лист и ладонь — сильное, буквы — слабое, углы букв остаются.
SMOOTH_SHAPES = 0.03
SMOOTH_LETTERS = 0.004
WORK = 16  # увеличение исходника перед обводкой


def _masks(np, source):
    """Маски исходника 0..1: светлое (лист, ладонь, буквы) и светлый лист."""
    rgb = source.astype(np.float32)
    rgb[:, -1] = rgb[:, -2]  # правый столбец — след уменьшения в Instagram

    def lum(value):
        return value[..., 0] * 0.299 + value[..., 1] * 0.587 + value[..., 2] * 0.114

    low, high = lum(np.array(GREEN, np.float32)), lum(np.array(PALE, np.float32))
    light = np.clip((lum(rgb) - low) / (high - low), 0, 1)
    pale = ((light > 0.5) & (rgb[..., 2] < (PALE[2] + WHITE[2]) / 2)).astype(np.float32)
    return light, pale


def _layout(np, mask):
    """Убирает подпись и опускает «aae» к центру свободного места."""
    out = np.zeros_like(mask)
    out[: AAE_ROWS[0]] = mask[: AAE_ROWS[0]]
    top = AAE_ROWS[0] + AAE_SHIFT
    out[top : top + AAE_ROWS[1] - AAE_ROWS[0]] = mask[AAE_ROWS[0] : AAE_ROWS[1]]
    return out


def _binary(cv2, np, mask):
    height, width = mask.shape
    big = cv2.resize(mask, (width * WORK, height * WORK), interpolation=cv2.INTER_CUBIC)
    big = cv2.GaussianBlur(big, (0, 0), 0.8 * WORK)
    return (big >= 0.5).astype(np.uint8)


def _contours(cv2, np, binary, smooth):
    """Контуры в точках исходника, сглаженные замкнутым сплайном."""
    from scipy.interpolate import splev, splprep

    found, hierarchy = cv2.findContours(binary, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    shapes = []
    for contour in found:
        points = contour[:, 0, :].astype(np.float64)[:: WORK // 4] / WORK
        if len(points) >= 8:
            tck, _ = splprep([points[:, 0], points[:, 1]], s=len(points) * smooth, per=True)
            x, y = splev(np.linspace(0, 1, len(points) * 4), tck)
            points = np.stack([x, y], 1)
        shapes.append(points)
    return shapes, (hierarchy[0] if hierarchy is not None else [])


def _fill(cv2, np, contours, size, width):
    shapes, hierarchy = contours
    canvas = np.zeros((size, size), np.uint8)
    scale = size / width * 16  # 4 бита дробной точки для fillPoly
    for holes in (False, True):
        for index, points in enumerate(shapes):
            if (hierarchy[index][3] != -1) == holes:
                polygon = np.round(points * scale).astype(np.int32)
                cv2.fillPoly(canvas, [polygon], 0 if holes else 1, cv2.LINE_AA, shift=4)
    return canvas.astype(np.float32)


def _drop_specks(cv2, np, binary, min_area: float = 12.0):
    count, labels, stats, _ = cv2.connectedComponentsWithStats(binary, 8)
    keep = np.zeros_like(binary)
    for label in range(1, count):
        if stats[label, cv2.CC_STAT_AREA] >= min_area * WORK * WORK:
            keep[labels == label] = 1
    return keep


def traced(size: int):
    """Значок size × size из логотипа Instagram: обводка, сглаживание, 3 цвета."""
    import cv2
    import numpy as np
    from PIL import Image

    source = np.array(Image.open(SOURCE).convert("RGB"))
    width = source.shape[1]
    light, pale = (_layout(np, mask) for mask in _masks(np, source))
    light_bin = _binary(cv2, np, light)
    pale_bin = _binary(cv2, np, pale)
    opening = np.ones((int(1.6 * WORK) | 1,) * 2, np.uint8)
    pale_bin = cv2.morphologyEx(pale_bin, cv2.MORPH_OPEN, opening)
    grow = np.ones((int(0.8 * WORK) | 1,) * 2, np.uint8)
    pale_bin = _drop_specks(cv2, np, cv2.dilate(pale_bin, grow) & light_bin)
    canvas = size * 4
    cut = AAE_ROWS[0] * WORK

    def shapes(binary):
        top, letters = binary.copy(), binary.copy()
        top[cut:] = 0
        letters[:cut] = 0
        first = _fill(cv2, np, _contours(cv2, np, top, SMOOTH_SHAPES), canvas, width)
        second = _fill(cv2, np, _contours(cv2, np, letters, SMOOTH_LETTERS), canvas, width)
        return np.maximum(first, second)

    light_fill, pale_fill = shapes(light_bin), shapes(pale_bin)
    white_fill = np.clip(light_fill - pale_fill, 0, 1)
    image = np.empty((canvas, canvas, 3), np.float32)
    image[:] = GREEN
    image = image * (1 - pale_fill[..., None]) + np.array(PALE) * pale_fill[..., None]
    image = image * (1 - white_fill[..., None]) + np.array(WHITE) * white_fill[..., None]
    small = cv2.resize(image, (size, size), interpolation=cv2.INTER_AREA)
    return Image.fromarray(np.clip(small + 0.5, 0, 255).astype(np.uint8))


def icon(size: int):
    from PIL import Image

    if ORIGINAL.exists():
        return Image.open(ORIGINAL).convert("RGB").resize((size, size), Image.LANCZOS)
    return traced(size)


def main() -> list[Path]:
    written = []
    for size in SIZES:
        path = OUT / f"icon-{size}.png"
        icon(size).save(path, optimize=True)
        written.append(path)
    icon(1024).save(MARK, optimize=True)
    written.append(MARK)
    return written


if __name__ == "__main__":
    for path in main():
        print(path)
