// @vitest-environment jsdom
// Строку списка уже закрыл другой человек (T62, круг 55, D-213). Система просила «Обновите экран»,
// а у приложения на телефоне такой кнопки нет. Теперь рядом с отказом стоит «Обновить список».
import { act, createElement } from "react";
import type { ComponentType } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { setAsker } from "./ask";
import { ApiError } from "./api";
import type { Me } from "./api";
import { refusal } from "./hooks";
import { StartView } from "./nav";
import { errorText, t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const AT = "2026-12-01T10:00:00Z";
const product = { id: 9, name: "Мука", unit: "кг" };
const card = (id: number) => ({
  ...{ id, name: "Строка 1", city: "", contact_person: "", activity: "", status: "", note: "" },
  ...{ last_contact_on: null, manager_name: "", owner_name: "", contacts: [] },
});
const rows: Record<string, unknown> = {
  "/demand/waiting": [
    {
      ...{ id: 1, client_id: 3, client: "Строка 1", product, quantity: "5", state: "arrived" },
      ...{ note: "", created_by: "", created_at: AT, arrived_at: AT, dialog_id: null, stock: "9" },
    },
  ],
  "/orders/purchases": [
    {
      ...{
        line_id: 1,
        order_id: 7,
        client: "Строка 1",
        product: "Мука",
        quantity: "5",
        unit: "кг",
      },
      ...{ missing_at: AT, missing_by: "", missing_note: "", ordered_at: null, ordered_by: "" },
      note: "",
    },
  ],
  "/demand/pairs": {
    total: 1,
    items: [{ id: 1, kind: "together", clients: 3, product, other: { id: 8, name: "Строка 1" } }],
  },
  "/clients/pairs": {
    total: 1,
    items: [{ id: 1, reasons: [], score: 1, low: card(3), high: card(4), needs_head: false }],
  },
  "/deals/my-day": {
    ...{ open: 1, later: 0, free: [], overdue: [], leads: [], idle: [], risk: [], due: [] },
    today: [
      {
        ...{ id: 1, deal_id: 1, client: "Строка 1", funnel: "new_client", kind: "call" },
        ...{ title: "", due_at: AT, state: "open", overdue: false, assignee: "" },
      },
    ],
    totals: { free: 0, overdue: 0, today: 1, leads: 0, idle: 0, due: 0, risk: 0 },
  },
};
const empty: Record<string, unknown> = {
  "/demand/pairs": { total: 0, items: [] },
  "/clients/pairs": { total: 0, items: [] },
  "/deals/my-day": {
    ...{
      open: 0,
      later: 0,
      free: [],
      overdue: [],
      today: [],
      leads: [],
      idle: [],
      risk: [],
      due: [],
    },
    totals: { free: 0, overdue: 0, today: 0, leads: 0, idle: 0, due: 0, risk: 0 },
  },
};
let closed = false;
let only = ""; // список, в котором есть строка: в остальных пусто
let answer: Error = new Error("нет связи");
let posts: string[] = [];
let seen: Element[] = []; // к чему прокрутили экран
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  postJson: (path: string) => {
    posts.push(path);
    return Promise.reject(answer);
  },
  getJson: (path: string) => {
    const key = Object.keys(rows).find((end) => path.split("?")[0].endsWith(end));
    const count = (list: string) => (only === list && !closed ? 1 : 0);
    const today = {
      ...{ sales: true, dialogs: null, load: null, approvals: null, agent: null, money: null },
      ...{ exchange: null, risk: null, drafts: null, asks: 0, payments: 0 },
      ...{ arrived: count("/demand/waiting"), purchases: count("/orders/purchases") },
    };
    if (!key) return Promise.resolve(path.endsWith("/today") ? today : []);
    return Promise.resolve(only === key && !closed ? rows[key] : (empty[key] ?? []));
  },
}));

let root: Root;
beforeEach(() => {
  closed = false;
  posts = [];
  seen = [];
  Element.prototype.scrollIntoView = function () {
    seen.push(this);
  };
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  setAsker(async () => true);
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

const me = { menu: [], actions: [], role: "manager" } as unknown as Me;
const button = (label: string) =>
  [...document.querySelectorAll<HTMLElement>("button")].filter((b) => b.textContent === label);
type Load = () => Promise<{ [name: string]: unknown }>;
const day = () => import("./sections/MyDay");
const goods = () => import("./sections/Demand");
const alike = () => import("./sections/Pairs");
// Код отказа, список, экран, компонент и кнопки до записи.
const twice = [t.demand.purchaseDone, t.demand.purchaseDone];
const LISTS: [string, string, Load, string, string[]][] = [
  ["waiting_closed", "/demand/waiting", day, "default", [t.demand.done]],
  ["purchase_closed", "/orders/purchases", day, "default", twice],
  ["task_closed", "/deals/my-day", day, "default", [t.deals.done]],
  ["pair_decided", "/demand/pairs", goods, "PairsView", [t.demand.pairReject]],
  ["pair_closed", "/clients/pairs", alike, "default", [t.pairs.different]],
];

async function press(list: string, load: Load, name: string, labels: string[]) {
  only = list;
  const screen = createElement(
    (await load())[name] as ComponentType<object>,
    {
      ...{ me, head: true, onClose: () => undefined },
    } as object,
  );
  await act(async () => root.render(createElement(StartView, { value: null }, screen)));
  expect(document.body.textContent).toContain("Строка 1");
  for (const label of labels) {
    const found = button(label);
    expect(found.length).toBeGreaterThan(0);
    await act(async () => found[found.length - 1].click());
  }
  expect(posts).toHaveLength(1);
}

test.each(LISTS)(
  "%s: «Обновить список» убирает закрытую строку",
  async (code, list, load, name, way) => {
    answer = new ApiError(409, code);
    await press(list, load, name, way);
    const error = document.querySelector(".error")!;
    expect(error.textContent).toContain(errorText(code));
    closed = true;
    const fresh = error.querySelector<HTMLElement>("button")!;
    expect(fresh.textContent).toBe(t.refreshList);
    await act(async () => fresh.click());
    expect(document.body.textContent).not.toContain("Строка 1");
    expect(document.querySelector(".error")).toBeNull();
    expect(posts).toHaveLength(1);
  },
);

test.each(LISTS)(
  "%s: при другом отказе кнопки обновления нет",
  async (_code, list, load, name, way) => {
    answer = new ApiError(403, "forbidden");
    await press(list, load, name, way);
    const error = document.querySelector(".error")!;
    expect(error.querySelector("button")).toBeNull();
    // Отказ под нижней карточкой не прячется за меню телефона.
    expect(seen).toContain(error);
    expect(button(t.refreshList)).toHaveLength(0);
  },
);

test("отказ помнит место и отличает закрытую строку от прочих", () => {
  const gone = refusal("7", new ApiError(409, "prospect_state"));
  expect(gone).toEqual({ at: "7", text: errorText("prospect_state"), gone: true });
  expect(refusal("7", new ApiError(409, "phone_taken")).gone).toBe(false);
  expect(refusal("7", new Error("нет связи")).gone).toBe(false);
});

test("текст отказа не просит обновить страницу", () => {
  const says = JSON.stringify(t.errors ?? {});
  expect(says.length).toBeGreaterThan(5000);
  expect(says).not.toMatch(/Обновите (экран|страницу)/);
});
