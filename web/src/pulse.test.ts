// @vitest-environment jsdom
// Экран очереди узнаёт о новом сам, а длинный список не теряет место (D-211, T62, круг 53).
// Кладовщик держал «К сборке» открытой весь день и не видел нового заказа. После закрытия
// карточки «Все заказы» возвращались к первым 50 строкам: из 150 раскрытых 100 пропадали.
import { act, createElement, useEffect } from "react";
import type { ComponentType } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ApiError } from "./api";
import { PULSE_MS, SLOW_PULSE_MS, useList, usePulse } from "./hooks";
import { CardTurn, StartView } from "./nav";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

type Query = Record<string, unknown>;
const net = vi.hoisted(() => ({ asked: [] as string[], total: 1, broken: false }));
const AT = "2026-12-01T08:05:00Z";
const row = (id: number) => ({
  ...{ id, deal_id: id, client_id: id, client_name: `Проба ${id}`, name: `Проба ${id}` },
  ...{ owner: "", title: "", city: "", stage_at: AT, created_at: AT, due_at: null, late: false },
  ...{ total: null, lines: [], segment: "all", channel: "Проба", reasons: [], contacts: [] },
  ...{ stage: "closed", status: "requested" },
});
const bare = { prices: [], other_codes: [], substitutes: [], pack_size: null };
const rows = () => Array.from({ length: net.total }, (_, id) => row(id));
const named = () => rows().map((one) => ({ ...one, client: one.name }));
const whole = () => rows().map((one) => ({ ...one, client: { id: one.id, name: one.name } }));

const routes: Record<string, (query: Query) => unknown> = {
  "/deals/board": () => ({
    stages: [{ code: "new", total: net.total, deals: named() }],
    ...{ funnels: { new_client: net.total }, won: 0, lost: 0 },
  }),
  "/deals/my-day": () => ({
    ...{
      open: 1,
      later: 0,
      free: [],
      overdue: [],
      today: [],
      idle: [],
      due: [],
      risk: [],
      leads: named(),
    },
    totals: { free: 0, terms: 0, overdue: 0, today: 0, idle: 0, due: 0, risk: 0, leads: net.total },
  }),
  "/today": () => ({ sales: true }),
  "/orders/setup": () => ({ can_work: false, views: ["board"], price_types: [] }),
  "/orders/counts": () => ({ attention: net.total, mine: 0, all: net.total }),
  "/orders/attention": rows,
  "/orders/list": () => ({ counts: {}, total: net.total, items: rows() }),
  "/stock/orders": () => ({ items: rows(), counts: { pick: net.total } }),
  "/stock/samples": () => ({ items: whole(), counts: { requested: 1 }, total: net.total }),
  "/samples": () => ({ items: whole(), counts: { requested: 1 }, total: net.total }),
  "/claims": () => ({
    waits: {},
    items: whole().map((one) => ({ ...one, status: "check" })),
    ...{ counts: { check: net.total }, total: net.total },
  }),
  "/campaigns/setup": () => ({ can_work: true, channels: [{ id: 1 }] }),
  "/campaigns": () => ({
    items: rows().map((one) => ({ ...one, status: "draft" })),
    counts: { draft: net.total },
  }),
  "/clients": () => ({ items: rows(), total: net.total, cities: [], statuses: [] }),
  "/prices/history": () => ({
    items: rows().map((one) => ({ ...one, state: "queued", format: "pdf", rows: 1, sent_at: AT })),
    total: net.total,
  }),
  "/library/wanted": () => rows().map((one) => ({ product: one, code: "1", asks: [] })),
  "/products": () => ({
    items: rows().map((one) => ({ ...one, code: "1", unit: "кг", ...bare })),
    ...{ total: net.total, price_types: [], synced_at: null, stock_at: null },
  }),
};
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string, query: Query = {}) => {
    const short = path.replace("/api/v1", "");
    net.asked.push(short);
    if (net.broken) return Promise.reject(new ApiError(502, "server_error"));
    return short in routes ? Promise.resolve(routes[short](query)) : new Promise(() => undefined);
  },
}));

