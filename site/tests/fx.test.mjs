// The heap of a dry band below the wall (fx.js Heap): its sides crumble the way the photo is built, with no veil and
// no straight cut (owner 07.12: a fade over the side read as a grey veil).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

/* fx.js in a sandbox: a canvas whose 2D context records what draw() calls and keeps the pixels of its strips */
function load() {
  const calls = [];
  const ctx = (cv) => new Proxy({
    getImageData(x, y, w, h) { calls.push(["get", x, y, w, h]); const data = new Uint8ClampedArray(w * h * 4); for (let i = 0; i < data.length; i += 4) data.set([120, 70, 40, 255], i); return { data, width: w, height: h }; },
    putImageData(im, x, y) { calls.push(["put", im, x, y]); cv.put = im; },
    createLinearGradient() { calls.push(["gradient"]); return { addColorStop() {} }; },
    drawImage(...a) { calls.push(["draw", ...a]); },
  }, { get: (t, k) => (k in t ? t[k] : () => {}), set: (t, k, v) => { t[k] = v; return true; } });
  const el = () => { const e = { style: {}, width: 0, height: 0, classList: { add() {} }, setAttribute() {}, append() {} }; e.getContext = () => ctx(e); return e; };
  class Image { set src(v) { this.complete = true; this.naturalWidth = 1000; this.naturalHeight = 1336; } }
  const window = {};
  vm.runInNewContext(readFileSync(new URL("../public/shared/fx.js", import.meta.url), "utf8"), { window, document: { createElement: el }, Image, devicePixelRatio: 1 });
  return { FX: window.AAEFX, calls };
}

const F = 16;
const gone = (Heap, depth) => { let s = 0; while (s < 4 * F && Heap.stay(255, 1, s, depth, F) === 0) s++; return s; };

test("a pixel of the heap stays as the photo has it or goes: no veil", () => {
  const { FX } = load();
  for (let al = 0; al <= 255; al += 15) for (const light of [0, .3, .7, 1]) for (let side = 0; side <= 4 * F; side += 3) for (const depth of [0, 4, F, 2 * F, 5 * F]) {
    const v = FX.Heap.stay(al, light, side, depth, F);
    assert.ok(v === 0 || v === al, `alpha ${al} -> ${v} at side ${side}, depth ${depth}`);
  }
});

test("the heap ends at the band side from F down, keeps all right under the band and in the middle", () => {
  const { Heap } = load().FX;
  for (const depth of [F, 2 * F, 10 * F]) assert.equal(Heap.stay(255, 1, 0, depth, F), 0, `nothing at the side ${depth} px down`);
  for (let side = 0; side < 4 * F; side++) assert.equal(Heap.stay(200, .5, side, 0, F), 200, "the row under the band stays whole");
  assert.equal(Heap.stay(30, 0, 4 * F, 10 * F, F), 30, "past 4 F from the side even loose powder stays");
});

test("loose and dark goes first, dense and light grains stay longer: the edge follows the grains", () => {
  const { Heap } = load().FX;
  let denser = 0, lighter = 0;
  for (let side = 0; side < 4 * F; side++) {
    if (Heap.stay(60, .2, side, 2 * F, F)) assert.ok(Heap.stay(255, .2, side, 2 * F, F), "denser stays where looser does");
    if (Heap.stay(255, .2, side, 2 * F, F)) assert.ok(Heap.stay(255, 1, side, 2 * F, F), "lighter stays where darker does");
    if (!Heap.stay(60, .2, side, 2 * F, F) && Heap.stay(255, .2, side, 2 * F, F)) denser++;
    if (!Heap.stay(255, .2, side, 2 * F, F) && Heap.stay(255, 1, side, 2 * F, F)) lighter++;
  }
  assert.ok(denser > 2, `px where only the denser stays: ${denser}`);
  assert.ok(lighter > 2, `px where only the lighter stays: ${lighter}`);
  assert.ok(gone(Heap, 2 * F) > 0 && gone(Heap, 2 * F) < 2 * F, `a solid grain ${gone(Heap, 2 * F)} px from the side`);
});

test("the heap narrows lower down, like a pile: no straight cut down its side", () => {
  const { Heap } = load().FX;
  const at = [F, 2 * F, 3 * F, 4 * F].map((d) => gone(Heap, d));
  for (let i = 1; i < at.length; i++) assert.ok(at[i] > at[i - 1], `the solid edge goes in with depth: ${at}`);
});

test("draw: below the band the sides are read back and crumbled pixel by pixel, never faded with a gradient", () => {
  const { FX, calls } = load();
  const band = { clientWidth: 200, clientHeight: 400, offsetLeft: 300, parentElement: { clientWidth: 1000 }, classList: { add() {} }, append() {} };
  const h = new FX.Heap(band, "/media/band/cocoa.webp", .6237);
  calls.length = 0; h.sig = ""; h.draw();
  assert.equal(calls.filter((c) => c[0] === "gradient").length, 0, "no gradient");
  const puts = calls.filter((c) => c[0] === "put");
  assert.equal(puts.length, 2, "both sides of a band in the middle of the page");
  assert.ok(puts.every((p) => p[3] >= 400), "only below the band");
  for (const p of puts) assert.ok(p[1].data.some((v, i) => i % 4 === 3 && v === 0), "some pixels went");
  /* a band at the page edge: its outer side runs on past the page, only the inner one crumbles */
  calls.length = 0; band.offsetLeft = 0; h.sig = ""; h.draw();
  assert.equal(calls.filter((c) => c[0] === "put").length, 1);
});
