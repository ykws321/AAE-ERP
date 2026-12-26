"""The tenge sign of both fonts in its own files, 1 KB each: prices do not need all of latin-ext.

Run from site/ after npm ci, with fonttools and brotli: python tools/tenge.py
"""

from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont

TENGE = 0x20B8

for name in ("onest", "unbounded"):
    files = Path("node_modules/@fontsource-variable") / name / "files"
    font = TTFont(files / f"{name}-latin-ext-wght-normal.woff2")
    options = subset.Options()
    options.name_IDs = [0, 1, 2, 13, 14]  # the author and the licence stay in the file
    options.layout_features = []
    options.notdef_outline = False
    cut = subset.Subsetter(options)
    cut.populate(unicodes=[TENGE])
    cut.subset(font)
    font.flavor = "woff2"
    out = Path("public/fonts") / f"{name}-tenge.woff2"
    out.parent.mkdir(exist_ok=True)
    font.save(out)
    print(out, out.stat().st_size)
