// The hero of the palette layout (shared/wall.js, D-363). The owner, 26.12: the drips jerk, a drip parts from its band
// under the pointer, arcs cut the products where 2 bands meet, too many grains fly. Each test holds 1 of these.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const read = (p) => readFileSync(new URL("../public/" + p, import.meta.url), "utf8");
const near = (a, b, by, text) => assert.ok(Math.abs(a - b) <= by, `${text}: ${a} is not ${b} (± ${by})`);

function page({ card = null, log = [], errors = null, worker, timers = [], open = 1, w = 1536, h = 321 } = {}) {
  if (worker === undefined) worker = class { constructor() { queueMicrotask(() => this.onmessage()); } terminate() {} };
  const window = {}, listeners = {}, x2d = new Proxy({}, { get: (t, k) => k in t ? t[k] : () => ({ addColorStop() {} }), set: (t, k, v) => { t[k] = v; return true; } });
  const el = () => ({ style: {}, classList: { set: new Set(), add(c) { this.set.add(c); }, remove(c) { this.set.delete(c); }, contains(c) { return this.set.has(c); } }, setAttribute() {}, addEventListener() {}, append() {}, remove() {}, getContext: (kind) => kind === "2d" ? x2d : (log.push(kind), card) });
  vm.runInNewContext(read("shared/wall.js"), { window, document: { createElement: el }, console: { error: (e) => (errors ? errors.push(e) : console.error(e)) }, performance, devicePixelRatio: 2, getComputedStyle: () => ({ getPropertyValue: () => String(open) }), addEventListener: (k, f) => { listeners[k] = f; }, requestAnimationFrame() {}, setTimeout: (f, ms) => { if (ms === 1500) timers.push(f); else setTimeout(f, ms); }, Worker: worker, Image: class { async decode() { if (/broken/.test(this.src)) throw new Error('no photo'); } } });
  const wall = Object.assign(el(), { clientWidth: w, clientHeight: h });
  const band = () => { const tex = el(); return Object.assign(el(), { tex, querySelector: () => tex }); };
  return { ...window.AAEWall, wall, band, listeners };
}
const { PHOTOS, SIZE, edgeAt, run, heightOf, partsOf, grow, place } = page();
const WET = ["rasp", "apple"], ORDER = ["rasp", "cocoa", "apple", "paprika", "poppy"];
/* a band from a phone of 320 px to a wide screen, and the heights of the wall that go with it */
const SIZES = [[320, 282], [360, 326], [390, 371], [768, 451], [1280, 282], [1536, 321], [1920, 418], [2560, 572]];

/* the wall as it stands on the page, without WebGL: its geometry is all here */
function stand(w, h, { ids = ORDER, open = -1, grown = 1, by = 1.4 } = {}) {
  const p = page({ open: open < 0 ? 1 : by, w, h }), v = Object.create(p.Wall.prototype), z = Math.min(1.35, Math.max(.6, h / 400));
  Object.assign(v, { wall: p.wall, h, w, z, d: 2, reach: .34, t0: grown === 1 ? -Infinity : 0, items: ids.map((id) => ({ p: p.PHOTOS[id], wet: p.PHOTOS[id].drips.length > 0, seed: id === "poppy" })) });
  v.fit();
  const share = w / (ids.length - 1 + (open < 0 ? 1 : by));
  let x = 0;
  const plan = v.items.map((it, i) => {
    const bw = i === open ? share * by : share, b = { it, x, w: bw, g: p.place(it.p, it.focus, x, bw, h) }; x += bw;
    [b.ls] = v.lengths(it, i, b.g, b.x, b.w, 1e9); return b;
  });
  v.meet(plan);
  return { v, plan, h, z };
}
/* the lower edge of the mass in a mesh, [x, y] per column: the last row above the grains and drips */
const lip = (m) => Array.from({ length: m.n }, (_, c) => { const o = (c * m.rows + 8) * SIZE; return [m.v[o], m.v[o + 1]]; });

