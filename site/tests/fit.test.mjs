// The big word of a product panel (T62, round 142): the panel cut «МАЛИНА», «ЯБЛОКО», «ПАПРИКА» at every width.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const js = readFileSync(new URL("../public/palette/palette.js", import.meta.url), "utf8");

test("a long word gets smaller until its panel holds it whole, a short one keeps its size, and a wider window gives the size back", () => {
  const src = js.match(/function fitNames\(\) \{[^]*?\n {2}\}/)[0], CSS = 64;
  const word = (letters) => ({ style: { fontSize: "" }, clientWidth: 291, get size() { return parseFloat(this.style.fontSize) || CSS; }, get scrollWidth() { return Math.max(this.clientWidth, Math.round(letters * this.size)); } });
  const names = [word(6), word(3)], fit = vm.runInNewContext(`${src} fitNames`, { names, getComputedStyle: (n) => ({ fontSize: n.size + "px" }) });
  fit(); assert.ok(6 * names[0].size <= 291 && 6 * names[0].size > 285, `${names[0].size}`); assert.equal(names[1].style.fontSize, "");
  names[0].clientWidth = 807; fit(); assert.equal(names[0].style.fontSize, "", "the size of the styles is back");
});

test("the words are fitted at the start, with the fonts in place and after a turn of the phone", () => {
  assert.match(js, /const fit = \(\) => \{ fitWord\(\); fitNames\(\); \};\n {2}fit\(\);/);
  assert.match(js, /setTimeout\(fit, 200\)/); assert.match(js, /fonts\.ready[^\n]*\{ fit\(\); ScrollTrigger\.refresh\(\); \}/);
});
