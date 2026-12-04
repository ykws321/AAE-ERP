"""Key the paper out of a top-down photo of a dry product that ends in its own edge
(a heap) on plain paper.

usage: key_heap.py <in.png> <out.webp> <site_tex.webp> [width]

The product layer stays opaque, the edge and the grains get their own soft alpha, the paper goes.
The colour of the product is matched to the site photo of the same product.
Prints the edge row (part of the height) where the solid layer ends in most columns.
"""

import json
import sys

import cv2
import numpy as np
from PIL import Image

src, dst, ref = sys.argv[1:4]
OW = int(sys.argv[4]) if len(sys.argv) > 4 else 1000
rgb = np.asarray(Image.open(src).convert("RGB")).astype(np.float32) / 255
h, w, _ = rgb.shape


def smooth(x, a, b):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


# ---- the paper: a smooth fit over the bright, grey pixels of the lower part
lum = rgb.mean(2)
sat = rgb.max(2) - rgb.min(2)
cand = (lum > np.percentile(lum[int(h * 0.85) :], 40) - 0.02) & (sat < 0.12)
cand[: int(h * 0.55)] = False
ys, xs = np.nonzero(cand)
if len(ys) > 80000:
    sel = np.random.default_rng(3).choice(len(ys), 80000, replace=False)
    ys, xs = ys[sel], xs[sel]
u, v = xs / w - 0.5, ys / h - 0.5
A = np.stack([np.ones_like(u), u, v, u * u, v * v, u * v], 1)
yy, xx = np.mgrid[0:h, 0:w]
U, V = xx / w - 0.5, yy / h - 0.5
F = np.stack([np.ones_like(U), U, V, U * U, V * V, U * V], -1)
paper = np.empty_like(rgb)
for c in range(3):
    t = rgb[ys, xs, c]
    k = np.linalg.lstsq(A, t, rcond=None)[0]
    for _ in range(3):
        keep = (t - A @ k) > -0.015
        k = np.linalg.lstsq(A[keep], t[keep], rcond=None)[0]
    paper[..., c] = F @ k

# ---- alpha: how far each pixel goes from the paper toward the product colour
prod = np.median(rgb[: int(h * 0.45)].reshape(-1, 3), 0)
vec = prod[None, None] - paper
a0 = ((rgb - paper) * vec).sum(2) / np.maximum((vec * vec).sum(2), 1e-4)
a = smooth(a0, 0.035, 0.9)
# the layer itself is opaque: everything above the edge, and the solid body of the edge
solid = (cv2.GaussianBlur(a, (0, 0), 3) > 0.55).astype(np.uint8)
solid = cv2.morphologyEx(
    solid, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15))
)
# the edge: the first row (from the top) where the layer covers clearly less than it does at the top
cover = np.convolve(cv2.GaussianBlur(a, (0, 0), 2).mean(1), np.ones(15) / 15, "same")
top = np.median(cover[int(h * 0.05) : int(h * 0.4)])
edge = int(np.argmax((cover < top * 0.9) & (np.arange(h) > h * 0.3)))
# high above the edge the layer is opaque; toward the edge the keyed alpha takes over slowly
rows = np.arange(h)[:, None].astype(np.float32)
force = 1 - smooth(
    rows, edge - h * 0.2, edge - h * 0.03
)  # a long hand-over: no row where the layer changes at once
a = np.maximum(a, force)
core = (a > 0.9).astype(np.float32)

# ---- colour of the product: unmixed from the paper, matched to the site photo
fg = paper + (rgb - paper) / np.maximum(a, 0.05)[..., None]
fg = np.where((a > 0.97)[..., None], rgb, fg)
local = (
    cv2.GaussianBlur(rgb * core[..., None], (0, 0), 25)
    / np.maximum(cv2.GaussianBlur(core, (0, 0), 25), 1e-3)[..., None]
)
local = np.where((cv2.GaussianBlur(core, (0, 0), 25) > 0.02)[..., None], local, prod)
fg = np.where((a < 0.25)[..., None], local + (fg - local) * smooth(a, 0.05, 0.25)[..., None], fg)
site = np.asarray(Image.open(ref).convert("RGB")).astype(np.float32).reshape(-1, 3).mean(0) / 255
mine = rgb[:edge].reshape(-1, 3).mean(0)
gain = np.clip(site / mine, 0.85, 1.2)
fg = np.clip(fg * gain[None, None], 0, 1)

oh = int(round(h * OW / w))
out = cv2.resize(np.dstack([fg * a[..., None], a]), (OW, oh), interpolation=cv2.INTER_AREA)
al = np.clip(out[..., 3], 0, 1)
col = np.clip(out[..., :3] / np.maximum(al, 1e-4)[..., None], 0, 1)
col = np.where((al > 1e-3)[..., None], col, 0)
Image.fromarray((np.dstack([col, al]) * 255 + 0.5).astype(np.uint8), "RGBA").save(
    dst, quality=80, alpha_quality=88, method=6
)
print(
    json.dumps(
        {
            "src": src,
            "size": [OW, oh],
            "edge": round(edge / h, 4),
            "gain": gain.round(3).tolist(),
            "paper": paper[int(h * 0.95), w // 2].round(3).tolist(),
        }
    )
)