test("no gap under the pointer: at every width the lower side of the wall is the same row of the photo, and the photo covers the band", () => {
  for (const id of ORDER) for (const [W, h] of SIZES) for (const by of [.7, 1, 1.4, 1.9]) for (const f of [0, .3, .5, 1]) {
    const w = W / 5 * by, p = PHOTOS[id], g = place(p, f, 100, w, h);
    near(g.y0 + p.row * g.k, h, 1e-6, `${id} ${W} x ${by}`);
    assert.ok(g.x0 <= 100 + 1e-6 && g.x0 + p.w * g.k >= 100 + w - 1e-6, `${id}: the photo covers a band of ${w} px`);
  }
});

test("the photo grows softly with its band: 1 px of width never moves it by a step", () => {
  for (const id of ORDER) for (let w = 60; w < 900; w += 1) {
    const a = place(PHOTOS[id], .5, 0, w, 321), b = place(PHOTOS[id], .5, 0, w + 1, 321);
    assert.ok(b.k >= a.k && b.k - a.k < a.k * .012, `${id} at ${w} px`);
  }
});

test("no arcs: 2 neighbours meet at 1 height, with no step wider than the overlap of a lip on a heap", () => {
  for (const [W, h] of SIZES) for (const open of [-1, 0, 1, 2, 3, 4]) {
    const { v, plan, z } = stand(W, h, { open });
    const edges = plan.map((b) => lip(v.mesh(b.it, b.g, b, b.ls, b.x, b.x + b.w)));
    plan.forEach((b, i) => {
      if (!i) return;
      const a = plan[i - 1], r = Math.min(13 * z, a.w * .12, b.w * .12) + .5;
      const ya = edges[i - 1].at(-1)[1] + (a.it.wet ? r : 0), yb = edges[i][0][1] + (b.it.wet ? r : 0);
      near(ya, yb, 6 * z + 2, `${W}: bands ${i - 1} and ${i}, open ${open}`);
      assert.ok(edges[i][0][1] >= h - 1 && edges[i - 1].at(-1)[1] >= h - 1, `${W}: no white wedge above the lower side of the wall`);
    });
  }
});

test("a heap keeps its grains: its photo bends by less than 1 px a px, so no grain is drawn as a streak", () => {
  for (const [W, h] of SIZES) {
    const { v, plan } = stand(W, h);
    for (const b of plan) if (!b.it.wet) for (const [from, to] of [[b.x, b.x + b.w], [b.x - 30, b.x], [b.x + b.w, b.x + b.w + 30]]) {
      const m = v.mesh(b.it, b.g, b, b.ls, from, to), e = lip(m);
      for (let c = 1; c < e.length; c++) {
        const own = (x) => b.g.y0 + edgeAt(b.it.p, (x - b.g.x0) / b.g.k) * b.g.k, move = (e[c][1] - own(e[c][0])) - (e[c - 1][1] - own(e[c - 1][0])), dx = e[c][0] - e[c - 1][0];
        assert.ok(Math.abs(move) < dx + .01, `${W}: column at ${e[c][0].toFixed()} px bends by ${(move / dx).toFixed(2)}`);
      }
    }
  }
});

/* a drip of the still at a length, as run() takes it */
const drop = (id, j, k, l) => { const [full, flare, tip] = partsOf(PHOTOS[id], j, k); return { full, flare, tip, l, g: heightOf(l, flare, tip) }; };

test("a drip is a round drop from the first frame: the owner, 28.12, saw it pressed flat and cut off at the start", () => {
  for (const [W, h] of SIZES) {
    const { v } = stand(W, h); v.t0 = Infinity; /* the page is shown, the drips have not started */
    v.items.forEach((it, i) => {
      if (!it.wet) return;
      const x = W / 5 * i, g = place(it.p, it.focus, x, W / 5, h), [ls, live] = v.lengths(it, i, g, x, W / 5, 1e9);
      assert.equal(live, true);
      it.p.drips.forEach(([, , a, b], j) => {
        if (!it.home[j]) return;
        assert.ok(ls[j] > .3 * (b - a) * g.k, `${W}: a drop ${((b - a) * g.k).toFixed()} px wide is ${ls[j].toFixed()} px high`);
        const d = drop(ORDER[i], j, g.k, ls[j]);
        for (let y = 1; y < d.l; y += .5) { const [one, two] = run(y, d), [one0, two0] = run(y - .5, d); assert.ok(one - one0 < .65 && two - two0 < .65, `${W}: the photo is pressed at ${y} of ${d.l} px: ${one - one0}, ${two - two0}, ${JSON.stringify(d)}`); }
      });
    });
  }
});

