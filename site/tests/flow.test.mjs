import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

/* flow.js in a sandbox with a small fake page: a wall 1000 x 400 px, bands as boxes, a 2D context that records every
   drawImage, a clock the test moves. It counts the videos and the WebGL canvases the hero makes. */
function load({ wallW = 1000, wallH = 400 } = {}) {
  const made = { video: 0, webgl: 0 }, draws = [], shadows = [], clock = { now: 0 };
  const ctx = () => new Proxy({ draws, drawImage(...a) { draws.push(a); }, ellipse(...a) { draws.push(["ellipse", ...a]); }, createLinearGradient: () => ({ addColorStop() {} }) }, { get: (t, k) => (k in t ? t[k] : () => {}), set: (t, k, v) => { t[k] = v; if (k.startsWith("shadow")) shadows.push([k, v]); return true; } });
  const el = (tag) => ({
    tag, style: {}, className: "", attrs: {}, children: [], width: 0, height: 0,
    setAttribute(k, v) { this.attrs[k] = v; }, removeAttribute() {}, append(c) { this.children.push(c); },
    addEventListener() {}, load() {}, remove() {}, play() { return Promise.resolve(); }, pause() {},
    getContext(kind) { if (kind === "webgl") { made.webgl++; return null; } return ctx(); },
  });
  const document = { createElement(tag) { if (tag === "video") made.video++; return el(tag); } };
  class Image {
    constructor() { this.complete = false; this.naturalWidth = 0; }
    set src(v) { this._src = v; this.complete = true; this.width = this.naturalWidth = 1032; this.height = this.naturalHeight = 1536; if (this.onload) this.onload(); }
    get src() { return this._src; }
  }
  const window = {};
  vm.runInNewContext(readFileSync(new URL("../public/shared/flow.js", import.meta.url), "utf8"), {
    window, document, Image, devicePixelRatio: 1, performance: { now: () => clock.now }, setTimeout: () => {},
  });
  const wall = el("div");
  Object.assign(wall, { clientWidth: wallW, clientHeight: wallH, getBoundingClientRect: () => ({ left: 0, top: 0, width: wallW, height: wallH }) });
  const band = (left, width) => ({ getBoundingClientRect: () => ({ left, top: 0, width, height: wallH }) });
  return { Flow: window.AAEFlow.Flow, made, wall, band, draws, shadows, clock };
}

/* a frame of 1032 x 1536 px with 128 columns: the lip at 60%, a drip of 6 columns every 32 columns down to 90% */
const clip = { id: "rasp", base: "/media/flow/", vw: 1032, vh: 1536, lip: 0.5, focus: [[0.3, 0.5]], prof: Array.from({ length: 128 }, (_, i) => (i % 32 >= 13 && i % 32 < 19 ? 0.9 : 0.6)) };

test("hero: a still and a lip still per wet band, no footage and no WebGL, on a phone and on a computer", () => {
  for (const reduce of [false, true]) {
    const { Flow, made, wall, band } = load();
    const flow = new Flow(wall, { reduce, base: "/media/flow/" });
    const it = flow.add(band(0, 200), clip);
    flow.play();
    assert.equal(made.video, 0);
    assert.equal(made.webgl, 0);
    assert.match(it.img.src, /\/media\/flow\/rasp\.webp$/);
    assert.equal(it.src, it.img, "the still is drawn as the file holds it: no pixel work on the page");
  }
});

test("a drip runs out of the lip once: a slow start, a soft stop, no jump between frames", () => {
  const { Flow } = load();
  const dur = 1300;
  assert.equal(Flow.grow(-50, dur), 0);
  assert.equal(Flow.grow(dur, dur), 1);
  assert.equal(Flow.grow(dur * 3, dur), 1);
  assert.ok(Flow.grow(dur * .03, dur) < .001, "it starts without a jolt");
  assert.ok(1 - Flow.grow(dur * .97, dur) < .001, "it stops without a jolt");
  let prev = 0, most = 0;
  for (let ms = 16; ms <= dur; ms += 16) { const g = Flow.grow(ms, dur); assert.ok(g >= prev); most = Math.max(most, g - prev); prev = g; }
  assert.ok(most < .025, `the largest step between 60 fps frames: ${most}`);
});

/* a band 130 px wide at the left page edge: the frame (537.5 x 800 px) sits centred, at -203.75 px. One drip hangs
   whole at 0-2 px, the band's right side cuts the next one (119.6-136.4 px). */
const narrow = 130;

