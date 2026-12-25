// @vitest-environment jsdom
// Поиск внутри раздела «Прайс» (T62, круг 108): рубрика в сборке и в индустрии, строка в «Сверке».
// Русскими буквами находится и «Таңғы», слова стоят в любом порядке.
import { act, createElement } from "react";
import type { ReactElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Me } from "./api";
import { StartView } from "./nav";
import { t } from "./strings";
import type { PriceSetup } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const groups = ["Глазурь белая", "Таңғы нан", "Соль"].map((name) => ({ name, count: 1 }));
const setup = {
  ...{ can_edit: true, can_send: false, can_discount: false, can_history: false },
  ...{
    industries: [],
    groups,
    names: {},
    price_types: [{ id: 1, name: "Опт", currency: "KZT" }],
    synced_at: null,
  },
} as PriceSetup;
const line = (id: number, group: string, name: string) => ({
  ...{ id, position: id, group, name, price: "100.00", price_docs: null, pack: "" },
  ...{ status: "question", product: null, candidates: [] },
});
const check = {
  sheet: { file_name: "прайс.xlsx", uploaded_at: "2026-12-25T05:00:00Z", uploaded_by: "" },
  counts: { rows: 3, question: 3 },
  rows: [line(1, "Начинки", "Вишня"), line(2, "Начинки", "Таңғы нан"), line(3, "Соль", "Морская")],
};
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (url: string) => {
    if (url.endsWith("/setup")) return Promise.resolve(setup);
    if (url.endsWith("/hints")) return Promise.resolve({ items: [], running: false, error: "" });
    return Promise.resolve(url.endsWith("/price-check") ? check : []);
  },
  postJson: () => new Promise(() => undefined),
}));

let root: Root;
beforeEach(() => {
  sessionStorage.clear();
  Element.prototype.scrollIntoView = () => undefined;
  HTMLDialogElement.prototype.showModal = () => undefined;
  HTMLDialogElement.prototype.close = () => undefined;
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(() => {
  act(() => root.unmount());
  document.body.replaceChildren();
});

const wait = () => act(async () => new Promise((done) => setTimeout(done, 20)));
async function show(element: ReactElement, view = "") {
  await act(async () => root.render(createElement(StartView, { value: view }, element)));
  await wait();
}
async function type(label: string, value: string) {
  const field = document.querySelector<HTMLInputElement>(`input[aria-label="${label}"]`)!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(field, value);
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });
}
// Какие из названий стоят в списке.
const seen = (list: string, names: string[]) => {
  const rows = [...document.querySelectorAll(`${list} > li`)].map((row) => row.textContent ?? "");
  expect(rows.every((row) => names.some((name) => row.includes(name)))).toBe(true);
  return names.filter((name) => rows.some((row) => row.includes(name)));
};
const GROUPS = groups.map((group) => group.name);
const CASES: [string, string[]][] = [
  ["", GROUPS],
  ["тангы", ["Таңғы нан"]],
  ["белая глаз", ["Глазурь белая"]],
  ["сода", []],
];

test("рубрику находят в сборке прайса", async () => {
  const { default: Prices } = await import("./sections/Prices");
  await show(createElement(Prices, { me: { menu: [], actions: [] } as unknown as Me }), "build");
  for (const [text, found] of CASES) {
    await type(t.prices.groupSearch, text);
    expect(seen(".price-groups ul", GROUPS), text).toEqual(found);
  }
});

test("рубрику находят в окне индустрии", async () => {
  const { default: PriceIndustries } = await import("./sections/PriceIndustries");
  const none = () => undefined;
  await show(createElement(PriceIndustries, { setup, onChanged: none, onReload: none }));
  const add = [...document.querySelectorAll("button")].find((button) =>
    button.textContent?.includes(t.prices.industryNew),
  );
  await act(async () => add!.click());
  for (const [text, found] of CASES) {
    await type(t.prices.groupSearch, text);
    expect(seen(".price-group-list", GROUPS), text).toEqual(found);
  }
});

test("строку «Сверки» находят по названию и по рубрике", async () => {
  const { default: PriceCheck } = await import("./sections/PriceCheck");
  await show(createElement(PriceCheck, { onChanged: () => undefined }));
  const names = ["Вишня", "Таңғы нан", "Морская"];
  const cases: [string, string[]][] = [
    ["", names],
    ["нан тангы", ["Таңғы нан"]],
    ["начинки", ["Вишня", "Таңғы нан"]],
    ["вишня начинки", ["Вишня"]],
    ["соль", ["Морская"]],
    ["сода", []],
  ];
  for (const [text, found] of cases) {
    await type(t.priceCheck.find, text);
    expect(seen(".check-rows", names), text).toEqual(found);
  }
});
