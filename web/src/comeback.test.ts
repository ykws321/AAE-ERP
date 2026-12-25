// @vitest-environment jsdom
// Клиент отказался — и вернулся (D-313, T62, круг 94): отказ снимают, причины и клиенты видны,
// товар, которого не было, ждут в листе ожидания.
import { act, createElement } from "react";
import type { ReactElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ApiError } from "./api";
import type { Me } from "./api";
import { formatMetric } from "./reports";
import DealWindow from "./sections/DealWindow";
import Funnel, { DealCard } from "./sections/Funnel";
import { ClientWaits } from "./sections/Waits";
import { t } from "./strings";
import type { Deal } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const d = t.deals;
const AT = "2026-12-20T07:00:00Z";
const net = vi.hoisted(() => ({
  reads: {} as Record<string, unknown>,
  posts: [] as [string, unknown][],
  gets: [] as [string, unknown][],
  answer: (path: string): unknown => path,
}));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string, query?: unknown) => {
    net.gets.push([path.replace("/api/v1", ""), query]);
    const key = Object.keys(net.reads).find((end) => path.endsWith(end));
    const found = key ? net.reads[key] : { items: [], total: 0 };
    return found instanceof Error ? Promise.reject(found) : Promise.resolve(found);
  },
  postJson: async (path: string, body: unknown) => {
    net.posts.push([path.replace("/api/v1", ""), body]);
    return net.answer(path);
  },
}));

const me = (actions: string[] = ["orders.work"]) =>
  ({ id: 1, menu: ["orders", "clients"], actions, role: "manager" }) as unknown as Me;
const deal = (values: object = {}) => ({
  ...{ id: 5, client: "Проба", client_id: 3, funnel: "new_client", stage: "offer", owner: "Дана" },
  ...{ result: "open", due_at: AT, facts: {}, tasks: [], events: [], next_stages: ["samples"] },
  ...{ needs_terms: "", closed_chat: null, missing: [], lost_reason: "", lost_note: "" },
  ...{ closed_at: null, city: "", title: "", source: "", ...values },
});
const lost = (values: object = {}) =>
  deal({ result: "lost", due_at: null, closed_at: AT, next_stages: [], lost_reason: "price", lost_note: "Дорого", ...values }); // prettier-ignore
const codes = ["new", "qualify", "offer", "samples", "trial", "terms", "first_order"];
const board = (values: object = {}) => ({
  stages: codes.map((code) => ({ code, total: 0, deals: [] })),
  ...{ funnels: { new_client: 0 }, won: 1, lost: 2, ...values },
});

let root: Root;
beforeEach(() => {
  Object.assign(net, { posts: [], gets: [], answer: (path: string) => path });
  net.reads = {
    "/deals/5": deal(),
    "/deals/meta": {
      funnels: ["new_client", "growth"].map((code) => ({
        code,
        stages: codes.map((stage) => ({ code: stage, minutes: 60 })),
      })),
      ...{ system_funnels: [], facts: [], reasons: ["price"], sources: [], people: [] },
    },
    "/orders/clients/3": { orders: [], orders_total: 0, can_order: true, frequent: [] },
    "/demand/waiting": [],
    "/deals/board": board(),
  };
  Element.prototype.scrollIntoView = () => undefined;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  localStorage.clear();
  sessionStorage.clear();
});
const show = (screen: ReactElement) => act(async () => root.render(screen));
const plain = (text: string) => text.replaceAll("\u00a0", " ");
const page = () => plain(document.body.textContent!);
const buttons = (label: string) =>
  [...document.querySelectorAll("button")].filter((item) => item.textContent === label);
const press = (label: string, at = 0) => act(async () => buttons(label)[at].click());
const closeTop = () =>
  act(async () => void [...document.querySelectorAll("dialog")].at(-1)!.dispatchEvent(new Event("close"))); // prettier-ignore
const none = () => undefined;
const open = (who = me(), onClose: (changed: boolean) => void = none) =>
  show(createElement(DealWindow, { key: Math.random(), me: who, dealId: 5, onClose }));
