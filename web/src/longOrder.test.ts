// @vitest-environment jsdom
// Заказ на 120 товаров — 25 экранов прокрутки (T62, круг 67). Проверка писала «Строк без цены: 1»
// и не вела к строке, а число товаров и сумма стояли только внизу.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Me } from "./api";
import { MANY_LINES, wrongLine } from "./orders";
import { t } from "./strings";
import type { OrderLine } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const net = vi.hoisted(() => ({ stage: "draft", count: 40, checks: [] as object[] }));
const line = (id: number, extra = {}) => ({
  ...{ id: id + 500, position: id, product_id: id, code: `P-${id}`, name: `Товар ${id}` },
  ...{ unit: "кг", pack_base: null, pack_label: "", packs: null, quantity: "2.000" },
  ...{ list_price: "10.00", price: "10.00", manual: false, amount: "20.00", gone: false },
  ...{ missing: false, stock: "9.000", free: "9.000", substitutes: [], ...extra },
});
const WRONG: Record<number, object> = {
  12: { gone: true },
  15: { price: null, list_price: null },
  18: { manual: true, price: "7.00" },
  21: { free: "1.000" },
};
const lines = () => Array.from({ length: net.count }, (_, at) => line(at + 1, WRONG[at + 1]));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) => {
    if (path.endsWith("/orders/setup")) return Promise.resolve({ price_types: [], reasons: [] });
    if (path.endsWith("/orders/7"))
      return Promise.resolve({
        ...{ id: 7, client_id: 3, client_name: "Проба", stage: net.stage, docs: "with", note: "" },
        ...{ price_type_id: null, deferral_days: 0, files: [], history: [], total: "800.00" },
        ...{ checks: net.checks, stock_at: "2026-12-18T07:58:00Z", lines_items: lines() },
        actions: net.stage === "draft" ? ["edit"] : [],
      });
    if (path.includes("/orders/clients/")) return Promise.resolve({ frequent: [], items: [] });
    return Promise.resolve([]);
  },
}));

let root: Root;
const seen: string[] = [];
beforeEach(() => {
  Object.assign(net, { stage: "draft", count: 40, checks: [] });
  seen.length = 0;
  Element.prototype.scrollIntoView = function (this: HTMLElement) {
    if (this.dataset.line) seen.push(this.dataset.line);
  };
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
});
async function open() {
  const { default: OrderWindow } = await import("./sections/OrderWindow");
  const me = { menu: ["orders"], actions: [], role: "manager" } as unknown as Me;
  const onClose = () => undefined;
  await act(async () => root.render(createElement(OrderWindow, { me, orderId: 7, onClose })));
}
const text = (query: string) => document.querySelector(query)?.textContent ?? "";
const links = () => [...document.querySelectorAll<HTMLElement>(".order-checks li button.link")];

test.each([
  ["product_gone", "12"],
  ["no_price", "15"],
  ["manual_price", "18"],
  ["stock_short", "21"],
])("проверка «%s» ведёт к своей строке", async (code, id) => {
  net.checks = [
    { code: "no_terms", level: "approval" },
    { code, level: "block", lines: 1 },
  ];
  await open();
  // У проверки не про строку («условия клиента не утверждены») кнопки нет.
  expect(links()).toHaveLength(1);
  expect(links()[0].title).toBe(t.orders.showLineHint(`Товар ${id}`));
  await act(async () => links()[0].click());
  expect(seen).toEqual([id]);
  expect((document.activeElement as HTMLElement).dataset.line).toBe(id);
});

test("отправленный заказ РОП тоже ведёт к строке, а не только черновик", async () => {
  net.stage = "approval";
  net.checks = [{ code: "stock_short", level: "approval", lines: 1 }];
  await open();
  await act(async () => links()[0].click());
  expect(seen).toEqual(["21"]);
});

test.each(["draft", "reserve"])(
  "длинный заказ, этап %s: число товаров и сумма наверху",
  async (stage) => {
    net.stage = stage;
    await open();
    const note = [...document.querySelectorAll("p.muted")].map((one) => one.textContent);
    expect(note.filter((one) => one?.startsWith(t.orders.linesCount(40)))).toHaveLength(1);
    expect(text(".order-props .wide-only")).toContain("800");
  },
);

test("короткий заказ весь на экране: лишних чисел и кнопок в нём нет", async () => {
  net.count = MANY_LINES;
  net.checks = [{ code: "stock_short", level: "approval", lines: 1 }];
  await open();
  expect(document.querySelectorAll(".order-line")).toHaveLength(MANY_LINES);
  expect(document.body.textContent).not.toContain(t.orders.linesCount(MANY_LINES));
  expect(document.body.textContent).toContain("Остатки");
  expect(document.querySelector(".wide-only")).toBeNull();
  const few = [1, 2, 3, 4].map((id) => line(id)) as unknown as OrderLine[];
  const short = line(5, { free: "1.000" }) as unknown as OrderLine;
  expect(wrongLine("stock_short", [...few, short])).toBeUndefined();
  expect(wrongLine("stock_short", [...few, few[0], short])).toBe(short);
  expect(wrongLine("overdue", [...few, few[0], short])).toBeUndefined();
});
