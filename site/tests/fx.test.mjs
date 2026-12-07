// The heap of a dry band below the wall (fx.js Heap). The heap stays as the photo has it; a side on the page rounds up
// into the band corner, where a wet band's lip rounds up too, and the heap narrows lower down. The line goes through the
// powder the way it is built, with a soft edge; loose grains thin out towards it whole (owner 07.12: a fade over the
// side read as a grey veil, a cut along the grains as pixel steps, a side running straight down as a blurred line).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

/* fx.js in a sandbox: canvases whose 2D context records what draw() does. The photo is 1000 x 1336 px; the pixels
   any getImageData reads come from the test, in the coordinates of the rect read. */
function load(photo = () => 0) {
  const calls = [];
  const ctx = () => {
    const t = {
      globalCompositeOperation: "source-over",
      getImageData(x, y, w, h) { calls.push(["get", x, y, w, h]); const data = new Uint8ClampedArray(w * h * 4); for (let i = 0; i < w * h; i++) data.set([120, 70, 40, photo(i % w, Math.floor(i / w))], i * 4); return { data, width: w, height: h }; },
      putImageData(im, x, y) { calls.push(["put", im, x, y]); },
      createLinearGradient() { calls.push(["gradient"]); return { addColorStop() {} }; },
      fill() { calls.push(["fill", t.globalCompositeOperation]); },
      arc(x, y, r) { calls.push(["arc", x, y, r]); },
    };
    return new Proxy(t, { get: (o, k) => (k in o ? o[k] : () => {}), set: (o, k, v) => { o[k] = v; return true; } });
  };
  const el = () => { const e = { style: {}, width: 0, height: 0, setAttribute() {}, append() {} }; e.getContext = () => ctx(); return e; };
  class Image { set src(v) { this.complete = true; this.naturalWidth = 1000; this.naturalHeight = 1336; if (this.onload) this.onload(); } }
  const window = {};
  vm.runInNewContext(readFileSync(new URL("../public/shared/fx.js", import.meta.url), "utf8"), { window, document: { createElement: el }, Image, devicePixelRatio: 1 });
  return { Heap: window.AAEFX.Heap, calls };
}

const R = 30;
const band = (offsetLeft) => ({ clientWidth: 200, clientHeight: 400, offsetLeft, parentElement: { clientWidth: 1000 }, classList: { add() {} }, append() {} });

test("the edge line: at the wall it is the band side itself, it rounds in over R, then keeps going in slowly", () => {
  const { Heap } = load();
  for (const seed of [0, 1, 40]) {
    assert.equal(Heap.edge(0, R, seed), 0, "the heap ends in the band corner, where a wet lip ends too");
    assert.ok(Heap.edge(R / 4, R, seed) > R / 3, "it rounds in fast under the corner");
    assert.ok(Math.abs(Heap.edge(R, R, seed) - R) < .15 * R, "R in at R deep");
    const at = Array.from({ length: 10 * R }, (_, t) => Heap.edge(t, R, seed));
    for (let t = 1; t < at.length; t++) assert.ok(at[t] - at[t - 1] > -.05 * R && at[t] - at[t - 1] < .6 * R, `smooth at ${t}`);
    assert.ok(at[9 * R] > at[3 * R] + R, "lower down the heap narrows like a pile");
  }
});

test("the cut follows the powder: soft over about a pixel, dense light grains stay past it, loose dark powder goes before it", () => {
  const { Heap } = load();
  assert.equal(Heap.keep(255, 1, -10), 255, "well inside: as the photo has it");
  assert.equal(Heap.keep(255, 1, 10), 0, "well outside: gone");
  const dense = (u) => Heap.keep(255, 1, u), loose = (u) => Heap.keep(80, .1, u);
  const reach = (f) => { let u = -6; while (u < 6 && f(u) > 0) u += .1; return u; };
  assert.ok(reach(dense) > 1.5, `a dense, light grain stays ${reach(dense).toFixed(1)} px past the line`);
  assert.ok(reach(loose) < -1, `loose, dark powder goes ${(-reach(loose)).toFixed(1)} px before it`);
  const soft = [-1, -.6, -.2, .2, .6, 1].map((v) => Heap.keep(200, .5, v)).filter((v) => v > 0 && v < 200);
  assert.ok(soft.length >= 3, `soft, not a step: ${soft}`);
  for (let u = -5; u < 5; u += .25) assert.ok(Heap.keep(200, .5, u + .25) <= Heap.keep(200, .5, u));
});

test("loose grains thin out towards the line: all gone at it, a few 1.5 F in, none 2 F in", () => {
  const { Heap } = load();
  const F = 16;
  assert.equal(Heap.thin(0, F), 1);
  assert.equal(Heap.thin(2 * F, F), 0);
  for (let d = 1; d <= 2 * F; d++) assert.ok(Heap.thin(d, F) <= Heap.thin(d - 1, F));
  assert.ok(Heap.thin(F / 2, F) > .3 && Heap.thin(F / 2, F) < .8, "gradual, not a step");
  assert.ok(Heap.thin(1.5 * F, F) > .01 && Heap.thin(1.5 * F, F) < .2);
});