test("a drip is shifted, never squeezed or stretched: every piece keeps the scale of the frame", () => {
  const { Flow, wall, band, draws, clock } = load();
  const flow = new Flow(wall, { reach: .3 });
  const it = flow.add(band(0, narrow), clip);
  flow.size(); flow.play(0);
  let pieces = 0;
  for (clock.now = 0; clock.now <= 4000; clock.now += 16) {
    draws.length = 0; flow.draw();
    for (const d of draws) if (d.length === 9 && d[0] === it.img) {
      const [, , , sw, sh, , , dw, dh] = d;
      pieces++;
      assert.ok(Math.abs(sh / dh - 1536 / 800) < 1e-6, `rows ${sh} -> ${dh}`);
      assert.ok(Math.abs(sw / dw - 1032 / 537.5) < 1e-6, `columns ${sw} -> ${dw}`);
    }
  }
  assert.ok(pieces > 100, `pieces drawn: ${pieces}`);
});

test("a drip hangs at most reach of the wall below the band; one the band side cuts goes up under the lip", () => {
  const { Flow, wall, band, clock } = load();
  const flow = new Flow(wall, { reach: .3 });
  const it = flow.add(band(0, narrow), clip);
  flow.size(); flow.play(0);
  for (clock.now = 0; clock.now <= 5000; clock.now += 16) flow.draw();
  const g = flow.geo(it, wall.getBoundingClientRect()), low = 400 * 1.3;
  assert.deepEqual([g.fx, g.fw, g.fh], [-203.75, 537.5, 800]);
  const at = (s) => ({ s, bottom: s.yA + (s.D - s.lip0) * g.fh - s.off, left: g.fx + s.x0 * g.fw, right: g.fx + s.x1 * g.fw });
  const whole = it.segs.map(at).find((d) => d.right > 0 && d.right <= narrow);
  assert.ok(whole.bottom <= low + .5, `a whole drip ends at ${whole.bottom}, the limit is ${low}`);
  assert.ok(whole.bottom > 400 + 60, `and it does hang below the band: ${whole.bottom}`);
  const cut = it.segs.map(at).find((d) => d.left < narrow && d.right > narrow);
  assert.ok(cut, "the band side cuts a drip");
  assert.ok(Math.abs(cut.s.off - (cut.s.D - cut.s.lip0) * g.fh) < .01, `the cut drip is all under the lip: ${cut.s.off}`);
  assert.equal(Flow.side(1), 0, "up before the side touches it");
  assert.equal(Flow.side(21), 1, "all out 20 px from the side");
  for (let x = 1; x < 21; x++) assert.ok(Flow.side(x + 1) >= Flow.side(x));
});

test("the band side never cuts a drip in half: the drip goes up as the side moves, at once, with no clock (owner 07.12)", () => {
  const { Flow, wall, band, clock } = load();
  let width = 300;
  const flow = new Flow(wall, { reach: .3 });
  const it = flow.add({ getBoundingClientRect: () => ({ left: 0, top: 0, width, height: 400 }) }, clip);
  flow.size(); flow.play(0);
  for (clock.now = 0; clock.now <= 5000; clock.now += 16) flow.draw();
  /* the band snaps narrow in 1 frame: every drip the new side (with its round corner) reaches is already all under
     the lip */
  width = narrow; clock.now += 16; flow.draw();
  const g = flow.geo(it, wall.getBoundingClientRect()), r = Flow.corner(narrow);
  let cut = 0;
  for (const s of it.segs) {
    const right = g.fx + s.c1 * g.fw, left = g.fx + s.c0 * g.fw;
    if (left < narrow && right > narrow - r) { cut++; assert.ok(Math.abs(s.off - (s.D - s.lip0) * g.fh) < .01, `a cut drip shows ${(s.D - s.lip0) * g.fh - s.off} px`); }
  }
  assert.ok(cut > 0, "the side reaches a drip");
});

test("reduced motion: the drips hang from the first frame, nothing moves after it", () => {
  const { Flow, wall, band, clock } = load();
  const flow = new Flow(wall, { reduce: true, reach: .3 });
  const it = flow.add(band(0, 200), clip);
  flow.size();
  clock.now = 0; flow.draw();
  const first = it.segs.map((s) => s.off);
  clock.now = 3000;
  assert.equal(flow.draw(), false, "no frame to draw");
  assert.deepEqual(it.segs.map((s) => s.off), first);
  assert.ok(it.segs.some((s) => s.off < (s.D - s.lip0) * 800), "a drip shows");
});

test("a drip takes its neck flare with it: the run reaches down the slope to the lip, so no curved stub stays (owner 07.12)", () => {
  const { Flow, wall, band } = load();
  /* the lip at 60%; a drip at columns 40-45 down to 90%, its neck flares out over columns 36-39 and 46-49 */
  const flare = { 36: .63, 37: .66, 38: .69, 39: .72, 46: .72, 47: .69, 48: .66, 49: .63 };
  const prof = Array.from({ length: 128 }, (_, i) => (i >= 40 && i < 46 ? .9 : flare[i] ?? .6));
  const flow = new Flow(wall, { base: "/media/flow/" });
  const it = flow.add(band(0, 200), { ...clip, prof });
  assert.equal(it.segs.length, 1);
  assert.equal(it.segs[0].x0, 36 / 128, "the left flare goes with the drip");
  assert.equal(it.segs[0].x1, 50 / 128, "the right flare goes with the drip");
  assert.equal(it.segs[0].lip0, .6, "a cut drip leaves the lip flat");
});