async function type(label: string, value: string) {
  const field = [...document.querySelectorAll<HTMLInputElement>("input")].find(
    (item) =>
      item.getAttribute("aria-label") === label ||
      item.closest("label")?.textContent?.startsWith(label),
  )!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(field, value);
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

// ---------- Окно сделки ----------

test("ошибочный отказ снимают в окне сделки", async () => {
  net.reads["/deals/5"] = lost({ can_return: true });
  const closed = vi.fn();
  await open(me(), closed);
  expect(page()).toContain(plain(d.resultLost("Цена. Дорого")));
  net.answer = () => deal();
  await press(d.reopen);
  expect(net.posts).toEqual([["/deals/5/reopen", {}]]);
  expect(buttons(d.reopen)).toHaveLength(0);
  expect(page()).not.toContain("Сделка закрыта");
  expect(buttons(d.lost)).toHaveLength(1); // сделка снова живая
  await closeTop();
  expect(closed).toHaveBeenCalledWith(true);
});

const waits = [{ id: 40, product: "Соль", quantity: "52.000", unit: "кг" }];
const reason = async (code: string) => {
  const field = [...document.querySelectorAll("select")].find((item) =>
    item.closest("label")?.textContent?.startsWith(d.lostReason),
  )!;
  await act(async () => {
    field.value = code;
    field.dispatchEvent(new Event("change", { bubbles: true }));
  });
};
const over = () => document.querySelector<HTMLInputElement>("label.check input");

test("отказ в сделке спрашивает, ждёт ли клиент товар дальше (T62, круг 104, D-327)", async () => {
  net.reads["/deals/5"] = deal({ client_waits: waits });
  await open();
  await press(d.lost);
  expect(page()).toContain(plain(t.demand.waitsNow));
  expect(page()).toContain(plain(t.demand.arrivedLine("Соль", "52", "кг")));
  expect(over()!.checked).toBe(false); // причины ещё нет
  await reason("price");
  expect(over()!.checked).toBe(true);
  net.answer = () => lost();
  await press(d.confirmLost);
  expect(net.posts).toEqual([["/deals/5/lost", { reason: "price", note: "", drop_waits: true }]]);
});

test("клиент ничего не ждёт — отказ вопроса не задаёт", async () => {
  await open();
  await press(d.lost);
  await reason("price");
  expect(over()).toBeNull();
  net.answer = () => lost();
  await press(d.confirmLost);
  expect(net.posts).toEqual([["/deals/5/lost", { reason: "price", note: "" }]]);
});

test("«Клиент ушёл» задаёт тот же вопрос, другие результаты — нет", async () => {
  const shown = deal({ funnel: "return", stage: "signal", client_waits: waits });
  net.reads["/deals/5"] = shown;
  net.answer = () => shown;
  await open();
  expect(over()).toBeNull();
  await press(t.rhythm.save);
  expect(net.posts.at(-1)![1]).not.toHaveProperty("drop_waits");
  await open();
  await press(t.dealOutcomes.left);
  await reason("price");
  await act(async () => over()!.click()); // клиент ушёл, но о товаре просил сообщить
  await press(t.rhythm.save);
  const body = { outcome: "left", on: null, reason: "price", note: "", drop_waits: false };
  expect(net.posts.at(-1)).toEqual(["/deals/5/outcome", body]);
});

test("отказ сервера снять отказ стоит у кнопки", async () => {
  net.reads["/deals/5"] = lost({ can_return: true });
  await open();
  net.answer = () => Promise.reject(new ApiError(403, "forbidden"));
  await press(d.reopen);
  expect(document.querySelector(".deal-ends + [role=alert]")!.textContent).toContain(
    t.errors.forbidden,
  );
});

test("старый отказ, успех и открытая сделка кнопки не имеют", async () => {
  for (const shown of [lost({ can_return: false }), lost(), deal({ result: "won" }), deal()]) {
    net.reads["/deals/5"] = shown;
    await open();
    expect(buttons(d.reopen)).toHaveLength(0);
  }
});

test("новая сделка говорит, на чём расстались", async () => {
  const before = { at: AT, reason: "price", note: "Дорого", owner: "Тимур" };
  net.reads["/deals/5"] = deal({ before });
  await open();
  expect(page()).toContain("Клиент уже отказался 20.12");
  expect(page()).toContain("Причина: Цена. Дорого · Тимур");
  // Пояснение чужой сделки сервер не отдаёт.
  net.reads["/deals/5"] = deal({ before: { ...before, note: "", owner: "" } });
  await open();
  expect(page()).toMatch(/Причина: Цена\.?(?! Дорого)/);
  expect(page()).not.toMatch(/Цена\. ·|Цена ·/);
  net.reads["/deals/5"] = deal({ before: null });
  await open();
  expect(page()).not.toContain("уже отказался");
});

test("первый заказ подтверждён: окно говорит, что сделка закроется сама", async () => {
  const stage = { stage: "first_order", due_at: null, next_stages: ["terms"] };
  for (const placed of [true, false]) {
    net.reads["/deals/5"] = deal({ ...stage, placed });
    await open();
    expect(page().includes(d.placed)).toBe(placed);
  }
});

test("товара не было — клиента записывают в лист ожидания прямо из отказа", async () => {
  net.reads["/deals/5"] = lost({ lost_reason: "no_product" });
  await open(me([]));
  expect(buttons(t.waits.add)).toHaveLength(0); // заказы ведёт другой
  net.reads["/deals/5"] = lost();
  await open();
  expect(buttons(t.waits.add)).toHaveLength(0); // дело не в товаре
  net.reads["/deals/5"] = lost({ lost_reason: "no_product" });
  await open();
  await press(t.waits.add);
  expect(page()).toContain(plain(t.demand.waitTitle("Проба")));
  await closeTop();
  expect(page()).not.toContain(plain(t.demand.waitTitle("Проба")));
  // Что клиент уже ждёт, видно тут же.
  net.reads["/demand/waiting"] = [
    {
      ...{ id: 7, client_id: 3, client: "Проба", product_id: 9, product: "Какао", unit: "кг" },
      ...{ quantity: "25.000", docs: "with", order_id: null, order_stage: "", rest: false },
      ...{ state: "waiting", created_at: AT, arrived_at: null, owner: "Дана", mine: true },
      ...{ can_close: true, free: "0", gone: false, supply: "", supply_note: "" },
      ...{ supply_at: null, supply_by: "" },
    },
  ];
  await open();
  expect(page()).toContain(plain(t.waits.inClient));
  expect(page()).toContain("Какао");
});

// ---------- Новая запись листа ожидания ----------

test("запись из карточки клиента: товар, количество, документы", async () => {
  await show(createElement(ClientWaits, { clientId: 3, client: "Кафе", turn: 0, onOpen: none }));
  expect(document.querySelector("h4")).toBeNull(); // клиент ничего не ждёт
  await press(t.waits.add);
  const save = () => buttons(t.demand.waitSave)[0];
  expect(save().disabled).toBe(true); // товар не выбран
  net.reads["/products"] = { items: [{ id: 9, name: "Какао", unit: "кг" }], total: 1 };
  vi.useFakeTimers();
  await type(t.claims.findProduct, "какао");
  await act(async () => vi.advanceTimersByTimeAsync(1000));
  vi.useRealTimers();
  await press("Какао");
  expect(buttons("Какао")).toHaveLength(0); // выбран: поиск очищен, название стоит в поле
  expect(document.querySelector("dialog .field b")!.textContent).toBe("Какао");
  expect(page()).toContain(plain(t.demand.quantity("кг")));
  await type(t.demand.quantity("кг"), "1 200,5");
  const docs = document.querySelector("dialog select") as HTMLSelectElement;
  expect(docs.value).toBe("with");
  await act(async () => {
    docs.value = "without";
    docs.dispatchEvent(new Event("change", { bubbles: true }));
  });
  net.answer = () => Promise.reject(new ApiError(422, "bad_quantity"));
  const send = () =>
    act(async () => void document.querySelector("form")!.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }))); // prettier-ignore
  await send();
  expect(page()).toContain(plain(t.errors.bad_quantity));
  expect(save().disabled).toBe(false);
  net.answer = () => ({});
  const before = net.gets.length;
  await send();
  const body = { client_id: 3, product_id: 9, quantity: "1200.5", docs: "without" };
  expect(net.posts.at(-1)).toEqual(["/demand/waiting", body]);
  expect(document.querySelector("dialog")).toBeNull();
  expect(net.gets.slice(before)).toEqual([["/demand/waiting", { client_id: 3 }]]);
  // Открыли и закрыли: перечитывать нечего.
  await press(t.waits.add);
  await closeTop();
  expect(net.gets).toHaveLength(before + 1);
});

