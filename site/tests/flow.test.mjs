import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

/* flow.js in a sandbox with a small fake page: it counts the videos and the WebGL canvases the hero makes. */
function load() {
  const made = { video: 0, webgl: 0 };
  const el = (tag) => ({
    tag, style: {}, className: "", attrs: {}, children: [],
    setAttribute(k, v) { this.attrs[k] = v; }, removeAttribute() {}, append(c) { this.children.push(c); },
    addEventListener() {}, load() {}, remove() {}, play() { return Promise.resolve(); }, pause() {},
    getContext(kind) { if (kind === "webgl") made.webgl++; return null; },
  });
  const document = { createElement(tag) { if (tag === "video") made.video++; return el(tag); } };
  class Image { constructor() { this.complete = false; this.naturalWidth = 0; } }
  const timers = [];
  const window = {};
  vm.runInNewContext(readFileSync(new URL("../public/shared/flow.js", import.meta.url), "utf8"), {
    window, document, Image, devicePixelRatio: 3, performance: { now: () => 0 },
    setTimeout: (fn) => timers.push(fn),
  });
  return { Flow: window.AAEFlow.Flow, made, wall: el("div"), timers };
}

const clip = { id: "rasp", vw: 10, vh: 20, lip: 0.5, prof: Array.from({ length: 40 }, (_, i) => (i % 9 ? 0.6 : 0.9)), focus: [[0.3, 0.5]] };

test("hero on a phone: stills only, no 3.9 MB footage and no WebGL", () => {
  const { Flow, made, wall, timers } = load();
  const flow = new Flow(wall, { still: true });
  const it = flow.add({}, clip);
  flow.play();
  timers.forEach((fn) => fn());
  assert.equal(made.video, 0);
  assert.equal(made.webgl, 0);
  assert.equal(it.video, null);
  assert.equal(it.state, "ab"); // the start still fades into the end still
  assert.match(it.imgA.src, /rasp-a\.webp$/);
  assert.match(it.imgB.src, /rasp-b\.webp$/);
});

test("hero on a computer keeps its footage", () => {
  const { Flow, made, wall } = load();
  const flow = new Flow(wall, {});
  const it = flow.add({}, { ...clip, rev: "abc" });
  flow.play();
  assert.equal(made.video, 1);
  assert.equal(made.webgl, 1);
  assert.match(it.video.src, /rasp\.mp4\?abc$/);
});

test("an overloaded computer: the footage gives way to the end stills", () => {
  const { Flow, wall } = load();
  const flow = new Flow(wall, {});
  const playing = flow.add({}, clip), waiting = flow.add({}, { ...clip, id: "apple" });
  playing.state = "v";
  flow.calm();
  assert.equal(playing.state, "vb"); // the video fades into the end still
  assert.equal(waiting.state, "ab"); // the start still fades into the end still
  playing.state = "b";
  flow.calm();
  assert.equal(playing.state, "b"); // a band at its end stays there
});

test("a drip inside the band hangs whole; a drip the band side cuts goes up into the lip", () => {
  const { Flow } = load();
  assert.equal(Flow.dripScale(0, 30), 1); // touching the side, not cut: no stub
  assert.equal(Flow.dripScale(2, 30), 1); // near the side: whole, not squeezed
  const some = Flow.dripScale(-4, 30);
  assert.ok(some > 0 && some < 1, String(some)); // partly cut: shorter
  assert.equal(Flow.dripScale(-10, 30), 0); // a third cut: gone, no half drip with a straight edge
  assert.equal(Flow.dripScale(-25, 30), 0);
});
