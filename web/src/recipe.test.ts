// @vitest-environment jsdom
// Техкарта на экране (T62, круг 116): рецепт вводят на весь замес, карточка пишет расход на
// 1 изделие, малый — граммами. Раньше 1,4 г на булочку в расчёте становились 1 г.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import PriceCards from "./sections/PriceCards";
import { t } from "./strings";
import type { PriceSetup } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const c = t.priceCards;
const net = vi.hoisted(() => ({ cards: [] as object[], posts: [] as [string, unknown][] }));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: () => Promise.resolve({ items: net.cards, can_edit: true }),
  postJson: (path: string, body: unknown) => {
    net.posts.push([path, body]);
    return Promise.resolve({ items: net.cards, can_edit: true });
  },
}));

const line = {
  ...{ product_id: 5, name: "Мак", unit: "кг", qty: "0.14", unit_qty: "0.001400" },
  ...{ price: "3100", cost: "4.34", month_qty: "17.024", month_sum: "52774.40" },
};
const card = (more: object = {}) => ({
  ...{ id: 4, name: "Булочка", industry_id: null, industry: "", sale_price: "250", clients: 0 },
  ...{ units_per_day: "400", other_share: "0", price_type_id: null, price_type: "Опт" },
  ...{ batch: 100, extra_cost: "2000.00", unit_extra: "20.00", missing: 0, unit_other: "0" },
  ...{ unit_cost: "24.34", unit_margin: "225.66", margin_share: "90.3", month_units: "12160" },
  ...{ month_revenue: "1", month_profit: "1", month_ours: "1", segment_month: "0" },
  ...{ updated_at: "2026-12-01", lines: [line], ...more },
});

let root: Root;
beforeEach(() => {
  Object.assign(net, { cards: [card()], posts: [] });
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
    this.dispatchEvent(new Event("close"));
  };
  Element.prototype.scrollIntoView = () => undefined;
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});
async function open() {
  const setup = { industries: [], price_types: [], groups: [] } as unknown as PriceSetup;
  await act(async () => root.render(createElement(PriceCards, { setup })));
}
const shown = () => document.querySelector(".price-card")!.textContent!;

test("карточка: расход на 1 изделие граммами, сырьё не от нас — тоже на 1 изделие", async () => {
  await open();
  expect(shown()).toContain(c.batchText(100));
  expect(document.querySelector("td[data-label]")!.textContent).toBe("1,4\u00a0г");
  expect(shown()).toContain(c.extraText("20\u00a0₸"));
  expect(shown()).not.toContain("2\u00a0000\u00a0₸");
});

test("рецепт на 1 изделие: слов о рецепте в карточке нет", async () => {
  net.cards = [card({ batch: 1 })];
  await open();
  expect(shown()).not.toContain(c.batchText(1));
});

test("окно: размер рецепта меняют, подсказка под товаром идёт за ним, запись его несёт", async () => {
  await open();
  const press = (name: string) =>
    act(async () =>
      [...document.querySelectorAll("button")].find((b) => b.textContent === name)!.click(),
    );
  await press(c.change);
  const batch = document.querySelector<HTMLInputElement>('dialog input[type="number"]')!;
  expect(batch.value).toBe("100");
  const hint = () => document.querySelector(".price-card-name small")!.textContent;
  expect(hint()).toBe(c.perItem("1,4\u00a0г"));
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(batch, "50");
    batch.dispatchEvent(new Event("input", { bubbles: true }));
  });
  expect(hint()).toBe(c.perItem("2,8\u00a0г"));
  await press(t.save);
  expect(net.posts).toEqual([
    ["/api/v1/prices/cards/4", expect.objectContaining({ batch: 50, extra_cost: "2000" })],
  ]);
});
