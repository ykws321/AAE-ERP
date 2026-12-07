"""Rebuild the packed drip video: smooth edge at 1.5x and even motion.

usage: build_flow.py <id> <frames_dir> <site_flow_dir> <out_dir>

Why: the keyed edge of 720p footage is 1 px wide, so a picture shown 1.5-2x larger gets
a stair edge;
the generated footage moves in a 4-frame beat (one frame of each 4 almost stands still).
What: the edge is drawn again at 1.5x from a smooth contour; the clock follows the real
motion, so every
output frame moves the same small step; in-between frames come from optical flow.
The stills of the site (start and end, 1.5x, cropped to 688 px of 720) stay as they are.
"""

import glob
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(__file__))
import cv2
import key
import numpy as np
from PIL import Image

pid, fdir, site, out = sys.argv[1:5]
os.makedirs(out, exist_ok=True)
VW, VH, CW, CH, FPS, SO = 720, 1280, 688, 1024, 30, 1.5
OW, OH = int(CW * SO), int(CH * SO)  # 1032 x 1536
KW = dict(shadow_gain=0.62, shadow_cap=0.38)
INK = key.INK


def load(p):
    return np.asarray(Image.open(p).convert("RGB")).astype(np.float32) / 255


frames = sorted(glob.glob(os.path.join(fdir, "*.png")))
N = len(frames)
print(pid, N, "frames: keying", flush=True)
mats = []
for f in frames:
    fg, a, sh = key.matte(load(f), **KW)
    mats.append(np.dstack([fg * a[..., None], a, sh]).astype(np.float32))

# ---- the real motion: how much of the picture changes from frame to frame
A = np.stack([m[:CH, :CW, 3] for m in mats])
step = np.abs(np.diff(A, axis=0)).mean((1, 2))
prog = np.concatenate([[0], np.cumsum(step)])
tip = np.array([int(np.nonzero((m[..., 3] > 0.5).sum(1) > 3)[0].max()) for m in mats])
settle = max(int(np.argmax(tip >= tip[-1] - 1)), N // 2)
D = round(settle / 24.0 / 1.12, 2)
M = int(round(D * FPS))
tau = np.linspace(0, 1, 2001)
v = (tau + 0.1) ** 0.55 * (1 - tau) ** 1.25
gcurve = np.concatenate([[0], np.cumsum((v[1:] + v[:-1]) / 2)])
gcurve /= gcurve[-1]
P = np.interp(np.linspace(0, 1, M), tau, gcurve) * prog[settle]
src = np.interp(
    P, prog[: settle + 1], np.arange(settle + 1)
)  # same step of motion per output frame
seq = list(src) + list(
    np.linspace(settle, N - 1, 7)[1:]
)  # 6 closing frames walk to the true last frame
print(f" drips stop at {settle} of {N}; {D:.2f} s, {len(seq)} frames", flush=True)

# ---- in-between frames from optical flow
dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
g8 = [
    np.clip(
        cv2.cvtColor(key.over(key.rgba(load(f), **KW)), cv2.COLOR_RGB2GRAY) * 255, 0, 255
    ).astype(np.uint8)
    for f in frames
]
flows = {}
yy, xx = np.mgrid[0:VH, 0:VW].astype(np.float32)


def between(i, f):
    if f < 1e-3 or i >= N - 1:
        return mats[min(i, N - 1)]
    if i not in flows:
        flows[i] = cv2.GaussianBlur(dis.calc(g8[i], g8[i + 1], None), (0, 0), 2)
    u = flows[i]
    f = np.float32(f)
    a = cv2.remap(
        mats[i],
        xx - f * u[..., 0],
        yy - f * u[..., 1],
        cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    )
    b = cv2.remap(
        mats[i + 1],
        xx + (1 - f) * u[..., 0],
        yy + (1 - f) * u[..., 1],
        cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    )
    return a * (1 - f) + b * f


def smooth(x, lo, hi):
    t = np.clip((x - lo) / (hi - lo), 0, 1)
    return t * t * (3 - 2 * t)


def ext(pm, w, s):
    num = cv2.GaussianBlur(pm * w[..., None], (0, 0), s)
    den = cv2.GaussianBlur(w, (0, 0), s)
    return num / np.maximum(den, 1e-4)[..., None], den


def up(F):
    """720p matte -> 1.5x straight colour (run on past the edge) and alpha with a smooth edge.
    Straight colour on both sides of the edge keeps the halved colour detail of yuv420
    from a light or dark rim."""
    F = F[:CH, :CW]
    big = cv2.resize(F, (OW, OH), interpolation=cv2.INTER_CUBIC)
    pm, a, sh = (
        np.clip(big[..., :3], 0, 1),
        np.clip(big[..., 3], 0, 1),
        np.clip(cv2.resize(F[..., 4], (OW, OH), interpolation=cv2.INTER_LINEAR), 0, 1),
    )
    a_s = smooth(
        cv2.GaussianBlur(a, (0, 0), 1.15), 0.34, 0.66
    )  # the contour of the object, round and 1.5 px soft
    inner = pm / np.maximum(a, 1e-3)[..., None]
    core = cv2.erode((a > 0.97).astype(np.uint8), np.ones((5, 5), np.uint8)).astype(
        np.float32
    )  # 2 px in from the keyed rim
    e1, d1 = ext(inner * core[..., None], core, 2.5)
    e2, d2 = ext(inner * core[..., None], core, 14)
    far = np.where((d1 > 0.02)[..., None], e1, e2)
    dist = cv2.distanceTransform((a_s > 0.5).astype(np.uint8), cv2.DIST_L2, 5)
    rim = (1 - smooth(dist, 0.5, 3.5))[..., None]  # 1 at the edge, 0 from 3.5 px inside
    col = np.clip(inner * (1 - rim) + far * rim, 0, 1)
    soft = cv2.GaussianBlur(col, (0, 0), 1.4)
    col = np.clip(col + 0.4 * (col - soft), 0, 1)
    sh = cv2.dilate(sh, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))) * (
        1 - a_s
    )  # the shadow starts right at the new edge, no light gap
    out_a = a_s + sh
    straight = (col * a_s[..., None] + INK * sh[..., None]) / np.maximum(out_a, 1e-4)[..., None]
    straight = np.where((out_a > 0.02)[..., None], straight, col)
    return np.clip(straight, 0, 1), out_a, a_s


