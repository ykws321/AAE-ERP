// Круг 126 (T62): в 1С 5 типов цен — последний столбец «Товаров» уходил за край экрана.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { Me } from "./api";
import { t } from "./strings";
import Products from "./sections/Products";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let types: string[] = [];
const price = (type: string, value: string, currency = "KZT") => ({ type, value, currency });
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: () =>
    Promise.resolve({
      ...{ total: 2, price_types: types, stock_state: "ready", two_bases: true },
      ...{ stock_at: null, synced_at: null },
      items: [
        {
          ...{ id: 1, code: "1", name: "Какао", article: "", unit: "кг", group_name: "" },
          ...{ pack_size: null, pack_unit: "", other_codes: [], substitutes: [], quality: null },
          ...{ free_without: "5", free_with: "2" },
          prices: [price("Оптовая", "900"), price("Импорт", "23", "USD")],
        },
        {
          ...{ id: 2, code: "2", name: "Соль", article: "", unit: "кг", group_name: "" },
          ...{ pack_size: null, pack_unit: "", other_codes: [], substitutes: [], quality: null },
          ...{ free_without: "5", free_with: "2", prices: [] },
        },
      ],
    }),
}));

let root: Root;
const texts = (selector: string) =>
  [...document.querySelectorAll(selector)].map((item) => item.textContent);
const open = async (names: string[]) => {
  types = names;
  const me = { actions: [], menu: [] } as unknown as Me;
  await act(async () => root.render(createElement(Products, { me })));
};

beforeEach(() => {
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});

it("5 типов цен: 1 столбец «Цены», у каждой цены имя типа, пустых строк нет", async () => {
  await open(["Импорт", "Оптовая", "Плановая", "Приходная", "Розничная"]);
  const heads = texts("[role=columnheader]");
  expect(heads.at(-1)).toBe(t.products.columns.prices);
  expect(heads).not.toContain("Розничная");
  expect(texts(".price-line")).toEqual(["Оптовая900\u00a0₸", "Импорт23\u00a0$"]);
  expect(texts(".cell-prices")[1]).toBe(t.products.noPrice); // у товара нет ни 1 цены
  expect(document.querySelector(".cell-price")).toBeNull();
});

it("4 типа цен: столбец на каждый тип, как раньше", async () => {
  await open(["Оптовая", "Плановая", "Приходная", "Розничная"]);
  expect(texts("[role=columnheader]").slice(-4)).toEqual([
    "Оптовая",
    "Плановая",
    "Приходная",
    "Розничная",
  ]);
  expect(document.querySelectorAll(".cell-price")).toHaveLength(8);
  expect(document.querySelector(".cell-prices")).toBeNull();
});
