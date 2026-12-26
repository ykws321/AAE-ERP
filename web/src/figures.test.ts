// Таблица чисел агента (T62, круг 44): текст стоит слева, число — справа. День в «Расходе» был
// прижат к правому краю, как число, и висел между скиллом и запросами.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import { StartView } from "./nav";
import shell from "./App.css?raw";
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
  root = createRoot(document.body.appendChild(document.createElement("div")));
  const screen = createElement(Agent);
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
  const at = (rule: string) => flat.indexOf(rule);
  // Места мало — сначала мельче буквы, потом зазор (круг 48): 6 px остались самым узким таблицам.
  const nine = ".report-table:has(th:nth-child(9)) :is(th, td)";
  // «Рынок»: 8 колонок сумм не входили и в 742 px, поэтому мелкие буквы начинаются с 799 (круг 142).
  const seven =
    ".report-table:not(dialog *):has(th:nth-child(7)) :is(th, td) { font-size: var(--t-s); }";
  const wide = `@container (max-width: 799px) { ${seven} ${nine} { padding-inline: 4px; font-size: var(--t-s); } }`;
  const eight = ".report-table:has(th:nth-child(8)) :is(th, td) { padding-inline: 4px; }";
  const narrow = `@container (max-width: 719px) { ${eight} ${nine} { padding-inline: 3px; } }`;
  expect(at(wide)).toBeGreaterThan(0);
  // У правил 1 вес: побеждает последнее, узкое место — ниже.
  expect(at(narrow)).toBeGreaterThan(at(wide));
  // Других правил с отступом 3 px у таблицы отчёта нет, и место меряет сама обёртка.
  expect(flat.match(/\.report-table[^{}]*:is\(th, td\) \{ padding-inline: 3px;/g)).toHaveLength(1);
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

// Настоящие данные длиннее пробных (T62, круг 47). Пробная сумма «117 000 ₸» входила, а «987 654 321 ₸»
// кончалась многоточием. Ширина текста 14 px шрифтом CRM, в px; на экране это меряет обход
// с AUDIT_LONG=1 (e2e/long.cjs).
const SUM = 101; // «987 654 321 ₸»
const NAME = 106; // «Петропавловск» и «Абдрахманова»
const plain = css.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\s+/g, " ");
const columnsOf = (list: string) =>
  [
    ...plain.matchAll(
      new RegExp(
        `\\.rows\\.${list} \\.rows-head, \\.rows\\.${list} \\.row \\{ grid-template-columns: ([^;]+);`,
        "g",
      ),
    ),
  ].map((rule) =>
    [...rule[1].matchAll(/minmax\( ?(\d+)(?:px)?, [^)]+\)|(\d+)px/g)].map((column) =>
      Number(column[1] ?? column[2]),
    ),
  );

test("«Клиенты»: город и фамилия менеджера входят целиком", () => {
  const [wide, narrow] = columnsOf("clients");
  expect([wide.length, narrow.length]).toEqual([6, 4]);
  expect(Math.min(wide[1], wide[5], narrow[1])).toBeGreaterThanOrEqual(NAME);
  expect(plain).toContain(".rows.clients :is(.cell-city, .cell-manager) { white-space: normal; }");
  // Телефон: метка статуса — у правого края и при длинном городе под ней.
  expect(plain).toContain(
    ".rows.clients .cell-status { grid-row: 1; grid-column: 2; justify-self: end; }",
  );
});

test("«Заказы»: сумма до 999 млн входит целиком, менеджеру хватает места", () => {
  const [wide, middle, narrow] = columnsOf("orders");
  expect([wide.length, middle.length, narrow.length]).toEqual([6, 6, 4]);
  expect(Math.min(wide[3], middle[3], narrow[2])).toBeGreaterThanOrEqual(SUM);
  expect(narrow[3]).toBeGreaterThanOrEqual(NAME);
  // Узкая рабочая область: колонок «№» и «Дата» нет, номер и дата стоят под именем клиента.
  const at = plain.indexOf(
    "@container (max-width: 719px) { .rows.orders .rows-head, .rows.orders .row {",
  );
  expect(at).toBeGreaterThan(plain.indexOf("@container (max-width: 799px) { .rows.clients"));
  const rules = plain.slice(at, at + 700);
  expect(rules).toContain(
    ".rows.orders > * > :is(:nth-child(1), :nth-child(6)) { display: none; }",
  );
  expect(rules).toContain(".rows.orders .row-number { display: block; }");
});

