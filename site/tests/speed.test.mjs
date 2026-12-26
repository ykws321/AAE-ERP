// The page answers a phone soon (W02): Lighthouse on a phone was 68 of 100, because 1 step built the whole page and held it
// for 1 s, and the first picture waited for 2 files of styles.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";
import { inlineStyles } from "../tools/inline.mjs";

const read = (p) => readFileSync(new URL("../public/" + p, import.meta.url), "utf8");
const PAGES = ["_l/palette.html", "_l/task.html"];

test("styles go inside the page at the build: no file stands between the answer and the first picture", () => {
  for (const p of PAGES) {
    const html = inlineStyles(read(p), read);
    assert.doesNotMatch(html, /rel="stylesheet"/, p);
    assert.ok(html.includes(read("shared/site.css")), `${p}: common styles`);
    assert.ok(html.indexOf(read("shared/site.css")) < html.indexOf(read(p.includes("palette") ? "palette/palette.css" : "task/task.css")), `${p}: the layout comes after the common styles`);
  }
  assert.equal(inlineStyles('<link rel="stylesheet" href="/a.css">', () => "a{content:'$&'}"), "<style>a{content:'$&'}</style>", "a dollar sign stays as it is");
  assert.throws(() => inlineStyles('<link rel="stylesheet" href="/a.css">', () => "</style><script>"), /a\.css/);
  for (const p of ["shared/site.css", "palette/palette.css", "task/task.css"]) for (const [, url] of read(p).matchAll(/url\(["']?([^"')]+)/g)) assert.match(url, /^(\/|data:|#)/, `${p}: ${url} does not depend on the place of the file`);
  assert.match(readFileSync(new URL("../build.mjs", import.meta.url), "utf8"), /inlineStyles\(/);
});

test("scripts do not hold the picture, and the preloader stands from the first frame without them", () => {
  for (const p of PAGES) {
    const html = read(p), all = [...html.matchAll(/<script[^>]*src=[^>]*>/g)].map((m) => m[0]);
    assert.ok(all.length >= 9, p); for (const s of all) assert.match(s, /^<script defer src="\/[a-z./A-Z]+">$/, `${p}: ${s}`);
    assert.match(all[0], /shared\/data\.js/, `${p}: the data comes first`);
    assert.match(html, /<html lang="ru" class="js">/, p);
    assert.match(html, /<noscript><style>[^<]*!important\}<\/style><\/noscript>/, `${p}: without scripts the page is seen`);
  }
  assert.doesNotMatch(read("shared/data.js"), /classList/);
});

test("the page is built in steps, and the preloader opens it when it is whole", () => {
  const js = read("palette/palette.js"), at = (s) => { const i = js.indexOf(s); assert.ok(i > 0, s); return i; };
  assert.match(js, /async function init\(\)/); assert.match(js, /init\(\)\.catch\(fail\)/, "a fault after a step is not lost");
  assert.ok((js.match(/await turn\(\);/g) || []).length >= 9);
  const marks = ["build: hero bands", "hero: the bands and what runs out", "build: marquee", "build: task scene", "build: statement", "build: catalogue", "smooth scroll", "catalogue: tiles rise"].map((m) => at("---------- " + m));
  assert.deepEqual(marks, [...marks].sort((a, b) => a - b), "the photos of the hero are asked for first");
  for (let i = 1; i < marks.length; i++) if (i !== 1) assert.ok(js.slice(marks[i - 1], marks[i]).includes("await turn();"), `a step before mark ${i}`);
  assert.ok(js.slice(at("classList.add('wait')"), marks[0]).includes("await painted();"), "the first frame goes before the photos: they took the whole net of a phone, and the words came after them");
  const end = js.lastIndexOf("await turn();"); assert.ok(at("intro.play()") > end && at("$('.pre').remove()") > end && at("window.__wall = wall") < end, "nothing is built after the page is shown");
  assert.match(js, /getContext\('2d', \{ willReadFrequently: true \}\)/, "the grain is not read back from the graphics card");
});

test("the logo of the preloader stands from the first frame and leaves once", () => {
  const js = read("palette/palette.js"), moves = js.match(/'\.pre__logo'/g); assert.equal(moves.length, 1);
  assert.match(js, /intro\.to\('\.pre__logo', \{ scale: \.5, opacity: 0,/);
  assert.doesNotMatch(read("palette/palette.css").match(/\.pre__logo\{[^}]*\}/)[0], /opacity|scale/);
});

test("a step waits for a frame, and a hidden tab, which draws none, goes on by the timer", async () => {
  const src = read("palette/palette.js").match(/const turn = [^\n]+/)[0], run = async (frames) => {
    const timers = []; let done = 0;
    const turn = vm.runInNewContext(`${src} turn`, { setTimeout: (f, ms = 0) => timers.push([ms, f]), requestAnimationFrame: (f) => { if (frames) timers.push([16, f]); } });
    turn().then(() => { done = 1; }); let t = 0;
    while (timers.length && !done) { timers.sort((a, b) => a[0] - b[0]); const [ms, f] = timers.shift(); t += ms; f(); await null; await null; }
    return done && t;
  };
  assert.ok(await run(true) < 40); assert.equal(await run(false), 120);
});

test("the photos wait for the words on the screen, not for a frame that was asked for", async () => {
  const src = read("palette/palette.js").match(/const painted = [\s\S]+?\n\}\);/)[0];
  const run = async ({ at = Infinity, other = false, types = ["paint"], hidden = false, none = false }) => {
    const timers = []; let done = 0, off = 0, asked;
    class PerformanceObserver {
      static supportedEntryTypes = types;
      constructor(f) { this.f = f; }
      observe(o) { asked = o; const say = (name) => this.f({ getEntriesByName: (n) => n === name ? [1] : [] }, this); if (other) timers.push([5, () => say("first-paint")]); if (at < Infinity) timers.push([at, () => say("first-contentful-paint")]); }
      disconnect() { off++; }
    }
    const window = none ? {} : { PerformanceObserver };
    const painted = vm.runInNewContext(`${src} painted`, { window, PerformanceObserver, document: { hidden }, turn: () => new Promise((next) => timers.push([16, next])), setTimeout: (f, ms) => timers.push([ms, f]) });
    painted().then(() => { done = 1; }); let t = 0;
    while (timers.length && !done) { timers.sort((a, b) => a[0] - b[0]); const [ms, f] = timers.shift(); t = ms; f(); for (let i = 0; i < 5; i++) await null; }
    return [done && t, off, asked && asked.buffered];
  };
  assert.deepEqual(await run({ at: 300, other: true }), [300, 1, true], "the background alone is not the words");
  assert.deepEqual(await run({}), [800, 0, true], "a browser that never says does not hold the page");
  assert.equal((await run({ hidden: true }))[0], 16, "a hidden tab shows nothing"); assert.equal((await run({ types: ["mark"] }))[0], 16); assert.equal((await run({ none: true }))[0], 16);
});

test("the choices that are not taken can be read: 3 to 1 on every colour of the content", () => {
  const css = read("palette/palette.css"), rule = css.match(/\n\.opt\{[^}]*\}/)[0], a = Number(rule.match(/opacity:([.\d]+)/)[1]);
  assert.ok(Number(rule.match(/clamp\(([.\d]+)rem/)[1]) * 16 >= 18.67, "a bold text of this size counts as large");
  const lin = (v) => (v /= 255) <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4, lum = (c) => .2126 * lin(c[0]) + .7152 * lin(c[1]) + .0722 * lin(c[2]);
  const { tasks } = JSON.parse(readFileSync(new URL("../content.json", import.meta.url), "utf8")); assert.ok(tasks.length >= 5);
  for (const t of tasks) { const b = [1, 3, 5].map((i) => parseInt(t.hex.slice(i, i + 2), 16)), k = (lum(b.map((v) => 255 * a + v * (1 - a))) + .05) / (lum(b) + .05); assert.ok(k >= 3, `${t.title}: ${k.toFixed(2)}`); }
});

test("a price takes 1 KB of fonts, not the whole set of rare letters", () => {
  const faces = [...read("shared/site.css").matchAll(/@font-face\{[^}]*\}/g)].map((m) => m[0]), has = (range, code) => range.split(",").some((r) => { const [a, b = a] = r.replace("U+", "").split("-"); return parseInt(a, 16) <= code && code <= parseInt(b, 16); });
  for (const family of ["Onest", "Unbounded"]) {
    const mine = faces.filter((f) => f.includes(`"${family}"`) && has(f.match(/unicode-range:([^}]*)/)[1], 0x20b8));
    assert.equal(mine.length, 1, family); const file = mine[0].match(/url\(\/(fonts\/[^)]*)\)/)[1];
    const bytes = readFileSync(new URL("../public/" + file, import.meta.url)); assert.equal(bytes.toString("latin1", 0, 4), "wOF2"); assert.ok(bytes.length < 2048, `${file}: ${bytes.length}`);
  }
  assert.match(read("shared/data.js"), /₸/, "the prices carry this sign");
});