test("a drip runs out as itself: whole at the end it is the still, its tip goes down as it is, the change is in the neck", () => {
  for (const id of WET) PHOTOS[id].drips.forEach((_, j) => {
    const [full, flare, tip] = partsOf(PHOTOS[id], j, 1), from = .8 * (flare + tip);
    assert.ok(full >= 1.2 * (flare + tip), `${id} ${j}: a neck between the flare and the tip`);
    for (const y of [0, 10, 55, 80]) assert.equal(run(y, drop(id, j, 1, full))[0], y, "at full length the still is as the camera saw it");
    let last = null;
    for (let l = from; l < full; l += .5) {
      const d = drop(id, j, 1, l), rows = [];
      near(run(l - 1e-9, d)[1], full, 1e-6, "the tip hangs at the length of the drip"); assert.equal(run(l - 1e-9, d)[2], 1);
      for (let y = 0; y <= full; y += 2) {
        const [one, two, mix] = run(y, d); rows.push([one, two, mix]);
        if (mix > 0 && mix < 1) for (const row of [one, two]) assert.ok(row >= flare - .31 * tip && row <= full - .69 * tip, `${id} ${j}: at ${l} px the parts meet at ${row.toFixed()} of ${full}`);
      }
      if (last) rows.forEach(([one, two, mix], n) => {
        if (n * 2 >= l - 1) return; /* below the drip there is nothing */
        const [one0, two0, mix0] = last[n], far = (a, b, seen) => seen * Math.abs(a - b);
        assert.ok(far(one, one0, 1 - mix) < .7 && far(two, two0, mix) < .8 && Math.abs(mix - mix0) < .12, `${id} ${j}: row ${n * 2} at length ${l} jumps: ${[one, one0, two, two0, mix, mix0].map((q) => q.toFixed(2))}`);
      });
      last = rows;
    }
  });
  let was = 0; for (let l = 0; l < 200; l += .5) { const g = heightOf(l, 40, 60); assert.ok(g >= was && g - was <= .0051 && g <= Math.min(1, l / 100) + 1e-9); was = g; } assert.equal(was, 1);
});

test("a drip starts and ends without a jolt, in every frame it goes only down", () => {
  assert.equal(grow(-1, .6), 0); assert.equal(grow(0, .6), 0);
  assert.equal(grow(Infinity, .6), 1, "less motion: the drip hangs at once (NaN here took the whole band away)");
  const at = (n) => grow(n / 60, .6); let last = 0, step = 0;
  for (let n = 1; n < 600; n++) {
    const s = at(n) - at(n - 1);
    assert.ok(at(n) >= last && at(n) <= 1, `frame ${n}`);
    assert.ok(Math.abs(s - step) < .0009 || step === 0 && s < .0009, `frame ${n}: no jolt`);
    last = at(n); step = s;
  }
  assert.ok(at(599) === 1, "it comes to rest");
});

test("no band side cuts a drip: at rest and beside an open band each long drip is whole inside its band", () => {
  for (const [W, h] of SIZES) for (const open of W >= 900 ? [-1, 0, 1, 2, 3, 4] : [-1]) {
    const { plan, z } = stand(W, h, { open });
    for (const b of plan) b.it.p.drips.forEach(([, , a, e, low], j) => {
      const x0 = b.g.x0 + a * b.g.k, x1 = b.g.x0 + e * b.g.k, inside = x0 >= b.x + 3 && x1 <= b.x + b.w - 3;
      assert.ok(inside || b.ls[j] <= 7 * z + .01, `${W}, open ${open}: a drip ${x0.toFixed()}..${x1.toFixed()} in ${b.x.toFixed()}..${(b.x + b.w).toFixed()} is ${b.ls[j].toFixed(1)} px long`);
      if (inside && b.it.home[j]) near(b.ls[j], (low - edgeAt(b.it.p, (a + e) / 2)) * b.g.k, .01, "a drip that fits is out whole");
    });
    for (const b of plan) if (b.it.wet) assert.ok(b.it.home.some(Boolean), `${W}: every wet band has a drip`);
  }
});

