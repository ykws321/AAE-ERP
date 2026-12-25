// Закуп (T62, круг 74): экран закупщика, правка срока поставки и метки заказа, чей товар едет.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { DOT } from "./format";
import { MenuCodes, OpenSection } from "./nav";
import { supplyOf } from "./orders";
import { t } from "./strings";
import type { OrderRow, PurchaseTask, Supply } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let tasks: PurchaseTask[] = [];
const posts: [string, unknown][] = [];
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: () => Promise.resolve(tasks),
  postJson: (path: string, body: unknown) => {
    posts.push([path, body]);
    return Promise.resolve({});
  },
}));

let root: Root;
beforeEach(() => {
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  posts.length = 0;
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});

const task: PurchaseTask = {
  ...{ order_id: 7, line_id: 70, client: "Проба", docs: "with", product_id: 1, product: "Мак" },
  ...{ code: "P-1", unit: "кг", quantity: "3.000", missing_at: null, missing_by: "" },
  ...{ missing_note: "", ordered_at: null, ordered_by: "", note: "" },
};
const text = () => document.body.textContent ?? "";
async function press(name: string) {
  const button = [...document.querySelectorAll("button")].find((one) => one.textContent === name);
  await act(async () => button!.click());
}

async function block() {
  const { PurchaseBlock } = await import("./sections/Demand");
  const parts = { turn: 0, onChanged: () => undefined, onOpen: () => undefined };
  await act(async () => root.render(createElement(PurchaseBlock, parts)));
}

test("не заказан: «Заказали у поставщика» пишет отметку, правки ещё нет", async () => {
  tasks = [task];
  await block();
  expect(text()).not.toContain(t.demand.purchaseEdit);
  await press(t.demand.purchaseDone);
  await act(async () => document.querySelector("form")!.requestSubmit());
  expect(posts).toEqual([["/api/v1/orders/7/purchase-ordered", { line_id: 70, note: "" }]]);
});

test("заказан: заметка открывается с прежним текстом, срок меняется, отметка снимается", async () => {
  tasks = [{ ...task, ordered_at: "2026-12-20T05:00:00Z", note: "придёт 28.12" }];
  await block();
  await press(t.demand.purchaseEdit);
  expect(document.querySelector("textarea")!.value).toBe("придёт 28.12");
  await act(async () => document.querySelector("form")!.requestSubmit());
  await press(t.demand.purchaseEdit);
  await press(t.demand.purchaseUndo);
  const path = "/api/v1/orders/7/purchase-change";
  expect(posts).toEqual([
    [path, { line_id: 70, note: "придёт 28.12", ordered: true }],
    [path, { line_id: 70, note: "придёт 28.12", ordered: false }],
  ]);
});

const buy = {
  ...{ product_id: 1, product: "Мак", unit: "кг", order_qty: "36", stock_qty: "0.000" },
  ...{ week_qty: "6.7", signal: "up" },
};
async function buyBlock(count: number, stock: string | null = "0.000") {
  const { BuyBlock } = await import("./sections/Demand");
  const open = vi.fn();
  const rows = count ? [{ ...buy, stock_qty: stock }] : [];
  const body = createElement(BuyBlock, { buy: { count, rows } });
  await act(async () =>
    root.render(
      createElement(
        OpenSection.Provider,
        { value: open },
        createElement(MenuCodes, { value: ["reports"] }, body),
      ),
    ),
  );
  return open;
}

test("что закупить: товар, сколько и почему, кнопка ведёт ко всем", async () => {
  const open = await buyBlock(12);
  expect(document.querySelector("li > b")!.textContent).toBe("36\u00a0кг");
  expect(text()).toContain(`остаток в\u00a01С 0\u00a0кг${DOT}спрос 6,7\u00a0кг в\u00a0неделю`);
  await press(t.demand.buyAll(12));
  expect(open).toHaveBeenCalledWith("reports", "purchase");
  // Остаток неизвестен — это не ноль: про него молчим.
  await buyBlock(1, null);
  expect(text()).not.toContain("остаток");
  expect(text()).toContain(t.day.openPurchase);
  await buyBlock(0);
  expect(text()).toContain(t.demand.buyNone);
});