test("below the band the lip still is drawn, and a drip that is up draws nothing of the drip still (owner 07.12)", () => {
  const { Flow, wall, band, draws, clock } = load();
  const flow = new Flow(wall, { reach: .3, base: "/media/flow/" });
  const it = flow.add(band(0, narrow), clip);
  assert.match(it.lipImg.src, /\/media\/flow\/rasp-lip\.webp$/);
  flow.size(); flow.play(0);
  for (clock.now = 0; clock.now <= 5000; clock.now += 16) flow.draw();
  flow.sig = "";   /* draw the last frame again */
  draws.length = 0; flow.draw();
  assert.ok(draws.some((d) => d[0] === it.lipImg), "the lip still");
  const g = flow.geo(it, wall.getBoundingClientRect());
  const below = draws.filter((d) => d[0] === it.img && d.length === 9 && d[6] >= 400);
  assert.ok(below.length > 0, "the drips that are out");
  for (const s of it.segs) {
    const left = g.fx + s.x0 * g.fw, right = g.fx + s.x1 * g.fw;
    if (s.off < s.len - .01) continue;
    for (const d of below) assert.ok(d[5] + d[7] <= left + .5 || d[5] >= right - .5, `a drip that is up at ${left}-${right} is drawn at ${d[5]}`);
  }
});

test("the neck comes in with the drip: none while it is under the lip, whole from a third of the way out", () => {
  const { Flow, wall, band, clock } = load();
  const flow = new Flow(wall, { reach: .3 });
  const it = flow.add(band(0, 300), clip);
  flow.size(); flow.play(0);
  clock.now = 0; flow.draw();
  assert.ok(it.segs.every((s) => s.neck === 0 && s.off === s.len), "all under the lip before the start");
  let prev = it.segs.map(() => 0);
  for (clock.now = 16; clock.now <= 5000; clock.now += 16) {
    flow.draw();
    it.segs.forEach((s, k) => { assert.ok(s.neck >= prev[k] - 1e-9, "the neck only grows"); prev[k] = s.neck; });
  }
  for (const s of it.segs) if (s.off < s.len * .6) assert.equal(s.neck, 1);
});

test("below the wall a wet band has round lower corners, none on the side at the page edge; drips keep out of them (owner 07.12)", () => {
  for (const [left, corners] of [[300, 2], [0, 1]]) {
    const { Flow, wall, band, draws, clock } = load();
    const flow = new Flow(wall, { reach: .3 });
    const it = flow.add(band(left, 200), clip);
    flow.size(); flow.play(0);
    for (clock.now = 0; clock.now <= 5000; clock.now += 16) flow.draw();
    flow.sig = ""; draws.length = 0; flow.draw();
    const r = Flow.corner(200), dl = (it.lipLow - it.lip) * 800 + 2;
    const arcs = draws.filter((d) => d[0] === "ellipse");
    assert.equal(arcs.length, corners, `band at ${left}`);
    for (const a of arcs) { assert.equal(a[3], r); assert.ok(Math.abs(a[4] - dl) < 1e-6, "as deep as the lip"); }
    const g = flow.geo(it, wall.getBoundingClientRect());
    for (const s of it.segs) {
      const inside = Math.min(left ? g.fx + s.c0 * g.fw - g.bx : 1e9, g.bx + g.bw - (g.fx + s.c1 * g.fw));
      if (inside < r + 1) assert.ok(s.off > s.len - .01, `a drip ${inside} px from the side is up`);
    }
    assert.equal(Flow.corner(400), 24);
    assert.ok(Math.abs(Flow.corner(100) - 10) < 1e-9, "10% of a narrow band");
  }
});

/* The frame facts of the page (palette.js FLOWS), read as the page has them. */
function pageFlows() {
  const src = readFileSync(new URL("../public/palette/palette.js", import.meta.url), "utf8");
  const block = src.match(/const FLOWS = (\{[\s\S]*?\n {2}\});/);
  assert.ok(block, "palette.js names its frame facts");
  return vm.runInNewContext(`(${block[1]})`);
}

