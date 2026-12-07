"""Readies a drip still of the palette hero: its drips fit the reach; a lip still without drips.

usage: uv run --no-project --with pillow --with numpy python drips.py <still.webp> <lip> <reach>
  still  media/flow/<id>.webp without its baked shadow (unshadow.py); it is written over
  lip    FLOWS[id].lip of palette.js: the row on the lower edge of the band, part of the height
  reach  --reach of palette.css: a drip ends at most reach x the wall height below the band
Writes media/flow/<id>-lip.webp (the bottom of the frame, from 16 rows above the band edge)
and prints the new FLOWS[id].prof.

Why: the page drew every drip from one still and moved its lower part up under the lip,
column by column. That left straight cuts, steps and stubs at the lip (owner 07.12). Now the
page lays each drip, whole, over a clean lip (shared/flow.js), so:
1. The lip still: under each drip (with the flare of its neck) the product ends on a smooth
   curve from the lip on the left to the lip on the right (cubic, both slopes kept, never
   above the higher side), 1.5 px soft.
2. A drip longer than the reach is made smaller here, once, the same in both directions
   (never stretched): it hangs from the same point of the curve and ends at the reach. Its
   top fades into the lip above the curve, where the lip is solid, so no seam shows. At rest
   every drip on the page is this still as it is.
3. prof: the lowest row of the product in 128 columns, the highest of each column's pixels.
Run it on the stills as they came from unshadow.py (git history): on its own output it finds
that the drips fit and makes the same lip still again.
"""

import json
import sys

import numpy as np
from PIL import Image

N_COLS = 128
FADE = 12  # rows above the curve where a smaller drip fades into the lip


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


def lip_curves(alpha, prof):
    """For each drip run: its pixel columns xa..xb and the curve of the lip under it."""
    h, w = alpha.shape
    low = lowest(alpha)
    cw = w / len(prof)
    out = []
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
        out.append((xa, xb, line))
    return out


def smaller(pre, lip, xa, xb, line, cap):
    """Lays the drip of columns xa..xb over the lip, smaller, so it ends at cap. Premultiplied."""
    h = pre.shape[0]
    region = pre[:, xa : xb + 1]
    bottom = int(lowest(region[..., 3]).max())
    alpha = region[..., 3] > 127
    # the middle of the drip's tip
    xc = xa + float(np.mean(np.nonzero(alpha[bottom - 20 : bottom + 1])[1]))
    top = float(np.interp(xc, np.arange(xa, xb + 1), line))
    s = (cap - top) / (bottom - top)
    if s >= 1:
        return 1.0
    y0 = int(np.floor(top - FADE / s - 2))  # the rows of the drip with the rows it fades over
    src = region[y0:].astype(np.float32)
    img = Image.fromarray(np.round(np.clip(src, 0, 255)).astype(np.uint8), "RGBa")
    size = (max(1, round(src.shape[1] * s)), max(1, round(src.shape[0] * s)))
    small = np.asarray(img.resize(size, Image.LANCZOS))
    small = small.astype(np.float32)
    # the anchor (xc, top) stays where it is
    ox = int(round(xc - (xc - xa) * s))
    oy = int(round(top - (top - y0) * s))
    layer = np.zeros_like(lip)
    hh, ww = min(small.shape[0], h - oy), min(small.shape[1], lip.shape[1] - ox)
    layer[oy : oy + hh, ox : ox + ww] = small[:hh, :ww]
    # the top of the smaller drip fades in above the curve, where the lip is solid
    cols = np.arange(lip.shape[1], dtype=np.float64)
    under = np.interp(cols, np.arange(xa, xb + 1), line, left=np.inf, right=np.inf)
    ys = np.arange(h, dtype=np.float64)[:, None]
    t = np.clip((ys - (under[None, :] - FADE - 1)) / FADE, 0, 1)
    layer *= (t * t * (3 - 2 * t))[..., None]
    lip[:] = layer + lip * (1 - layer[..., 3:4] / 255)
    return s


def straight(pre):
    out = pre.copy()
    a = out[..., 3:4]
    out[..., :3] = np.where(a > 0, out[..., :3] * 255 / np.maximum(a, 1e-6), 0)
    return out


def save(pre, path):
    Image.fromarray(np.round(np.clip(straight(pre), 0, 255)).astype(np.uint8), "RGBA").save(
        path, "WEBP", quality=92, alpha_quality=100, method=6
    )


def main(path, lip_row, reach):
    rgba = np.array(Image.open(path).convert("RGBA")).astype(np.float32)
    h = rgba.shape[0]
    pre = rgba.copy()
    pre[..., :3] *= pre[..., 3:4] / 255  # premultiplied, so resampling and fading keep the colour
    cap = int(np.floor(lip_row * (1 + reach) * h)) - 2
    prof = profile(pre[..., 3])
    curves = lip_curves(pre[..., 3], prof)
    lip = pre.copy()
    ys = np.arange(h, dtype=np.float64)[:, None]
    for xa, xb, line in curves:
        lip[:, xa : xb + 1] *= (np.clip(line[None, :] + 1.0 - ys, 0, 1.5) / 1.5)[..., None]
    wet, sizes = lip.copy(), []
    fits = [int(lowest(pre[:, xa : xb + 1, 3]).max()) <= cap for xa, xb, _ in curves]
    # the drips that fit first: the still as it is in their columns; then the smaller ones over them
    for (xa, xb, _), fit in zip(curves, fits, strict=True):
        if fit:
            wet[:, xa : xb + 1] = pre[:, xa : xb + 1]
    for (xa, xb, line), fit in zip(curves, fits, strict=True):
        sizes.append(1.0 if fit else round(smaller(pre, wet, xa, xb, line, cap), 3))
    save(wet, path)
    # the lip still keeps only the rows under the band (and 16 above): the page shows it only
    # there. It is the bottom of the frame: the page finds its first row from its height.
    save(lip[int(lip_row * h) - 16 :], path.replace(".webp", "-lip.webp"))
    print(path, "drip sizes:", sizes, file=sys.stderr)
    print(json.dumps(profile(wet[..., 3]), separators=(",", ":")))


if __name__ == "__main__":
    main(sys.argv[1], float(sys.argv[2]), float(sys.argv[3]))
