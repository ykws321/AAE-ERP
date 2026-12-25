// @vitest-environment jsdom
// У клиента ТОО и ИП (D-331): на кого счёт, накладная и акт, говорит менеджер.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Me } from "./api";
import { ApiError } from "./api";
import { DOT } from "./format";
import { t } from "./strings";
import { setAsker } from "./ask";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const net = vi.hoisted(() => ({
  answers: {} as Record<string, unknown>,
  posts: [] as [string, unknown][],
  after: {} as unknown,
  fail: null as unknown,
}));

vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (url: string) => {
    const found = Object.keys(net.answers).find((part) => url.includes(part));
    return found ? Promise.resolve(net.answers[found]) : new Promise(() => undefined);
  },
  postJson: (url: string, body: unknown) => {
    net.posts.push([url, body]);
    return net.fail ? Promise.reject(net.fail) : Promise.resolve(net.after);
  },
}));

const o = t.orders;
const b = o.onecBuyer;
const ltd = { id: 1, name: "ТОО Проба", bin: "990540000011", picked: false, last: false };
const sole = { id: 2, name: "ИП Проба", bin: "", picked: false, last: false };
const order = {
  ...{ id: 7, client_id: 3, client_name: "Проба", stage: "reserve", docs: "with", note: "" },
  ...{ price_type_id: null, deferral_days: 0, files: [], history: [], total: "800.00" },
  ...{ checks: [], stock_at: null, lines_items: [], paid_at: null },
  ...{ onec_sale: null, onec_sale_second: null, onec_bill: null, onec_buyers: [ltd, sole] },
  ...{ updated_at: "2026-12-25T05:00:00Z", created_at: "2026-12-25T05:00:00Z", ship_to: "" },
  actions: ["onec_bill", "onec_sale", "onec_buyer"],
};
const me = { id: 1, actions: ["orders.work", "orders.onec_sale"], menu: [] } as unknown as Me;

let root: Root;
let box: HTMLElement;

beforeEach(() => {
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  Element.prototype.scrollIntoView = () => undefined;
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
  net.posts = [];
  net.fail = null;
  box = document.createElement("div");
  document.body.append(box);
  root = createRoot(box);
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.replaceChildren();
  setAsker(null);
  vi.unstubAllGlobals();
});

const text = () => document.body.textContent ?? "";
const button = (name: string) =>
  [...document.querySelectorAll("button")].filter((item) => item.textContent?.trim() === name);
const press = (item: Element) => act(async () => (item as HTMLElement).click());

async function openOrder(part: object = {}) {
  net.answers = {
    "/orders/7": { ...order, ...part },
    "/orders/setup": { price_types: [], reasons: [] },
  };
  const { default: OrderWindow } = await import("./sections/OrderWindow");
  await act(async () =>
    root.render(createElement(OrderWindow, { me, orderId: 7, onClose: () => undefined } as never)),
  );
}
// Кнопка действия стоит в полосе окна или в меню «Ещё».
async function step(name: string) {
  if (button(name).length === 0) await press(document.querySelector("[aria-haspopup]")!);
  await press(button(name)[0]);
}
const radios = () => [...document.querySelectorAll<HTMLInputElement>('input[name="onec-buyer"]')];
const save = (name: string) => button(name).at(-1) as HTMLButtonElement;

test.each([
  ["счёт", o.actions.onec_bill, "/onec-bill"],
  ["накладная", o.actions.onec_sale, "/onec-sale"],
])("%s: сначала на кого, потом документ, 1 запросом", async (_, name, path) => {
  await openOrder();
  await step(name);
  expect(text()).toContain(b.title);
  expect(net.posts).toEqual([]);
  // Впервые не отмечен никто: CRM не угадывает.
  expect(radios().map((item) => item.checked)).toEqual([false, false]);
  expect(save(name).disabled).toBe(true);
  expect(text()).toContain(b.bin("990540000011"));
  expect(text()).toContain(b.bin(""));
  // Накладную удаляет только бухгалтерия: окно говорит это вместо второго вопроса.
  expect(text().includes(o.asks.onec_sale.text)).toBe(path === "/onec-sale");
  await press(radios()[1]);
  net.after = { ...order, onec_buyers: [ltd, { ...sole, picked: true }] };
  await press(save(name));
  expect(net.posts).toEqual([[`/api/v1/orders/7${path}`, { buyer_id: 2 }]]);
  expect(radios()).toEqual([]);
  expect(text()).toContain(b.now("ИП Проба"));
});

test("покупатель прошлого заказа отмечен сразу", async () => {
  await openOrder({ onec_buyers: [ltd, { ...sole, last: true }] });
  await step(o.actions.onec_bill);
  expect(radios().map((item) => item.checked)).toEqual([false, true]);
  expect(text()).toContain(b.last);
  expect(save(o.actions.onec_bill).disabled).toBe(false);
});

