// Заказ со строкой «товара нет» (T62, круг 45): кнопок «Собран» и «Отгружено» нет, и окно говорит
// кладовщику почему. Раньше без связи обе кнопки оставались и вели к отказу.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Me } from "./api";
import { queue } from "./outbox";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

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
  expect(text).not.toContain(t.errors.missing_lines);
});

test("«Товара нет» ждёт связи: вместо кнопок — причина", async () => {
  const body = { line_id: 1, missing: true };
  queue(localStorage, { order: 7, path: "/missing", body, label: "строка 1" });
  const text = await open();
  expect(text).toContain(t.errors.missing_lines);
  const names = [...document.querySelectorAll("button")].map((button) => button.textContent);
  expect(names).toContain(t.orders.actions.found);
  expect(names).not.toContain(t.orders.actions.ship);
  expect(names).not.toContain(t.orders.actions.pack);
});