test("a drip hangs at most --reach of the wall below it, so it only touches the top of the title", () => {
  const css = read("palette/palette.css"), reach = +css.match(/\.hero\{--wall:[^}]*--reach:([\d.]+)/)[1];
  for (const id of WET) for (const [, , , , low] of PHOTOS[id].drips) assert.ok(low <= PHOTOS[id].row * (1 + reach), `${id}: ${low}`);
  assert.match(css, /@media\(hover:hover\) and \(min-width:900px\)\{\.hero\{--open:1\.4\}\.wall \.band:hover\{flex-grow:var\(--open\)\}\}/, "1 number for the page and for wall.js");
});

test("the wall is drawn again only when something has changed", () => {
  const p = page({ w: 600 }), v = Object.create(p.Wall.prototype); let painted = 0;
  const box = (left, right) => ({ getBoundingClientRect: () => ({ left, right, width: right - left, height: 321 }) });
  const gl = new Proxy({}, { get: (t, k) => k === "clear" ? () => { painted++; } : () => {} });
  Object.assign(p.wall, box(0, 600)); p.wall.classList.add("on");
  Object.assign(v, { wall: p.wall, ok: true, gl, u: {}, cv: { width: 0, height: 0, style: {} }, reach: .34, t0: -Infinity, sig: "", paint() {},
    items: ["rasp", "cocoa"].map((id, i) => ({ p: PHOTOS[id], wet: !i, band: box(i * 300, i * 300 + 300), home: [] })) });
  assert.equal(v.draw(0), false); v.draw(16); v.draw(32); assert.equal(painted, 1, "at rest it costs nothing");
  v.items[0].band = box(0, 320); v.draw(48); assert.equal(painted, 2, "a band has moved");
});

test("few grains, by time and not by frames: about 40 in the air, as many at 30 frames a second as at 120", () => {
  const count = (fps) => {
    const { v, plan, h } = stand(1536, 321), cv = { getContext: () => ({}) }; v.plan = plan;
    const d = new (page().Dust)(cv, { items: [], w: 1536, h }); Object.assign(d, { wall: v, h, fall: 250, from: v.items.filter((i) => !i.wet).map((it) => ({ it, due: 0, pics: [1] })) });
    let sum = 0, n = 0; for (let t = 0; t < 40; t += 1 / fps) { d.step(1 / fps, t); if (t > 10) { sum += d.list.length; n++; } for (const g of d.list) assert.ok(g.y < h + 250 && g.v > 0); }
    return sum / n;
  };
  const slow = count(30), fast = count(120);
  assert.ok(slow > 8 && slow < 50, `in the air: ${slow.toFixed()}`); near(slow, fast, slow * .25, "30 and 120 frames a second");
});

test("a browser without WebGL shows the same photos as plain pictures; a photo that is missing leaves the site photo", async () => {
  const errors = [], p = page({ errors }), wall = new p.Wall(p.wall, {}), a = p.band(), b = p.band(), c = p.band();
  wall.add(a, "rasp"); wall.add(b, "banana", { photo: "/media/p/banana-l.webp", hex: "#e8d28a" }); wall.add(c, "poppy", { photo: "/media/p/poppy-l.webp" }).failed = true;
  await wall.ready(); assert.deepEqual(errors, [], "no WebGL is not a fault");
  assert.match(a.tex.style.background, /flow\/rasp\.webp/); assert.equal(a.style.background, "none");
  assert.match(b.tex.style.backgroundImage, /banana-l/); assert.equal(b.style.background, "");
  assert.match(c.tex.style.backgroundImage, /poppy-l/, "no white band under white words"); assert.equal(c.style.background, "");
  assert.equal(p.wall.classList.contains("on"), false); assert.equal(typeof p.listeners.resize, "function", "the pictures follow the window");
});

