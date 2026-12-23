// @vitest-environment jsdom
// Вкладку оставили открытой на ночь (T62, круг 67). Утром «Проверка оплат» стояла на вчерашнем
// числе и не показывала новых отгрузок, отчёт и журнал — на вчерашних числах.
import { act, createElement } from "react";
import type { ComponentType } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { SLOW_PULSE_MS } from "./hooks";
import { StartView, ViewsSlot } from "./nav";
import type { SectionViews } from "./nav";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

type Query = Record<string, unknown>;
const net = vi.hoisted(() => ({ asked: [] as { path: string; query: Query }[] }));
const day = () => new Date(Date.now() + 5 * 3_600_000).toISOString().slice(0, 10);
const answer = (path: string, query: Query): unknown => {
  if (path === "/reports/setup")
    return { panels: ["chat", "work"], docs_panels: [], undated_panels: [], today: day() };
  if (path.startsWith("/reports/"))
    return {
      ...{ panel: path.slice(9), start: query.day_from, end: query.day_to, docs: "" },
      ...{ tiles: [], bars: [], tables: [] },
    };
  if (path === "/payments/checks")
    return { scope: query.scope, rows: [], counts: { new: 0, due: 0, paid: 0, waiting: 0 } };
  if (path === "/library") return { items: [], total: 0 };
  if (path.startsWith("/audit") || path === "/prices/lists") return [];
  if (path === "/prices/setup")
    return {
      ...{ price_types: [{ id: 1, name: "Оптовая" }], industries: [], groups: [], rubrics: [] },
      ...{ can_edit: true, can_send: true, can_history: false },
    };
  return null;
};
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string, query: Query = {}) => {
    const short = path.replace("/api/v1", "");
    net.asked.push({ path: short, query });
    const data = answer(short, query);
    return data ? Promise.resolve(data) : new Promise(() => undefined);
  },
  postJson: async (path: string) => {
    net.asked.push({ path: path.replace("/api/v1", ""), query: {} });
    return { items: [], total: 0, hidden: 0, price_types: [], industries: [] };
  },
}));

let hidden = false;
let root: Root;
beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime("2026-12-23T22:30:00+05:00");
  net.asked = [];
  hidden = false;
  vi.spyOn(document, "hidden", "get").mockImplementation(() => hidden);
  Element.prototype.scrollIntoView = () => undefined;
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
  vi.useRealTimers();
  vi.restoreAllMocks();
});

const me = { role: "director", menu: ["payments", "reports", "audit", "documents"], actions: [] };
let views: SectionViews | null = null;
type Load = () => Promise<{ default: unknown }>;
async function open(load: Load, view: string) {
  const { default: Section } = await load();
  const screen = createElement(Section as ComponentType<Query>, { me });
  const start = createElement(StartView, { value: view }, screen);
  const keep = (next: SectionViews | null) => void (views = next);
  await act(async () => root.render(createElement(ViewsSlot, { value: keep }, start)));
  await act(async () => vi.advanceTimersByTimeAsync(400));
}
// ПК спал: таймеры стояли, утром вкладку открыли снова.
async function morning() {
  hidden = true;
  vi.setSystemTime("2026-12-24T09:10:00+05:00");
  hidden = false;
  await act(async () => void document.dispatchEvent(new Event("visibilitychange")));
  await act(async () => vi.advanceTimersByTimeAsync(0));
}
const asks = (path: string) => net.asked.filter((one) => one.path === path);
const last = (path: string) => asks(path).at(-1)?.query;
const dates = () => [...document.querySelectorAll<HTMLInputElement>('input[type="date"]')];
const type = (field: HTMLInputElement | HTMLSelectElement, value: string) =>
  act(async () => {
    const kind = field instanceof HTMLSelectElement ? HTMLSelectElement : HTMLInputElement;
    Object.getOwnPropertyDescriptor(kind.prototype, "value")!.set!.call(field, value);
    field.dispatchEvent(new Event("input", { bubbles: true }));
    field.dispatchEvent(new Event("change", { bubbles: true }));
  });

