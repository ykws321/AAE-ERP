// The hero of the palette layout: each wet band is a still of the product with its drips and a lip still without them,
// each dry band one photo.
// These tests check that every file a band names is there and that its frame facts match the file, so a band never draws
// stretched or from a gap.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, existsSync } from "node:fs";

const root = new URL("../public/", import.meta.url);
const src = readFileSync(new URL("palette/palette.js", root), "utf8");
const file = (p) => new URL(p.replace(/^\//, ""), root);

/* width and height of a lossy, lossless or extended WebP */
function webpSize(buf) {
  const kind = buf.toString("ascii", 12, 16);
  if (kind === "VP8X") return [1 + buf.readUIntLE(24, 3), 1 + buf.readUIntLE(27, 3)];
  if (kind === "VP8 ") return [buf.readUInt16LE(26) & 0x3fff, buf.readUInt16LE(28) & 0x3fff];
  if (kind === "VP8L") { const b = buf.readUInt32LE(21); return [(b & 0x3fff) + 1, ((b >> 14) & 0x3fff) + 1]; }
  throw new Error("not a webp: " + kind);
}

const flows = [...src.matchAll(/(\w+): \{ id: '(\w+)', base: '([^']+)', vw: (\d+), vh: (\d+), lip: ([\d.]+)/g)]
  .map((m) => ({ id: m[2], base: m[3], vw: +m[4], vh: +m[5], lip: +m[6] }));
const heaps = [...src.matchAll(/(\w+): \{ src: '([^']+)', e: ([\d.]+) \}/g)].map((m) => ({ id: m[1], src: m[2], e: +m[3] }));

test("drip bands: a still and its lip still per band, of the frame size the page uses; no footage left on the site", () => {
  assert.ok(flows.length >= 2, "the palette layout names its drip stills");
  for (const f of flows) {
    assert.deepEqual(webpSize(readFileSync(file(`${f.base}${f.id}.webp`))), [f.vw, f.vh], `${f.id}.webp`);
    /* the lip still is the bottom of the frame, from 16 rows above the band edge (site/tools/drips.py) */
    assert.deepEqual(webpSize(readFileSync(file(`${f.base}${f.id}-lip.webp`))), [f.vw, f.vh - Math.floor(f.lip * f.vh) + 16], `${f.id}-lip.webp`);
    assert.ok(f.lip > .3 && f.lip < .9, `${f.id}: the band edge sits inside the frame`);
    for (const gone of [`${f.id}.mp4`, `${f.id}-a.webp`, `${f.id}-b.webp`]) assert.equal(existsSync(file(`${f.base}${gone}`)), false, gone);
  }
});

test("dry bands: every heap photo is there and its edge row is inside the photo", () => {
  assert.ok(heaps.length >= 3, "the palette layout names its heap photos");
  for (const h of heaps) {
    assert.ok(existsSync(file(h.src)), h.src);
    const [w, ht] = webpSize(readFileSync(file(h.src)));
    assert.ok(w >= 900 && ht > w, `${h.src}: a tall photo, sharp on a 3x phone`);
    assert.ok(h.e > .4 && h.e < .9, `${h.id}: edge row`);
  }
});

// The company logo (D-166, D-167): the whole mark (leaf, hand and «aae» with margins) is the tab icon, the preloader,
// the header logo, og:image and Organization.logo; the footer shows the mark without its green square, as a mask in
// the colour of the layout, so no green label sits on a green or lime footer.
test("company logo: the whole mark in the head, the sign in both footers", () => {
  const png = (p) => readFileSync(file(p));
  const mark = png("/media/aae-mark.png"), sign = png("/media/aae-sign.png");
  assert.equal(mark.toString("ascii", 1, 4), "PNG");
  assert.deepEqual([mark.readUInt32BE(16), mark.readUInt32BE(20)], [512, 512], "square mark, sharp on a 3x screen");
  assert.equal(sign.toString("ascii", 1, 4), "PNG");
  assert.equal(sign[25], 6, "the sign is RGBA: its alpha is the mask");
  const css = readFileSync(file("shared/site.css"), "utf8");
  assert.match(css, /\.foot__sign\{[^}]*mask:url\(\/media\/aae-sign\.png\)/, "site.css: the footer sign is a mask of the sign file");
  assert.match(css, /\.foot__sign\{[^}]*aspect-ratio:320\/378/, "site.css: the footer sign keeps the file's proportions");
  assert.deepEqual([sign.readUInt32BE(16), sign.readUInt32BE(20)], [320, 378], "sign size matches the CSS aspect ratio");
  for (const page of ["_l/palette.html", "_l/task.html"]) {
    const html = readFileSync(file(page), "utf8");
    assert.doesNotMatch(html, /aae-label/, `${page}: no green label on the site`);
    assert.match(html, /<link rel="icon" href="\/media\/aae-mark\.png">/, `${page}: tab icon`);
    assert.match(html, /class="head__logo"[^>]*><img src="\/media\/aae-mark\.png"/, `${page}: header logo`);
    assert.match(html, /class="foot__brand"><i class="foot__sign" role="img" aria-label="Логотип AlmatyAgroExport"><\/i>/, `${page}: footer sign`);
    assert.match(html, /property="og:image" content="https:\/\/almatyagroexport\.kz\/media\/aae-mark\.png"/, `${page}: og:image`);
    const ld = JSON.parse(html.match(/<script type="application\/ld\+json">(.+?)<\/script>/)[1]);
    assert.equal(ld.logo, "https://almatyagroexport.kz/media/aae-mark.png", `${page}: Organization.logo`);
  }
  assert.match(readFileSync(file("_l/palette.html"), "utf8"), /<img class="pre__logo" src="\/media\/aae-mark\.png"/, "palette: preloader logo");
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
