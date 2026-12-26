// The hero of the palette layout: each band is 1 photo of a product that ends in its own lower edge.
// These tests check that every photo is there and that its facts match the file, so a band never draws from a gap.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, existsSync } from "node:fs";
import vm from "node:vm";

const root = new URL("../public/", import.meta.url);
const file = (p) => new URL(p.replace(/^\//, ""), root);

/* width and height of a lossy, lossless or extended WebP */
function webpSize(buf) {
  const kind = buf.toString("ascii", 12, 16);
  if (kind === "VP8X") return [1 + buf.readUIntLE(24, 3), 1 + buf.readUIntLE(27, 3)];
  if (kind === "VP8 ") return [buf.readUInt16LE(26) & 0x3fff, buf.readUInt16LE(28) & 0x3fff];
  if (kind === "VP8L") { const b = buf.readUInt32LE(21); return [(b & 0x3fff) + 1, ((b >> 14) & 0x3fff) + 1]; }
  throw new Error("not a webp: " + kind);
}

/* the photos of the bands with the facts the page draws them by (shared/wall.js, made by tools/wall_edges.py) */
const sandbox = {};
vm.runInNewContext(readFileSync(new URL("shared/wall.js", root), "utf8"), { window: sandbox });
const PHOTOS = Object.entries(sandbox.AAEWall.PHOTOS);

test("bands: every photo is there, is of the size the page uses and is sharp on a 3x phone", () => {
  assert.equal(PHOTOS.length, 5);
  for (const [id, p] of PHOTOS) {
    assert.deepEqual(webpSize(readFileSync(file(p.src))), [p.w, p.h], p.src);
    assert.ok(p.w >= 900 && p.h > p.w, `${id}: a tall photo`);
    assert.equal(p.edge.length, 128, `${id}: the edge has 128 columns`);
    assert.ok(p.row > p.h * .4 && p.row < Math.min(...p.edge), `${id}: the lower side of the wall is inside the product`);
    assert.ok(Math.max(...p.edge) < p.h, `${id}: the edge is inside the photo`);
    assert.ok(p.tones.length === 5 && p.tones.every((t) => /^#[0-9a-f]{6}$/.test(t)), `${id}: colours of the grains`);
  }
});

test("bands: the photos of a phone are there, are the columns `cut` of the whole ones and are light", () => {
  let all = 0;
  for (const [id, p] of PHOTOS) {
    const [a, b] = p.cut, own = readFileSync(file(p.src.replace(".webp", "-m.webp")));
    assert.ok(a >= 0 && a < b && b <= p.w, `${id}: the cut is inside the photo`);
    assert.deepEqual(webpSize(own), [b - a, p.h], `${id}: made again with tools/phone_cut.py`);
    all += own.length;
  }
  assert.ok(all < 700 * 1024, `5 photos of a phone: ${all >> 10} KB`);
});

test("bands: the old way is gone whole: no footage, no lip stills, no second photo of a band", () => {
  for (const id of ["rasp", "apple"]) for (const end of [".mp4", "-a.webp", "-b.webp", "-lip.webp"]) assert.equal(existsSync(file(`/media/flow/${id}${end}`)), false, id + end);
  assert.equal(existsSync(file("/shared/fx.js")), false);
  assert.doesNotMatch(readFileSync(file("/_l/palette.html"), "utf8"), /fx\.js|flow\.js/);
  assert.match(readFileSync(file("/_l/palette.html"), "utf8"), /<script defer src="\/shared\/wall\.js">[\s\S]*<script defer src="\/palette\/palette\.js"/, "wall.js is read before palette.js");
});

// The company logo (D-166, D-170): the whole mark (leaf, hand and «aae» with margins) is the tab icon (aae-icon.png), the preloader,
// the header logo, og:image and Organization.logo; the footer shows the mark without its green square, as a mask in
// the colour of the layout, so no green label sits on a green or lime footer.
test("company logo: the whole mark in the head, the sign in both footers", () => {
  const png = (p) => readFileSync(file(p));
  const mark = png("/media/aae-mark.png"), sign = png("/media/aae-sign.png");
  assert.equal(mark.toString("ascii", 1, 4), "PNG");
  assert.deepEqual([mark.readUInt32BE(16), mark.readUInt32BE(20)], [512, 512], "square mark, sharp on a 3x screen");
  const light = png("/media/aae-mark-s.webp"); assert.deepEqual(webpSize(light), [312, 312], "104 px on a 3x phone"); assert.ok(light.length < 8 * 1024, `the logo of the page: ${light.length} bytes`);
  const icon = png("/media/aae-icon.png"); assert.deepEqual([icon.readUInt32BE(16), icon.readUInt32BE(20)], [96, 96], "the tab icon"); assert.ok(icon.length < 3 * 1024, `the browser asks for it before the title is drawn: ${icon.length} bytes`);
  assert.equal(sign.toString("ascii", 1, 4), "PNG");
  assert.equal(sign[25], 6, "the sign is RGBA: its alpha is the mask");
  const css = readFileSync(file("shared/site.css"), "utf8");
  assert.match(css, /\.foot__sign\{[^}]*mask:url\(\/media\/aae-sign\.png\)/, "site.css: the footer sign is a mask of the sign file");
  assert.match(css, /\.foot__sign\{[^}]*aspect-ratio:320\/378/, "site.css: the footer sign keeps the file's proportions");
  assert.deepEqual([sign.readUInt32BE(16), sign.readUInt32BE(20)], [320, 378], "sign size matches the CSS aspect ratio");
  for (const page of ["_l/palette.html", "_l/task.html"]) {
    const html = readFileSync(file(page), "utf8");
    assert.doesNotMatch(html, /aae-label/, `${page}: no green label on the site`);
    assert.match(html, /<link rel="icon" href="\/media\/aae-icon\.png" sizes="96x96" type="image\/png">/, `${page}: tab icon`);
    assert.match(html, /class="head__logo"[^>]*><img src="\/media\/aae-mark-s\.webp"/, `${page}: header logo`);
    assert.match(html, /class="foot__brand"><i class="foot__sign" role="img" aria-label="Логотип AlmatyAgroExport"><\/i>/, `${page}: footer sign`);
    assert.match(html, /property="og:image" content="https:\/\/almatyagroexport\.kz\/media\/aae-mark\.png"/, `${page}: og:image`);
    const ld = JSON.parse(html.match(/<script type="application\/ld\+json">(.+?)<\/script>/)[1]);
    assert.equal(ld.logo, "https://almatyagroexport.kz/media/aae-mark.png", `${page}: Organization.logo`);
  }
  assert.match(readFileSync(file("_l/palette.html"), "utf8"), /<img class="pre__logo" src="\/media\/aae-mark-s\.webp"/, "palette: preloader logo");
});

test("tile price: the sum and «за кг» stay on one line on every screen (owner 07.12)", () => {
  const css = readFileSync(file("palette/palette.css"), "utf8");
  const rules = [...css.matchAll(/\.item__price\{([^}]*)\}/g)].map((m) => m[1]);
  assert.ok(rules.length >= 2, "price rules found");
  assert.match(rules[0], /display:flex/);
  assert.match(rules[0], /white-space:nowrap/);
  for (const r of rules) {
    assert.doesNotMatch(r, /display:grid|flex-wrap:wrap/, r);
  }
});