const state = { hidden: false, onLine: true };
let root: Root;
beforeEach(() => {
  vi.useFakeTimers();
  Object.assign(net, { asked: [], total: 1, broken: false });
  Object.assign(state, { hidden: false, onLine: true });
  vi.spyOn(document, "hidden", "get").mockImplementation(() => state.hidden);
  vi.spyOn(navigator, "onLine", "get").mockImplementation(() => state.onLine);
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

const later = (ms: number) => act(async () => vi.advanceTimersByTimeAsync(ms));
const me = {
  role: "platform_owner",
  menu: ["orders", "clients", "claims", "samples", "campaigns", "stock"],
  actions: ["samples.issue", "deals.all", "deals.work"],
};
type Load = () => Promise<{ default: unknown }>;
async function open(load: Load, view: string, extra = {}) {
  const { default: Section } = await load();
  const screen = createElement(Section as ComponentType<Query>, { me, ...extra });
  await act(async () => root.render(createElement(StartView, { value: view }, screen)));
  await later(400);
}

// Раздел, представление, маршрут, строка списка.
const SCREENS: [string, Load, string, string, string][] = [
  ["Мой день", () => import("./sections/MyDay"), "all", "/deals/my-day", ".deal-card"],
  [
    "Мой день, заказы",
    () => import("./sections/MyDay"),
    "orders",
    "/orders/attention",
    ".deal-card",
  ],
  [
    "Заказы, ждут вас",
    () => import("./sections/Orders"),
    "attention",
    "/orders/attention",
    ".deal-card",
  ],
  ["Заказы, числа", () => import("./sections/Orders"), "attention", "/orders/counts", ".deal-card"],
  ["Все заказы", () => import("./sections/Orders"), "list", "/orders/list", ".row"],
  ["Заказы по этапам", () => import("./sections/Orders"), "board", "/orders/list", ".deal-card"],
  ["Склад", () => import("./sections/Stock"), "pick", "/stock/orders", ".deal-card"],
  [
    "Склад, образцы",
    () => import("./sections/Stock"),
    "samples_requested",
    "/stock/samples",
    ".deal-card",
  ],
  ["Образцы", () => import("./sections/Samples"), "requested", "/samples", ".deal-card"],
  ["Претензии", () => import("./sections/Claims"), "check", "/claims", ".deal-card"],
  ["Кампании", () => import("./sections/Campaigns"), "draft", "/campaigns", ".deal-card"],
  ["Клиенты", () => import("./sections/Clients"), "list", "/clients", ".row"],
  ["Товары", () => import("./sections/Products"), "list", "/products", ".row"],
  ["Воронка", () => import("./sections/Funnel"), "board", "/deals/board", ".deal-card"],
  // Прайс «в очереди» и просьба о документе ждали повторного входа (T62, круг 102).
  ["Отправки", () => import("./sections/PriceHistory"), "", "/prices/history", ".price-sent"],
  [
    "Документы, ждут клиенты",
    () => import("./sections/QualityAsks"),
    "",
    "/library/wanted",
    ".quality-asks li",
  ],
];

test.each(SCREENS)("%s: новое встаёт само через минуту", async (_, load, view, path, item) => {
  await open(load, view);
  const shown = () => document.querySelectorAll(item).length;
  const asked = () => net.asked.filter((one) => one === path).length;
  const [first, seen] = [asked(), shown()];
  expect(seen).toBeGreaterThan(0);
  net.total = 2;
  await later(PULSE_MS / 2);
  expect(asked()).toBe(first);
  await later(PULSE_MS / 2);
  expect(asked()).toBeGreaterThan(first);
  expect(shown()).toBeGreaterThan(seen);
  // Сервер не ответил: прежние строки стоят, рядом — ошибка чтения, а не пустой экран.
  net.broken = true;
  await later(PULSE_MS);
  expect(shown()).toBeGreaterThan(seen);
  expect(document.querySelector("p.error")).not.toBeNull();
  net.broken = false;
  await later(PULSE_MS);
  expect(document.querySelector("p.error")).toBeNull();
});

function Beat(props: { on: () => void; every?: number }) {
  usePulse(props.on, props.every);
  return createElement("div", null, createElement("textarea"), createElement("input", SEARCH));
}
const SEARCH = { type: "search" };

test("запись поверх раздела закрыли: очередь свежая сразу, отчёт ждёт своего срока", async () => {
  const [queue, report] = [vi.fn(), vi.fn()];
  const show = (value: number) =>
    act(async () =>
      root.render(
        createElement(
          ...([CardTurn.Provider, { value }] as const),
          createElement(Beat, { on: queue }),
          createElement(Beat, { on: report, every: SLOW_PULSE_MS }),
        ),
      ),
    );
  await show(0);
  await show(1);
  expect([queue.mock.calls.length, report.mock.calls.length]).toEqual([1, 0]);
  state.onLine = false;
  await show(2);
  expect(queue).toHaveBeenCalledTimes(1);
});

test("под рукой экран не меняется: окно, набор текста, скрытая вкладка, нет сети", async () => {
  const on = vi.fn();
  await act(async () => root.render(createElement(Beat, { on })));
  await later(PULSE_MS);
  expect(on).toHaveBeenCalledTimes(1);

  const dialog = document.body.appendChild(document.createElement("dialog"));
  dialog.setAttribute("open", "");
  await later(PULSE_MS);
  expect(on).toHaveBeenCalledTimes(1);
  dialog.remove();

  document.querySelector("textarea")!.focus();
  await later(PULSE_MS);
  expect(on).toHaveBeenCalledTimes(1);
  document.querySelector("input")!.focus();
  await later(PULSE_MS);
  expect(on).toHaveBeenCalledTimes(2);

  state.hidden = true;
  await later(PULSE_MS * 3);
  expect(on).toHaveBeenCalledTimes(2);
  // Вкладку открыли снова: экран свежий сразу, а не через минуту. Второй раз подряд — нет.
  state.hidden = false;
  await act(async () => void document.dispatchEvent(new Event("visibilitychange")));
  expect(on).toHaveBeenCalledTimes(3);
  await act(async () => void document.dispatchEvent(new Event("visibilitychange")));
  expect(on).toHaveBeenCalledTimes(3);

  state.onLine = false;
  await later(PULSE_MS);
  expect(on).toHaveBeenCalledTimes(3);
  state.onLine = true;
  await act(async () => void window.dispatchEvent(new Event("online")));
  expect(on).toHaveBeenCalledTimes(4);

  await act(async () => root.render(null));
  await later(PULSE_MS * 2);
  await act(async () => void window.dispatchEvent(new Event("online")));
  expect(on).toHaveBeenCalledTimes(4);
});

// --- Список со страницами ---

type Page = { total: number; items: number[] };
const book = { total: 130, from: 0, asks: [] as number[], fail: -1, gap: -1 };
let hold: (() => void)[] | null = null;
async function read(offset: number): Promise<Page> {
  book.asks.push(offset);
  if (hold) await new Promise<void>((done) => hold!.push(done));
  if (book.fail === offset) throw new ApiError(502, "server_error");
  if (book.gap === offset && book.asks.length < 9) return { total: book.total, items: [] };
  const count = Math.max(0, Math.min(50, book.total - offset));
  return {
    total: book.total,
    items: Array.from({ length: count }, (_, id) => book.from + offset + id),
  };
}
type View = ReturnType<typeof useList<number, Page>>;
let view: View;
function Book(props: { name: string; turn: number }) {
  const list = useList<number, Page>(read, props.name, props.turn);
  useEffect(() => {
    view = list;
  });
  return null;
}
const paint = (name: string, turn = 0) =>
  act(async () => root.render(createElement(Book, { name, turn })));
const release = () => act(async () => hold!.splice(0).forEach((done) => done()));
beforeEach(() => {
  Object.assign(book, { total: 130, from: 0, asks: [], fail: -1, gap: -1 });
  hold = null;
});

test("перечитанный список не сворачивается: те же 130 строк, прежние видны, пока идёт ответ", async () => {
  await paint("а");
  expect(view.items).toHaveLength(50);
  await act(async () => view.more());
  await act(async () => view.more());
  expect(view.items).toHaveLength(130);
  book.asks = [];
  book.from = 1000;
  hold = [];
  await act(async () => view.reload());
  expect([view.items.length, view.items[0], view.busy]).toEqual([130, 0, false]);
  await release();
  await release();
  await release();
  expect(book.asks).toEqual([0, 50, 100]);
  expect([view.items.length, view.items[0], view.items[129]]).toEqual([130, 1000, 1129]);
  // turn делает то же, что reload.
  hold = null;
  book.from = 5000;
  await paint("а", 1);
  expect([view.items.length, view.items[129]]).toEqual([130, 5129]);
});

test("другой поиск начинает список заново", async () => {
  await paint("а");
  await act(async () => view.more());
  expect(view.items).toHaveLength(100);
  book.asks = [];
  hold = [];
  await paint("б");
  expect([view.data, view.items.length, view.busy]).toEqual([null, 0, true]);
  await release();
  expect(book.asks).toEqual([0]);
  expect(view.items).toHaveLength(50);
});

test("ошибка чтения не убирает строки, список стал короче — лишнего не ждёт", async () => {
  await paint("а");
  await act(async () => view.more());
  book.fail = 0;
  await act(async () => view.reload());
  expect([view.items.length, view.error]).toEqual([100, t.errors.server_error]);
  book.fail = 100;
  await act(async () => view.more());
  expect([view.items.length, view.error]).toEqual([100, t.errors.server_error]);
  expect(view.busy).toBe(false);
  book.fail = -1;
  book.total = 60;
  book.asks = [];
  await act(async () => view.reload());
  expect(book.asks).toEqual([0, 50]);
  expect([view.items.length, view.error]).toEqual([60, ""]);
});

test("пустая страница раньше конца не крутит чтение без конца", async () => {
  await paint("а");
  await act(async () => view.more());
  // Строки закрыли в другой вкладке между 2 страницами: число прежнее, а страницы уже нет.
  book.gap = 50;
  book.asks = [];
  await act(async () => view.reload());
  expect(book.asks).toEqual([0, 50]);
  expect(view.items).toHaveLength(50);
});

test.each([
  ["закрыли 3 строки", 127, 3],
  ["добавили 2 строки", 132, -2],
])(
  "«Показать ещё», а в списке %s: он читается заново, без пропусков и повторов",
  async (_, total, from) => {
    await paint("а");
    book.asks = [];
    Object.assign(book, { total, from });
    await act(async () => view.more());
    expect(book.asks).toEqual([50, 0, 50]);
    expect(view.items).toEqual(Array.from({ length: 100 }, (_row, at) => from + at));
    // Список прежний: дальше идёт только следующая страница.
    book.asks = [];
    await act(async () => view.more());
    expect(book.asks).toEqual([100]);
    expect(view.items).toHaveLength(total);
  },
);

test("«Показать ещё» во время перечитывания берёт страницу после свежих строк", async () => {
  await paint("а");
  book.from = 1000;
  book.asks = [];
  hold = [];
  await act(async () => view.reload());
  await act(async () => view.more());
  expect(view.busy).toBe(true);
  await release();
  await release();
  expect(book.asks).toEqual([0, 50]);
  expect([view.items.length, view.items[0], view.items[99]]).toEqual([100, 1000, 1099]);
  expect(view.busy).toBe(false);
});