const PAY: Load = () => import("./sections/Payments");
test("«Проверка оплат» утром стоит на новом дне, даже если курсор остался в дате", async () => {
  await open(PAY, "day");
  expect(last("/payments/checks")).toMatchObject({ day: "2026-12-23" });
  dates()[0].focus();
  await morning();
  expect(last("/payments/checks")).toMatchObject({ day: "2026-12-24" });
  expect([dates()[0].value, dates()[0].max]).toEqual(["2026-12-24", "2026-12-25"]);
});

test("день, который выбрал человек, утром стоит на месте; «сегодня» снова идёт за часами", async () => {
  await open(PAY, "day");
  await type(dates()[0], "2026-12-20");
  await morning();
  expect(last("/payments/checks")).toMatchObject({ day: "2026-12-20" });
  await type(dates()[0], "2026-12-24");
  vi.setSystemTime("2026-12-25T09:10:00+05:00");
  await act(async () => void document.dispatchEvent(new Event("visibilitychange")));
  expect(last("/payments/checks")).toMatchObject({ day: "2026-12-25" });
});

const REPORTS: Load = () => import("./sections/Reports");
test("отчёт утром считает до сегодня и остаётся на своей панели и периоде", async () => {
  await open(REPORTS, "work");
  expect(last("/reports/work")).toMatchObject({ day_from: "2026-12-01", day_to: "2026-12-23" });
  await morning();
  expect(last("/reports/work")).toMatchObject({ day_from: "2026-12-01", day_to: "2026-12-24" });
  const period = document.querySelector("select")!;
  await type(period, "days30");
  expect(last("/reports/work")).toMatchObject({ day_from: "2026-11-25", day_to: "2026-12-24" });
  vi.setSystemTime("2026-12-25T09:10:00+05:00");
  await act(async () => void document.dispatchEvent(new Event("visibilitychange")));
  await act(async () => vi.advanceTimersByTimeAsync(0));
  expect(last("/reports/work")).toMatchObject({ day_from: "2026-11-26", day_to: "2026-12-25" });
  expect(asks("/reports/chat")).toHaveLength(0);
});

test("панель отчёта, которую открыл человек, утром та же", async () => {
  await open(REPORTS, "");
  expect(asks("/reports/chat").length).toBeGreaterThan(0);
  await act(async () => views!.pick("work"));
  await morning();
  const seen = asks("/reports/chat").length;
  expect(last("/reports/work")).toMatchObject({ day_to: "2026-12-24" });
  await act(async () => vi.advanceTimersByTimeAsync(SLOW_PULSE_MS));
  expect(asks("/reports/chat")).toHaveLength(seen);
});

test("свой период отчёта новый день не трогает; числа отчёта обновляются раз в 10 минут", async () => {
  await open(REPORTS, "work");
  await type(document.querySelector("select")!, "custom");
  await type(dates()[0], "2026-10-01");
  await morning();
  expect(last("/reports/work")).toMatchObject({ day_from: "2026-10-01", day_to: "2026-12-23" });
  const seen = asks("/reports/work").length;
  await act(async () => vi.advanceTimersByTimeAsync(SLOW_PULSE_MS / 2));
  expect(asks("/reports/work").length).toBe(seen);
  await act(async () => vi.advanceTimersByTimeAsync(SLOW_PULSE_MS / 2));
  expect(asks("/reports/work").length).toBe(seen + 1);
});

test.each<[string, Load, string, string]>([
  ["Журнал действий", () => import("./sections/Audit"), "all", "/audit"],
  ["Документы", () => import("./sections/Documents"), "active", "/library"],
  ["Агент", () => import("./sections/Agent"), "launches", "/agent/state"],
])("%s: утром список читается заново, а тем же вечером — нет", async (_, load, view, path) => {
  await open(load, view);
  const seen = asks(path).length;
  expect(seen).toBeGreaterThan(0);
  await act(async () => vi.advanceTimersByTimeAsync(300_000));
  expect(asks(path)).toHaveLength(seen);
  await morning();
  expect(asks(path)).toHaveLength(seen + 1);
});

test("«Собрать прайс» перечитывает цены раз в 10 минут: клиенту уйдут они же", async () => {
  await open(() => import("./sections/Prices"), "build");
  const seen = asks("/prices/preview").length;
  expect(seen).toBeGreaterThan(0);
  await act(async () => vi.advanceTimersByTimeAsync(SLOW_PULSE_MS));
  expect(asks("/prices/preview")).toHaveLength(seen + 1);
});
