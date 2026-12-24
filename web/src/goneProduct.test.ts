// Товар ушёл из каталога, а строка с ним осталась. Отказ говорил «Уберите строку» и не называл
// какую (T62, круг 60): строка помечена в черновике заказа и в техкарте.
import { act, createElement } from "react";
import type { ReactElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Me } from "./api";
import { t } from "./strings";
import type { PriceSetup } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let swaps = false;
const line = (id: number, name: string, gone: boolean) => ({
  id,
  position: id,
  product_id: id,
  code: `P-${id}`,
  name,
  unit: "кг",
  pack_base: null,
  pack_label: "",
  packs: null,
  quantity: "2.000",
  list_price: "1000.00",
  price: "1000.00",
  manual: false,
  amount: "2000.00",
  gone,
  missing: false,
  stock: "0.000",
  free: "0.000",
  substitutes:
    gone && swaps ? [{ product_id: 9, name: "Соль морская", unit: "кг", free: "8" }] : [],
});
const order = (gone: boolean) => ({
  id: 7,
  client_id: 3,
  client_name: "Проба",
  stage: "draft",
  docs: "with",
  price_type_id: null,
  deferral_days: 0,
  note: "",
  checks: gone ? [{ code: "product_gone", lines: 1, level: "block" }] : [],
  files: [],
  history: [],
  actions: ["edit"],
  lines_items: [line(1, "Глазурь", false), line(2, "Соль", gone)],
});
const card = {
  id: 4,
  name: "Эклер",
  industry_id: null,
  industry: "",
  sale_price: "500.00",
  units_per_day: "100",
  other_share: "0",
  extra_cost: "0",
  price_type_id: null,
  missing: 1,
  lines: [
    {
      product_id: 1,
      name: "Глазурь",
      unit: "кг",
      qty: "0.1",
      month_qty: "1",
      price: "900.00",
      gone: false,
    },
    {
      product_id: 2,
      name: "Соль",
      unit: "кг",
      qty: "0.2",
      month_qty: "1",
      price: null,
      gone: true,
    },
  ],
};
let gone = false;
let refusal = "";

vi.mock("./api", async (load) => {
  const real = await load<typeof import("./api")>();
  return {
    ...real,
    getJson: (path: string) => {
      if (path.endsWith("/orders/setup")) return Promise.resolve({ price_types: [], reasons: [] });
      if (path.endsWith("/orders/7")) return Promise.resolve(order(gone));
      if (path.includes("/orders/clients/")) return Promise.resolve({ frequent: [], items: [] });
      if (path.endsWith("/hints")) return Promise.resolve({ items: [], running: false });
      if (path.endsWith("/cards")) return Promise.resolve({ items: [card], can_edit: true });
      return Promise.resolve([]);
    },
    postJson: () => Promise.reject(new real.ApiError(422, refusal)),
  };
});

let root: Root;
const show = (node: ReactElement) => act(async () => root.render(node));
const rows = (list: string) =>
  [...document.querySelectorAll(`${list} li`)].map((row) => row.querySelector(".gone-product"));

beforeEach(() => {
  Element.prototype.scrollIntoView = () => undefined;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  root = createRoot(document.body.appendChild(document.createElement("div")));
});

afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  gone = false;
  swaps = false;
  refusal = "";
});

async function openOrder() {
  const { default: OrderWindow } = await import("./sections/OrderWindow");
  const me = { menu: ["orders"], actions: [], role: "manager" } as unknown as Me;
  await show(createElement(OrderWindow, { me, orderId: 7, onClose: () => undefined }));
}

test("черновик помечает только строку с ушедшим товаром", async () => {
  gone = true;
  await openOrder();
  const [first, second] = rows(".order-lines");
  expect(first).toBeNull();
  expect(second?.textContent).toContain(t.goneProductHint);
  expect(document.querySelector(".order-checks")?.textContent).toContain(
    t.orderChecks.product_gone({ lines: 1 }),
  );
});

test("у ушедшего товара нет кнопок, на которые сервер откажет, а замена остаётся", async () => {
  gone = true;
  await openOrder();
  const demand = () =>
    [...document.querySelectorAll(".order-lines li")].map((row) =>
      [...row.querySelectorAll(".line-demand button")].map((button) => button.className),
    );
  expect(demand()).toEqual([["ghost compact", "ghost compact"], []]);
  expect(document.querySelectorAll(".order-lines .line-demand")).toHaveLength(1); // пустой полосы нет
  await act(async () => root.render(null));
  swaps = true;
  await openOrder();
  expect(demand()).toEqual([["ghost compact", "ghost compact"], ["chip"]]);
});

test("товар сняли при открытом черновике: отказ приносит пометку", async () => {
  await openOrder();
  expect(rows(".order-lines")).toEqual([null, null]);
  gone = true;
  refusal = "bad_product";
  const more = document.querySelector<HTMLElement>(`button[aria-label="${t.orders.more}"]`);
  await act(async () => more?.click());
  await act(async () => {
    await new Promise((done) => setTimeout(done, 700));
  });
  expect(rows(".order-lines").map(Boolean)).toEqual([false, true]);
  // Набранное человеком остаётся: свежий заказ приносит только пометку.
  expect(document.querySelector<HTMLInputElement>(".order-lines input")?.value).toBe("3");
});

test("техкарта помечает строку с ушедшим товаром", async () => {
  const { default: PriceCards } = await import("./sections/PriceCards");
  const setup = { can_edit: true, industries: [], price_types: [] } as unknown as PriceSetup;
  await show(createElement(PriceCards, { setup }));
  const edit = document.querySelector<HTMLElement>(".price-cards button.ghost");
  await act(async () => edit?.click());
  expect(rows(".price-card-lines").map(Boolean)).toEqual([false, true]);
});

test("индустрия называет рубрику и товар, которых в прайсе больше нет", async () => {
  const { default: PriceIndustries } = await import("./sections/PriceIndustries");
  const row = (id: number, name: string, groups: string[], products: number[]) => ({
    ...{ id, name, keywords: "", groups: ["Начинки", ...groups], products: [5, ...products] },
    ...{ excluded: [], related: [], count: 3, gone_groups: groups, gone_products: products },
  });
  const setup = {
    industries: [row(1, "Кофейни", [], []), row(2, "Кондитеры", ["Глазури"], [6])],
    groups: [{ name: "Начинки", count: 3 }],
    names: { 5: "Соль", 6: "Какао" },
    can_edit: true,
  } as unknown as PriceSetup;
  const none = () => undefined;
  await show(createElement(PriceIndustries, { setup, onChanged: none, onReload: none }));
  const list = [...document.querySelectorAll<HTMLElement>(".file-list .file-row")];
  const said = list.map((item) => item.querySelector(".industry-gone")?.textContent ?? "");
  expect(said).toEqual(["", t.prices.industryGone(1, 1)]);

  await act(async () => list[1].click());
  const marked = (rows: string) =>
    [...document.querySelectorAll(`${rows} li`)].map((item) =>
      Boolean(item.querySelector(".badge")),
    );
  expect(document.querySelector("dialog .notice-warn")?.textContent).toContain(said[1]);
  expect(marked("dialog .price-group-list")).toEqual([true, false]); // ушедшая рубрика первой
  expect(marked("dialog .chips")).toEqual([false, true]);
  // Ушедшую рубрику можно снять: раньше её строки в окне не было.
  const box = document.querySelector<HTMLInputElement>("dialog .price-group-list input")!;
  expect(box.checked).toBe(true);
  await act(async () => box.click());
  expect(box.checked).toBe(false);
});