test("a wet band ends level with the dry ones: its lip hangs no deeper than a heap, the band ends inside the mass, every drip fits reach (owner 07.12)", () => {
  const reach = +readFileSync(new URL("../public/palette/palette.css", import.meta.url), "utf8").match(/--reach:([\d.]+)/)[1];
  const flows = Object.values(pageFlows());
  assert.ok(flows.length >= 2, "both wet bands");
  for (const f of flows) {
    const { Flow, wall, band } = load();
    const it = new Flow(wall, { reach }).add(band(0, 200), f);
    /* below the band, in parts of the wall: the frame stands lip of its height high on the wall */
    const below = (row) => row / f.lip - 1;
    /* the dry heaps end 3-5% of the wall below the band on the page (1440, 1024 and 390 px); the wavy lip between
       the drips may reach a little deeper, not the 10-12% it did */
    assert.ok(below(it.lipLow) <= .07, `${f.id}: the lip hangs ${below(it.lipLow).toFixed(3)} of the wall below the band`);
    assert.ok(f.lip < Math.min(...f.prof), `${f.id}: the band ends inside the mass, no gap above its edge`);
    assert.ok(below(Math.max(...f.prof)) <= reach, `${f.id}: the longest drip fits reach`);
  }
});

test("no shadow under the wet bands: the canvas casts none, so no grey silhouette by a drip (owner 07.12)", () => {
  const { Flow, wall, band, shadows, clock } = load();
  const flow = new Flow(wall, { reach: .3 });
  flow.add(band(300, 200), clip);
  flow.size(); flow.play(0);
  let frames = 0;
  for (clock.now = 0; clock.now <= 5000; clock.now += 16) { flow.sig = ""; flow.draw(); frames++; }
  assert.ok(frames > 300);
  const cast = shadows.filter(([k, v]) => (k === "shadowBlur" || k.startsWith("shadowOffset")) ? v !== 0 : k === "shadowColor" && !/^(transparent|rgba\(0, ?0, ?0, ?0\))$/.test(v));
  assert.deepEqual(cast, [], "no shadow is set");
});

/* the px from a drip to the round corner of its band, as Flow.hang measures it */
function inside(flow, it, s, wall) {
  const g = flow.geo(it, wall.getBoundingClientRect()), outL = g.bx < .5, outR = g.bx + g.bw > flow.w - .5;
  return Math.min(outL ? 1e9 : g.fx + s.c0 * g.fw - g.bx, outR ? 1e9 : g.bx + g.bw - (g.fx + s.c1 * g.fw)) - Flow0.corner(g.bw);
}
let Flow0;

test("a drip never rests half out, so its neck never shows the lip through it: all out or all up at every band width (owner 07.12)", () => {
  let half = 0;
  for (let w = 100; w <= 420; w += 4) {
    const { Flow, wall, band, clock } = load();
    Flow0 = Flow;
    const flow = new Flow(wall, { reach: 1 });
    const it = flow.add(band(0, w), clip);
    flow.size(); flow.play(0);
    for (clock.now = 0; clock.now <= 4000; clock.now += 16) flow.draw();
    for (const s of it.segs) {
      const ramp = Math.min(20, .15 * w), geo = Flow.side(inside(flow, it, s, wall), ramp);
      if (geo > 0 && geo < 1) half++;
      assert.ok(s.off < .01 || s.off > s.len - .01, `band ${w}: a drip rests ${s.off} of ${s.len} px under the lip`);
      assert.equal(s.off < .01, geo >= .5, `band ${w}: out if the side is half a ramp away or more (side ${geo})`);
    }
  }
  assert.ok(half > 5, `widths where the side alone would leave a drip half out: ${half}`);
});

test("a drip the side leaves room for comes out over a short time, not at once", () => {
  const { Flow, wall, clock } = load();
  Flow0 = Flow;
  let width = 200;
  const flow = new Flow(wall, { reach: 1 });
  const it = flow.add({ getBoundingClientRect: () => ({ left: 0, top: 0, width, height: 400 }) }, clip);
  flow.size(); flow.play(0);
  const ramp = () => Math.min(20, .15 * width);
  /* a width where a drip is up a little short of half a ramp from the corner */
  let s = null;
  for (width = 140; width < 400 && !s; width++) {
    for (let k = 0; k < 40; k++) { clock.now += 16; flow.draw(); }
    s = it.segs.find((v) => { const i = inside(flow, it, v, wall); return v.off > v.len - .01 && i > 1 + .3 * ramp() && i < 1 + .45 * ramp(); }) || null;
  }
  assert.ok(s, "such a width");
  /* the band grows (no time passes) until the side is well clear of it */
  while (inside(flow, it, s, wall) < 1 + .7 * ramp()) { width++; flow.draw(); }
  assert.ok(s.off > s.len - .01, "still up with no time passed");
  clock.now += 16; flow.draw();
  assert.ok(s.off > .01 && s.off < s.len - .01, `on its way out: ${s.off} of ${s.len}`);
  for (let k = 0; k < 30; k++) { clock.now += 16; flow.draw(); }
  assert.ok(s.off < .01, "all out in under half a second");
});
