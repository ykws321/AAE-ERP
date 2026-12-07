import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

/* head.js with a fake gsap that records every tween of the header and a ScrollTrigger that hands its onUpdate out */
function load(opts) {
  const tweens = [], window = {};
  let update = null;
  const gsap = { to: (el, v) => tweens.push(v.yPercent) };
  const ScrollTrigger = { create: (o) => { update = o.onUpdate; } };
  vm.runInNewContext(readFileSync(new URL("../public/shared/head.js", import.meta.url), "utf8"), { window, gsap, ScrollTrigger });
  const ctl = window.AAEHead({}, opts);
  const to = (y) => update({ scroll: () => y });
  return { ctl, tweens, to };
}

test("header: the jitter of a touch scroll does not move it; one tween per change of direction", () => {
  const { ctl, tweens, to } = load();
  /* down to 600 px in steps of 40: it stays above 240 px, one tween to hide below it, none after that */
  for (let y = 40; y <= 200; y += 40) to(y);
  assert.deepEqual([tweens, ctl.shown], [[], true]);
  for (let y = 240; y <= 600; y += 40) to(y);
  assert.deepEqual(tweens, [-180]);
  /* a touch scroll steps back and forth by a few px: nothing moves */
  for (const y of [596, 603, 598, 606, 601, 609]) to(y);
  assert.deepEqual(tweens, [-180]);
  assert.equal(ctl.shown, false);
  /* 13 px up in small steps: it comes back once */
  for (const y of [605, 601, 597, 593, 596]) to(y);
  assert.deepEqual(tweens, [-180, 0]);
  /* near the top it always shows */
  for (const y of [700, 800, 900]) to(y);
  assert.deepEqual(tweens, [-180, 0, -180]);
  to(120);
  assert.deepEqual(tweens, [-180, 0, -180, 0]);
});

test("header: during the intro the scroll does not move it; adding to the request shows it once", () => {
  let intro = true;
  const { ctl, tweens, to } = load({ busy: () => intro });
  for (let y = 40; y <= 600; y += 40) to(y);
  assert.deepEqual(tweens, []);
  intro = false;
  to(700);
  assert.deepEqual(tweens, [-180]);
  ctl.show(true); ctl.show(true);
  assert.deepEqual(tweens, [-180, 0]);
});
