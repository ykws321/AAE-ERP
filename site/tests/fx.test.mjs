// The heap of a dry band below the wall (fx.js Heap). The heap stays whole, as the photo has it; a side on the page ends
// in a soft, rough line, and the loose grains thin out towards it, each one whole or gone (owner 07.12: a fade over
// the side read as a grey veil, a cut along the grains as pixel steps).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

/* fx.js in a sandbox: canvases whose 2D context records what draw() does. The photo is 1000 x 1336 px; its pixels
   (for Heap.find) come from the test. */
function load(photo = () => 0) {
  const calls = [];
  const ctx = () => {
    const t = {
      globalCompositeOperation: "source-over",
      getImageData(x, y, w, h) { const data = new Uint8ClampedArray(w * h * 4); for (let i = 0; i < w * h; i++) data[i * 4 + 3] = photo(i % w, Math.floor(i / w)); return { data, width: w, height: h }; },
      createLinearGradient() { calls.push(["gradient"]); return { addColorStop() {} }; },
      fill() { calls.push(["fill", t.globalCompositeOperation, t.arcs.length]); t.arcs = []; },
      beginPath() { t.arcs = []; }, arc(x, y, r) { t.arcs.push([x, y, r]); calls.push(["arc", x, y, r]); },
      arcs: [],
    };
    return new Proxy(t, { get: (o, k) => (k in o ? o[k] : () => {}), set: (o, k, v) => { o[k] = v; return true; } });
  };
  const el = () => { const e = { style: {}, width: 0, height: 0, setAttribute() {}, append() {} }; e.getContext = () => ctx(); return e; };
  class Image { set src(v) { this.complete = true; this.naturalWidth = 1000; this.naturalHeight = 1336; if (this.onload) this.onload(); } }
  const window = {};
  vm.runInNewContext(readFileSync(new URL("../public/shared/fx.js", import.meta.url), "utf8"), { window, document: { createElement: el }, Image, devicePixelRatio: 1 });
  return { Heap: window.AAEFX.Heap, calls };
}

const F = 16;

test("the side line: from the band corner it bends in, then runs on rough and wavy, never straight, never far in", () => {
  const { Heap } = load();
  for (const seed of [0, 1, 40]) {
    assert.equal(Heap.side(0, F, seed), 0, "it starts at the band corner");
    const at = Array.from({ length: 30 * F }, (_, t) => Heap.side(t, F, seed));
    for (let t = 1; t < at.length; t++) assert.ok(Math.abs(at[t] - at[t - 1]) < .12 * F, `no jump at ${t}: ${at[t - 1]} -> ${at[t]}`);
    const low = at.slice(F);
    assert.ok(Math.min(...low) >= 0 && Math.max(...low) <= .65 * F, `in from the side by ${Math.min(...low)}-${Math.max(...low)}`);
    assert.ok(Math.max(...low) - Math.min(...low) > .25 * F, "it wanders: not a straight line");
    let turns = 0; for (let t = F + 1; t < at.length - 1; t++) if ((at[t] - at[t - 1]) * (at[t + 1] - at[t]) < 0) turns++;
    assert.ok(turns > at.length / 12, `rough at the size of a grain: ${turns} turns`);
  }
  assert.notDeepEqual([0, 1].map((k) => Heap.side(5 * F, F, k)), [0, 0], "the 2 sides of a band differ");
});

test("loose grains thin out towards the side: all gone at the line, none 2 F in", () => {
  const { Heap } = load();
  assert.equal(Heap.thin(0, F), 1);
  assert.equal(Heap.thin(2 * F, F), 0);
  assert.equal(Heap.thin(5 * F, F), 0);
  for (let d = 1; d <= 2 * F; d++) assert.ok(Heap.thin(d, F) <= Heap.thin(d - 1, F));
  assert.ok(Heap.thin(F / 2, F) > .3 && Heap.thin(F / 2, F) < .8, "gradual, not a step");
  assert.ok(Heap.thin(1.5 * F, F) > .01 && Heap.thin(1.5 * F, F) < .2, "a few still go 1.5 F in");
});

