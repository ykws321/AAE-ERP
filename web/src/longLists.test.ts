// @vitest-environment jsdom
// Длинные списки (T62, круг 51). Раздел показывал первые строки и молчал об остальных: столбец
// «Новый лид 86» держал 50 карточек, «Мой день» писал 50 вместо 86. Теперь число полное, а под
// строками стоит «Показать ещё».
import { act, createElement } from "react";
import type { ComponentType } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { PULSE_MS } from "./hooks";
import { StartView } from "./nav";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

type Query = Record<string, string | number | undefined>;
const net = vi.hoisted(() => ({
  total: 0,
  phone: false,
  down: false,
  broken: "",
  slow: false,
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
const next = (from: number) =>
  Array.from({ length: Math.max(0, Math.min(50, net.total - from)) }, (_, at) => from + at);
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
  // Списки по страницам: следующие 50 строк после прежних.
  "/products/groups": ({ offset }) => ({
    ...{ total: net.total, copies: net.total },
    items: next(Number(offset ?? 0)).map((id) => ({ ...card(id), unit: "кг", items: [] })),
  }),
  "/audit": ({ before }) =>
    next(before ? net.total - Number(before) + 1 : 0).map((at) => ({
      ...{ id: net.total - at, created_at: AT, actor_name: "Дана", actor_email: "", ip: "" },
      ...{ action: "auth.login", object_type: "", object_id: "", data: {}, names: {} },
    })),
  "/audit/people": () => [],
  "/orders/attention": () => [],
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
    if (net.slow) return new Promise(() => undefined);
    if (net.down || net.broken === short) return Promise.reject(new Error("нет связи"));
    return short in routes ? Promise.resolve(routes[short](query)) : new Promise(() => undefined);
  },
}));

let root: Root;
beforeEach(() => {
  net.asked = [];
  net.total = 86;
  net.phone = false;
  net.down = false;
  net.broken = "";
  net.slow = false;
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

// Связь пропала на «Показать ещё» (T62, круг 123). Вверху экрана стояла ошибка, а кнопка под
// последней строкой писала «Загрузка…» без конца или возвращалась к прежней подписи.
const press = () => act(async () => more()!.click());
test.each(LISTS)("%s: строки не пришли — кнопка говорит это и повторяет", async (...list) => {
  const [, load, view, path, row] = list;
  await open(load, view, { round: 0 });
  net.down = true;
  await press();
  expect([more()!.textContent, more()!.disabled]).toEqual([t.moreFailed, false]);
  await press(); // связи всё ещё нет
  expect([more()!.textContent, more()!.disabled]).toEqual([t.moreFailed, false]);
  net.down = false;
  await press();
  expect([document.querySelectorAll(row).length, more()]).toEqual([86, null]);
  expect(document.querySelector(".error")).toBeNull();
  // Повтор просит те же строки, а не ещё 50 сверху.
  expect(new Set(limits(path))).toEqual(new Set([50, 100]));
});

test.each(LISTS)("%s: повтор идёт — кнопка говорит «Загрузка…»", async (_, load, view) => {
  await open(load, view, { round: 0 });
  net.down = true;
  await press();
  net.slow = true;
  await press();
  expect([more()!.textContent, more()!.disabled]).toEqual([t.loading, true]);
});
test.each([
  ["Лишние коды", () => import("./sections/CatalogQueue"), "codes", ".groups > li"],
  ["Журнал", () => import("./sections/Audit"), "all", ".audit-row"],
] as const)("%s: страница не пришла — кнопка повторяет её", async (_, load, view, row) => {
  await open(load, view);
  const rows = () => document.querySelectorAll(row).length;
  expect([rows(), more()!.textContent]).toEqual([50, t.more]);
  net.down = true;
  await press();
  expect([rows(), more()!.textContent, more()!.disabled]).toEqual([50, t.moreFailed, false]);
  net.down = false;
  await press();
  expect([rows(), more()]).toEqual([86, null]);
  expect(document.querySelector(".error")).toBeNull();
});

test("кнопка конца списка одна на все разделы", () => {
  const files = import.meta.glob<string>("./**/*.tsx", {
    ...{ query: "?raw", import: "default", eager: true },
  });
  const own = Object.keys(files).filter((name) => files[name].includes('"ghost more"'));
  expect(Object.keys(files).length).toBeGreaterThan(60);
  expect(own).toEqual(["./ui.tsx"]);
});

// «Склад» читает заказы и образцы 2 запросами. Удачный ответ о заказах гасил отказ образцов:
// экран писал «Загрузка…» без конца и без «Повторить».
test("склад: сбой чтения образцов виден, хотя заказы прочитаны", async () => {
  net.broken = "/stock/samples";
  await open(() => import("./sections/Stock"), "samples_requested");
  const errors = () => document.querySelectorAll(".error").length;
  expect([errors(), document.querySelectorAll(".loading").length]).toEqual([1, 0]);
  net.broken = "";
  await act(async () => document.querySelector<HTMLButtonElement>(".error button")!.click());
  expect([errors(), document.querySelectorAll(".deal-card").length]).toEqual([0, 50]);
});

// «Кампании»: настройку читали 1 раз за открытие раздела. Не прочиталась — кнопка «Новая кампания»
// пропадала без слова, а «Цепочки» и «Автосообщения» открывались пустыми.
const campaigns = () => import("./sections/Campaigns");
const button = (text: string) =>
  [...document.querySelectorAll("button")].find((one) => one.textContent === text);
test.each(["draft", "chains", "auto"])("кампании, %s: настройка не прочитана", async (view) => {
  net.broken = "/campaigns/setup";
  await open(campaigns, view);
  const errors = () => document.querySelectorAll(".error").length;
  expect([errors(), button(t.campaigns.newButton)]).toEqual([1, undefined]);
  net.broken = "";
  await act(async () => document.querySelector<HTMLButtonElement>(".error button")!.click());
  expect(errors()).toBe(0);
  const work = view === "draft" ? button(t.campaigns.newButton) : null;
  expect(work ?? document.querySelector(".loading")).toBeTruthy();
});

test.each(["chains", "auto"])("кампании, %s: повтор идёт — «Загрузка…», не пусто", async (view) => {
  net.broken = "/campaigns/setup";
  await open(campaigns, view);
  net.slow = true;
  await act(async () => document.querySelector<HTMLButtonElement>(".error button")!.click());
  expect(document.querySelectorAll(".error").length).toBe(0);
  expect(document.querySelectorAll(".loading").length).toBe(1);
});

test("кампании: нет связи — 1 строка об ошибке, а не 2; настройка читается сама", async () => {
  net.down = true;
  await open(campaigns, "draft");
  expect(document.querySelectorAll(".error").length).toBe(1);
  net.down = false;
  vi.useFakeTimers();
  await act(async () => root.unmount());
  root = createRoot(document.body.appendChild(document.createElement("div")));
  net.broken = "/campaigns/setup";
  await open(campaigns, "draft");
  net.broken = "";
  await act(async () => void (await vi.advanceTimersByTimeAsync(PULSE_MS + 1000)));
  vi.useRealTimers();
  expect(document.querySelectorAll(".error").length).toBe(0);
  expect(button(t.campaigns.newButton)).toBeTruthy();
});
