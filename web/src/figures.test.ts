// Таблица чисел агента (T62, круг 44): текст стоит слева, число — справа. День в «Расходе» был
// прижат к правому краю, как число, и висел между скиллом и запросами.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import type { Me } from "./api";
import { StartView } from "./nav";
import css from "./sections.css?raw";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const cost = { day: "2026-12-22", skill: "button", calls: 1200, tokens_in: 5, tokens_out: 7 };
const state = {
  ...{ stopped: false, stopped_at: null, stopped_by: "", learn: 0, draft: 0, auto: 0, paused: 0 },
  ...{ can_stop: false, can_resume: false, can_review: true, can_edit: true },
};
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) => Promise.resolve(path.endsWith("/costs") ? [cost] : state),
}));

let root: Root;
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});

test("«Расход»: скилл и день слева, запросы и токены справа — в шапке и в строках", async () => {
  const { default: Agent } = await import("./sections/Agent");
  const me = { menu: ["agent"], actions: [], role: "platform_owner" } as unknown as Me;
  root = createRoot(document.body.appendChild(document.createElement("div")));
  const screen = createElement(Agent, { me });
  await act(async () => root.render(createElement(StartView.Provider, { value: "costs" }, screen)));
  const table = document.querySelector(".rows.figures")!;
  const names = (row: Element) => [...row.children].map((cell) => cell.className);
  const [head, line, total] = table.querySelectorAll("[role=row]");
  expect([...head.children].map((cell) => cell.textContent)).toEqual(t.agentPage.costsHead);
  expect(names(head)).toEqual(["", "word", "", "", ""]);
  expect(names(line)).toEqual(["", "word", "num", "num", "num"]);
  expect(names(total)).toEqual(["", "blank", "num", "num", "num"]);
  expect(css.replace(/\s+/g, " ")).toContain(
    ".rows.figures .num, .rows.figures .rows-head span:not(:first-child, .word) { text-align: right; }",
  );
});

// Широкая таблица отчёта (T62, круг 45): лишние 5–30 px прятали край последней колонки, а полоса
// вбок была почти во всю ширину, и её не замечали. Ширину на экране меряет e2e/measure.cjs.
test("таблица от 8 колонок: короткое слово не держит ширину, число и текст за ним не слипаются", () => {
  const rule = (name: string) => css.split(`${name} {`)[1]?.split("}")[0] ?? "";
  const wide = ".report-table:has(th:nth-child(8))";
  expect(rule(`${wide} td:not(.num, .when, :first-child)`)).toContain("min-width: 0;");
  const gap = Number(/padding-left: (\d+)px/.exec(rule(`${wide} .num + :not(.num)`))?.[1]);
  const side = Number(
    /padding-inline: (\d+)px/.exec(rule(".report-table:has(th:nth-child(12)) :is(th, td)"))?.[1],
  );
  expect(gap).toBeGreaterThanOrEqual(side * 2);
  // Подпись без места для переноса держала ширину, и 13 колонок не входили в экран 1440 px.
  expect(t.reportMetrics.stock_qty).toBe("Остаток в\u00a01С");
});

