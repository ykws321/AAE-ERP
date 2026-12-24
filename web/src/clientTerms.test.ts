// Условия клиента в карточке (T62, круг 45): при правке пропадал заголовок, и подсказка «в пределах
// этих условий» не говорила, каких.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const orders = {
  ...{
    terms: null,
    rhythm: null,
    orders: [],
    orders_total: 0,
    debt: "0",
    overdue: "0",
    overdue_orders: 0,
  },
  ...{ free_limit: null, can_terms: true, can_order: false },
};
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) =>
    Promise.resolve(path.includes("/clients/") ? orders : { price_types: [] }),
}));

let root: Root;
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});

test("заголовок «Условия клиента» виден и в карточке, и в правке", async () => {
  const { default: OrdersPart } = await import("./sections/OrdersPart");
  root = createRoot(document.body.appendChild(document.createElement("div")));
  const part = createElement(OrdersPart, { clientId: 7, turn: 0, onOpen: () => {} });
  await act(async () => root.render(part));
  const title = () => document.querySelector(".order-terms b")?.textContent;
  expect(title()).toBe(t.orders.terms);
  const edit = [...document.querySelectorAll("button")].find(
    (button) => button.textContent === t.orders.termsSet,
  )!;
  await act(async () => edit.click());
  expect(document.querySelector(".order-terms-form")).not.toBeNull();
  expect(title()).toBe(t.orders.terms);
  expect(document.querySelector(".order-terms small")?.textContent).toBe(t.orders.termsHint);
});