test("grains: each loose run of pixels below the heap edge, not the heap that reaches the edge row; their pixels marked", () => {
  const { Heap } = load();
  const w = 40, h = 30, a = new Uint8Array(w * h), loose = new Uint8Array(w * h);
  const put = (x0, y0, x1, y1, v = 255) => { for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) a[y * w + x] = v; };
  put(0, 0, 39, 3); put(10, 3, 12, 8);   /* the heap and a lump hanging from it */
  put(20, 10, 22, 12); put(30, 20, 30, 20);   /* 2 grains */
  put(5, 25, 7, 26, 30);   /* dust under alpha 40 */
  const g = Heap.grains(a, w, h, 3, loose);
  assert.equal(g.length, 2);
  assert.deepEqual([g[0].x, g[0].y, g[1].x, g[1].y], [21, 11, 30, 20]);
  assert.ok(Math.abs(g[0].r - Math.sqrt(9 / Math.PI)) < 1e-9);
  assert.equal(loose.reduce((n, v) => n + v, 0), 10, "the 10 pixels of the 2 grains");
  assert.equal(loose[11 * w + 21] + loose[20 * w + 30] + loose[5 * w + 11] + loose[25 * w + 6], 2, "grains yes, heap and dust no");
});

test("draw: no gradient; each side on the page is read back near its line and cut softly; a side at the page edge is left", () => {
  const { Heap, calls } = load(() => 255);
  const h = new Heap(band(300), "/media/band/cocoa.webp", .6237);
  calls.length = 0; h.sig = ""; h.draw();
  assert.equal(calls.filter((c) => c[0] === "gradient").length, 0, "no gradient: no veil");
  const puts = calls.filter((c) => c[0] === "put");
  assert.equal(puts.length, 2, "both sides of a band in the middle of the page");
  assert.ok(puts.every((p) => p[3] >= 400), "only below the band");
  for (const p of puts) {
    const al = Array.from(p[1].data.filter((_, i) => i % 4 === 3));
    assert.ok(al.includes(0) && al.includes(255), "gone past the line, whole inside it");
    assert.ok(al.some((v) => v > 0 && v < 255), "a soft edge between");
    assert.ok(al.slice(0, p[1].width).every((v) => v === 255), "the row under the band is whole: the heap reaches the corner");
  }
  calls.length = 0; h.band.offsetLeft = 0; h.sig = ""; h.draw();
  assert.equal(calls.filter((c) => c[0] === "put").length, 1, "only the inner side of a band at the page edge");
});

test("draw: grains at the line go whole, in the middle they stay, near the line some go and some stay", () => {
  const src = "/media/band/cocoa.webp", e = .6237, H0 = load().Heap, seed = new H0(band(300), src, e).seed;
  /* the geometry of draw() for this band: scale s, photo x0 and edge row r0, F and R */
  const z = 400 / 432, s = (400 + 6 * z) / (e * 1336), x0 = (200 - 1000 * s) / 2, r0 = Math.floor(e * 1336), F = 18 * z, Rr = 2 * F;
  const disc = (x, y, cx, cy) => Math.hypot(x - cx, y - cy) <= 3;
  /* 40 grains each F/2 inside the left line at its depth */
  const col = Array.from({ length: 40 }, (_, k) => { const y = 30 + 10 * k, gy = (r0 + y) * s, gr = Math.sqrt(29 / Math.PI) * s; return [(H0.edge(gy - 400, Rr, seed) + F / 2 + gr - x0) / s, y]; });
  const photo = (x, y) => (y < 2 ? 255 : disc(x, y, 295, 120) || disc(x, y, 500, 120) || disc(x, y, 705, 120) || col.some(([cx, cy]) => disc(x, y, Math.round(cx), cy)) ? 255 : 0);
  const { Heap, calls } = load(photo);
  const h = new Heap(band(300), src, e);
  assert.equal(h.grains.length, 43);
  calls.length = 0; h.sig = ""; h.draw();
  const arcs = calls.filter((c) => c[0] === "arc"), xs = arcs.map((c) => c[1]);
  assert.ok(xs.some((v) => v < 2) && xs.some((v) => v > 198), "the grains on the band sides go");
  assert.ok(!xs.some((v) => Math.abs(v - 100) < 1), "the one in the middle stays");
  const nearLine = arcs.filter((c) => c[2] > 410 && c[1] > 2 && c[1] < 100).length;
  assert.ok(nearLine > 4 && nearLine < 36, `${nearLine} of 40 near the line go`);
});
