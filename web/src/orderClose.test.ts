// Черновик заказа сохраняет себя через паузу. Правка, после которой окно сразу закрыли, раньше
// пропадала (T62, круг 23): крестик ждёт сохранение, а уход в другой раздел отправляет его сразу.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Me } from "./api";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const line = {
  id: 1,
  position: 1,
  product_id: 5,
  code: "P-5",
  name: "Глазурь",
  unit: "кг",
  pack_base: null,
  pack_label: "",
  packs: null,
  quantity: "2.000",
  list_price: "1000.00",
  price: "1000.00",
  manual: false,
  amount: "2000.00",
  missing: false,
  stock: null,
  free: null,
  substitutes: [],
};
const order = {
  id: 7,
  client_id: 3,
  client_name: "Проба",
  stage: "draft",
  docs: "with",
  price_type_id: null,
  deferral_days: 0,
  note: "",
  checks: [],
  files: [],
  history: [],
  actions: ["edit"],
  lines_items: [line],
};
const sent: { path: string; lines: { quantity?: string; packs?: string }[] }[] = [];
let refuse = false;

vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) => {
    if (path.endsWith("/orders/setup")) return Promise.resolve({ price_types: [], reasons: [] });
    if (path.endsWith("/orders/7")) return Promise.resolve(order);
    if (path.includes("/orders/clients/")) return Promise.resolve({ frequent: [], items: [] });
    return Promise.resolve([]);
  },
  postJson: (path: string, body: (typeof sent)[number]) => {
    sent.push({ path, lines: body.lines });
    return refuse ? Promise.reject(new Error("нет связи")) : Promise.resolve(order);
  },
}));

let root: Root;
const closed = vi.fn();

beforeEach(async () => {
  Element.prototype.scrollIntoView = () => undefined;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    if (!this.open) return;
    this.open = false;
    this.dispatchEvent(new Event("close"));
  };
  const { default: OrderWindow } = await import("./sections/OrderWindow");
  const box = document.body.appendChild(document.createElement("div"));
  root = createRoot(box);
  const me = { menu: ["orders"], actions: [], role: "manager" } as unknown as Me;
  await act(async () =>
    root.render(createElement(OrderWindow, { me, orderId: 7, onClose: closed })),
  );
});

afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  sent.length = 0;
  refuse = false;
  closed.mockClear();
});

const press = (name: string) =>
  act(async () => document.querySelector<HTMLElement>(`button[aria-label="${name}"]`)?.click());
const amounts = () => sent.map((item) => [item.path, item.lines[0].quantity]);

test("крестик ждёт сохранение последней правки", async () => {
  await press(t.orders.more);
  expect(sent).toEqual([]);
  await press(t.close);
  expect(amounts()).toEqual([["/api/v1/orders/7", "3"]]);
  expect(closed).toHaveBeenCalledTimes(1);
});

test("правка не сохранилась: окно остаётся с ошибкой, второе нажатие закрывает", async () => {
  refuse = true;
  await press(t.orders.more);
  await press(t.close);
  expect(closed).not.toHaveBeenCalled();
  expect(document.querySelector(".modal .error")?.textContent).toBeTruthy();
  await press(t.close);
  expect(closed).toHaveBeenCalledTimes(1);
});

test("окно сняли с экрана без крестика: правка уходит на сервер", async () => {
  await press(t.orders.more);
  await act(async () => root.render(null));
  expect(amounts()).toEqual([["/api/v1/orders/7", "3"]]);
});

test("правок не было: сервер не тревожим", async () => {
  await press(t.close);
  await act(async () => root.render(null));
  expect(sent).toEqual([]);
  expect(closed).toHaveBeenCalledTimes(1);
});