const line = { id: 1, missing: true, purchase_ordered_at: null, purchase_received: null };
const sent = { ...line, id: 2, purchase_ordered_at: "2026-12-20T05:00:00Z" };
const came = { ...sent, id: 3, purchase_received: { day: "2026-12-23", number: "1" } };
test.each<[string, Parameters<typeof supplyOf>[0], number[], Supply]>([
  ["всё на месте", [{ ...line, missing: false }], [], ""],
  ["не заказан", [line, came], [], "wait"],
  ["едет", [sent, came], [], "ordered"],
  ["пришёл", [came], [], "came"],
  ["отметка ждёт связи", [came], [3], "wait"],
])("состояние товара: %s", (_, lines, waiting, answer) => {
  expect(supplyOf(lines, new Set(waiting))).toBe(answer);
});

test.each<[Supply, string[], string, boolean]>([
  ["wait", ["missing"], t.orderAttention.missing, true],
  ["ordered", ["missing"], t.orders.supply.ordered, false],
  ["came", ["missing"], t.orders.supply.came, false],
  ["wait", [], t.orders.missingCount(1), true],
  ["came", [], t.orders.supply.came, false],
])("метка заказа: %s %j", async (supply, reasons, label, red) => {
  const { OrderMarks } = await import("./sections/Orders");
  const row = { ...{ stage: "shipment", due_on: null, missing: 1 }, supply, reasons };
  const parts = { row: row as unknown as OrderRow };
  await act(async () => root.render(createElement(OrderMarks, parts)));
  const badges = [...document.querySelectorAll(".badge")];
  expect(badges.map((badge) => badge.textContent)).toEqual([label]);
  expect(badges[0].classList.contains("status-refused")).toBe(red);
});

test.each<[string | null | undefined, string[], boolean]>([
  ["20000.00", ["остаток 20 000 ₸", "оплата до 07.01.2026"], true],
  ["0.00", ["платить нечего"], false], // вернул товар: ждать оплату не о чем
  [null, ["оплата до 07.01.2026"], true],
  [undefined, ["оплата до 07.01.2026"], true], // открытая вкладка со старым ответом сервера
])("метка остатка в списке заказов (T78): %s", async (left_sum, labels, red) => {
  const { OrderMarks } = await import("./sections/Orders");
  const row = { ...{ stage: "payment", due_on: "2026-01-07", missing: 0 }, reasons: [], left_sum };
  const parts = { row: row as unknown as OrderRow };
  await act(async () => root.render(createElement(OrderMarks, parts)));
  const badges = [...document.querySelectorAll(".badge")];
  expect(badges.map((badge) => badge.textContent.replaceAll("\u00a0", " "))).toEqual(labels);
  expect(badges.at(-1)!.classList.contains("status-refused")).toBe(red);
});

test("заказ закрыт по возврату, а склад срока оплаты не видит (круг 98)", async () => {
  const { OrderMarks } = await import("./sections/Orders");
  const marks = async (extra: object) => {
    const row = { stage: "payment", due_on: "2026-01-07", missing: 0, reasons: [], ...extra };
    await act(async () =>
      root.render(createElement(OrderMarks, { row: row as unknown as OrderRow })),
    );
    return [...document.querySelectorAll(".badge")].map((badge) => badge.textContent);
  };
  expect(await marks({ stage: "closed", total: "700.00", left_sum: "0.00" })).toEqual([
    t.orders.goodsBack,
  ]);
  expect(await marks({ total: "700.00", left_sum: null })).toHaveLength(1);
  // Сумм склад не видит: красное «оплата до…» стояло у него и там, где долга нет.
  expect(await marks({ total: null, left_sum: null })).toEqual([]);
});

test("товар едет, а другая причина остаётся своей и красной", async () => {
  const { OrderMarks } = await import("./sections/Orders");
  const row = { ...{ stage: "shipment", due_on: null, missing: 1 }, supply: "ordered" };
  const parts = { row: { ...row, reasons: ["returned", "missing"] } as unknown as OrderRow };
  await act(async () => root.render(createElement(OrderMarks, parts)));
  const badges = [...document.querySelectorAll(".badge")];
  expect(
    badges.map((item) => [item.textContent, item.classList.contains("status-refused")]),
  ).toEqual([
    [t.orderAttention.returned, true],
    [t.orders.supply.ordered, false],
  ]);
});
