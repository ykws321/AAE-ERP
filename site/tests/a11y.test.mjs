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

test("277 px: the price stands under the product name", () => {
  // Крупный шрифт в Android: Chrome увеличивает страницу, и 360 px становятся 277 (T62, круг 135).
  const narrow = (p) => read(p).split("@media(max-width:319px){")[1]?.split("\n}")[0] ?? "";
  assert.match(narrow("palette/palette.css"), /\.trow__price\{grid-column:2;/);
  assert.match(narrow("palette/palette.css"), /"sw txt add" "sw pack add" "sw price add"/);
  assert.match(narrow("task/task.css"), /\.leg em\{grid-column:2\}/);
  assert.match(narrow("task/task.css"), /"b n a" "b p a" "b k a"/);
  // Поле заявки сжимается вместе с окном: своя ширина поля больше 229 px и выводила его за край.
  const form = read("shared/site.css");
  for (const rule of [".lead__card,.lead__done{position", ".lead__f{display"]) {
    assert.match(form.slice(form.indexOf(rule)).split("}")[0], /grid-template-columns:minmax\(0,1fr\)/, rule);
  }
});

test("bars that gsap moves are centred without translate", () => {
  // 26.12: при «уменьшении движения» gsap терял translate, и «Отправить заявку» уходила за край телефона.
  for (const p of styles) {
    const rule = (name) => read(p).match(new RegExp(`\\n\\.${name}\\{([^}]*)\\}`))?.[1] ?? "";
    assert.match(rule("req"), /margin-inline:auto/, p);
    assert.match(rule("req"), /max-width:calc\(100% - 16px\)/, p);
    assert.match(rule("head"), /margin-inline:auto/, p);
    assert.doesNotMatch(rule("head") + rule("req") + rule("toast"), /translate:/, p);
  }
});
