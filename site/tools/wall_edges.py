"""The lower edge of the hero photos, for public/shared/wall.js (PHOTOS).

usage: uv run --no-project --with pillow --with numpy --with scipy python wall_edges.py
         <photo.webp> [...]

A photo is a product on nothing: the solid product above, its own lower edge below (tools/drips.py
for the wet ones, tools/key_heap.py for the dry ones). Prints one line per photo, in photo px:

  row    the row that lies on the lower edge of the bands: the photo is solid down to it
  edge   the lower edge of the solid product, 128 columns; in a wet photo without its drips
  drips  [left, right, core left, core right, lowest row, neck from, neck to] of each drip; left
         and right take in the flare of its neck; the neck is where its sides run straight down,
         between the flare and the round tip
  tones  colours of the product near the edge: the falling grains take them
"""

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

COLUMNS = 128


def solid_edge(alpha: np.ndarray, open_by: int) -> np.ndarray:
    """The lowest row of the mass that hangs together with the top, per column."""
    pad = 2 * open_by + 2
    solid = np.pad(alpha > 128, ((pad, 0), (pad, pad)), mode="edge")
    solid = ndimage.binary_fill_holes(solid)
    opened = ndimage.binary_opening(solid, iterations=open_by)[pad:, pad:-pad]
    labels, _ = ndimage.label(opened)
    mass = labels == labels[0, labels.shape[1] // 2]
    return np.array([np.nonzero(mass[:, x])[0].max() + 1 for x in range(mass.shape[1])], float)


def drips_of(edge: np.ndarray) -> tuple[np.ndarray, list]:
    """A drip is a run of columns that hangs well below the lip; the run takes in the flare of
    its neck, down the slope to the lip. Returns the lip with the drips taken off, and the drips."""
    n = len(edge)
    low = np.sort(edge)[int(n * 0.2)]
    line, flat = low + 69, low + 9
    lip, found, end, i = edge.copy(), [], 0, 0
    slope = ndimage.gaussian_filter1d(edge, 2)
    while i < n:
        if edge[i] <= line:
            i += 1
            continue
        j = i
        while j < n and edge[j] > line:
            j += 1
        a, b = i, j
        while a > end and slope[a - 1] < slope[a] and edge[a - 1] > flat:
            a -= 1
        while b < n and slope[b] < slope[b - 1] and edge[b] > flat:
            b += 1
        left = edge[a - 1] if a else edge[min(b, n - 1)]
        right = edge[b] if b < n else left
        t = np.linspace(0, 1, b - a + 2)[1:-1]
        lip[a:b] = np.minimum(edge[a:b], left + (right - left) * t * t * (3 - 2 * t))
        found.append([a, b, i, j, int(edge[i:j].max())])
        end = i = b
    return lip, found


def neck_of(alpha: np.ndarray, base: float, drip: list) -> list[int]:
    """The longest run of rows where the width of a drip stays within 8%: its sides run down there,
    and there it may be made shorter unseen."""
    left, right, low, top = drip[0], drip[1], drip[4], int(base)
    wide = (alpha[top:low, left:right] > 128).sum(1)
    best, i = (0, 0), 0
    for j in range(len(wide)):
        while np.ptp(wide[i : j + 1]) > 0.08 * wide[i : j + 1].max():
            i += 1
        if j - i > best[1] - best[0]:
            best = (i, j)
    return [top + best[0], top + best[1]]


def tones_of(photo: np.ndarray, edge: np.ndarray) -> list[str]:
    low = int(edge.min())
    part = photo[low - 90 : low - 10, :, :3].reshape(-1, 3)
    order = part[np.argsort(part.sum(1))]
    picks = [order[int(len(order) * q)] for q in (0.12, 0.3, 0.5, 0.68, 0.84)]
    return ["#" + "".join(f"{int(v):02x}" for v in pick) for pick in picks]


def main(names: list[str]) -> None:
    for name in names:
        photo = np.asarray(Image.open(name).convert("RGBA"))
        height, width = photo.shape[:2]
        edge = solid_edge(photo[..., 3], 6)
        if Path(name).parent.name == "flow":  # wet
            lip, drips = drips_of(edge)
            for v in drips:
                v += neck_of(photo[..., 3], lip[(v[2] + v[3]) // 2], v)
        else:  # a heap has bumps, not drips
            lip, drips = ndimage.gaussian_filter1d(edge, 14, mode="nearest"), []
        at = np.clip(((np.arange(COLUMNS) + 0.5) * width / COLUMNS).astype(int), 0, width - 1)
        facts = {
            "w": width,
            "h": height,
            "row": int(lip.min()) - 6,
            "edge": [round(float(v)) for v in lip[at]],
            "drips": drips,
            "tones": tones_of(photo, lip),
        }
        print(f"{Path(name).stem}: {json.dumps(facts)}")


if __name__ == "__main__":
    main(sys.argv[1:])
