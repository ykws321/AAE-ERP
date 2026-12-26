// Закупочная цена (T93): столбец в «Товарах» есть, в сообщение клиенту её не вставить.
import { act, createElement } from "react";
import type { FunctionComponent } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Me } from "./api";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root;
const price = (type: string, value: string) => ({
  ...{ type, value, currency: "KZT", period: "2026-12-01" },
});
const product = {
  ...{ id: 1, name: "Халва", code: "1", unit: "кг", article: "", group_name: "" },
  ...{ pack_size: null, pack_unit: "", other_codes: [], substitutes: [], quality: null },
  prices: [price("Оптовая", "1000.00"), price("Приходная", "7777.00")],
};
const page = (more: object) => ({
  ...{ total: 1, synced_at: null, items: [product], stock_state: "none" },
  ...{ price_types: ["Оптовая"], two_bases: false, stock_at: null, ...more },
});
const show = async <P extends object>(view: FunctionComponent<P>, props: P, more: object) => {
  const headers = { "content-type": "application/json" };
  vi.stubGlobal("fetch", async (path: string) => {
    const body = path.includes("/products") ? page(more) : { total: 0, items: [] };
    return new Response(JSON.stringify(body), { headers });
  });
  act(() => root.render(createElement(view, props)));
  await act(async () => new Promise((done) => setTimeout(done, 400)));
};

beforeEach(() => {
  HTMLDialogElement.prototype.showModal = function open() {
    this.setAttribute("open", "");
  };
  HTMLDialogElement.prototype.close = () => undefined;
  document.body.innerHTML = '<div id="root"></div>';
  root = createRoot(document.getElementById("root") as HTMLElement);
});
afterEach(() => {
  act(() => root.unmount());
  vi.unstubAllGlobals();
});

test.each([
  [{ cost_types: ["Приходная"] }, ["Оптовая", "Приходная"]],
  [{ cost_types: [] }, ["Оптовая"]],
  // Сервер до обновления такого поля не присылает.
  [{}, ["Оптовая"]],
])("«Товары»: столбцы цен %j", async (more, titles) => {
  const { default: Products } = await import("./sections/Products");
  const me = { actions: [], menu: ["products"] } as unknown as Me;
  await show(Products, { me }, more);
  const cells = [...document.querySelectorAll<HTMLElement>(".row .cell-price")];
  expect(cells.map((cell) => cell.dataset.title)).toEqual(titles);
  expect(document.body.textContent?.includes("777")).toBe(titles.length === 2);
});

test("«Каталог и прайс» в сообщении: закупочного типа в выборе нет", async () => {
  const { default: PriceWindow } = await import("./sections/PriceWindow");
  const props = { dialogId: 1, onInsert: () => undefined, onClose: () => undefined };
  await show(PriceWindow, props, { cost_types: ["Приходная"] });
  const kinds = [...document.querySelectorAll("dialog select option")];
  expect(kinds.map((kind) => kind.textContent)).toEqual(["Оптовая"]);
  expect(document.body.textContent).not.toContain("777");
});

const load = { runs: 0, measured: 0, requests: 0, read_seconds: 0, slowest: null };
const onec = (kinds?: object[]) => ({
  ...{ state: "ok", at: null, interval_minutes: 5, slow_limit: null, day: load, week: load },
  ...{ runs: [], tokens: [], warehouses: [], ...(kinds && { price_types: kinds }) },
});

test("«Консоль» → «1С»: владелец выбирает назначение типа цен", async () => {
  const kinds = [
    { id: 1, name: "Оптовая", use: "sale", prices: 3 },
    { id: 2, name: "Плановая", use: "", prices: 0 },
  ];
  const posts: [string, string][] = [];
  const headers = { "content-type": "application/json" };
  vi.stubGlobal("fetch", async (path: string, options?: RequestInit) => {
    if (options?.method === "POST") posts.push([path, String(options.body)]);
    const after = kinds.map((kind) => (posts.length > 0 ? { ...kind, use: "cost" } : kind));
    return new Response(JSON.stringify(onec(after)), { headers });
  });
  const { default: OnecPart } = await import("./sections/OnecPart");
  act(() => root.render(createElement(OnecPart)));
  await act(async () => new Promise((done) => setTimeout(done, 20)));
  const pick = (name: string) =>
    document.querySelector<HTMLSelectElement>(`select[aria-label="${name}"]`)!;
  const words = (name: string) => [...pick(name).options].map((option) => option.textContent);
  const uses = t.console.onec.priceUses;
  // Назначение выбрано — снять его нельзя. Не выбрано — поле говорит, что тип закрыт.
  expect(words("Оптовая")).toEqual([uses.sale, uses.cost]);
  expect([pick("Плановая").value, words("Плановая")[0]]).toEqual(["", uses[""]]);
  act(() => {
    pick("Плановая").value = "cost";
    pick("Плановая").dispatchEvent(new Event("change", { bubbles: true }));
  });
  await act(async () => new Promise((done) => setTimeout(done, 20)));
  expect(posts).toEqual([["/api/v1/console/onec/price-types/2", '{"use":"cost"}']]);
  expect(pick("Плановая").value).toBe("cost");
});

test("сервер до обновления типов цен не присылает: консоль открывается", async () => {
  const headers = { "content-type": "application/json" };
  vi.stubGlobal("fetch", async () => new Response(JSON.stringify(onec()), { headers }));
  const { default: OnecPart } = await import("./sections/OnecPart");
  act(() => root.render(createElement(OnecPart)));
  await act(async () => new Promise((done) => setTimeout(done, 20)));
  expect(document.body.textContent).toContain(t.console.onec.noPriceTypes);
});
