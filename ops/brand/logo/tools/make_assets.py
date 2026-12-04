import json, os
p = json.load(open("ops/brand/logo/tools/parts.json"))
GREEN, LEAF, WHITE = "#508f00", "#c4dc74", "#ffffff"
OUT = "ops/brand/logo/out"; os.makedirs(OUT, exist_ok=True)
mark = f'<path d="{p["leaf"]}" fill="{LEAF}"/><path d="{p["hand"]}" fill="{WHITE}"/>'
aae = f'<path d="{p["aae"]}" fill="{WHITE}"/>'
name = f'<path d="{p["name"]}" fill="{WHITE}"/>'
def svg(view, body, title="AlmatyAgroExport"):
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{view}" role="img" aria-label="{title}"><title>{title}</title>{body}</svg>\n'
# 1. Полный логотип: ярлык с зубцами.
open(f"{OUT}/aae-logo.svg", "w").write(svg("19.5 15 210 304", f'<path d="{p["tag"]}" fill="{GREEN}"/>{mark}{aae}{name}'))
# 2. Квадратный знак: лист, ладонь и «aae» (значок приложения, знак в CRM).
def square(scale_h, rounded):
    s = scale_h / 184.0; cx, cy = 124.25, 152.0
    g = f'<g transform="translate(128 128) scale({s:.4f}) translate({-cx} {-cy})">{mark}{aae}</g>'
    bg = f'<rect width="256" height="256" rx="{56 if rounded else 0}" fill="{GREEN}"/>'
    return svg("0 0 256 256", bg + g)
open(f"{OUT}/aae-mark.svg", "w").write(square(176, True))
open(f"{OUT}/aae-mark-square.svg", "w").write(square(176, False))
open(f"{OUT}/aae-mark-maskable.svg", "w").write(square(132, False))
# 3. Малый знак: только лист и ладонь (вкладка браузера 16–32 px).
s = 190 / 150.0; cx, cy = 124.5, 113.0
open(f"{OUT}/aae-leaf.svg", "w").write(svg("0 0 256 256", f'<rect width="256" height="256" rx="56" fill="{GREEN}"/><g transform="translate(128 128) scale({s:.4f}) translate({-cx} {-cy})">{mark}</g>'))
print(os.listdir(OUT))
