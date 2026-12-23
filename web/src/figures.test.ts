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
