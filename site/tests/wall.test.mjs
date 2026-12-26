// The hero of the palette layout (shared/wall.js, D-363). The owner, 26.12: the drips jerk, a drip parts from its band
// under the pointer, arcs cut the products where 2 bands meet, too many grains fly. Each test holds 1 of these.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const read = (p) => readFileSync(new URL("../public/" + p, import.meta.url), "utf8");
const near = (a, b, by, text) => assert.ok(Math.abs(a - b) <= by, `${text}: ${a} is not ${b} (± ${by})`);

function page({ webgl = false, open = 1, w = 1536, h = 321 } = {}) {
  const window = {}, listeners = {}, x2d = new Proxy({}, { get: (t, k) => k in t ? t[k] : () => ({ addColorStop() {} }), set: (t, k, v) => { t[k] = v; return true; } });
  const el = () => ({ style: {}, classList: { set: new Set(), add(c) { this.set.add(c); }, remove(c) { this.set.delete(c); }, contains(c) { return this.set.has(c); } }, setAttribute() {}, addEventListener() {}, append() {}, remove() {}, getContext: (kind) => kind === "2d" ? x2d : webgl ? {} : null });
  vm.runInNewContext(read("shared/wall.js"), { window, document: { createElement: el }, console, performance, devicePixelRatio: 2, getComputedStyle: () => ({ getPropertyValue: () => String(open) }), addEventListener: (k, f) => { listeners[k] = f; }, requestAnimationFrame() {} });
  const wall = Object.assign(el(), { clientWidth: w, clientHeight: h });
  const band = () => { const tex = el(); return Object.assign(el(), { tex, querySelector: () => tex }); };
  return { ...window.AAEWall, wall, band, listeners };
}
const { PHOTOS, edgeAt, hang, grow, place } = page();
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
const lip = (m) => Array.from({ length: m.n }, (_, c) => { const o = (c * m.rows + 8) * 7; return [m.v[o], m.v[o + 1]]; });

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

test("a drip runs out as itself: whole at the end it is the still, its tip never jumps, its neck is never torn", () => {
  for (const s of [0, 10, 55, 80, 99]) assert.equal(hang(s, 80, 80), s, "at full length the still is as the camera saw it");
  for (let l = 0; l <= 80; l += .5) {
    near(hang(80, 80, l), l, 1e-9, "the tip hangs at the length of the drip");
    let last = 0;
    for (let s = 0; s <= 90; s += .5) { const y = hang(s, 80, l); assert.ok(y >= last - 1e-9 && y - last < 1.01, `row ${s} at length ${l}`); last = y; }
    for (let s = 1; s <= 80; s++) assert.ok(Math.abs(hang(s, 80, l) - hang(s, 80, Math.min(80, l + .5))) < 1.3, `row ${s} moves softly at length ${l}`);
  }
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
  const p = page(), wall = new p.Wall(p.wall, {}), a = p.band(), b = p.band(), c = p.band();
  wall.add(a, "rasp"); wall.add(b, "banana", { photo: "/media/p/banana-l.webp", hex: "#e8d28a" }); wall.add(c, "poppy", { photo: "/media/p/poppy-l.webp" }).failed = true;
  await wall.ready();
  assert.match(a.tex.style.background, /flow\/rasp\.webp/); assert.equal(a.style.background, "none");
  assert.match(b.tex.style.backgroundImage, /banana-l/); assert.equal(b.style.background, "");
  assert.match(c.tex.style.backgroundImage, /poppy-l/, "no white band under white words"); assert.equal(c.style.background, "");
  assert.equal(p.wall.classList.contains("on"), false); assert.equal(typeof p.listeners.resize, "function", "the pictures follow the window");
});

test("the words of a label do not jump under the pointer: its width is that of a band beside an open one", () => {
  assert.match(read("palette/palette.css"), /@media\(min-width:900px\)\{\.band__label\{right:auto;width:calc\(100vw \/ \(var\(--n,5\) - 1 \+ var\(--open\)\) - /);
  assert.match(read("palette/palette.js"), /setProperty\('--n', SITE\.cats\.length\)/);
});

test("the page starts the drips when the preloader opens, and does not wait for a slow photo", () => {
  const js = read("palette/palette.js");
  assert.match(js, /Promise\.race\(\[wall\.ready\(\), new Promise\(\(done\) => setTimeout\(done, 2500\)\)\]\)/);
  assert.match(js, /\.to\('\.pre i', \{ yPercent: -101/, "the bars move, they are not laid out again in every frame");
  assert.match(js, /\.add\(\(\) => wall\.play\(\), 'bars\+=\.75'\)/);
});
