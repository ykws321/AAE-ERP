"""Makes the 2 stills of a drip band of the palette hero from a frame of its drip footage.

usage: uv run --no-project --with pillow --with numpy python drips.py
         <packed.mp4> <frame> <lip> <reach> <out>
  packed.mp4  the packed drip footage: colour on the left half, alpha in the green of the right half
              (site/tools/build_flow.py; in git history: site/public/media/flow/<id>.mp4 of 0e4e5f6)
  frame       the frame to take: one whose longest drip ends above the reach
              (rasp 35, apple 52: the drips the owner approved on 07.12)
  lip         FLOWS[id].lip of palette.js: the row on the lower edge of the band, part of the
              height, just above the product's own lip (rasp 0.588, apple 0.619: the lip hangs
              as low as the dry heaps)
  reach       --reach of palette.css: a drip ends at most reach x the wall height below the band
  out         media/flow/<id>.webp; the lip still goes to media/flow/<id>-lip.webp
Prints the new FLOWS[id].prof. Needs ffmpeg on the PATH.

Why: the hero shows real drips, as the camera saw them (owner 07.12: drips that were cut, made
smaller or moved from another place read as glued pieces). The last frame of the footage has
drips longer than the reach, the first has none: a frame in between has every drip real and
short enough. The page draws this still as it is at rest (shared/flow.js).
What:
1. The frame: colour and alpha of the packed footage. The alpha up to 0.42 is the shadow baked
   into the footage and goes to 0 (the page casts its own shadow from the shape); above it the
   product keeps its soft edge. A light unsharp mask gives back the detail of the video codec.
2. The lip still: the same frame with the drips taken off. Under each drip (with the flare of
   its neck) the product ends on a smooth curve from the lip on the left to the lip on the
   right (cubic, both slopes kept, never above the higher side), 1.5 px soft. The page shows it
   only under a drip that is up: before the intro and at a side of the band. It keeps only the
   rows under the band (and 16 above): the bottom of the frame, the page finds its first row
   from its height.
3. prof: the lowest row of the product in 128 columns, the highest of each column's pixels.
"""

import json
import os
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image, ImageFilter

N_COLS = 128
SHADOW = 0.42  # the baked shadow of the footage never goes above alpha 0.40 (build_flow.py)


def lowest(alpha):
    """The lowest row of the product in each pixel column (alpha over half); 0 where none."""
    h = alpha.shape[0]
    solid = alpha > 127
    return np.where(solid.any(axis=0), h - 1 - np.argmax(solid[::-1], axis=0), 0).astype(np.float64)


def profile(alpha):
    h, w = alpha.shape
    low = lowest(alpha)
    cols = [low[int(i * w / N_COLS) : int((i + 1) * w / N_COLS)] for i in range(N_COLS)]
    return [round(float(c.max()) / h, 4) for c in cols]


def runs(prof):
    """The drip runs of flow.js (Flow.add): [a, b) in columns, the neck flare included."""
    p, n = prof, len(prof)
    base = sorted(p)[int(n * 0.2)]
    thr = base + 0.045
    out, end, i = [], 0, 0
    while i < n:
        if p[i] > thr:
            j = i
            while j < n and p[j] > thr:
                j += 1
            a, b = i, j
            while a > end and p[a - 1] < p[a] and p[a - 1] > base + 0.006:
                a -= 1
            while b < n and p[b] < p[b - 1] and p[b] > base + 0.006 and not p[b] > thr:
                b += 1
            out.append((a, b))
            end, i = b, b
        else:
            i += 1
    return out


def curve(x0, y0, s0, x1, y1, s1, xs):
    """Cubic Hermite from (x0, y0) with slope s0 to (x1, y1) with slope s1."""
    t = (xs - x0) / (x1 - x0)
    dx = x1 - x0
    h00, h10 = 2 * t**3 - 3 * t**2 + 1, t**3 - 2 * t**2 + t
    h01, h11 = -2 * t**3 + 3 * t**2, t**3 - t**2
    return h00 * y0 + h10 * dx * s0 + h01 * y1 + h11 * dx * s1


def lip_alpha(alpha, prof):
    """The alpha of the lip still: under each drip run the product ends on a smooth curve."""
    h, w = alpha.shape
    low = lowest(alpha)
    cw = w / len(prof)
    out = alpha.copy()
    ys = np.arange(h, dtype=np.float64)[:, None]
    for a, b in runs(prof):
        # 2 px into the lip on each side, where the photo's own edge is
        xa = max(0, int(round(a * cw)) - 2)
        xb = min(w - 1, int(round(b * cw)) + 1)
        k = 6  # the slope of each side, from the 6 px beyond it
        sa = (low[xa] - low[max(0, xa - k)]) / k if xa >= k else 0.0
        sb = (low[min(w - 1, xb + k)] - low[xb]) / k if xb + k < w else 0.0
        sa, sb = float(np.clip(sa, -0.6, 0.6)), float(np.clip(sb, -0.6, 0.6))
        xs = np.arange(xa, xb + 1, dtype=np.float64)
        line = np.maximum(curve(xa, low[xa], sa, xb, low[xb], sb, xs), min(low[xa], low[xb]) - 1)
        out[:, xa : xb + 1] *= np.clip(line[None, :] + 1.0 - ys, 0, 1.5) / 1.5
    return out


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

    def save(a, path, top=0):
        rgba = np.concatenate([colour, a[..., None]], axis=-1)[top:]
        img = Image.fromarray(np.round(rgba).astype(np.uint8), "RGBA")
        img.save(path, "WEBP", quality=92, alpha_quality=100, method=6)

    save(alpha, out)
    prof = profile(alpha)
    save(lip_alpha(alpha, prof), out.replace(".webp", "-lip.webp"), int(lip_row * h) - 16)
    print(f"{out}: frame {n}, longest drip ends at row {end} of {cap}", file=sys.stderr)
    print(json.dumps(prof, separators=(",", ":")))


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4]), sys.argv[5])
