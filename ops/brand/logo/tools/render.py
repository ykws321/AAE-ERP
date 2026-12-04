import os
from playwright.sync_api import sync_playwright
jobs = [("aae-logo.svg", 420, 608, "aae-logo.png"), ("aae-logo.svg", 1050, 1520, "aae-logo@2x.png"),
        ("aae-mark.svg", 1024, 1024, "aae-mark-1024.png"), ("aae-mark.svg", 256, 256, "aae-mark.png"),
        ("aae-mark-square.svg", 512, 512, "icon-512.png"), ("aae-mark-square.svg", 192, 192, "icon-192.png"),
        ("aae-mark-square.svg", 180, 180, "apple-touch-icon.png"),
        ("aae-mark-maskable.svg", 512, 512, "icon-maskable-512.png"), ("aae-leaf.svg", 256, 256, "aae-leaf-256.png")]
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/opt/pw-browsers/chromium-1243/chrome-linux64/chrome", args=["--no-sandbox"])
    for src, w, h, out in jobs:
        pg = b.new_page(viewport={"width": w, "height": h})
        pg.goto(f"file://{os.getcwd()}/ops/brand/logo/out/{src}"); pg.wait_for_timeout(150)
        pg.screenshot(path=f"ops/brand/logo/out/{out}", omit_background=True); pg.close()
    b.close()
