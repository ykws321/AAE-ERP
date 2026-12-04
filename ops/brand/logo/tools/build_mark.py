import numpy as np
from PIL import Image
im = np.asarray(Image.open('/mnt/user-data/uploads/de36a5e1-image.jpg').convert('RGB')).astype(float)
R, G, B = im[..., 0], im[..., 1], im[..., 2]
white = (R > 200) & (G > 200) & (B > 190)
light = (G > 185) & (R > 140) & (B < 180) & ~white

def runs(col):
    ys = np.where(col)[0]
    out = []
    if not len(ys):
        return out
    s = p = ys[0]
    for y in ys[1:]:
        if y != p + 1:
            out.append((s, p)); s = y
        p = y
    out.append((s, p)); return out

def edge(mask, x0, x1, y0, y1, pick):
    pts = []
    for x in range(x0, x1 + 1):
        rr = [r for r in runs(mask[y0:y1, x]) if r[1] - r[0] >= 1]
        v = pick(rr)
        if v is not None:
            pts.append((x + 0.5, v + y0))
    return np.array(pts)

def fit(pts, deg=5):
    c = np.polyfit(pts[:, 0], pts[:, 1], deg)
    f = lambda x: np.polyval(c, x)
    f.slope = lambda x: float(np.polyval(np.polyder(c), x))
    return f

def round_join(f_in, x_in, dir_in, f_out, x_out, dir_out, k):
    """Скругление по касательным: приходим по f_in в x_in (dir_in = +1 вправо, -1 влево),
    уходим по f_out из x_out в сторону dir_out."""
    p0 = np.array([x_in, float(f_in(x_in))]); p3 = np.array([x_out, float(f_out(x_out))])
    t_in = np.array([dir_in, dir_in * f_in.slope(x_in)]); t_in /= np.linalg.norm(t_in)
    t_out = np.array([dir_out, dir_out * f_out.slope(x_out)]); t_out /= np.linalg.norm(t_out)
    c1 = p0 + k * t_in; c2 = p3 - k * t_out
    return f"C{c1[0]:.2f},{c1[1]:.2f} {c2[0]:.2f},{c2[1]:.2f} {p3[0]:.2f},{p3[1]:.2f}"

def cr(points):
    """Catmull-Rom через точки -> кубические сегменты Безье."""
    d = []
    P = [points[0]] + points + [points[-1]]
    for i in range(1, len(P) - 2):
        p0, p1, p2, p3 = map(np.array, P[i - 1:i + 3])
        c1 = p1 + (p2 - p0) / 6; c2 = p2 - (p3 - p1) / 6
        d.append(f"C{c1[0]:.2f},{c1[1]:.2f} {c2[0]:.2f},{c2[1]:.2f} {p2[0]:.2f},{p2[1]:.2f}")
    return " ".join(d)

def curve(f, xa, xb, step=3):
    n = max(2, int(abs(xb - xa) / step))
    xs = np.linspace(xa, xb, n + 1)
    return [(x, float(f(x))) for x in xs]

# --- лист -------------------------------------------------------------------------------
top = fit(edge(light, 56, 192, 40, 120, lambda rr: rr[0][0] - 0.5 if rr else None))
bot = fit(edge(light, 56, 190, 40, 120, lambda rr: rr[-1][1] + 0.5 if rr else None))
vu = fit(edge(light, 90, 189, 40, 120, lambda rr: rr[0][1] + 0.5 if len(rr) >= 2 else None), 4)
vl = fit(edge(light, 90, 189, 40, 120, lambda rr: rr[1][0] - 0.5 if len(rr) >= 2 else None), 4)
L = (52.0, 87.6); TR = (195.6, 90.4); BR = (192.4, 103.0); V = (86.5, 88.6)
leaf = [L] + curve(top, 56, 192)[1:] + [TR]
part1 = f"M{L[0]},{L[1]} " + cr(leaf)
back = [TR] + curve(vu, 189, 92) + [V]
part2 = cr(back)
fwd = [V] + curve(vl, 92, 189) + [BR]
part3 = cr(fwd)
low = [BR] + curve(bot, 189, 56) + [L]
part4 = cr(low)
leaf_d = f"{part1} {part2} {part3} {part4} Z"

# --- ладонь -----------------------------------------------------------------------------
hb = fit(edge(white, 56, 194, 110, 170, lambda rr: rr[-1][1] + 1.0 if rr else None), 6)
sw = fit(edge(white, 56, 121, 110, 170, lambda rr: rr[-1][0] - 0.9 if rr else None), 4)   # верх «пальцев»
pt = fit(edge(white, 97, 194, 110, 170, lambda rr: rr[0][0] - 0.9 if rr else None), 5)    # верх ладони
th = fit(edge(white, 97, 121, 110, 170, lambda rr: rr[0][1] + 0.5 if len(rr) >= 2 else None), 3)  # низ большого пальца
RT = (198.6, 114.0)
# скругления: кончик пальцев слева, кончик большого пальца, конец выемки
outer = curve(hb, 56, 194)
d = [f"M{56},{float(sw(56)):.2f}"]
d.append(round_join(sw, 56, -1, hb, 56, +1, 9.0))
d.append(cr(outer + [RT]))
d.append(cr([RT] + curve(pt, 194, 98)))
d.append(round_join(pt, 98, -1, th, 98, +1, 4.2))
d.append(cr(curve(th, 98, 120)))
d.append(round_join(th, 120, +1, sw, 120, -1, 3.2))
d.append(cr(curve(sw, 120, 56)))
d.append("Z")
hand_d = " ".join(d)
open('ops/brand/logo/tools/leaf.d', 'w').write(leaf_d); open('ops/brand/logo/tools/hand.d', 'w').write(hand_d)
print(len(leaf_d), len(hand_d))
