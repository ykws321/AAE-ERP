// @vitest-environment jsdom
// Длинные списки (T62, круг 51). Раздел показывал первые строки и молчал об остальных: столбец
// «Новый лид 86» держал 50 карточек, «Мой день» писал 50 вместо 86. Теперь число полное, а под
// строками стоит «Показать ещё».
import { act, createElement } from "react";
import type { ComponentType } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { StartView } from "./nav";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

type Query = Record<string, string | number | undefined>;
const net = vi.hoisted(() => ({
  total: 0,
  phone: false,
  asked: [] as { path: string; query: Record<string, string | number | undefined> }[],
}));
const AT = "2026-12-01T08:05:00Z";
const card = (id: number) => ({
  ...{ id, deal_id: id, client_id: id, client_name: `Проба ${id}`, name: `Проба ${id}` },
  ...{ owner: "", title: "", city: "", stage_at: AT, created_at: AT, due_at: null, late: false },
  ...{ total: null, lines: [], segment: "all", channel: "Проба", reasons: [] },
});
// Клиент — имя у сделки и задачи, карточка — у претензии и образца.
const named = (id: number) => ({ ...card(id), client: `Проба ${id}`, stage: "new" });
const whole = (id: number, status: string) => ({
  ...{ ...card(id), client: { id, name: `Проба ${id}` }, status },
});
const some = <Row>(query: Query, row: (id: number) => Row) =>
  Array.from({ length: Math.min(net.total, Number(query.limit ?? 50)) }, (_, id) => row(id));
const none = { free: 0, terms: 0, overdue: 0, today: 0, leads: 0, idle: 0, due: 0, risk: 0 };

const routes: Record<string, (query: Query) => unknown> = {
  "/deals/board": (query) => ({
    stages: [{ code: "new", total: net.total, deals: some(query, named) }],
    ...{ funnels: { new_client: net.total }, won: 0, lost: 0 },
  }),
  "/deals/my-day": (query) => ({
    ...{ open: 1, later: 0, free: [], overdue: [], today: [], idle: [], due: [], risk: [] },
    leads: some(query, named),
    totals: { ...none, leads: net.total },
  }),
  "/today": () => ({ sales: true }),
  "/orders/setup": () => ({ can_create: false, views: ["board"], price_types: [] }),
  "/orders/counts": () => ({ attention: 0, mine: 0, all: net.total }),
  "/orders/list": (query) => ({
    counts: {},
    total: query.stage === "payment" ? net.total : 0,
    items:
      query.stage === "payment" ? some(query, (id) => ({ ...named(id), stage: "payment" })) : [],
  }),
  "/stock/orders": (query) => ({
    items: some(query, (id) => ({ ...named(id), stage: "closed" })),
    counts: { pick: 0, packed: 0, ship: 0, done: net.total },
  }),
  "/stock/samples": (query) => ({
    items: some(query, (id) => whole(id, "requested")),
    ...{ counts: { requested: net.total, issued: 0 }, total: net.total },
  }),
  "/samples": (query) => ({
    items: some(query, (id) => whole(id, "requested")),
    ...{ counts: { requested: net.total }, total: net.total },
  }),
  "/claims": (query) => ({
    waits: {},
    items: some(query, (id) => whole(id, "closed")),
    ...{ counts: { closed: net.total }, total: net.total },
  }),
  "/campaigns/setup": () => ({ can_work: true, channels: [{ id: 1 }] }),
  "/campaigns": (query) => ({
    items: some(query, (id) => ({ ...card(id), status: "draft" })),
    counts: { draft: net.total },
  }),
  "/reports/setup": () => ({
    ...{ panels: ["products"], docs_panels: [], undated_panels: [], today: "2026-12-23" },
    export: true,
  }),
  "/reports/products": () => ({
    ...{ panel: "products", start: "2026-12-01", end: "2026-12-23", docs: "", tiles: [], bars: [] },
    tables: [
      {
        key: "still",
        columns: [{ key: "product", kind: "text" }],
        rows: Array.from({ length: Math.min(net.total, 300) }, (_, id) => ({ product: `${id}` })),
        total: net.total,
      },
    ],
  }),
};
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string, query: Query = {}) => {
    const short = path.replace("/api/v1", "");
    net.asked.push({ path: short, query });
    return short in routes ? Promise.resolve(routes[short](query)) : new Promise(() => undefined);
  },
}));

