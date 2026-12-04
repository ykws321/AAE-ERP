"""Removes the rim of the old background from a keyed RGBA picture.

The soft band of the alpha (old baked shadow, spill) goes, the alpha goes in by ~1.5 px,
and the colour of the outer 3 px comes from the clean inside nearby.
The page gives the shadow (CSS drop-shadow).
usage: clean_edge.py <in.webp> <out.webp> [erode px]"""

import sys

import cv2
import numpy as np
from PIL import Image

src, dst = sys.argv[1], sys.argv[2]
erode = float(sys.argv[3]) if len(sys.argv) > 3 else 1.5
im = Image.open(src).convert("RGBA")
a = np.asarray(im.getchannel("A")).astype(np.float32) / 255
a = np.clip((a - 0.55) / 0.4, 0, 1)
rgb = np.asarray(im.convert("RGB")).astype(np.float32)
# inside: fully opaque and 3 px away from any edge
inner = cv2.erode((a > 0.995).astype(np.float32), np.ones((7, 7), np.uint8))


# colour of the clean inside nearby: blur of colour*inside / blur of inside
def blur(x, r):
    return cv2.GaussianBlur(x.astype(np.float32), (0, 0), r)


w = blur(inner, 3.5)
fill = np.stack([blur(rgb[..., k] * inner, 3.5) for k in range(3)], -1) / np.maximum(
    w[..., None], 1e-4
)
ring = (a > 0) & (inner < 0.5)
out_rgb = np.where(ring[..., None] & (w[..., None] > 0.02), fill, rgb)
# alpha in by `erode` px: a minimum over a disc, then a light blur back
k = int(np.ceil(erode)) * 2 + 1
ae = cv2.erode(a, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
ae = blur(ae, 1.0)
ae = np.clip((ae - 0.08) / 0.9, 0, 1)
res = np.dstack([np.clip(out_rgb, 0, 255), ae * 255]).astype(np.uint8)
Image.fromarray(res, "RGBA").save(dst, "WEBP", quality=90, method=6, exact=True)
print(dst, "rim px", int(ring.sum()))
