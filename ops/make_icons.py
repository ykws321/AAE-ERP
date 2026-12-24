"""Создаёт знаки компании из её логотипа-ярлыка:
- web/public/icon-192.png, icon-512.png — значки приложения CRM;
- web/public/icon-maskable-512.png — тот же знак для Android, который режет значок кругом;
- ops/brand/aae-mark-1024.png — большой знак;
- web/public/brand/aae-mark.png, aae-label.png — знак колонки разделов и ярлык экрана входа CRM;
- site/public/media/aae-mark.png — знак сайта: значок вкладки, заставка, шапка, og:image;
- site/public/media/aae-sign.png — знак сайта без фона: маска, цвет даёт страница (подвал).

Запуск из корня репозитория: python ops/make_icons.py
Нужны пакеты Pillow, numpy, opencv-python-headless и scipy.

Источник (D-122, D-166, D-170):
- ops/brand/logo.png — большой квадратный знак от компании. Если файл есть, значки берут его
  как есть, только меняют размер.
- Иначе ops/brand/aae-label.png — ярлык компании «AAE знак.png», 500 px. Знак берёт с ярлыка
  лист, ладонь и «aae» целиком: контуры обводятся, сглаживаются сплайнами и заливаются 3 цветами
  логотипа на квадрате с полями. Мелкая подпись «AlmatyAgroExport» на знаке не читается: знак
  её не берёт.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BRAND = ROOT / "ops" / "brand"
ORIGINAL = BRAND / "logo.png"
MARK = BRAND / "aae-mark-1024.png"
OUT = ROOT / "web" / "public"
SIZES = (192, 512)
# Логотип-ярлык компании с подписью (файл компании «AAE знак.png», 500 px, D-166).
LABEL = BRAND / "aae-label.png"
LABEL_TOLERANCE = 24  # белое поле исходника: до 24 единиц от чистого белого
BRAND_OUT = OUT / "brand"
BRAND_MARK = 96  # знак в колонке разделов: 40 px на экране с плотностью 2
BRAND_LABEL = 240  # ярлык на экране входа: 120 px на экране с плотностью 2
SITE_OUT = ROOT / "site" / "public" / "media"
SITE_MARK = 512  # заставка 104 px на экране с плотностью 3, og:image
SITE_SIGN = 320  # знак подвала 88 px на экране с плотностью 3

# Цвета ярлыка, самые частые точки исходника: фон, светлый лист, белый.
GREEN = (80, 143, 0)
PALE = (201, 220, 108)
WHITE = (255, 255, 255)

# Части знака на ярлыке, точки исходника 500 px (лево, верх, право, низ):
# лист и ладонь — строки 139–248, «aae» — строки 273–324. Подпись (строки 336–352) и зубцы
# низа ярлыка в знак не входят.
SHAPES_BOX = (166, 133, 332, 256)
LETTERS_BOX = (166, 266, 332, 330)
MARK_FILL = 0.68  # высота знака — доля стороны квадрата; остальное — поля
MASK_FILL = 0.88  # знак для круга Android: доля стороны
SIGN_PAD = 0.02  # поле знака без фона: доля его ширины, чтобы край не срезался
# Сглаживание контура: лист и ладонь — сильное, буквы — слабое, углы букв остаются.
SMOOTH_SHAPES = 0.03
SMOOTH_LETTERS = 0.004
WORK = 8  # увеличение исходника перед обводкой


def _masks(np, source):
    """Маски исходника 0..1: светлое (лист, ладонь, буквы) и светлый лист."""
    rgb = source.astype(np.float32)

    def lum(value):
        return value[..., 0] * 0.299 + value[..., 1] * 0.587 + value[..., 2] * 0.114

    low, high = lum(np.array(GREEN, np.float32)), lum(np.array(PALE, np.float32))
    light = np.clip((lum(rgb) - low) / (high - low), 0, 1)
    pale = ((light > 0.5) & (rgb[..., 2] < (PALE[2] + WHITE[2]) / 2)).astype(np.float32)
    return light, pale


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


def _square(np, light):
    """Квадрат исходника с знаком в центре: (верх, лево, сторона) в точках исходника."""
    rows, cols = np.where(light > 0.5)
    top, bottom, left, right = rows.min(), rows.max() + 1, cols.min(), cols.max() + 1
    side = int(np.ceil((bottom - top) / MARK_FILL))
    corner_top = int(round((top + bottom - side) / 2))
    corner_left = int(round((left + right - side) / 2))
    return corner_top, corner_left, side


def _fills(size: int):
    """Заливки знака на квадрате size × size с полями: (светлое, светлый лист), 0..1."""
    import cv2
    import numpy as np
    from PIL import Image

    source = np.array(Image.open(LABEL).convert("RGB"))
    light, pale = _masks(np, source)
    keep = np.zeros_like(light)
    for left, top, right, bottom in (SHAPES_BOX, LETTERS_BOX):
        keep[top:bottom, left:right] = 1
    light, pale = light * keep, pale * keep
    corner_top, corner_left, side = _square(np, light)

    def crop(mask):
        out = np.zeros((side, side), np.float32)
        top, left = max(0, corner_top), max(0, corner_left)
        bottom = min(mask.shape[0], corner_top + side)
        right = min(mask.shape[1], corner_left + side)
        out[top - corner_top : bottom - corner_top, left - corner_left : right - corner_left] = (
            mask[top:bottom, left:right]
        )
        return out

    light, pale = crop(light), crop(pale)
    light_bin = _binary(cv2, np, light)
    pale_bin = _binary(cv2, np, pale)
    opening = np.ones((int(1.6 * WORK) | 1,) * 2, np.uint8)
    pale_bin = cv2.morphologyEx(pale_bin, cv2.MORPH_OPEN, opening)
    grow = np.ones((int(0.8 * WORK) | 1,) * 2, np.uint8)
    pale_bin = _drop_specks(cv2, np, cv2.dilate(pale_bin, grow) & light_bin)
    canvas = size * 4
    cut = (LETTERS_BOX[1] - corner_top) * WORK  # строка между ладонью и «aae»

    def shapes(binary):
        top, letters = binary.copy(), binary.copy()
        top[cut:] = 0
        letters[:cut] = 0
        first = _fill(cv2, np, _contours(cv2, np, top, SMOOTH_SHAPES), canvas, side)
        second = _fill(cv2, np, _contours(cv2, np, letters, SMOOTH_LETTERS), canvas, side)
        return np.maximum(first, second)

    def down(fill):
        return cv2.resize(fill, (size, size), interpolation=cv2.INTER_AREA)

    return down(shapes(light_bin)), down(shapes(pale_bin))


def mark(size: int):
    """Знак size × size: лист, ладонь и «aae» с ярлыка на зелёном квадрате с полями."""
    import numpy as np
    from PIL import Image

    light, pale = _fills(size)
    white = np.clip(light - pale, 0, 1)
    image = np.empty((size, size, 3), np.float32)
    image[:] = GREEN
    image = image * (1 - pale[..., None]) + np.array(PALE) * pale[..., None]
    image = image * (1 - white[..., None]) + np.array(WHITE) * white[..., None]
    return Image.fromarray(np.clip(image + 0.5, 0, 255).astype(np.uint8))


def sign(width: int):
    """Знак без фона шириной width: белые формы, прозрачность — маска для CSS mask-image."""
    import numpy as np
    from PIL import Image

    work = width * 2
    light, _ = _fills(work)
    rows, cols = np.where(light > 0.02)
    pad = int(np.ceil(work * SIGN_PAD))
    top, bottom = max(0, rows.min() - pad), min(work, rows.max() + 1 + pad)
    left, right = max(0, cols.min() - pad), min(work, cols.max() + 1 + pad)
    alpha = light[top:bottom, left:right]
    rgba = np.zeros((*alpha.shape, 4), np.uint8)
    rgba[..., :3] = 255
    rgba[..., 3] = np.clip(alpha * 255 + 0.5, 0, 255).astype(np.uint8)
    image = Image.fromarray(rgba, "RGBA")
    height = round(image.height * width / image.width)
    return image.resize((width, height), Image.LANCZOS)


def icon(size: int):
    from PIL import Image

    if ORIGINAL.exists():
        return Image.open(ORIGINAL).convert("RGB").resize((size, size), Image.LANCZOS)
    return mark(size)


def maskable(size: int):
    """Знак для значка Android: система режет его кругом, и знак стоит внутри круга 80 % стороны.
    Без него Android клал зелёный квадрат на белый круг (T62)."""
    from PIL import Image

    side = round(size * MASK_FILL)
    whole = Image.open(MARK).convert("RGB")
    image = Image.new("RGB", (size, size), whole.getpixel((0, 0)))
    at = (size - side) // 2
    image.paste(whole.resize((side, side), Image.LANCZOS), (at, at))
    return image


def label(width: int):
    """Логотип-ярлык с подписью «AlmatyAgroExport» (D-166): поле вокруг ярлыка прозрачное.
    Белое поле исходника заливается от краёв: белые буквы внутри ярлыка остаются."""
    import numpy as np
    from PIL import Image, ImageDraw

    image = Image.open(LABEL).convert("RGB")
    near_white = 255 - LABEL_TOLERANCE
    rgb = np.array(image).astype(np.int32)
    box = np.where((rgb < near_white).any(axis=2))
    top, bottom = box[0].min(), box[0].max() + 1
    left, right = box[1].min(), box[1].max() + 1
    image = image.crop((left - 2, top - 2, right + 2, bottom + 2))
    marked = image.copy()
    right, bottom = marked.width - 1, marked.height - 1
    for corner in ((0, 0), (right, 0), (0, bottom), (right, bottom)):
        ImageDraw.floodfill(marked, corner, (255, 0, 255), thresh=LABEL_TOLERANCE)
    alpha = np.where((np.array(marked) == (255, 0, 255)).all(axis=2), 0, 255).astype(np.uint8)
    rgba = image.convert("RGBA")
    rgba.putalpha(Image.fromarray(alpha))
    height = round(rgba.height * width / rgba.width)
    return rgba.resize((width, height), Image.LANCZOS)


def brand() -> list[Path]:
    """Файлы логотипа для CRM: знак в колонке разделов, ярлык на экране входа (D-166)."""
    from PIL import Image

    BRAND_OUT.mkdir(parents=True, exist_ok=True)
    mark_file = Image.open(MARK).convert("RGB").resize((BRAND_MARK, BRAND_MARK), Image.LANCZOS)
    mark_file.save(BRAND_OUT / "aae-mark.png", optimize=True)
    label(BRAND_LABEL).save(BRAND_OUT / "aae-label.png", optimize=True)
    return [BRAND_OUT / "aae-mark.png", BRAND_OUT / "aae-label.png"]


def site() -> list[Path]:
    """Файлы логотипа для сайта (D-170): знак на зелёном квадрате и знак без фона."""
    from PIL import Image

    SITE_OUT.mkdir(parents=True, exist_ok=True)
    mark_file = Image.open(MARK).convert("RGB").resize((SITE_MARK, SITE_MARK), Image.LANCZOS)
    mark_file.save(SITE_OUT / "aae-mark.png", optimize=True)
    sign(SITE_SIGN).save(SITE_OUT / "aae-sign.png", optimize=True)
    return [SITE_OUT / "aae-mark.png", SITE_OUT / "aae-sign.png"]


def main() -> list[Path]:
    written = []
    for size in SIZES:
        path = OUT / f"icon-{size}.png"
        icon(size).save(path, optimize=True)
        written.append(path)
    icon(1024).save(MARK, optimize=True)
    written.append(MARK)
    maskable(max(SIZES)).save(OUT / "icon-maskable-512.png", optimize=True)
    written.append(OUT / "icon-maskable-512.png")
    written.extend(brand())
    written.extend(site())
    return written


if __name__ == "__main__":
    for path in main():
        print(path)