// ---------- Воронка ----------

test("метка «вернулся» стоит на карточке сделки", async () => {
  for (const back of [true, false, undefined]) {
    const row = { ...deal({ due_at: null }), back } as unknown as Deal;
    await show(createElement(DealCard, { deal: row, showOwner: false, onOpen: none }));
    expect(page().includes(d.back)).toBe(back === true);
  }
});

const LOST = {
  total: 60,
  reasons: [
    { code: "price", total: 45 },
    { code: "no_contact", total: 15 },
  ],
  deals: [
    { ...lost({ id: 5 }), client: "Кафе" },
    { ...lost({ id: 6, lost_reason: "no_contact", lost_note: "" }), client: "Цех" },
  ],
};

test("число отказов ведёт к причинам и клиентам", async () => {
  net.reads["/deals/lost"] = LOST;
  net.reads["/deals/5"] = lost({ can_return: true });
  await show(createElement(Funnel, { me: me(["deals.all"]), round: 0 }));
  await press(d.lostOpen);
  const asked = () => net.gets.filter(([path]) => path === "/deals/lost");
  expect(asked()).toEqual([["/deals/lost", { funnel: "new_client", scope: "all", limit: 50 }]]);
  const dialog = () => plain(document.querySelector("dialog")!.textContent!);
  expect(dialog()).toContain("Отказы за 30 дней: Новый клиент");
  expect(dialog()).toContain("Цена45");
  expect(dialog()).toContain("Нет связи15");
  const rows = [...document.querySelectorAll("dialog .merges li")].map((row) => plain(row.textContent!)); // prettier-ignore
  expect(rows[0]).toMatch(/^КафеЦена\. Дорого20\.12.* · Дана/);
  expect(rows[1]).toMatch(/^ЦехНет связи20\.12/);
  expect(buttons(t.loading)).toHaveLength(1); // строк больше, чем показано
  // Отказ сняли — список и воронка читаются заново.
  await press(t.open);
  net.answer = () => deal();
  await press(d.reopen);
  const before = asked().length;
  await closeTop();
  expect(asked()).toHaveLength(before + 1);
  const boards = () => net.gets.filter(([path]) => path === "/deals/board").length;
  const seen = boards();
  await closeTop();
  expect(boards()).toBe(seen + 1);
});

