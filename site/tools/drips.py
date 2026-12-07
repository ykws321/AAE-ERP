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
FADE = 12  # rows above the curve where a drip laid over the lip fades into it
SMALLEST = 0.7  # a drip that would be smaller takes the shape of another drip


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


def tip(pre, xa, xb):
    """The drip of columns xa..xb: its lowest row and the middle of its tip."""
    region = pre[:, xa : xb + 1, 3]
    bottom = int(lowest(region).max())
    xc = xa + float(np.mean(np.nonzero(region[bottom - 20 : bottom + 1] > 127)[1]))
    return bottom, xc


def lay(pre, wet, low, src, dst, cap, mirror):
    """Lays the drip of run src over the lip at run dst, hanging under the tip of the drip that
    was there; smaller (the same in both directions) if it would end below cap. Only the drip
    is taken, from its own curve down: its lip, with the dark rim of its edge, stays behind.
    The drip is lifted until its curve is nowhere below the curve at dst, so its top lies in the
    solid lip and no gap opens; there it fades in over a few rows. Premultiplied RGBA.
    low: the lowest row of the lip still in each column (the edge outside the runs)."""
    h, w = wet.shape[:2]
    (sa, sb, sline), (da, db, dline) = src, dst
    s_bottom, s_xc = tip(pre, sa, sb)
    s_top = float(np.interp(s_xc, np.arange(sa, sb + 1), sline))
    d_xc = tip(pre, da, db)[1]
    d_top = float(np.interp(d_xc, np.arange(da, db + 1), dline))
    s = min(1.0, (cap - d_top) / (s_bottom - s_top))
    y0 = int(np.floor(s_top - 12 / s))  # the drip with a few rows of lip above its curve
    src_px = pre[y0:, sa : sb + 1].astype(np.float32)
    sl = np.asarray(sline, dtype=np.float64)
    ax = s_xc - sa  # the anchor in the region
    if mirror:
        src_px, sl = src_px[:, ::-1], sl[::-1]
        ax = (sb - sa) - ax
    img = Image.fromarray(np.round(np.clip(src_px, 0, 255)).astype(np.uint8), "RGBa")
    if s < 1:
        size = (max(1, round(src_px.shape[1] * s)), max(1, round(src_px.shape[0] * s)))
        img = img.resize(size, Image.LANCZOS)
    part = np.asarray(img).astype(np.float32)
    ox = d_xc - ax * s
    under = low.copy()
    under[da : db + 1] = dline
    cols = np.arange(w, dtype=np.float64)
    # the curve of the drip where it is laid, before the lift
    curve_at = np.interp(
        cols, ox + np.arange(len(sl)) * s, d_top + (sl - s_top) * s, np.inf, np.inf
    )
    inside = np.isfinite(curve_at)
    lift = max(0.0, float(np.max(curve_at[inside] - under[inside])))
    oy = int(round(d_top - lift - (s_top - y0) * s))
    curve_at = curve_at - lift
    oxi = int(round(ox))
    layer = np.zeros_like(wet)
    x0, x1 = max(0, oxi), min(w, oxi + part.shape[1])
    hh = min(part.shape[0], h - oy)
    layer[oy : oy + hh, x0:x1] = part[:hh, x0 - oxi : x1 - oxi]
    ys = np.arange(h, dtype=np.float64)[:, None]
    t = np.clip((ys - (curve_at[None, :] - 6)) / 8, 0, 1)
    t[:, ~inside] = 0
    layer *= (t * t * (3 - 2 * t))[..., None]
    wet[:] = layer + wet * (1 - layer[..., 3:4] / 255)
    return s, (x0, x1), lift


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
    wet, done = lip.copy(), []
    edge = lowest(lip[..., 3])
    need = []
    for xa, xb, line in curves:
        bottom, xc = tip(pre, xa, xb)
        top = float(np.interp(xc, np.arange(xa, xb + 1), line))
        need.append(min(1.0, (cap - top) / (bottom - top)))
    # the drips that fit first: the still as it is in their columns; then the others over them
    for (xa, xb, _), n in zip(curves, need, strict=True):
        if n >= 1:
            wet[:, xa : xb + 1] = pre[:, xa : xb + 1]
    for k, ((xa, xb, _), n) in enumerate(zip(curves, need, strict=True)):
        if n >= 1:
            done.append("as is")
            continue
        # A drip that would be much smaller than the others (owner 07.12: a thin drip) takes the
        # shape of another drip of the same still that fits, mirrored, as wide as can be.
        src, mirror = curves[k], False
        if n < SMALLEST:
            fit = [
                c for c, m in zip(curves, need, strict=True) if m >= 0.75 and c[1] - c[0] <= xb - xa
            ]
            if fit:
                src, mirror = max(fit, key=lambda c: c[1] - c[0]), True
        s, cols, lift = lay(pre, wet, edge, src, curves[k], cap, mirror)
        name = "own" if src is curves[k] else f"from {src[0]}-{src[1]}, mirrored"
        done.append(f"{name}, size {s:.2f}, lifted {lift:.0f}, columns {cols} of {xa}-{xb}")
    save(wet, path)
    # the lip still keeps only the rows under the band (and 16 above): the page shows it only
    # there. It is the bottom of the frame: the page finds its first row from its height.
    save(lip[int(lip_row * h) - 16 :], path.replace(".webp", "-lip.webp"))
    print(path, "drips:", *done, sep="\n  ", file=sys.stderr)
    print(json.dumps(profile(wet[..., 3]), separators=(",", ":")))


if __name__ == "__main__":
    main(sys.argv[1], float(sys.argv[2]), float(sys.argv[3]))
