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

test("цена за кг с тиынами не округляется: цена × вес = сумма мешка рядом", () => {
  const { money, total, fromPrice } = site();
  const plain = (text) => text.replace(/\s/g, " ");
  for (const [n, text] of [[493.8, "493,80 ₸"], [494, "494 ₸"], [12345, "12 345 ₸"],
    [1234.5, "1 234,50 ₸"], [0.1 + 0.2, "0,30 ₸"], [99.999, "100 ₸"], [null, "по запросу"],
  ]) assert.equal(plain(money(n)), text);
  for (const [price, kg, text] of [[493.8, 25, "12 345 ₸"], [333.33, 3, "1 000 ₸"],
    [85.5, 25, "2 137,50 ₸"], [2000, 25, "50 000 ₸"], [666.67, 3, "2 000 ₸"], [null, 25, "—"],
  ]) assert.equal(plain(total({ price, kg })), text);
  assert.doesNotMatch(money(1234567.5), / /); // число и знак ₸ не разрываются по строкам
  assert.match(plain(fromPrice([{ price: 493.8 }, { price: 700 }])), /от 493,80 ₸ за кг/);
});

test("оба вида каталога ищут 1 правилом", () => {
  for (const path of ["palette/palette.js", "task/task.js"]) {
    const code = read(path);
    assert.match(code, /finds\(p, (filter\.)?q\)/, path);
    assert.doesNotMatch(code, /toLowerCase\(\)\.includes/, path);
  }
});