test("посмотрели и закрыли — воронка не перечитывается", async () => {
  net.reads["/deals/lost"] = LOST;
  await show(createElement(Funnel, { me: me(), round: 0 }));
  await press(d.lostOpen);
  expect(net.gets.at(-1)).toEqual(["/deals/lost", { funnel: "new_client", scope: "mine", limit: 50 }]); // prettier-ignore
  await press(t.open);
  await closeTop();
  const count = net.gets.length;
  await closeTop();
  expect(net.gets).toHaveLength(count);
});

test("отказов нет — кнопки нет, список после возврата пустой", async () => {
  net.reads["/deals/board"] = board({ lost: 0 });
  await show(createElement(Funnel, { me: me(), round: 0 }));
  expect(buttons(d.lostOpen)).toHaveLength(0);
  const { default: LostDeals } = await import("./sections/LostDeals");
  net.reads["/deals/lost"] = { total: 0, reasons: [], deals: [] };
  const props = { me: me(), funnel: "growth", scope: "mine", onClose: none };
  await show(createElement(LostDeals, props));
  expect(page()).toContain(plain(d.lostNone));
  // Не прочли — строка с «Повторить».
  net.reads["/deals/lost"] = new ApiError(500, "server");
  await show(createElement(LostDeals, { ...props, key: "again" }));
  net.reads["/deals/lost"] = LOST;
  await press(t.retry);
  expect(page()).toContain("Кто отказался");
});

test("причина отказа лида в отчёте стоит словами", () => {
  expect(formatMetric("reason", "no_contact")).toBe("Нет связи");
  expect(formatMetric("reason", "no_stock")).toBe("Нет на складе");
  expect(formatMetric("reason", "x")).toBe("x");
});
