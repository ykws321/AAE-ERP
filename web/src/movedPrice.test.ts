// @vitest-environment jsdom
// Черновик лежал, а цена в 1С изменилась (T62, круг 81): заказ молча уходил по старой цене.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Me } from "./api";
import { formatMoney } from "./format";
import { draftFrom, keepPrices, movedLines, wrongLine } from "./orders";
import OrderWindow from "./sections/OrderWindow";
import { t } from "./strings";
import type { Order, OrderLine } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

type Body = { fresh_prices: boolean; lines: { product_id: number; price?: string }[] };
const net = vi.hoisted(() => ({ order: {} as object, posts: [] as unknown[] }));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) => {
    if (path.endsWith("/orders/setup")) return Promise.resolve({ price_types: [], reasons: [] });
    if (path.endsWith("/orders/7")) return Promise.resolve(net.order);
    if (path.includes("/orders/clients/")) return Promise.resolve({ frequent: [], items: [] });
    return Promise.resolve([]);
  },
  // Сервер: новые цены берёт только по просьбе, цену человека сравнивает с прайсом.
  postJson: async (_path: string, body: Body) => {
    net.posts.push(body);
    const old = net.order as Order;
    const lines_items = old.lines_items.map((row) => {
      const own = body.lines.find((item) => item.product_id === row.product_id)?.price;
      if (own)
        return { ...row, price: own, list_price: row.price_now, manual: true, price_now: null };
      if (!body.fresh_prices || !row.price_now) return row;
      return { ...row, price: row.price_now, list_price: row.price_now, price_now: null };
    });
    net.order = { ...old, lines_items };
    return net.order;
  },
}));

const line = (id: number, extra: object = {}) => ({
  ...{ id: id + 500, position: id, product_id: id, code: `P-${id}`, name: `Товар ${id}` },
  ...{ unit: "кг", pack_base: null, pack_label: "", packs: null, quantity: "2.000" },
  ...{ list_price: "1000.00", price: "1000.00", manual: false, amount: "2000.00", gone: false },
  ...{ missing: false, stock: null, free: null, substitutes: [], price_now: null, ...extra },
});
const moved = { price_now: "1100.00" };
const order = (values: object = {}) => ({
  ...{ id: 7, client_id: 3, client_name: "Проба", stage: "draft", docs: "with", note: "" },
  ...{ price_type_id: 1, deferral_days: 0, files: [], history: [], total: "4000.00", checks: [] },
  ...{ lines_items: [line(1, moved), line(2)], actions: ["edit"], updated_at: "2026-12-01" },
  ...values,
});

let root: Root;
beforeEach(() => {
  net.posts = [];
  net.order = order();
  Element.prototype.scrollIntoView = () => undefined;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = () => undefined;
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.useRealTimers();
});
async function open() {
  vi.useFakeTimers();
  const me = { menu: ["orders"], actions: [], role: "manager" } as unknown as Me;
  await act(async () =>
    root.render(createElement(OrderWindow, { me, orderId: 7, onClose: () => undefined })),
  );
}
const page = () => document.body.textContent!;
const press = (label: string) =>
  act(async () => {
    [...document.querySelectorAll("button")].find((one) => one.textContent === label)!.click();
  });
const saved = () => act(async () => void (await vi.advanceTimersByTimeAsync(700)));
const last = () => net.posts.at(-1) as Body;
const money = (value: string) => `${formatMoney(value)}`;

test("вопрос о цене стоит над товарами, а в строке видны обе цены", async () => {
  await open();
  expect(page()).toContain(t.orders.pricesMoved(1));
  const rows = [...document.querySelectorAll(".order-line-price small")].map((one) => one.textContent!); // prettier-ignore
  expect(rows[0]).toContain(money("1000.00"));
  expect(rows[0]).toContain(money("1100.00"));
  expect(rows[1]).not.toContain(money("1100.00"));
});

test("цены не менялись — вопроса нет", async () => {
  net.order = order({ lines_items: [line(1), line(2)] });
  await open();
  expect(document.querySelector(".price-moved")).toBeNull();
  expect(page()).not.toContain(t.orders.pricesTake);
});

test("«Взять новые цены» просит сервер 1 раз и даёт вернуться", async () => {
  await open();
  await press(t.orders.pricesTake);
  expect(page()).not.toContain(t.orders.pricesTaken(1)); // ответа сервера ещё нет
  await saved();
  expect(last().fresh_prices).toBe(true);
  expect(last().lines.every((row) => row.price === undefined)).toBe(true);
  expect(document.querySelector(".price-moved")).toBeNull();
  expect(page()).toContain(t.orders.pricesTaken(1));
  await press(t.undo.back);
  await saved();
  // Прежняя цена — уже цена человека: её решает РОП. Новые цены больше не просят.
  expect(last().fresh_prices).toBe(false);
  expect(last().lines.map((row) => row.price)).toEqual(["1000", undefined]);
  expect(page()).not.toContain(t.orders.pricesTaken(1));
});

test("«Вернуть» не трогает цену, которую человек ввёл после новых", async () => {
  await open();
  await press(t.orders.pricesTake);
  await saved();
  const field = document.querySelector<HTMLInputElement>(".order-line-price input")!;
  await act(async () => {
    const write = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
    write.call(field, "1050");
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await press(t.undo.back);
  await saved();
  expect(last().lines.map((row) => row.price)).toEqual(["1050", undefined]);
});

test("«Оставить прежние» пишет прежнюю цену только сменившейся строке", async () => {
  await open();
  await press(t.orders.pricesKeep);
  expect(document.querySelector(".price-moved")).toBeNull();
  await saved();
  expect(last().fresh_prices).toBe(false);
  expect(last().lines.map((row) => row.price)).toEqual(["1000", undefined]);
  expect(page()).toContain(t.orders.manual);
});

test("цену строки ввёл человек — вопроса о ней нет", () => {
  const items = [line(1, moved), line(2, moved)] as unknown as OrderLine[];
  const draft = draftFrom({ lines_items: items } as Order);
  const typed = [{ ...draft[0], price: "900" }, draft[1]];
  expect(movedLines(typed, items).map((row) => row.product_id)).toEqual([2]);
  expect(keepPrices(typed, items).map((row) => row.price)).toEqual(["900", "1000"]);
});

test("длинный заказ: проверка цены ведёт к строке", () => {
  const items = [1, 2, 3, 4, 5, 6, 7].map((id) => line(id, id === 6 ? moved : {}));
  expect(wrongLine("price_changed", items as unknown as OrderLine[])?.product_id).toBe(6);
});

test("запрет в черновике и повод у РОП говорят разное", () => {
  const text = t.orderChecks.price_changed;
  expect(text({ lines: 2, level: "block" })).toContain("Решите над товарами");
  expect(text({ lines: 2, level: "approval" })).toContain("Заказ уйдёт по\u00a0прежней");
});

test.each([
  ["block", t.orders.checksWaitBlock],
  ["approval", t.orders.checksWaitApproval],
  ["info", t.orders.checksWaitOk],
])("заказ у РОП, уровень %s: итог проверки на сейчас", async (level, text) => {
  net.order = order({ stage: "check", actions: [], checks: [{ code: "stock_unknown", level }] });
  await open();
  expect(document.querySelector(".order-checks > p")!.textContent).toBe(text);
  // Выбирает менеджер в черновике. РОП видит обе цены у своей строки.
  expect(document.querySelector(".price-moved")).toBeNull();
  const rows = [...document.querySelectorAll(".order-line-price")].map((one) => one.textContent!);
  expect(rows.map((one) => one.includes(money("1100.00")))).toEqual([true, false]);
});
