import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const read = (path) => readFileSync(new URL(`../public/${path}`, import.meta.url), "utf8");
const products = [
  { id: "a", name: "Глазурь белая жёлтая", note: "для глазировочной машины", kg: 5 },
  { id: "b", name: "Пудра Savat", note: "қант ұнтағы", kg: 10 },
  { id: "c", name: "Хлеб ржаной, смесь", note: "", kg: 25 },
];
function site() {
  const window = {};
  const document = {
    documentElement: { classList: { add() {} } },
    getElementById: () => ({ textContent: JSON.stringify({ products }) }),
  };
  vm.runInNewContext(read("shared/data.js"), { window, document });
  return window.SITE;
}

test("покупатель находит товар по словам в любом порядке, без «ё», казахских букв и раскладки", () => {
  const { P, finds } = site();
  const found = (q) => P.filter((p) => finds(p, q)).map((p) => p.id).join("");
  for (const [q, ids] of [
    ["", "abc"], ["  ", "abc"], ["белая глазурь", "a"], ["ЖЕЛТАЯ", "a"], ["машины белая", "a"],
    ["кант", "b"], ["қант", "b"], ["ЫФМФЕ", "b"], ["[kt,", "c"], ["ukfpehm <tkfz", "a"],
    ["глазурь savat", ""], ["gel", ""], ["соль", ""],
  ]) assert.equal(found(q), ids, q);
});

test("оба вида каталога ищут 1 правилом", () => {
  for (const path of ["palette/palette.js", "task/task.js"]) {
    const code = read(path);
    assert.match(code, /finds\(p, (filter\.)?q\)/, path);
    assert.doesNotMatch(code, /toLowerCase\(\)\.includes/, path);
  }
});