test("grains: each loose run of pixels below the heap edge, not the heap that reaches the edge row", () => {
  const { Heap } = load();
  const w = 40, h = 30, a = new Uint8Array(w * h);
  const put = (x0, y0, x1, y1, v = 255) => { for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) a[y * w + x] = v; };
  put(0, 0, 39, 3);          /* the heap: it reaches row 0 */
  put(10, 3, 12, 8);         /* a lump hanging from it: part of the heap */
  put(20, 10, 22, 12);       /* a grain, 3 x 3 */
  put(30, 20, 30, 20);       /* a grain, 1 px */
  put(5, 25, 7, 26, 30);     /* dust under alpha 40: no grain */
  const g = Heap.grains(a, w, h, 3);
  assert.equal(g.length, 2);
  assert.deepEqual([g[0].x, g[0].y], [21, 11]);
  assert.ok(Math.abs(g[0].r - Math.sqrt(9 / Math.PI)) < 1e-9);
  assert.deepEqual([g[1].x, g[1].y], [30, 20]);
  assert.ok(g.every((v) => v.u >= 0 && v.u < 1));
});

test("draw: no fade with a gradient; each side on the page is cut along its line, grains at the line go whole", () => {
  /* the photo: the heap above row 834 (its edge), one grain at each band side and one in the middle, below it */
  const grain = (x, y, cx, cy) => (Math.hypot(x - cx, y - cy) <= 4 ? 255 : 0);
  const { Heap, calls } = load((x, y) => (y < 2 ? 255 : grain(x, y, 295, 120) || grain(x, y, 500, 120) || grain(x, y, 705, 120)));
  const band = { clientWidth: 200, clientHeight: 400, offsetLeft: 300, parentElement: { clientWidth: 1000 }, classList: { add() {} }, append() {} };
  const h = new Heap(band, "/media/band/cocoa.webp", .6237);
  assert.equal(h.grains.length, 3, "the 3 grains of the photo");
  const run = (left) => { band.offsetLeft = left; calls.length = 0; h.sig = ""; h.draw(); return calls; };
  const mid = run(300);
  assert.equal(mid.filter((c) => c[0] === "gradient").length, 0, "no gradient: no veil");
  const cuts = mid.filter((c) => c[0] === "fill" && c[1] === "destination-out");
  assert.equal(cuts.length, 3, "2 side lines and the grains");
  const arcs = mid.filter((c) => c[0] === "arc");
  assert.equal(arcs.length, 2, "the 2 grains at the sides go, the middle one stays");
  assert.ok(arcs.every(([, x]) => x < 40 || x > 160), `at the sides: ${arcs.map((a) => a[1])}`);
  /* a band at the page edge: its outer side runs on past the page */
  const edge = run(0);
  assert.equal(edge.filter((c) => c[0] === "fill" && c[1] === "destination-out").length, 2, "1 side line and the grains");
  assert.equal(edge.filter((c) => c[0] === "arc").length, 1, "only the grain at the inner side goes");
});

test("draw: of many grains near a side some go and some stay, so they thin out instead of stopping at a line", () => {
  /* 40 grains in a column about F/2 inside the left side line */
  const { Heap, calls } = load((x, y) => (y < 2 ? 255 : y >= 30 && y < 430 && (y - 30) % 10 < 5 && Math.abs(x - 323) < 3 ? 255 : 0));
  const band = { clientWidth: 200, clientHeight: 400, offsetLeft: 300, parentElement: { clientWidth: 1000 }, classList: { add() {} }, append() {} };
  const h = new Heap(band, "/media/band/cocoa.webp", .6237);
  assert.equal(h.grains.length, 40);
  calls.length = 0; h.sig = ""; h.draw();
  const gone = calls.filter((c) => c[0] === "arc").length;
  assert.ok(gone > 5 && gone < 35, `${gone} of 40 go`);
});