test("плитка: сумма до 999 млн входит при любом числе колонок", () => {
  const rule = (name: string) => plain.split(` ${name} { `)[1]?.split("}")[0] ?? "";
  const font =
    /font-size: clamp\( ?var\(--t-l\), calc\(\(100cqi \/ var\(--columns, 4\) - (\d+)px\) \/ ([\d.]+)\), var\(--t-xl\) ?\)/.exec(
      rule(".stat-tile b"),
    );
  // Поля, рамка и зазор плитки. «987 654 321 ₸» кеглем 20 px — 144 px: 7,2 кегля.
  const side = Number(/padding: \d+px (\d+)px/.exec(rule(".stat-tile"))?.[1]);
  const gap = Number(/gap: (\d+)px/.exec(rule(".stat-tiles"))?.[1]);
  expect(Number(font?.[1])).toBeGreaterThanOrEqual(side * 2 + 2 + gap);
  expect(Number(font?.[2])).toBeGreaterThanOrEqual(144 / 20);
  // Кегль считает колонки по той же переменной, что и сетка: сетку меняет только она.
  expect(rule(".stat-tiles")).toContain(
    "grid-template-columns: repeat(var(--columns), minmax(0, 1fr));",
  );
  for (const [from, name] of [
    ["640", "mid"],
    ["820", "wide"],
    ["1120", "full"],
  ]) {
    expect(plain).toContain(
      `@container (min-width: ${from}px) { .stat-tiles { --columns: var(--${name}); } }`,
    );
  }
});

test("длинное имя не раздвигает карточку и не роняет кнопку на новую строку", () => {
  const rule = (name: string) => plain.split(`} ${name} { `)[1]?.split("}")[0] ?? "";
  expect(rule(".agent-run")).toContain("grid-template-columns: minmax(0, 1fr);");
  expect(rule(".agent-run header .badge")).toContain("white-space: normal;");
  expect(rule(".merges li")).toContain("display: flex;");
  expect(rule(".merges li")).not.toContain("wrap");
  expect(rule(".merges li > span")).toContain("min-width: 0; overflow-wrap: anywhere;");
  expect(rule(".order-props .merges li")).toContain("flex-wrap: wrap;");
});

// Планшет боком, 1112 px: колонка представлений оставляла «Отделу продаж» 648 px из нужных 685,
// и последняя колонка была срезана (T62, круг 123). Ширину меряет e2e/measure.cjs.
test("колонка представлений стоит, только когда таблице рядом хватает места", () => {
  const edges = [...shell.matchAll(/@media ([^{]*max-width: 1\d{3}px[^{]*)\{/g)].map((at) => at[1]);
  expect(edges.map((rule) => rule.trim())).toEqual([
    "(max-width: 1139px)",
    "(min-width: 861px) and (max-width: 1139px)",
  ]);
  const beside = 88 + 264 + 100; // разделы, представления, поля рабочей области
  expect(1140 - beside).toBeGreaterThanOrEqual(685);
});

// Претензия, «Написать в WhatsApp» без связи: ошибка встала между кнопками, и «Клиенту сообщили»
// рвалась на 2 строки (T62, круг 129).
test("ошибка кнопки занимает свою строку над рядом кнопок", () => {
  expect(css).toMatch(/\n\.actions:has\(> p\.error\) \{\s*flex-wrap: wrap;\s*\}/);
  const own = css.match(/\n\.actions > p\.error \{([^}]*)\}/)?.[1] ?? "";
  expect(own).toContain("flex: 1 1 100%;");
  expect(own).toContain("order: -1;");
  // Общий предел ширины текста пускал кнопку в ту же строку.
  expect(own).toContain("max-width: none;");
});
