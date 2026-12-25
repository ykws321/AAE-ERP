// @vitest-environment jsdom
// 1С сменила единицу товара (T62, круг 86): «26 кг» молча становились «26 шт».
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Me } from "./api";
import { wrongLine } from "./orders";
import css from "./sections.css?raw";
import OrderWindow from "./sections/OrderWindow";
import PriceCards from "./sections/PriceCards";
import { leadItem } from "./site";
import { t } from "./strings";
import type { OrderLine, PriceSetup } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

type Body = { lines: { product_id: number; quantity?: string; packs?: string; unit: string }[] };
const net = vi.hoisted(() => ({
  order: {} as object,
  cards: {} as object,
  posts: [] as unknown[],
}));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string, query?: { id?: number }) => {
    if (path.endsWith("/orders/setup")) return Promise.resolve({ price_types: [], reasons: [] });
    if (path.endsWith("/orders/7")) return Promise.resolve(net.order);
    if (path.includes("/orders/clients/")) return Promise.resolve({ frequent: [], items: [] });
    if (path.endsWith("/prices/cards")) return Promise.resolve(net.cards);
    if (path.endsWith("/orders/products") && query?.id === 9)
      return Promise.resolve([
        {
          id: 9,
          code: "P-9",
          name: "Ведро",
          unit: "шт",
          pack_base: null,
          pack_label: "",
          price: "5",
        },
      ]);
    return Promise.resolve([]);
  },
  postJson: async (_path: string, body: Body) => {
    net.posts.push(body);
    return net.order;
  },
}));