let root: Root;
beforeEach(() => {
  net.asked = [];
  net.total = 86;
  net.phone = false;
  Element.prototype.scrollIntoView = () => undefined;
  window.matchMedia = ((rule: string) => ({
    matches: net.phone && rule.includes("860px"),
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  })) as never;
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});

const me = {
  role: "platform_owner",
  menu: ["orders", "clients", "claims", "samples", "campaigns", "stock", "reports"],
  actions: ["samples.issue", "deals.all"],
};
async function open(load: () => Promise<{ default: unknown }>, view: string | null, extra = {}) {
  const { default: Section } = await load();
  const screen = createElement(Section as ComponentType<Record<string, unknown>>, { me, ...extra });
  await act(async () => root.render(createElement(StartView, { value: view }, screen)));
}
const more = () => document.querySelector<HTMLButtonElement>("button.more");
const limits = (path: string) =>
  net.asked.filter((one) => one.path === path).map((one) => one.query.limit);

// Раздел, представление, маршрут, строка списка.
const LISTS: [string, () => Promise<{ default: unknown }>, string | null, string, string][] = [
  ["Воронка", () => import("./sections/Funnel"), null, "/deals/board", ".deal-card"],
  ["Мой день", () => import("./sections/MyDay"), "all", "/deals/my-day", ".deal-card"],
  ["Заказы по этапам", () => import("./sections/Orders"), "board", "/orders/list", ".deal-card"],
  ["Склад", () => import("./sections/Stock"), "done", "/stock/orders", ".deal-card"],
  [
    "Склад, образцы",
    () => import("./sections/Stock"),
    "samples_requested",
    "/stock/samples",
    ".deal-card",
  ],
  ["Образцы", () => import("./sections/Samples"), "requested", "/samples", ".deal-card"],
  ["Претензии", () => import("./sections/Claims"), "closed", "/claims", ".deal-card"],
  ["Кампании", () => import("./sections/Campaigns"), "draft", "/campaigns", ".deal-card"],
];

test.each(LISTS)("%s: 50 строк, «Показать ещё», затем все", async (_, load, view, path, row) => {
  await open(load, view, { round: 0 });
  const rows = () => document.querySelectorAll(row).length;
  expect([rows(), more()!.textContent, more()!.disabled]).toEqual([50, t.more, false]);
  await act(async () => more()!.click());
  expect([rows(), more()]).toEqual([86, null]);
  expect(new Set(limits(path))).toEqual(new Set([50, 100]));
});

test.each(LISTS)("%s: всё вошло — кнопки нет", async (_, load, view) => {
  net.total = 50;
  await open(load, view, { round: 0 });
  expect(more()).toBeNull();
});

test("«Мой день» пишет полное число, а не число пришедших строк", async () => {
  await open(() => import("./sections/MyDay"), "all");
  const head = [...document.querySelectorAll("h2")].find((one) =>
    one.textContent!.startsWith(t.day.leads),
  )!;
  expect(head.textContent).toBe(`${t.day.leads}86`);
});

test("таблица отчёта говорит, сколько строк скрыто, и где они все", async () => {
  net.total = 400;
  await open(() => import("./sections/Reports"), "products");
  expect(document.querySelector(".report-part")!.textContent).toContain(
    t.reports.cut(300, 400, true),
  );
  expect([document.querySelectorAll("tbody tr").length, more()]).toEqual([300, null]);
});

test("на телефоне таблица отчёта — 50 карточек и «Показать ещё»", async () => {
  net.phone = true;
  net.total = 104;
  await open(() => import("./sections/Reports"), "products");
  const rows = () => document.querySelectorAll("tbody tr").length;
  expect(document.querySelector(".report-part")!.textContent).not.toContain("Показано строк");
  expect([rows(), more()!.disabled]).toEqual([50, false]);
  await act(async () => more()!.click());
  expect(rows()).toBe(100);
  await act(async () => more()!.click());
  expect([rows(), more()]).toEqual([104, null]);
});
