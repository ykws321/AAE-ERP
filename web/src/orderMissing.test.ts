// Заказ со строкой «товара нет» (T62, круг 45): кнопок «Собран» и «Отгружено» нет, и окно говорит
// кладовщику почему. Раньше без связи обе кнопки оставались и вели к отказу.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ApiError } from "./api";
import type { Me } from "./api";
import { queue, readBox } from "./outbox";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let link = true;
const posts: string[] = [];
const line = { id: 1, position: 1, name: "Глазурь", unit: "кг", quantity: "2.000", packs: null };
const order = {
  ...{ id: 7, client_id: 3, client_name: "Проба", stage: "shipment", docs: "with", note: "" },
  ...{ deferral_days: 0, checks: [], files: [], history: [], total: null },
  actions: ["pack", "missing", "ship"],
  lines_items: [{ ...line, missing: false, missing_note: "", stock: null, free: null }],
};
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) =>
    Promise.resolve(path.endsWith("/orders/7") ? order : { price_types: [], reasons: [] }),
  postJson: (path: string) => {
    posts.push(path);
    return link ? Promise.resolve(order) : Promise.reject(new ApiError(0, "server_error"));
  },
}));

let root: Root;
beforeEach(() => {
  Element.prototype.scrollIntoView = () => undefined;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  localStorage.clear();
  link = true;
  posts.length = 0;
});

async function open() {
  const { default: OrderWindow } = await import("./sections/OrderWindow");
  root = createRoot(document.body.appendChild(document.createElement("div")));
  const me = { id: 5, menu: ["stock"], actions: ["orders.ship"], role: "storekeeper" };
  const parts = { me: me as unknown as Me, orderId: 7, onClose: () => {} };
  await act(async () => root.render(createElement(OrderWindow, parts)));
  return document.body.textContent ?? "";
}

test("товар на месте: кнопки стоят, объяснения нет", async () => {
  const text = await open();
  expect(text).toContain(t.orders.actions.ship);
  expect(text).not.toContain(t.orders.supplyHint.wait);
});

test("склад с заказом закончил: подсказки о кнопках «Собран» и «Отгружено» нет", async () => {
  const [row] = order.lines_items;
  const was = { actions: order.actions, lines_items: order.lines_items };
  Object.assign(order, { actions: [], lines_items: [{ ...row, missing: true }] });
  const text = await open();
  Object.assign(order, was);
  expect(text).toContain(t.orders.missingMark);
  expect(text).not.toContain(t.orders.supplyHint.wait);
});

test("«Товара нет» ждёт связи: вместо кнопок — причина", async () => {
  const body = { line_id: 1, missing: true };
  queue(localStorage, { order: 7, path: "/missing", body, label: "строка 1" });
  const text = await open();
  expect(text).toContain(t.orders.supplyHint.wait);
  const names = [...document.querySelectorAll("button")].map((button) => button.textContent);
  expect(names).toContain(t.orders.actions.found);
  expect(names).not.toContain(t.orders.actions.ship);
  expect(names).not.toContain(t.orders.actions.pack);
});

// Товар пришёл в 1С (T62, круг 74): строка зовёт проверить полку, а не пишет «нет на складе».
test.each([
  [null, t.orders.missingMark, t.orders.supplyHint.ordered],
  [{ day: "2026-12-24", number: "5" }, t.orders.missingCame, t.orders.supplyHint.came],
])("заказанный товар, поступление %j: метка и подсказка", async (received, mark, hint) => {
  const bought = { purchase_ordered_at: "2026-12-20T05:00:00Z", purchase_ordered_by: "Айдос" };
  const [good] = order.lines_items;
  const short = { ...good, ...bought, missing: true, purchase_received: received };
  order.lines_items = [short];
  const text = await open();
  order.lines_items = [good];
  expect(document.querySelector(".order-line-missing .badge")!.textContent).toBe(mark);
  expect(document.querySelector(".order-line")!.classList.contains("missing")).toBe(!received);
  expect(text).toContain(hint);
});

// Общий телефон склада (T62, круг 62): отметку 1 сотрудника сервер записывал на другого.
test("отметка без связи помнит, кто её поставил", async () => {
  link = false;
  await open();
  const packed = [...document.querySelectorAll("button")].find(
    (button) => button.textContent === t.orders.actions.pack,
  );
  await act(async () => packed!.click());
  expect(readBox(localStorage).marks.map((mark) => mark.who)).toEqual([5]);
});

test("чужая отметка в заказе не видна и не уходит: строка говорит, чья она ждёт", async () => {
  const mark = {
    path: "/missing" as const,
    body: { line_id: 1, missing: true },
    label: "строка 1",
  };
  queue(localStorage, { ...mark, order: 7, who: 6 });
  expect(await open()).not.toContain(t.orders.supplyHint.wait);
  const { default: StockOutbox } = await import("./sections/StockOutbox");
  const others = t.stock.outbox.others(t.stock.outbox.mark(7, "строка 1"));
  await act(async () => root.render(createElement(StockOutbox, { who: 5 })));
  expect(document.body.textContent).toContain(others);
  expect(posts).toEqual([]);
  queue(localStorage, { ...mark, order: 8, who: 5 });
  await act(async () => void window.dispatchEvent(new Event("online")));
  expect(posts).toEqual(["/api/v1/orders/8/missing"]);
  expect(document.body.textContent).toContain(others);
  const drop = [...document.querySelectorAll("button")].find(
    (button) => button.textContent === t.stock.outbox.dropOthers,
  );
  await act(async () => drop!.click());
  expect(document.body.textContent).not.toContain(others);
  expect(readBox(localStorage).marks).toEqual([]);
});
