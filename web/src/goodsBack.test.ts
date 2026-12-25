// @vitest-environment jsdom
// Клиент вернул весь товар (D-317): отмечать нечего, заказ закрывает CRM (T62, круг 98).
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Me } from "./api";
import OrderPay from "./sections/OrderPay";
import OrderWindow from "./sections/OrderWindow";
import Payments from "./sections/Payments";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const AT = "2026-12-20T05:00:00Z";
const check = (id: number, extra: object = {}) => ({
  ...{ id, day: "2026-12-20", order_id: id, order_open: false, number: "", client_id: 3 },
  ...{ client: `Кафе ${id}`, total: "700.00", state: "waiting", method: "", source: "person" },
  ...{ wait_until: "2026-12-21", note: "", onec_paid: "0.00", returned: "0.00", hint: "" },
  ...{ owner: "", checked_by: "Айгуль", checked_at: AT, carried: false, ...extra },
});
const back = check(2, { returned: "700.00", nothing_due: true });
const line = (stock: string | null) => ({
  ...{ id: 2, product_id: 2, name: "Мак", code: "001", unit: "кг", quantity: "25", packs: null },
  ...{ pack_label: "", pack_size: null, price: "28.00", list_price: null, amount: "700.00" },
  ...{ manual: false, missing: false, stock, free: stock, swaps: [] },
});
const order = (extra: object = {}) => ({
  ...{ id: 7, client_id: 3, client_name: "Проба", stage: "closed", docs: "with", note: "" },
  ...{ price_type_id: null, deferral_days: 0, total: "700.00", checks: [], files: [] },
  ...{ history: [], actions: [], lines_items: [line(null)], approved_at: null, approved_by: "" },
  ...{ updated_at: AT, shipped_at: AT, shipped_by: "Склад", stock_at: AT, ...extra },
});
let reads: Record<string, unknown> = {};
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) => {
    const key = Object.keys(reads).find((end) => path.split("?")[0].endsWith(end));
    return key ? Promise.resolve(reads[key]) : new Promise(() => undefined);
  },
}));

let root: Root;
beforeEach(() => {
  reads = { "/orders/setup": { price_types: [], reasons: [] } };
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
  Element.prototype.scrollIntoView = () => undefined;
  HTMLDialogElement.prototype.showModal = function open() {
    this.setAttribute("open", "");
  };
  HTMLDialogElement.prototype.close = () => undefined;
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});
const me = { menu: ["payments"], actions: ["payments.check"], role: "accountant" } as unknown as Me;
const text = () => document.body.textContent;

test("«Проверка оплат»: у возвращённого товара нет кнопок и обещания оплаты", async () => {
  reads["/payments/checks"] = {
    ...{ day: "2026-12-20", scope: "day", rows: [check(1, { carried: true }), back] },
    ...{ counts: { new: 0, due: 1, waiting: 1, unpaid: 0, paid: 0 } },
  };
  await act(async () => root.render(createElement(Payments, { me })));
  const rows = [...document.querySelectorAll("li.pay-row")];
  expect(rows.map((row) => row.querySelectorAll(".pay-actions button").length)).toEqual([3, 0]);
  expect(rows[1].textContent).toContain(t.payments.goodsBack);
  expect(rows[1].textContent).toContain(t.payments.nothingDue);
  expect(rows[1].textContent).not.toContain("21.12.2026");
  // Метка «Перенесено» день отгрузки не повторяет: он стоит рядом.
  expect(rows[0].textContent.split("20.12.2026")).toHaveLength(2);
  expect(rows[0].textContent).toContain(t.payments.carried);
  // Жёлтое «Ждём» зовёт к делу, которого нет.
  expect(rows.map((row) => row.className)).toEqual(["pay-row state-waiting", "pay-row state-back"]);
  expect(rows[1].querySelector(".badge")!.className).toBe("badge pay-back");
});

test("окно заказа: возврат сказан, «оплату пока не нашла» не стоит", async () => {
  reads["/payments/order/7"] = { check: back, payments: [] };
  await act(async () => root.render(createElement(OrderPay, { orderId: 7 })));
  expect(text()).toContain(t.payments.goodsBack);
  expect(text()).not.toContain(t.payments.orderPayNone);
  await act(async () => root.unmount());
  root = createRoot(document.body.appendChild(document.createElement("div")));
  reads["/payments/order/7"] = { check: check(1), payments: [] };
  await act(async () => root.render(createElement(OrderPay, { orderId: 7 })));
  expect(text()).toContain(t.payments.orderPayNone);
});

test.each([
  ["остатка в строках нет", null, false],
  ["остаток стоит в строке", "100.000", true],
])("час остатка 1С: %s", async (_, stock, shown) => {
  reads["/orders/7"] = order({ lines_items: [line(stock)] });
  await act(async () =>
    root.render(createElement(OrderWindow, { me, orderId: 7, onClose: () => undefined })),
  );
  expect(text()).toContain("Мак");
  expect(text().includes(t.orders.stockAt("").trim())).toBe(shown);
});
