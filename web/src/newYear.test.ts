// @vitest-environment jsdom
// CRM 4 января (T62, круг 66). Копия базы жила в январе 2027 года: дата с годом не входила в
// столбец заказов и в список диалогов, отчёты за «Этот месяц» стояли пустыми без пути дальше.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { formatShort } from "./format";
import chat from "./sections/Chat.tsx?raw";
import css from "./sections.css?raw";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const net = vi.hoisted(() => ({ asked: [] as Record<string, string>[], shipped: 0 }));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: async (path: string, query: Record<string, string> = {}) => {
    if (path.endsWith("/setup"))
      return {
        ...{ panels: ["work"], docs_panels: [], undated_panels: [], today: "2027-01-04" },
        export: false,
      };
    net.asked.push(query);
    return {
      ...{ panel: "work", start: query.day_from, end: query.day_to, docs: "", bars: [] },
      ...{ tiles: [{ key: "shipped", kind: "count", value: net.shipped }], tables: [] },
    };
  },
}));

let root: Root;
beforeEach(() => {
  net.asked = [];
  net.shipped = 0;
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

async function openReports() {
  const { default: Reports } = await import("./sections/Reports");
  const me = { role: "sales_head", menu: ["reports"], actions: [] };
  await act(async () => root.render(createElement(Reports, { me } as never)));
}
const link = () =>
  [...document.querySelectorAll("button")].find((b) => b.textContent === t.reports.showLastMonth);
const period = () => document.querySelector<HTMLSelectElement>("select")?.value;

test("из пустого отчёта за этот месяц 1 нажатие ведёт к прошлому", async () => {
  await openReports();
  expect(net.asked.at(-1)).toMatchObject({ day_from: "2027-01-01", day_to: "2027-01-04" });
  await act(async () => link()?.click());
  expect(net.asked.at(-1)).toMatchObject({ day_from: "2026-12-01", day_to: "2026-12-31" });
  expect(period()).toBe("last_month");
  // Прошлый месяц тоже пуст: звать к нему второй раз некуда.
  expect(document.body.textContent).toContain(t.reports.noData);
  expect(link()).toBeUndefined();
});

test("у отчёта с числами подсказки о прошлом месяце нет", async () => {
  net.shipped = 3;
  await openReports();
  expect(document.body.textContent).not.toContain(t.reports.noData);
  expect(link()).toBeUndefined();
});

test("в узком списке дата прошлого года стоит без времени", () => {
  const now = new Date("2027-01-04T05:00:00Z");
  expect(formatShort("2026-12-16T04:38:00Z", now)).toBe("16.12.2026");
  expect(formatShort("2027-01-03T04:38:00Z", now)).toBe("03.01\u00a009:38");
  expect(formatShort(null, now)).toBe("");
  expect(chat).toContain("formatShort(dialog.last_at)");
});

test("столбец даты в списке заказов вмещает дату с годом", () => {
  const grids = [...css.matchAll(/\.rows\.orders[^{}]*\.row \{([^}]*)\}/g)]
    .map((one) => one[1].replace(/\/\*[\s\S]*?\*\//g, ""))
    .map((body) => /grid-template-columns:([^;]*);/.exec(body)?.[1].trim() ?? "")
    // Последний столбец с точной шириной — дата. В узком окне и на телефоне она под именем клиента.
    .filter((columns) => /\s\d+px$/.test(columns));
  expect(grids).toHaveLength(4);
  for (const columns of grids) expect(Number(/(\d+)px$/.exec(columns)?.[1])).toBe(128);
});

test("на телефоне список выбора берёт ширину своего слова", () => {
  const rule = /\n {2}\.toolbar select \{([^}]*)\}/.exec(css)?.[1] ?? "";
  expect(rule).toContain("flex: 1 1 auto");
  expect(rule).toContain("field-sizing: content");
  expect(css).not.toMatch(/\.report-tools > select/);
});
