// The hero of the palette layout: each band is one piece of footage or one photo. These tests check that every file
// a band names is there and that its frame facts match the file, so a band never draws stretched or from a gap.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, existsSync } from "node:fs";
import { createHash } from "node:crypto";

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

/* width and height of the first video track of an MP4 (tkhd, 16.16 fixed point) */
function mp4Size(buf) {
  const i = buf.indexOf("tkhd");
  assert.ok(i > 0, "no tkhd box");
  const box = i - 4, v = buf[box + 8], at = box + (v === 1 ? 96 : 84);
  return [buf.readUInt32BE(at) / 65536, buf.readUInt32BE(at + 4) / 65536];
}

const flows = [...src.matchAll(/(\w+): \{ id: '(\w+)', base: '([^']+)', rev: '(\w+)', vw: (\d+), vh: (\d+)(, straight: true)?, lip: ([\d.]+)/g)]
  .map((m) => ({ id: m[2], base: m[3], rev: m[4], vw: +m[5], vh: +m[6], lip: +m[8] }));
const heaps = [...src.matchAll(/(\w+): \{ src: '([^']+)', e: ([\d.]+) \}/g)].map((m) => ({ id: m[1], src: m[2], e: +m[3] }));

test("drip bands: the clip and both stills share the frame size the page uses", () => {
  assert.ok(flows.length >= 2, "the palette layout names its drip clips");
  for (const f of flows) {
    const [w, h] = mp4Size(readFileSync(file(`${f.base}${f.id}.mp4`)));
    assert.deepEqual([w, h], [f.vw * 2, f.vh], `${f.id}.mp4: colour and alpha side by side`);
    for (const s of ["a", "b"]) assert.deepEqual(webpSize(readFileSync(file(`${f.base}${f.id}-${s}.webp`))), [f.vw, f.vh], `${f.id}-${s}.webp`);
    assert.ok(f.lip > .3 && f.lip < .9, `${f.id}: the band edge sits inside the frame`);
    const sha = createHash("sha256").update(readFileSync(file(`${f.base}${f.id}.mp4`))).digest("hex");
    assert.equal(f.rev, sha.slice(0, 8), `${f.id}.mp4: rev follows the file, so browsers fetch a new clip`);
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

// The company logo (D-166): both layouts show the company's own label in the footer and name it as the
// organisation logo, and the file they name is a PNG whose width matches the page's 96 px at density 2.5.
test("company logo: the label sits in both footers, og:image and Organization.logo", () => {
  const png = readFileSync(file("/media/aae-label.png"));
  assert.equal(png.toString("ascii", 1, 4), "PNG");
  assert.equal(png.readUInt32BE(16), 240, "label width");
  for (const page of ["_l/palette.html", "_l/task.html"]) {
    const html = readFileSync(file(page), "utf8");
    assert.match(html, /class="foot__brand"><img src="\/media\/aae-label\.png"/, `${page}: footer logo`);
    assert.match(html, /property="og:image" content="https:\/\/almatyagroexport\.kz\/media\/aae-label\.png"/, `${page}: og:image`);
    const ld = JSON.parse(html.match(/<script type="application\/ld\+json">(.+?)<\/script>/)[1]);
    assert.equal(ld.logo, "https://almatyagroexport.kz/media/aae-label.png", `${page}: Organization.logo`);
  }
});
