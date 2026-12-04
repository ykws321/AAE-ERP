// Доступность разметки обоих макетов. Lighthouse 04.12 нашёл эти ошибки на almatyagroexport.kz.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const read = (p) => readFileSync(new URL(`../public/${p}`, import.meta.url), "utf8");
const sources = ["_l/palette.html", "_l/task.html", "palette/palette.js", "task/task.js"];
const styles = ["palette/palette.css", "task/task.css"];

test("aria-selected only on elements with a role that allows it", () => {
  let checked = 0;
  for (const p of sources) {
    for (const m of read(p).matchAll(/<button\b[^>]*>/g)) {
      checked++;
      if (/aria-selected=/.test(m[0])) assert.match(m[0], /role="(tab|option|gridcell|row)"/, `${p}: ${m[0]}`);
    }
  }
  assert.ok(checked > 10, `checked ${checked} buttons`);
});

test("toggle buttons of options and views use aria-pressed", () => {
  const pal = read("palette/palette.js");
  const task = read("task/task.js");
  assert.doesNotMatch(pal, /aria-selected/);
  assert.match(pal, /class="opt" data-i="\$\{i\}" aria-pressed="false"/);
  assert.doesNotMatch(task.match(/\$\$\('\.seg button'\)[^\n]*/)[0], /aria-selected/);
  for (const p of styles) assert.doesNotMatch(read(p), /(\.seg button|\.opt)\[aria-selected/, p);
});

test("logo link has a name even when the company name is empty", () => {
  for (const p of ["_l/palette.html", "_l/task.html"]) assert.match(read(p), /<a class="head__logo" href="#top" aria-label="[^"]+">/, p);
});

test("footer headings of the palette keep full opacity on green", () => {
  assert.doesNotMatch(read("palette/palette.css"), /\.foot__cols h3\{[^}]*opacity:\.\d/);
});
