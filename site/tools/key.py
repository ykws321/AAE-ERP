"""Blue-screen keyer for product footage.

matte(rgb) -> (fg_rgb, alpha_obj, shadow)
  rgb       float32 HxWx3, 0..1
  fg_rgb    unmixed, despilled colour of the object
  alpha_obj coverage of the object
  shadow    0..1 darkness of the soft shadow on the wall
"""

import cv2
import numpy as np


def _smooth(x, a, b):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def fit_wall(rgb, mask):
    """Quadratic fit of the clean wall colour from confident wall pixels."""
    h, w, _ = rgb.shape
    ys, xs = np.nonzero(mask)
    if len(ys) > 60000:
        sel = np.random.default_rng(1).choice(len(ys), 60000, replace=False)
        ys, xs = ys[sel], xs[sel]
    u, v = xs / w - 0.5, ys / h - 0.5
    A = np.stack([np.ones_like(u), u, v, u * u, v * v, u * v], 1)
    yy, xx = np.mgrid[0:h, 0:w]
    U, V = xx / w - 0.5, yy / h - 0.5
    F = np.stack([np.ones_like(U), U, V, U * U, V * V, U * V], -1)
    out = np.empty_like(rgb)
    for c in range(3):
        t = rgb[ys, xs, c]
        k = np.linalg.lstsq(A, t, rcond=None)[0]
        for _ in range(3):  # drop shadowed pixels: keep the bright side of the fit
            r = t - A @ k
            keep = r > -0.02
            k = np.linalg.lstsq(A[keep], t[keep], rcond=None)[0]
        out[..., c] = F @ k
    return np.clip(out, 0, 1)


def blueness(rgb):
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    return (b - np.maximum(r, g)) / np.maximum(b, 1e-3)


def matte(
    rgb,
    wall=None,
    lo=0.30,
    hi=0.90,
    shadow_gain=0.8,
    shadow_dead=0.07,
    shadow_reach=120,
    shadow_cap=0.5,
    edge_px=3,
):
    s = blueness(rgb)
    if wall is None:
        wall = fit_wall(rgb, (s > 0.5) & (rgb[..., 2] > 0.45))
    sw = np.maximum(blueness(wall), 0.2)
    a = 1 - _smooth(s / sw, lo, hi)
    # holes: transparent islands that do not touch the open wall are reflections
    # of the wall on the wet surface
    bg = (a < 0.5).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(bg, 8)
    if n > 1:
        big = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        small = (lab != big) & (lab != 0) & (stats[lab, cv2.CC_STAT_AREA] < 0.004 * bg.size)
        a = np.where(small, 1.0, a)
        hole_zone = cv2.dilate(small.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
        a = np.where(hole_zone, np.maximum(a, cv2.blur(a.astype(np.float32), (5, 5))), a)
    a = a.astype(np.float32)
    # unmix the object colour from the wall
    aa = np.maximum(a, 0.08)[..., None]
    fg = np.clip((rgb - (1 - a[..., None]) * wall) / aa, 0, 1)
    # despill: inside, blue never exceeds the stronger of red and green
    mx = np.maximum(fg[..., 0], fg[..., 1])
    fg[..., 2] = np.minimum(fg[..., 2], mx * 1.05 + 0.01)
    # edge band: blue is held at the ratio of the body colour
    solid = a > 0.97
    body = solid & (mx > 0.2) & (mx - fg[..., 2] > 0.08)
    if body.sum() > 500:
        q = float(np.median(fg[..., 2][body] / mx[body]))
        k = 2 * edge_px + 1
        band = cv2.dilate((a < 0.9).astype(np.uint8), np.ones((k, k), np.uint8)) > 0
        lim = mx * (q * 1.25) + 0.012
        fg[..., 2] = np.where(band, np.minimum(fg[..., 2], lim), fg[..., 2])
    # shadow on the wall: only the contact shadow next to the object,
    # not the wide darkening of the wall
    ratio = rgb[..., 2] / np.maximum(wall[..., 2], 1e-3)
    sh = np.clip((1 - ratio - shadow_dead) / 0.7, 0, 1) ** 1.2 * shadow_gain
    scale = rgb.shape[0] / 2688.0
    dist = cv2.distanceTransform((a < 0.5).astype(np.uint8), cv2.DIST_L2, 5)
    reach = shadow_reach * scale
    sh = sh * (1 - _smooth(dist, 0.3 * reach, reach))
    sh = cv2.GaussianBlur(sh.astype(np.float32), (0, 0), max(0.8, 2.2 * scale))
    sh = np.minimum(sh, shadow_cap) * (1 - a)
    return fg.astype(np.float32), a, sh.astype(np.float32)


INK = np.array([26, 19, 16], np.float32) / 255


def rgba(rgb, **kw):
    """Straight-alpha RGBA (float) with the shadow merged in as dark ink."""
    fg, a, sh = matte(rgb, **kw)
    out_a = a + (1 - a) * sh
    col = (fg * a[..., None] + INK * ((1 - a) * sh)[..., None]) / np.maximum(out_a, 1e-4)[..., None]
    return np.dstack([np.clip(col, 0, 1), out_a])


def over(rgba_img, ground=(246, 244, 239)):
    g = np.array(ground, np.float32) / 255
    a = rgba_img[..., 3:4]
    return rgba_img[..., :3] * a + g * (1 - a)
