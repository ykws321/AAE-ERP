"""Makes the still of a drip band of the palette hero from a frame of its drip footage.

usage: uv run --no-project --with pillow --with numpy python drips.py
         <packed.mp4> <frame> <lip> <reach> <out>
  packed.mp4  the packed drip footage: colour on the left half, alpha in the green of the right half
              (site/tools/build_flow.py; in git history: site/public/media/flow/<id>.mp4 of 0e4e5f6)
  frame       the frame to take: one whose longest drip ends above the reach
              (rasp 35, apple 52: the drips the owner approved on 07.12)
  lip         the row on the lower edge of the band, part of the height, just above the product's
              own lip (rasp 0.588, apple 0.619; PHOTOS[id].row of shared/wall.js is about it, in px)
  reach       --reach of palette.css: a drip ends at most reach x the wall height below the band
  out         media/flow/<id>.webp; then take its facts for the page with tools/wall_edges.py
Needs ffmpeg on the PATH.

Why: the hero shows real drips, as the camera saw them (owner 07.12: drips that were cut, made
smaller or moved from another place read as glued pieces). The last frame of the footage has
drips longer than the reach, the first has none: a frame in between has every drip real and
short enough. The page draws this still as it is at rest (shared/wall.js).
What: colour and alpha of the packed footage. The alpha up to 0.42 is the shadow baked
into the footage and goes to 0 (the page casts no shadow, owner 07.12); above it the
product keeps its soft edge. A light unsharp mask gives back the detail of the video codec.
"""

import os
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image, ImageFilter

SHADOW = 0.42  # the baked shadow of the footage never goes above alpha 0.40 (build_flow.py)


def lowest(alpha):
    """The lowest row of the product in each pixel column (alpha over half); 0 where none."""
    h = alpha.shape[0]
    solid = alpha > 127
    return np.where(solid.any(axis=0), h - 1 - np.argmax(solid[::-1], axis=0), 0).astype(np.float64)


def frame(video, n):
    """Frame n of the packed footage: straight colour (RGB) and alpha (0-255)."""
    with tempfile.TemporaryDirectory() as tmp:
        png = os.path.join(tmp, "frame.png")
        pick = f"select=eq(n\\,{n})"
        args = ["ffmpeg", "-v", "error", "-y", "-i", video, "-vf", pick, "-frames:v", "1", png]
        subprocess.run(args, check=True)
        packed = np.array(Image.open(png).convert("RGB"))
    w = packed.shape[1] // 2
    return packed[:, :w], packed[:, w:, 1].astype(np.float32)


def main(video, n, lip_row, reach, out):
    rgb, alpha = frame(video, n)
    h = alpha.shape[0]
    alpha = np.clip((alpha - SHADOW * 255) / (1 - SHADOW), 0, 255)
    cap = int(np.floor(lip_row * (1 + reach) * h)) - 2
    end = int(lowest(alpha).max())
    if end > cap:
        raise SystemExit(f"frame {n}: a drip ends at row {end}, below the reach ({cap})")
    sharp = Image.fromarray(rgb).filter(
        ImageFilter.UnsharpMask(radius=1.4, percent=70, threshold=2)
    )
    colour = np.asarray(sharp).astype(np.float32)

    rgba = np.concatenate([colour, alpha[..., None]], axis=-1)
    img = Image.fromarray(np.round(rgba).astype(np.uint8), "RGBA")
    img.save(out, "WEBP", quality=92, alpha_quality=100, method=6)
    print(f"{out}: frame {n}, longest drip ends at row {end} of {cap}", file=sys.stderr)


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4]), sys.argv[5])
