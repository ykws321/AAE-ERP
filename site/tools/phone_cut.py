"""The part of a hero photo that a phone shows, for public/shared/wall.js (PHOTOS, cut).

usage: uv run --no-project --with pillow python phone_cut.py <photo.webp> <left> <right>

On a phone a band is 64-108 px wide and shows about a third of its photo. The rest is loaded for
nothing: 1.6 MB for 5 bands. This cuts the columns left..right out at full height and sharpness and
writes <photo>-m.webp next to the photo. left and right go to `cut` of the photo in wall.js; the
test of wall.js checks that every phone stays inside them.
"""

import sys
from pathlib import Path

from PIL import Image

source, left, right = Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
photo = Image.open(source).convert("RGBA")
if not 0 <= left < right <= photo.width:
    raise SystemExit(f"{source.name}: столбцы {left}–{right} вне фото шириной {photo.width}")
target = source.with_name(f"{source.stem}-m.webp")
photo.crop((left, 0, right, photo.height)).save(target, quality=86, method=6, alpha_quality=90)
print(f"{target.name}: {right - left}×{photo.height}, {target.stat().st_size // 1024} КБ")