// Сумма рядом с именем-ссылкой (T62, круг 46): у строчной кнопки базовая линия — последняя строка,
// и при имени в 2 строки сумма опускалась ко 2-й. На экране это меряет e2e/measure.cjs.
test("«Проверка оплат»: сумма стоит у первой строки имени клиента", () => {
  const rule = (name: string) => css.split(`\n${name} {`)[1]?.split("}")[0] ?? "";
  expect(css).toMatch(/\.pay-head,[^{]*\{[^}]*align-items: baseline;/);
  expect(rule(".pay-head .client-name")).toContain("display: block;");
});

// Зазор колонок отчёта (T62, круг 46): на экране 1024 px место было, а подписи стояли через 6 px, и
// «Ушли за период» с «Лиды» читались одной фразой. Мера — место таблицы, а не ширина окна.
test("тесный отступ колонок — только где таблица иначе не входит", () => {
  const flat = css.replace(/\s+/g, " ");
  const tight = [
    ...flat.matchAll(
      /@container \(max-width: (\d+)px\) \{ \.report-table(:not\(dialog \*\))?:has\(th:nth-child\((\d+)\)\) :is\(th, td\) \{ padding-inline: 3px; \} \}/g,
    ),
  ];
  expect(tight.map((rule) => [rule[3], rule[1], !!rule[2]])).toEqual([
    ["8", "719", true],
    ["9", "799", false],
  ]);
  // Других правил с отступом 3 px у таблицы отчёта нет, и место меряет сама обёртка.
  expect(flat.match(/\.report-table[^{}]*:is\(th, td\) \{ padding-inline: 3px;/g)).toHaveLength(2);
  expect(flat).toMatch(/\.report-table-wrap \{ container-type: inline-size; max-height:/);
});

// Имя индустрии в 2 строки касалось рамки: высоту держало только min-height.
test("кнопка индустрии: у длинного имени есть поле сверху и снизу", () => {
  const rule = css.split("\n.price-chip {")[1]?.split("}")[0] ?? "";
  expect(Number(/padding: (\d+)px \d+px;/.exec(rule)?.[1])).toBeGreaterThanOrEqual(4);
});

// Число у правого края и текст у левого стояли через 16 px на мониторе 2560 px: «0 ₸ Проба РОП»
// читалось слитно. На экране это меряет e2e/measure.cjs.
test("широкая таблица: текст за числом отходит от него", () => {
  const flat = css.replace(/\s+/g, " ");
  const wide = [
    ...flat.matchAll(
      /@container \(min-width: (\d+)px\) \{ \.report-table(?::not\(:has\(th:nth-child\((\d+)\)\)\))? \.num \+ :not\(\.num\) \{ padding-left: (\d+)px; \} \}/g,
    ),
  ].map((rule) => [rule[1], rule[2], Number(rule[3]) >= 24]);
  expect(wide).toEqual([
    ["960", "9", true],
    ["1100", "12", true],
    ["1400", undefined, true],
  ]);
  // Список заказов: «Менеджер» — 5-я колонка, сразу за суммой.
  expect(flat).toMatch(
    /\.rows\.orders:not\(\.no-sum\) > \* > :nth-child\(5\) \{ padding-left: 16px;/,
  );
  const columns = Object.keys(t.orders.columns);
  expect(columns.indexOf("manager")).toBe(columns.indexOf("total") + 1);
});

// Телефон 320 px: «Себестоимость 1С» вылезала из плитки, а сумма касалась её края.
test("узкое место: плитка — строка, подпись слева, число справа", () => {
  const flat = css.replace(/\s+/g, " ");
  const at = (rule: string) => flat.indexOf(rule);
  const narrow = "@container (max-width: 289.98px) { ";
  const row = `${narrow}.stat-tiles { grid-template-columns: minmax(0, 1fr); gap: 6px; } .stat-tile { grid-template-columns: minmax(0, 1fr) auto;`;
  // Правило стоит после общего: у них 1 вес, и побеждает последнее.
  expect(at(row)).toBeGreaterThan(at(" .stat-tile { display: grid;"));
  expect(at(" .stat-tile { display: grid;")).toBeGreaterThan(0);
  // Плитка бывает кнопкой: высота нажатия на телефоне — от 44 px.
  expect(flat.slice(at(row), at(row) + 400)).toContain("min-height: 44px;");
  // Плитка «Моего дня» делит строки ряда с соседями: в 1 колонку соседей нет.
  const day = `${narrow}.day-tiles > .day-tile { grid-row: auto; grid-template-rows: auto; }`;
  expect(at(day)).toBeGreaterThan(at(".day-tiles > .day-tile { grid-row: span 3;"));
});
