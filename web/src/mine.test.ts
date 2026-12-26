// @vitest-environment jsdom
// «Мои показатели» (T62, круг 116): план и бонус CRM считает за месяц, остальное — за выбранный
// период. За «Этот год» рядом стояли отгрузки года и бонус декабря без слова о месяце, а на
// телефоне бонус был последней плиткой.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { blankCell } from "./reports";
import Reports from "./sections/Reports";
import css from "./sections.css?raw";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const net = vi.hoisted(() => ({ panel: "mine", set: true }));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: async (path: string) => {
    if (path.endsWith("/setup"))
      return {
        ...{ panels: [net.panel], docs_panels: [], undated_panels: [], today: "2026-12-25" },
        export: false,
      };
    const money = (key: string, value: string | null) => ({ key, kind: "money", value });
    const month = (value: string) => (net.set ? value : null);
    return {
      ...{ panel: net.panel, start: "2026-01-01", end: "2026-12-25", docs: "", bars: [] },
      tiles: [
        ...[money("shipped_sum", "900000"), money("plan_sum", month("500000"))],
        ...[money("completion", month("180")), money("bonus", month("1088"))],
      ],
      tables: [
        {
          ...{ key: "bonus", total: 2 },
          columns: ["part", "base", "rate", "new_count", "amount", "bonus_note"].map((key) => ({
            key,
            kind: ["part", "bonus_note"].includes(key) ? "text" : "money",
          })),
          rows: [
            { part: "Отгрузки", base: "108750", rate: "1", amount: "1087.50", ...none },
            { part: "bonus_total", base: null, rate: null, amount: "1087.50", ...none },
          ],
        },
      ],
    };
  },
}));
const none = { new_count: null, bonus_note: "" };

let root: Root;
beforeEach(() => {
  Object.assign(net, { panel: "mine", set: true });
  window.localStorage.clear();
  window.sessionStorage.clear();
  window.matchMedia = (() => ({
    matches: false,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  })) as never;
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});

async function open() {
  const me = { role: "manager", menu: ["reports"], actions: [] };
  await act(async () => root.render(createElement(Reports, { me } as never)));
}
const blocks = () =>
  [...document.querySelectorAll("section.report-part")].map((part) => [
    part.querySelector("h2")!.textContent,
    [...part.querySelectorAll(".stat-tile span")].map((name) => name.textContent),
  ]);

test("план и бонус названы месяцем и стоят первыми, показатели периода — ниже", async () => {
  await open();
  const [plan, table, period] = blocks();
  expect(plan[0]).toMatch(/^План и\u00a0бонус: декабрь 2026/);
  expect(plan[1]).toEqual(["plan_sum", "completion", "bonus"].map((key) => t.reportMetrics[key]));
  for (const none of Object.values(t.reports.mineNone))
    expect(document.body.textContent).not.toContain(none);
  expect(table[0]).toBe(t.reports.tables.bonus);
  expect(period).toEqual([t.reports.minePeriod, [t.reportMetrics.shipped_sum]]);
  expect(document.querySelectorAll("table")).toHaveLength(1);
});

test("другие панели стоят как были: плитки, затем таблицы", async () => {
  net.panel = "company";
  await open();
  expect(document.querySelectorAll(".stat-tile")).toHaveLength(4);
  expect(blocks().map(([title]) => title)).toEqual([t.reports.tables.bonus]);
});

test("итог бонуса на телефоне — 1 число, а не 4 прочерка", async () => {
  await open();
  const total = [...document.querySelectorAll("tbody tr")].at(-1)!;
  const seen = [...total.querySelectorAll("td:not(.blank)")].map((cell) => cell.textContent);
  expect(seen).toHaveLength(2);
  expect(seen[1]).toContain("1\u00a0087,50");
  expect(css).toMatch(/\.report-table\.cards td\.blank \{\n {4}display: none;/);
  // Прочерк в других отчётах значит «нет данных»: он остаётся.
  expect([blankCell("people", null), blankCell("people", ""), blankCell("bonus", "0")]).toEqual([
    false,
    true,
    false,
  ]);
});

test("плана и сетки нет — об этом сказано словами, а не прочерками", async () => {
  net.set = false;
  await open();
  const [plan] = blocks();
  expect(plan[1]).toEqual([]);
  const notes = [...document.querySelectorAll("section p.hint")].map((one) => one.textContent);
  expect(notes).toEqual([t.reports.mineNone.plan_sum, t.reports.mineNone.bonus]);
});
