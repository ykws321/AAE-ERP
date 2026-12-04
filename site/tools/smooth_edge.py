"""Smooths the stair edge of the product in a packed drip video (colour left, alpha right).

usage: uv run --with opencv-python-headless --with numpy python smooth_edge.py <in.mp4> <out.mp4>

Why: the alpha of the footage has steps of 4-8 px on the contour of the product (frames between
the keyed ones come from optical flow). On a 2-2.5x screen the steps show as pixels at the edge
of a drip. What: the product (alpha near 1) is split from its shadow (alpha up to 0.38); the
product contour is blurred and cut again, so it is round and about 2 px soft; the shadow stays.
The colour half is not touched: it holds straight colour that runs on past the edge.
"""

import subprocess
import sys

import cv2
import numpy as np

SRC, DST = sys.argv[1:3]
SHADOW = 0.40  # the shadow never goes above this alpha (build_flow.py: shadow_cap 0.38)
SIGMA = 2.2  # px of the 1032 px frame: rounds steps up to about 8 px


def probe(path):
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height,r_frame_rate", "-of", "csv=p=0", path], text=True)  # fmt: skip
    w, h, rate = out.strip().split(",")
    return int(w), int(h), rate


def smooth(x, a, b):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def fix(alpha):
    product = smooth(alpha, 0.55, 0.85)  # 1 on the product, 0 on the shadow and the paper
    round_ = smooth(cv2.GaussianBlur(product, (0, 0), SIGMA), 0.38, 0.62)
    shadow = np.minimum(alpha, SHADOW)
    return round_ + (1 - round_) * shadow


W, H, RATE = probe(SRC)
half = W // 2
dec = subprocess.Popen(
    ["ffmpeg", "-v", "error", "-i", SRC, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
    stdout=subprocess.PIPE,
)
enc = subprocess.Popen(
    ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
     "-r", RATE, "-i", "-", "-an", "-c:v", "libx264", "-preset", "slow", "-crf", "21",
     "-pix_fmt", "yuv420p", "-profile:v", "high", "-g", "30", "-movflags", "+faststart", DST],
    stdin=subprocess.PIPE,
)  # fmt: skip
n = 0
while True:
    raw = dec.stdout.read(W * H * 3)
    if len(raw) < W * H * 3:
        break
    f = np.frombuffer(raw, np.uint8).reshape(H, W, 3).copy()
    a = f[:, half:, 1].astype(np.float32) / 255
    f[:, half:, :] = np.clip(fix(a) * 255 + 0.5, 0, 255).astype(np.uint8)[..., None]
    enc.stdin.write(f.tobytes())
    n += 1
enc.stdin.close()
if enc.wait() or dec.wait():
    raise SystemExit("ffmpeg failed")
print(f"{SRC}: {n} frames -> {DST}")