const line = (id: number, extra: object = {}) => ({
  ...{ id: id + 500, position: id, product_id: id, code: `P-${id}`, name: `Товар ${id}` },
  ...{ unit: "кг", pack_base: "13.000", pack_label: "13 кг", packs: "2.000", quantity: "26.000" },
  ...{ list_price: "1000.00", price: "1000.00", manual: false, amount: "26000.00", gone: false },
  ...{ missing: false, stock: null, free: null, substitutes: [], price_now: null, ...extra },
});
const moved = { unit_now: "шт" };
const order = (values: object = {}) => ({
  ...{ id: 7, client_id: 3, client_name: "Проба", stage: "draft", docs: "with", note: "" },
  ...{ price_type_id: 1, deferral_days: 0, files: [], history: [], total: "52000.00", checks: [] },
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
const type = (field: HTMLInputElement | HTMLTextAreaElement, value: string) =>
  act(async () => {
    const kind = field instanceof HTMLTextAreaElement ? HTMLTextAreaElement : HTMLInputElement;
    Object.getOwnPropertyDescriptor(kind.prototype, "value")!.set!.call(field, value);
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });
const saved = () => act(async () => void (await vi.advanceTimersByTimeAsync(700)));
const last = () => (net.posts.at(-1) as Body).lines;
const amounts = () => [...document.querySelectorAll<HTMLInputElement>(".stepper input")];
const was = () =>
  [...document.querySelectorAll(".order-line .late-line")].map((o) => o.textContent);

test("поле количества пустое, рядом сказано, сколько было и в чём считают теперь", async () => {
  await open();
  expect(amounts().map((field) => field.value)).toEqual(["", "2"]);
  expect(was()).toEqual([t.orders.wasUnit("26\u00a0кг", "шт")]);
});

test("пока число не введено, правка другого поля оставляет прежние 26 кг", async () => {
  await open();
  await type(amounts()[1], "3");
  await saved();
  expect(last()[0]).toMatchObject({ quantity: "26.000", unit: "кг", packs: undefined });
  // С упаковками уходит и количество, которое видел человек: вес упаковки могли исправить.
  expect(last()[1]).toMatchObject({ packs: "3", quantity: "39.000", unit: "кг" });
});

test("человек ввёл число: оно уходит в новой единице, строка «Было» ушла", async () => {
  await open();
  await type(amounts()[0], "2");
  expect(was()).toEqual([]);
  await saved();
  expect(last()[0]).toMatchObject({ quantity: "2", unit: "шт" });
});

test("замена в другой единице ждёт число от человека", async () => {
  const swap = { product_id: 9, code: "P-9", name: "Ведро", unit: "шт", free: "40" };
  const short = { stock: "5.000", free: "5.000", substitutes: [swap] };
  net.order = order({ lines_items: [line(1, short)] });
  await open();
  await act(async () => document.querySelector<HTMLElement>(".line-demand-swaps button")!.click());
  expect(amounts().map((field) => field.value)).toEqual([""]);
  expect(was()).toEqual([t.orders.wasUnit("26\u00a0кг", "шт")]);
});

test("РОП видит у строки новую единицу, цена ведра названа за кг", async () => {
  net.order = order({ stage: "check", actions: [] });
  await open();
  expect(was()).toEqual([t.orders.unitNow("шт")]);
  const price = document.querySelector(".order-line-price")!.textContent;
  expect(price).toBe(t.orders.pricePer("1\u00a0000\u00a0₸", "кг"));
});

test("длинный заказ: проверка ведёт к строке", () => {
  const rows = (id: number, extra: object) =>
    [1, 2, 3, 4, 5, 6, 7].map((one) =>
      line(one, one === id ? extra : {}),
    ) as unknown as OrderLine[];
  expect(wrongLine("unit_changed", rows(6, moved))?.product_id).toBe(6);
  const half = { unit: "Шт.", quantity: "1.500" };
  expect(wrongLine("whole_pieces", rows(5, half))?.product_id).toBe(5);
  expect(wrongLine("whole_pieces", rows(5, { unit: "шт", quantity: "2.000" }))).toBeUndefined();
  expect(wrongLine("whole_pieces", rows(5, { quantity: "1.500" }))).toBeUndefined();
});

test("техкарта: товар со сменившейся единицей назван отдельно от товара без цены", async () => {
  const row = { product_id: 1, name: "Мука", qty: "0.020", month_qty: "6.080", unit: "шт" };
  const none = { price: null, cost: null, month_sum: null };
  const cost = { unit_cost: "1", unit_other: "0", unit_margin: "1", margin_share: "1" };
  const month = { month_units: "1", month_revenue: "1", month_profit: "1", month_ours: "1" };
  const card = {
    ...{ id: 4, name: "Торт", industry_id: null, industry: "", sale_price: "1500", clients: 0 },
    ...{ units_per_day: "10", other_share: "0", extra_cost: "0", price_type_id: null },
    ...{ price_type: "Опт", updated_at: "2026-12-01", segment_month: "0", ...cost, ...month },
    lines: [
      { ...row, ...none, unit_now: "кг" },
      { ...row, ...none, product_id: 2, name: "Соль" },
    ],
    missing: 2,
  };
  net.cards = { items: [card], can_edit: true };
  const setup = { industries: [], price_types: [], groups: [] } as unknown as PriceSetup;
  await act(async () => root.render(createElement(PriceCards, { setup })));
  const notes = [...document.querySelectorAll(".notice-warn")].map((one) => one.textContent);
  expect(notes).toEqual([t.priceCards.missing(1), t.priceCards.moved(1)]);
  expect(document.body.textContent).toContain(t.priceCards.unitNow("кг"));
  const change = [...document.querySelectorAll("button")].find((b) => b.textContent === t.priceCards.change)!; // prettier-ignore
  await act(async () => change.click());
  const fields = [...document.querySelectorAll<HTMLInputElement>(".price-card-lines input")];
  expect(fields.map((field) => field.value)).toEqual(["", "0,02"]);
  // «Было» стоит под названием: в столбце единицы 32 px оно заходило на крестик.
  const under = () => [...document.querySelectorAll(".price-card-name .late-line")].map((one) => one.textContent); // prettier-ignore
  expect(under()).toEqual([t.priceCards.was("0,02\u00a0шт")]);
  expect(document.querySelector(".price-card-lines li > small")!.textContent).toBe("кг");
  await type(fields[0], "0,5");
  expect(under()).toEqual([]);
  // Рецепт на 40 изделий: под каждой строкой — сколько выходит на 1, граммами (круг 116).
  const batch = document.querySelector<HTMLInputElement>('.price-part input[type="number"]')!;
  expect([batch.value, batch.min, batch.required]).toEqual(["1", "1", true]);
  await type(batch, "40");
  const per = [...document.querySelectorAll(".price-card-name .num")].map((one) => one.textContent);
  expect(per).toEqual(["12,5\u00a0г", "0,0005\u00a0шт"].map(t.priceCards.perItem));
  expect(document.querySelector(".price-card")!.textContent).not.toContain("рецепте");
});

test("цвет предупреждения в строке заказа не перебит серым", () => {
  const rules = [...css.matchAll(/([^{}]+)\{([^{}]*)\}/g)];
  const probe = document.body.appendChild(document.createElement("span"));
  probe.className = "order-line-name";
  const small = probe.appendChild(document.createElement("small"));
  const coloured = () =>
    rules.filter(([, names, body]) => {
      const list = names.replace(/\/\*[\s\S]*?\*\//g, "").trim();
      return /(^|[^-])color:/.test(body) && !list.startsWith("@") && small.matches(list);
    }).length;
  expect(coloured()).toBe(1); // обычная справка — серая
  small.className = "late-line";
  expect(coloured()).toBe(1); // только правило .late-line
});

test("заявка с сайта называет тару и вес", () => {
  const item = { id: "a", name: "Глазурь", qty: 2 };
  expect(leadItem({ ...item, pack: "мешок", kg: 25 })).toBe(
    "Глазурь\u00a0×\u00a02 (мешок 25\u00a0кг)",
  );
  expect(leadItem({ ...item, pack: "", kg: 0.5 })).toBe("Глазурь\u00a0×\u00a02 (0,5\u00a0кг)");
  expect(leadItem(item)).toBe("Глазурь\u00a0×\u00a02"); // заявка до круга 86
});