/* a graphics card that writes down what it is asked for, and builds the program only after `wait` questions */
function card({ parallel = true, wait = 0, built = true } = {}) {
  const log = [], gl = new Proxy({}, { get: (t, k) => {
    if (k === "getExtension") return (name) => parallel && name === "KHR_parallel_shader_compile" ? { COMPLETION_STATUS_KHR: "done" } : null;
    if (k === "getProgramParameter") return (_, what) => { log.push(what); return what === "done" ? wait-- <= 0 : built; };
    if (k === "isContextLost") return () => false;
    if (k === "getProgramInfoLog") return () => "bad program";
    return /^[A-Z_0-9]+$/.test(k) ? k : (...a) => { log.push(k); return {}; };
  } });
  return { gl, log };
}

test("the page never waits for the graphics card: the layer is asked for after the photos, its program is read when it is built", async () => {
  const { gl, log } = card({ wait: 3 }), p = page({ card: gl, log }), wall = new p.Wall(p.wall, {});
  for (const id of ORDER) wall.add(p.band(), id);
  assert.deepEqual(log, [], "nothing is asked of the card while the photos come");
  await wall.ready();
  assert.equal(log[0], "webgl2"); assert.equal(log.filter((x) => x === "texImage2D").length, 5);
  const end = log.indexOf("LINK_STATUS"); assert.equal(log.filter((x) => x === "done").length, 4); assert.ok(end > log.lastIndexOf("done"), "the result is read once, when it is there");
  assert.ok(log.indexOf("getUniformLocation") > end && log.indexOf("texImage2D") > end);
  assert.equal(wall.ok, true); assert.equal(p.wall.classList.contains("on"), true);
  const old = card({ parallel: false }), q = page({ card: old.gl, log: old.log }), flat = new q.Wall(q.wall, {}); flat.add(q.band(), "rasp");
  await flat.ready(); assert.equal(flat.ok, true, "a card that cannot tell when it is done is asked at once");
});

test("a worker waits for the card in place of the page; without it, or without its answer, the page goes on", async () => {
  const { gl, log } = card(), made = []; let off = 0;
  const p = page({ card: gl, log, worker: class { constructor(src) { made.push([src, this]); } terminate() { off++; } } }), wall = new p.Wall(p.wall, {}); wall.add(p.band(), "rasp");
  const ready = wall.ready(); await new Promise((next) => setTimeout(next, 20)); assert.deepEqual(log, [], "the card is still busy");
  assert.equal(made.length, 1); assert.equal(made[0][0], "/shared/free.js"); made[0][1].onmessage(); await ready; assert.deepEqual([log[0], off, wall.ok], ["webgl2", 1, true]);

  for (const kind of ["error", "none", "silent"]) {
    const { gl, log } = card(), timers = [], p = page({ card: gl, log, timers, worker: kind === "none" ? null : class { constructor() { if (kind === "error") queueMicrotask(() => this.onerror()); } terminate() {} } }), wall = new p.Wall(p.wall, {}); wall.add(p.band(), "rasp");
    const ready = wall.ready(); if (kind === "silent") { await new Promise((next) => setTimeout(next, 20)); assert.deepEqual(log, []); timers[0](); }
    await ready; assert.equal(wall.ok, true, kind);
  }
  const asked = [], free = (layer) => { vm.runInNewContext(read("shared/free.js"), { OffscreenCanvas: layer, postMessage: (v) => asked.push(v) }); };
  free(class { getContext(kind) { asked.push(kind); } }); free(undefined); assert.deepEqual(asked, ["webgl2", 0, 0], "it answers in any browser");
});

test("a card that cannot build the program, and a photo that does not come, leave plain pictures", async () => {
  for (const [built, src] of [[false, "/media/p/banana-l.webp"], [true, "/media/p/broken.webp"]]) {
    const { gl, log } = card({ built }), p = page({ card: gl, log, errors: [] }), wall = new p.Wall(p.wall, {}), a = p.band(), b = p.band();
    wall.add(a, "rasp"); wall.add(b, "banana", { photo: src });
    await wall.ready(); const plain = !built;
    assert.equal(wall.ok, !plain, src); assert.equal(p.wall.classList.contains("on"), !plain);
    if (plain) assert.match(a.tex.style.background, /flow\/rasp\.webp/); else assert.equal(wall.items[1].mode, 2, "the colour of the product in the shape");
  }
  const { gl, log } = card(), p = page({ card: gl, log, errors: [] }), wall = new p.Wall(p.wall, {}); p.PHOTOS.rasp.src = "/media/flow/broken.webp";
  wall.add(p.band(), "rasp"); wall.add(p.band(), "cocoa"); await wall.ready();
  assert.deepEqual([wall.ok, wall.items[0].failed, log], [false, true, []], "without a photo of its own shape the layer is not asked for");
});