test("выбор сделан: документ уходит сразу, без второго вопроса", async () => {
  await openOrder({ onec_buyers: [{ ...ltd, picked: true }, sole] });
  net.after = order;
  await step(o.actions.onec_bill);
  expect(net.posts.map(([url]) => url)).toEqual(["/api/v1/orders/7/onec-bill"]);
  expect(radios()).toEqual([]);
});

test("покупатель 1: ни окна, ни строки", async () => {
  await openOrder({ onec_buyers: [], actions: ["onec_bill"] });
  expect(text()).not.toContain(b.none);
  net.after = order;
  await step(o.actions.onec_bill);
  expect(net.posts).toHaveLength(1);
});

test("сменить покупателя: прежний отмечен, сохранить его же нельзя", async () => {
  await openOrder({ onec_buyers: [{ ...ltd, picked: true }, sole] });
  expect(text()).toContain(b.now("ТОО Проба"));
  await press(button(b.change)[0]);
  expect(radios().map((item) => item.checked)).toEqual([true, false]);
  expect(save(b.save).disabled).toBe(true);
  await press(radios()[1]);
  net.fail = new ApiError(409, "onec_buyer_not_allowed");
  await press(save(b.save));
  expect(net.posts[0]).toEqual(["/api/v1/orders/7/onec-buyer", { buyer_id: 2 }]);
  expect(text()).toContain(t.errors.onec_buyer_not_allowed);
});

test("покупателя сменили после счёта: окно говорит, почему счёт снова нужен", async () => {
  const paper = {
    ...{ id: 5, name: "Счёт на оплату 3.pdf", kind: "invoice", added_by: "", sent_by: "" },
    ...{ added_at: "2026-12-25T06:00:00Z", sent_at: null, state: "", outdated: true },
  };
  const event = { action: "orders.onec_buyer_set", actor: "Проба РОП", times: 1, cut: null };
  const history = [
    { ...event, at: "2026-12-25T07:00:00Z" },
    { ...event, at: "2026-12-25T06:30:00Z", actor: "Прошлый выбор" },
    { ...event, at: "2026-12-25T05:00:00Z", actor: "До счёта" },
    { ...event, at: "2026-12-25T07:30:00Z", action: "orders.packed", actor: "Склад" },
  ];
  await openOrder({ files: [paper], history, onec_buyers: [ltd, { ...sole, picked: true }] });
  const notes = [...document.querySelectorAll("div.order-note")];
  const note = notes.map((item) => item.textContent).join();
  expect(note).toContain(o.changed.title);
  expect(note.split(o.changed.buyer)).toHaveLength(2);
  expect(note).toContain("Проба РОП");
  expect(text()).toContain(o.fileOld);
});

test("накладная создана: на кого — видно, кнопки смены нет", async () => {
  await openOrder({ onec_buyers: [{ ...ltd, picked: true }, sole], actions: ["send"] });
  expect(text()).toContain(b.now("ТОО Проба"));
  expect(button(b.change)).toEqual([]);
});

test("не выбран, а менять нельзя: просить человека не о чем", async () => {
  await openOrder({ actions: ["send"] });
  expect(text()).not.toContain(b.none);
});

async function openActs(buyers: object[] | undefined) {
  net.answers = { "/act-state": { in_onec: true, items: [], buyers } };
  const { default: ActPart } = await import("./sections/ActPart");
  await act(async () => root.render(createElement(ActPart, { clientId: 3 })));
}
const send = () =>
  act(async () => {
    const form = document.querySelector("form")!;
    form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
  });

test("акт сверки: юрлицо выбирают, и оно подписано у акта", async () => {
  await openActs([ltd, sole]);
  const list = document.querySelector("select")!;
  expect([list.required, list.value]).toEqual([true, ""]);
  // Номер отличает 2 покупателей с 1 именем; на телефоне слова «БИН или ИИН» его закрывали.
  const names = [...list.options].map((item) => item.text);
  expect(names).toEqual([t.clients.acts.buyerNone, `ТОО Проба${DOT}990540000011`, "ИП Проба"]);
  await act(async () => {
    const set = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value")!.set!;
    set.call(list, "2");
    list.dispatchEvent(new Event("change", { bubbles: true }));
  });
  net.after = {
    ...{ id: 9, start: "2026-01-01", end: "2026-12-25", status: "queued", number: "", error: "" },
    ...{ created_at: "2026-12-25T06:00:00Z", done_at: null, buyer: "ИП Проба" },
  };
  await send();
  expect(net.posts[0][1]).toMatchObject({ buyer_id: 2 });
  expect(document.querySelector(".act-list")!.textContent).toContain("ИП Проба");
});

test.each([[[]], [undefined]])("акт: покупатель 1 — списка нет (%s)", async (buyers) => {
  await openActs(buyers);
  expect(document.querySelector("select")).toBeNull();
  net.after = { id: 9, start: "2026-01-01", end: "2026-12-25", status: "queued", number: "" };
  await send();
  expect(net.posts[0][1]).not.toHaveProperty("buyer_id");
});