# colour of the footage matched to the stills, start and end
def still(name):
    s = (
        np.asarray(Image.open(os.path.join(site, f"{pid}-{name}.webp")).convert("RGBA")).astype(
            np.float32
        )
        / 255
    )
    return s[..., :3] * s[..., 3:4], s[..., 3]


def gain(spm, sa, vpm, va):
    m = cv2.erode(((sa > 0.98) & (va > 0.98)).astype(np.uint8), np.ones((13, 13), np.uint8)) > 0
    return spm[m].mean(0) / vpm[m].mean(0)


f0, fN = up(mats[0]), up(mats[-1])
sA, sB = still("a"), still("b")
g0, g1 = gain(*sA, f0[0] * f0[1][..., None], f0[1]), gain(*sB, fN[0] * fN[1][..., None], fN[1])


def iou(x, y):
    return ((x > 0.5) & (y > 0.5)).sum() / max(1, ((x > 0.5) | (y > 0.5)).sum())


print(
    " gain",
    g0.round(3),
    g1.round(3),
    f"| IoU with stills: start {iou(sA[1], f0[1]):.4f} end {iou(sB[1], fN[1]):.4f}",
    flush=True,
)

dst = os.path.join(out, pid + ".mp4")
cmd = [
    "ffmpeg",
    "-v",
    "error",
    "-y",
    "-f",
    "rawvideo",
    "-pix_fmt",
    "rgb24",
    "-s",
    f"{OW * 2}x{OH}",
    "-r",
    str(FPS),
    "-i",
    "-",
    "-an",
    "-c:v",
    "libx264",
    "-preset",
    "slow",
    "-crf",
    "21",
    "-pix_fmt",
    "yuv420p",
    "-profile:v",
    "high",
    "-g",
    str(FPS),
    "-movflags",
    "+faststart",
    dst,
]
ff = subprocess.Popen(cmd, stdin=subprocess.PIPE)
prof = np.zeros(OW, np.float32)
areas = []
tips = []
for _n, sp in enumerate(seq):
    i = int(np.floor(sp))
    col, al, a_s = up(between(i, sp - i))
    t = min(1, sp / settle)
    g = g0 * (1 - t) + g1 * t
    col = np.clip(col * g, 0, 1)
    ff.stdin.write(
        (np.concatenate([col, np.repeat(al[..., None], 3, 2)], 1) * 255 + 0.5)
        .astype(np.uint8)
        .tobytes()
    )
    solid = a_s > 0.5
    low = np.where(solid.any(0), OH - 1 - np.argmax(solid[::-1], 0), 0)
    prof = np.maximum(prof, low)
    areas.append(int(solid.sum()))
    tips.append(int(low.max()))
ff.stdin.close()
ff.wait()

endS = sB[1] > 0.5
prof = np.maximum(prof, np.where(endS.any(0), OH - 1 - np.argmax(endS[::-1], 0), 0))
K = 129
pk = prof.reshape(K, OW // K).max(1) / OH
da = np.diff(areas)
info = {
    "id": pid,
    "vw": OW,
    "vh": OH,
    "fps": FPS,
    "frames": len(seq),
    "seconds": round(len(seq) / FPS, 2),
    "prof": [round(float(q), 3) for q in pk],
    "area_step": da.tolist(),
    "tip_step": np.diff(tips).tolist(),
    "bytes": os.path.getsize(dst),
}
with open(os.path.join(out, pid + ".json"), "w", encoding="utf-8") as file:
    json.dump(info, file)
print(json.dumps({k: v for k, v in info.items() if k not in ("prof",)}))