test("the words of a label do not jump under the pointer: its width is that of a band beside an open one", () => {
  assert.match(read("palette/palette.css"), /@media\(min-width:900px\)\{\.band__label\{right:auto;width:calc\(100vw \/ \(var\(--n,5\) - 1 \+ var\(--open\)\) - /);
  assert.match(read("palette/palette.js"), /setProperty\('--n', SITE\.cats\.length\)/);
});

test("the page starts the drips when the preloader opens, and does not wait for a slow photo", () => {
  const js = read("palette/palette.js");
  assert.match(js, /photos = wall\.ready\(\);\n  const loaded = Promise\.race\(\[photos, late\(2500\)\]\);/);
  assert.match(js, /\.to\('\.pre i', \{ yPercent: -101/, "the bars move, they are not laid out again in every frame");
  assert.match(js, /\.add\(\(\) => wall\.play\(\), 'bars\+=\.75'\)/);
});

test("the motion set in the CRM shapes the band of any product: a lip with drips, powder or seeds", () => {
  const p = page(), wall = new p.Wall(p.wall, {}), photo = "/media/p/x-l.webp";
  const add = (id, flow) => { const it = wall.add(p.band(), id, { flow, photo }); return [it.p.src.split("/").pop(), it.mode, it.wet, it.seed].join(); };
  for (const [id, flow, want] of [
    ["banana", "drip", "apple.webp,1,true,false"], ["banana", "dust", "paprika.webp,1,false,false"], ["banana", "seed", "poppy.webp,1,false,true"],
    ["banana", "", "paprika.webp,1,false,false"], ["banana", "unknown", "paprika.webp,1,false,false"],
    ["rasp", "dust", "paprika.webp,1,false,false"], ["paprika", "drip", "apple.webp,1,true,false"], ["cocoa", "seed", "poppy.webp,1,false,true"], ["poppy", "dust", "paprika.webp,1,false,false"],
    ["rasp", "drip", "rasp.webp,0,true,false"], ["rasp", "", "rasp.webp,0,true,false"], ["cocoa", "dust", "cocoa.webp,0,false,false"], ["poppy", "seed", "poppy.webp,0,false,true"], ["poppy", undefined, "poppy.webp,0,false,true"],
  ]) assert.equal(add(id, flow), want, `${id}, ${flow}`);
  assert.equal(wall.add(p.band(), "banana", { flow: "drip" }).mode, 2, "no photo at all: 1 colour in the shape");
  const { cats } = JSON.parse(readFileSync(new URL("../content.json", import.meta.url), "utf8"));
  for (const c of cats) assert.equal(wall.add(p.band(), c.band, { flow: c.flow, photo }).mode, 0, `${c.name}: its own photo`);
  assert.match(read("palette/palette.js"), /wall\.add\(b, b\.dataset\.p, \{ flow: SITE\.cats\[i\]\.flow,/);
});

test("the drips of another photo take the light of the lip, else they lie flat", () => {
  const p = page(), v = Object.create(p.Wall.prototype), sent = {};
  const gl = new Proxy({}, { get: (t, k) => k === "uniform1i" ? (name, value) => { sent[name] = value; } : () => {} });
  Object.assign(v, { gl, d: 1, z: 1, u: { wet: "wet", seed: "seed", mode: "mode" } });
  for (const wet of [true, false]) { v.paint({ p: PHOTOS.apple, wet, seed: false, mode: 1, tex: {}, other: { w: 2, h: 3 } }, 1, { v: [], n: 2, rows: 2 }); assert.equal(sent.wet, +wet); }
  assert.match(read("shared/wall.js"), /mode == 1 \? mix\(photo\(vuv\.xy\), photo\(vuv\.xz\), vf\.w\) \* \(wet \? light : 1\.\) : hue \* light/);
});

test("a phone loads only the part of a photo it shows, and shows the same picture", () => {
  const { cutOf } = page();
  for (const [W, H] of [[320, 568], [360, 640], [360, 780], [375, 667], [390, 844], [412, 823], [430, 932], [480, 854], [560, 1000]]) {
    const w = W / 5, h = Math.max(280, H * .4), z = Math.min(1.35, Math.max(.6, h / 400)), p = page({ w: W, h }), v = Object.create(p.Wall.prototype);
    Object.assign(v, { wall: p.wall, h, z, items: ORDER.map((id) => ({ p: cutOf(PHOTOS[id]) })) }); v.fit();
    v.items.forEach((it, i) => {
      const id = ORDER[i], whole = PHOTOS[id], [a, b] = whole.cut, g = place(it.p, it.focus, 0, w, h), past = it.p.drips.length ? 0 : 40 * z;
      near(g.k / place(whole, .5, 0, w, h).k, 1, .04, `${id} ${W}: as sharp and as large as the whole photo`);
      const l = (-g.x0 - past) / g.k, r = (w - g.x0 + past) / g.k;
      assert.ok(a === 0 || l >= 0, `${id} ${W}: ${l} is left of the cut`); assert.ok(b === whole.w || r <= it.p.w, `${id} ${W}: ${r} is right of ${it.p.w}`);
      if (WET.includes(id)) assert.ok(it.home.some(Boolean), `${id} ${W}: a whole drip`);
    });
  }
  for (const id of ORDER) {
    const whole = PHOTOS[id], cut = cutOf(whole), [a] = whole.cut;
    assert.equal(cut.src, whole.src.replace(".webp", "-m.webp"));
    for (let x = 8; x < cut.w - 8; x += 9) near(edgeAt(cut, x), edgeAt(whole, a + x), 4, `${id}: the edge at ${x}`);
    for (const [l, r, x, y, ...rows] of cut.drips) assert.ok(whole.drips.some((d) => [l + a, r + a, x + a, y + a, ...rows].join() === d.join()), `${id}: a drip of the whole photo`);
  }
  const js = read("palette/palette.js"); assert.match(js, /new AAEWall\.Wall\(wallEl, \{ reduce, reach, phone: innerWidth <= 560 \}\)/);
  const q = page(), wall = new q.Wall(q.wall, { phone: true }), it = wall.add(q.band(), "poppy"); assert.match(it.p.src, /poppy-m\.webp$/); assert.equal(it.seed, true);
});

test("the net is for the photos of the hero first: the small textures and the gallery wait", () => {
  const js = read("palette/palette.js"), css = read("palette/palette.css");
  assert.match(css, /\.wait \[style\*="background-image"\]\{background-image:none!important\}/);
  assert.ok(js.indexOf("classList.add('wait')") > 0 && js.indexOf("classList.add('wait')") < js.indexOf(".innerHTML"), "before the first texture is on the page");
  assert.match(js, /Promise\.race\(\[photos, late\(9000\)\]\)\.then\(\(\) => document\.documentElement\.classList\.remove\('wait'\)\)/, "a photo that hangs does not hide them for good");
  assert.match(read("shared/wall.js"), /img\.fetchPriority = 'high'; img\.src = src/);
  assert.match(js, /SITE\.near\(\$\('\.gal'\), /); assert.doesNotMatch(js, /pan__tex" style/);

  const load = (window) => { vm.runInNewContext(read("shared/data.js"), { window, document: { documentElement: { classList: { add() {} } }, getElementById: () => null } }); return window.SITE.near; };
  let runs = 0, see, off = 0, margin;
  const near = load({ IntersectionObserver: class { constructor(f, o) { see = f; margin = o.rootMargin; } observe() {} disconnect() { off++; } } });
  near({}, () => runs++); assert.equal(runs, 0, "far away: nothing is loaded"); assert.equal(margin, "150% 0px");
  see([{ isIntersecting: false }]); assert.equal(runs, 0); see([{ isIntersecting: true }]); assert.deepEqual([runs, off], [1, 1]);
  load({})({}, () => runs++); assert.equal(runs, 2, "an old browser loads at once"); near(null, () => runs++); assert.equal(runs, 3);
});
