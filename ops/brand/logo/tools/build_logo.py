import re
from fontTools.ttLib import TTFont
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.transformPen import TransformPen
FONTS = "web/node_modules/@fontsource/montserrat/files/"
GREEN, LEAF, WHITE = "#508f00", "#c4dc74", "#ffffff"

def text_path(text, weight, box, track=0.0):
    """Текст шрифтом Montserrat в рамку box=(x0, y0, x1, y1): высота по рамке, ширина — трекингом."""
    f = TTFont(FONTS + f"montserrat-latin-{weight}-normal.woff2")
    gs, cmap, hmtx = f.getGlyphSet(), f.getBestCmap(), f["hmtx"]
    names = [cmap[ord(c)] for c in text]
    def layout(spacing):
        x, items = 0.0, []
        for n in names:
            items.append((n, x)); x += hmtx[n][0] + spacing
        return items
    def bounds(items):
        bp = BoundsPen(gs)
        for n, x in items:
            gs[n].draw(TransformPen(bp, (1, 0, 0, 1, x, 0)))
        return bp.bounds
    x0, y0, x1, y1 = box
    b = bounds(layout(0))
    s = (y1 - y0) / (b[3] - b[1])
    want = (x1 - x0) / s
    spacing = (want - (b[2] - b[0])) / max(1, len(names) - 1) + track
    items = layout(spacing); b = bounds(items)
    pen = SVGPathPen(gs)
    for n, x in items:
        # y вверх в шрифте -> вниз в SVG; привязка к рамке
        tx = x0 - b[0] * s + x * s; ty = y1 + b[1] * s
        gs[n].draw(TransformPen(pen, (s, 0, 0, -s, tx, ty)))
    return pen.getCommands()

def tag_path(x0=19.5, x1=229.5, top=15.0, r=9.0, valley=309.6, tip=319.0, teeth=10):
    step = (x1 - x0) / (teeth - 1)
    d = [f"M{x0},{top + r}", f"A{r},{r} 0 0 1 {x0 + r},{top}", f"L{x1 - r},{top}",
         f"A{r},{r} 0 0 1 {x1},{top + r}", f"L{x1},{tip}"]
    for k in range(teeth - 1, 0, -1):
        xv = x0 + (k - 0.5) * step; xt = x0 + (k - 1) * step
        d += [f"L{xv:.2f},{valley}", f"L{xt:.2f},{tip}"]
    d.append("Z")
    return " ".join(d)

leaf = open("ops/brand/logo/tools/leaf.d").read(); hand = open("ops/brand/logo/tools/hand.d").read()
aae = text_path("aae", 700, (47.0, 194.0, 201.5, 244.0))
name = text_path("AlmatyAgroExport", 600, (48.0, 257.0, 200.8, 272.0))
parts = {"tag": tag_path(), "leaf": leaf, "hand": hand, "aae": aae, "name": name}
import json; json.dump(parts, open("ops/brand/logo/tools/parts.json", "w"))
full = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="10 6 230 324" width="230" height="324">
<path d="{parts['tag']}" fill="{GREEN}"/><path d="{leaf}" fill="{LEAF}"/><path d="{hand}" fill="{WHITE}"/>
<path d="{aae}" fill="{WHITE}"/><path d="{name}" fill="{WHITE}"/></svg>'''
open("ops/brand/logo/out/aae-logo-draft.svg", "w").write(full)
print("ok")
