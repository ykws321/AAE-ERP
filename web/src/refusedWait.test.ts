// @vitest-environment jsdom
// Клиент отказался от заказа или товара, а запись листа ожидания ждала дальше: товар приходил, и
// CRM звала того, кто отказался (T62, круг 104, D-327). Окно отказа называет запись, решает человек.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Me } from "./api";
import { waitsOver } from "./orders";
import OrderWindow from "./sections/OrderWindow";
import { t } from "./strings";
import type { Order } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const net = vi.hoisted(() => ({
  order: {} as object,
  waiting: [] as object[],
  posts: [] as [string, unknown][],
}));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) => {
    if (path.endsWith("/orders/7")) return Promise.resolve(net.order);
    if (path.endsWith("/demand/waiting")) return Promise.resolve(net.waiting);
    if (path.endsWith("/setup")) return Promise.resolve({ price_types: [] });
    return new Promise(() => undefined);
  },
  postJson: (path: string, body: unknown) => {
    net.posts.push([path.replace("/api/v1", ""), body]);
    return Promise.resolve(path.endsWith("/demand/waiting") ? row : net.order);
  },
}));

const salt = {
  ...{ id: 1, position: 1, product_id: 11, code: "A1", name: "Соль", unit: "кг", packs: null },
  ...{ quantity: "52.000", price: "200.00", amount: "10400.00", missing: false, missing_note: "" },
  ...{ stock: "5.000", free: "5.000", unit_now: "", purchase_received: null, pack_base: null },
  ...{ purchase_ordered_at: null, list_price: "200.00", substitutes: [], gone: false },
};
const row = {
  ...{ id: 40, client_id: 3, client: "Проба", product_id: 11, product: "Соль", unit: "кг" },
  ...{ quantity: "52.000", docs: "with", order_id: 7, state: "waiting", can_close: true },
};
const wait = { id: 40, product: "Соль", quantity: "52.000", unit: "кг" };
const base = {
  ...{ id: 7, client_id: 3, client_name: "Проба", stage: "reserve", docs: "with", note: "" },
  ...{ deferral_days: 0, checks: [], files: [], history: [], total: "10400.00", waits: [wait] },
  ...{ paid_at: null, packed_at: null, onec_sale: null, updated_at: "2026-12-25T05:00:00Z" },
  ...{ actions: ["cancel"], lines_items: [salt], price_type_id: 1 },
};

let root: Root;
beforeEach(() => {
  Element.prototype.scrollIntoView = () => undefined;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  Object.assign(net, { waiting: [], posts: [] });
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});

async function open(part: Partial<Order> | object = {}) {
  net.order = { ...base, ...part };
  const me = { id: 5, menu: ["orders"], actions: ["orders.work"], role: "manager" };
  const parts = { me: me as unknown as Me, orderId: 7, onClose: () => {} };
  await act(async () => root.render(createElement(OrderWindow, parts)));
}
const a = t.orders.actions;
const buttons = (label: string) =>
  [...document.querySelectorAll("button")].filter((item) => item.textContent?.trim() === label);
const press = (label: string, at = 0) => act(async () => buttons(label)[at].click());
async function menu(label: string) {
  if (buttons(label).length === 0) await press(t.shell.moreActions);
  await press(label);
}
const last = () => [...document.querySelectorAll("dialog")].at(-1)!;
const box = () => last().querySelector<HTMLInputElement>("input[type=checkbox]");
const pick = (value: string) =>
  act(async () => {
    const field = last().querySelector("select")!;
    field.value = value;
    field.dispatchEvent(new Event("change", { bubbles: true }));
  });
const send = () =>
  act(async () => last().querySelector<HTMLButtonElement>(".actions button.primary")!.click());

test("по какой причине клиент товара уже не ждёт", () => {
  const codes = { ...t.orderCancel, ...t.demand.reasons, ...t.dealReasons };
  const over = Object.keys(codes).filter(waitsOver);
  expect(over.toSorted()).toEqual([
    ...["client_refused", "not_target", "price", "quality", "stayed_with_supplier", "term"],
  ]);
});

test("отмена заказа называет, чего ждёт клиент, и снимает запись", async () => {
  await open();
  await menu(a.cancel);
  expect(last().textContent).toContain(t.orders.cancelWaits);
  expect(last().textContent).toContain(t.demand.arrivedLine("Соль", "52", "кг"));
  expect(box()!.checked).toBe(true);
  expect(last().textContent).toContain(t.demand.waitOverHint);
  await send();
  const body = { reason: "client_refused", note: "", drop_waits: true };
  expect(net.posts).toEqual([["/orders/7/cancel", body]]);
});

test("нет товара — клиент ждёт дальше; ответ человека сильнее причины", async () => {
  await open({ actions: ["ask_cancel"], paid_at: "2026-12-25T05:00:00Z", stage: "shipment" });
  await menu(a.ask_cancel);
  await pick("no_product");
  expect(box()!.checked).toBe(false);
  expect(last().textContent).toContain(t.demand.waitOnHint);
  await act(async () => box()!.click());
  await pick("duplicate");
  expect(box()!.checked).toBe(true);
  await send();
  const body = { reason: "duplicate", note: "", drop_waits: true };
  expect(net.posts).toEqual([["/orders/7/ask-cancel", body]]);
});

test("клиент ничего не ждёт — вопроса нет", async () => {
  await open({ waits: [] });
  await menu(a.cancel);
  expect(box()).toBeNull();
  await send();
  expect(net.posts).toEqual([["/orders/7/cancel", { reason: "client_refused", note: "" }]]);
});

const draft = { stage: "draft", actions: ["edit", "cancel"], waits: [] };

test("запись добавили в этом же черновике — окно отмены о ней знает, сняли — забывает", async () => {
  await open(draft);
  await press(t.demand.wait);
  await menu(a.cancel);
  expect(last().textContent).toContain(t.demand.arrivedLine("Соль", "52", "кг"));
  await act(async () => last().querySelector<HTMLButtonElement>("button")!.click());
  await press(t.demand.cancel);
  await menu(a.cancel);
  expect(box()).toBeNull();
});

test("отказ по строке: цена снимает ожидание, нехватка — нет", async () => {
  net.waiting = [row];
  await open(draft);
  await press(t.demand.lost);
  expect(box()!.checked).toBe(false);
  await pick("price");
  expect(box()!.checked).toBe(true);
  const form = last().querySelector("form")!;
  await act(async () => form.requestSubmit());
  expect(net.posts[0]).toEqual([
    "/demand/lost",
    { order_id: 7, product_id: 11, quantity: "52", reason: "price", drop_waits: true },
  ]);
});

test("чужую запись отказ по строке не трогает и о ней не спрашивает", async () => {
  net.waiting = [{ ...row, can_close: false }];
  await open(draft);
  await press(t.demand.lost);
  expect(box()).toBeNull();
});
