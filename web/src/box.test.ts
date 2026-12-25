// Склад узнаёт, что заказ изменили или отменили, а менеджер — что товар больше не держат (T62,
// круг 90, D-306, D-307).
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ApiError } from "./api";
import type { Me } from "./api";
import { formatMoment } from "./format";
import { readBox } from "./outbox";
import { boxNote, holdNote, stageHint } from "./orders";
import { t } from "./strings";
import type { Order } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const b = t.orders.box;
const a = t.orders.actions;
const AT = "2026-12-24T17:02:00Z";
const move = { code: "A1", name: "Соль", unit: "кг", quantity: "-40.000", pack: "10.000" };
const old = { at: AT, apart_at: null as string | null, moves: [move] };
const line = {
  ...{ id: 1, position: 1, product_id: 11, code: "A1", name: "Соль", unit: "кг", packs: null },
  ...{ quantity: "20.000", price: null, amount: null, missing: false, missing_note: "" },
  ...{ stock: null, free: null, unit_now: "", purchase_received: null, purchase_ordered_at: null },
};
// Заказ глазами кладовщика: сумм нет.
const base = {
  ...{ id: 7, client_id: 3, client_name: "Проба", stage: "reserve", docs: "with", note: "" },
  ...{ deferral_days: 0, checks: [], files: [], history: [], total: null, paid_at: null },
  ...{ packed_at: null, onec_sale: null, updated_at: AT, changed_at: AT, box: old },
  ...{ reserve_released: false, reserved_until: null, shipped: false, due_on: null },
  actions: ["pack", "missing", "picking"],
  lines_items: [line],
};
type Part = Record<string, unknown>;
const make = (part: Part = {}) => ({ ...base, ...part }) as unknown as Order;

let order: Order = make();
let refuse: (string | ApiError)[] = [];
let queue: Part = {};
const posts: [string, unknown][] = [];
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) =>
    Promise.resolve(
      path.endsWith("/stock/orders")
        ? { items: [], counts: { pick: 0, packed: 0, ship: 0, done: 0, ...queue } }
        : path.endsWith("/orders/7")
          ? order
          : { price_types: [] },
    ),
  postJson: (path: string, body: unknown) => {
    posts.push([path, body]);
    const code = refuse.shift();
    if (!code) return Promise.resolve(order);
    return Promise.reject(typeof code === "string" ? new ApiError(409, code) : code);
  },
}));

let root: Root | null = null;
beforeEach(() => {
  Element.prototype.scrollIntoView = () => undefined;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
});
afterEach(async () => {
  await act(async () => root?.unmount());
  root = null;
  document.body.innerHTML = "";
  localStorage.clear();
  posts.length = 0;
  refuse = [];
  queue = {};
});

const text = () => document.body.textContent ?? "";
const buttons = () => [...document.querySelectorAll("button")];
const labels = () => buttons().map((item) => item.textContent);
const main = () => document.querySelector("dialog .primary")?.textContent;

async function open(part: Part, rights = ["orders.ship"]) {
  order = make(part);
  const { default: OrderWindow } = await import("./sections/OrderWindow");
  const me = { id: 5, actions: rights, menu: ["orders"] } as unknown as Me;
  root = createRoot(document.body.appendChild(document.createElement("div")));
  await act(async () =>
    root!.render(createElement(OrderWindow, { me, orderId: 7, onClose: () => undefined })),
  );
}
async function press(label: string) {
  await act(async () => {
    buttons()
      .find((item) => item.textContent === label)!
      .click();
  });
}

test("коробка на прежний состав: что выложить и что доложить, в упаковках", () => {
  const more = { ...move, name: "Сахар", quantity: "2.500" };
  const loose = { ...move, name: "Мак", quantity: "-3.000", pack: "" };
  const note = boxNote(make({ box: { ...old, moves: [move, more, loose] } }))!;
  expect(note.title).toBe(b.repack);
  expect(note.moves).toEqual([
    "Выложить: Соль\u00a0— 4 × 10\u00a0кг = 40\u00a0кг",
    "Доложить: Сахар\u00a0— 2,5\u00a0кг",
    "Выложить: Мак\u00a0— 3\u00a0кг",
  ]);
  expect(boxNote(make({ box: { ...old, moves: [] } }))).toEqual({ title: b.same, moves: [] });
});

test.each([
  [{ stage: "cancelled" }, b.cancelled],
  [{ stage: "cancelled", box: { ...old, apart_at: AT } }, b.apart(formatMoment(AT))],
  [{ stage: "draft" }, b.waits],
  [{ stage: "check" }, b.waits],
  [{ box: null }, b.sheet(formatMoment(AT))],
])("запись о коробке %#", (part, title) => {
  expect(boxNote(make(part))).toEqual({ title, moves: [] });
});

test("говорить не о чем: состав не меняли, или собирать уже нечего", () => {
  expect(boxNote(make({ box: null, changed_at: null }))).toBeNull();
  expect(boxNote(make({ box: null, actions: ["unpack"] }))).toBeNull();
});

test("резерв снят или коробка стоит дольше срока — тому, кто продлевает", () => {
  const past = "2026-01-01T00:00:00Z";
  const late = { actions: ["extend"], reserved_until: past, packed_at: AT };
  expect(holdNote(make({ actions: ["extend"], reserve_released: true }))).toBe(
    t.orders.hold.released,
  );
  expect(holdNote(make(late))).toBe(t.orders.hold.box);
  expect(holdNote(make({ ...late, packed_at: null }))).toBe("");
  expect(holdNote(make({ ...late, paid_at: AT }))).toBe("");
  expect(holdNote(make({ ...late, reserved_until: "2999-01-01T00:00:00Z" }))).toBe("");
  expect(holdNote(make({ ...late, actions: [], reserve_released: true }))).toBe("");
});

test("подсказка этапа говорит кладовщику о его деле", () => {
  const s = t.orders.storeHint;
  expect(stageHint(make())).toBe(s.pick);
  expect(stageHint(make({ stage: "payment", packed_at: AT }))).toBe(s.packed);
  expect(stageHint(make({ stage: "payment", packed_at: AT, shipped: true }))).toBe(s.shipped);
  expect(stageHint(make({ total: "5.00" }))).toBe(t.orderStageHints.reserve);
  // «Товар в резерве» рядом с «Резерв снят» — неправда.
  expect(stageHint(make({ total: "5.00", reserve_released: true }))).toBe(t.orders.hold.papers);
  expect(stageHint(make({ stage: "shipment" }))).toBe(t.orderStageHints.shipment);
});

test("«Собран» уходит с составом, который человек видел", async () => {
  await open({});
  expect(text()).toContain(b.repack);
  await press(a.pack);
  expect(posts).toEqual([["/api/v1/orders/7/packed", { packed: true, seen: AT }]]);
});

test("«было — стало» читает тот, кто правит документы, а склад — что переложить", async () => {
  const cut = { product: "Соль", unit: "кг", was: "60.000", now: "20.000" };
  const history = [
    { action: "orders.line_reduced", actor: "Дана", at: AT, times: 1, total: null, cut },
  ];
  const file = {
    ...{ id: 1, kind: "waybill", name: "Накладная 1.pdf", size: 9, added_by: "Бухгалтер" },
    ...{ added_at: "2026-12-24T01:00:00Z", sent_by: "", sent_at: null, state: "", outdated: true },
  };
  const files = [file];
  await open({ history, files });
  expect(text()).toContain(b.repack);
  expect(text()).not.toContain(t.orders.changed.title);
  await act(async () => root!.unmount());
  document.body.innerHTML = "";
  await open({ history, files, total: "5.00", actions: [] }, ["orders.work"]);
  expect(text()).toContain(t.orders.changed.title);
});

test("состав не меняли — отметка говорит и это", async () => {
  await open({ changed_at: null, box: null });
  await press(a.pack);
  expect(posts[0][1]).toEqual({ packed: true, seen: "none" });
});

test("состав сменили под рукой: окно показывает свежий и просит сверить", async () => {
  await open({ box: null, changed_at: null });
  expect(text()).not.toContain(b.repack);
  refuse = ["lines_changed"];
  order = make();
  await press(a.pack);
  expect(text()).toContain(t.errors.lines_changed);
  expect(text()).toContain(b.repack);
});

test("связи нет: отметка ждёт в очереди вместе с составом, запись о коробке больше не просит", async () => {
  await open({});
  refuse = [new ApiError(0, "network")];
  await press(a.pack);
  const { marks } = readBox(localStorage);
  expect(marks.map((mark) => mark.body)).toEqual([{ packed: true, seen: AT }]);
  expect(labels()).toContain(a.unpack);
  expect(text()).not.toContain(b.repack);
});

test("отменённый заказ: главная кнопка «Разобрали», ошибся — вернул", async () => {
  await open({ stage: "cancelled", actions: ["apart"], cancel_reason: "price", cancel_note: "" });
  expect(main()).toBe(a.apart);
  await press(a.apart);
  expect(posts.pop()).toEqual(["/api/v1/orders/7/apart", { done: true }]);
  await act(async () => root!.unmount());
  document.body.innerHTML = "";
  await open({ stage: "cancelled", actions: ["apart_back"], cancel_reason: "price" });
  await press(a.apart_back);
  expect(posts.pop()).toEqual(["/api/v1/orders/7/apart", { done: false }]);
});

test("менеджеру — запись о резерве с кнопкой, и второй такой кнопки в окне нет", async () => {
  const mine = { total: "5.00", box: old, actions: ["extend", "cancel"], reserve_released: true };
  await open(mine, ["orders.work"]);
  expect(text()).toContain(t.orders.hold.released);
  expect(text()).not.toContain(b.repack); // коробку перекладывает склад
  expect(labels().filter((label) => label === a.extend)).toHaveLength(1);
  refuse = ["stock_taken"];
  await press(a.extend);
  expect(posts.pop()?.[0]).toBe("/api/v1/orders/7/reserve");
  expect(text()).toContain(t.errors.stock_taken);
});

test("«Разобрать» стоит в ряду, только когда есть что разбирать", async () => {
  const { default: Stock } = await import("./sections/Stock");
  const { ViewsSlot } = await import("./nav");
  const seen: string[][] = [];
  const show = async () => {
    const me = { id: 5, actions: ["orders.ship"], menu: ["stock"] } as unknown as Me;
    root = createRoot(document.body.appendChild(document.createElement("div")));
    const value = (views: { items: { label: string }[] } | null) => {
      if (views) seen.push(views.items.map((item) => item.label));
    };
    await act(async () =>
      root!.render(
        createElement(ViewsSlot.Provider, { value: value as never }, createElement(Stock, { me })),
      ),
    );
  };
  await show();
  expect(seen.at(-1)).not.toContain(t.stock.views.apart);
  await act(async () => root!.unmount());
  queue = { apart: 1 };
  await show();
  expect(seen.at(-1)).toContain(t.stock.views.apart);
});

test("список заказов: метка коробки есть, а у отменённого о ней говорит повод", async () => {
  const { OrderMarks } = await import("./sections/Orders");
  const marks = async (part: object) => {
    const row = { reasons: [], old_box: true, stage: "reserve", missing: 0, ...part };
    root = createRoot(document.body.appendChild(document.createElement("div")));
    await act(async () => root!.render(createElement(OrderMarks, { row: row as never })));
    const found = [...document.querySelectorAll(".badge")].map((item) => item.textContent);
    await act(async () => root!.unmount());
    document.body.innerHTML = "";
    return found;
  };
  expect(await marks({})).toEqual([b.mark]);
  expect(await marks({ old_box: false })).toEqual([]);
  expect(await marks({ stage: "cancelled", reasons: ["take_apart"] })).toEqual([
    t.orderAttention.take_apart,
  ]);
});

test("файлов не видно: складу — про накладную, отделу — про счёт и накладную", async () => {
  await open({ stage: "shipment" });
  expect(text()).toContain(t.orders.noWaybill);
  expect(text()).not.toContain(t.orders.noFiles);
  await act(async () => root?.unmount());
  document.body.innerHTML = "";
  await open({ stage: "shipment", total: "8000.00" });
  expect(text()).toContain(t.orders.noFiles);
  expect(text()).not.toContain(t.orders.noWaybill);
});

test("в отменённый заказ файлов уже не ждут: строки о них нет, накладная 1С видна", async () => {
  await open({ stage: "cancelled", box: null });
  expect(text()).not.toContain(t.orders.files);
  await act(async () => root?.unmount());
  document.body.innerHTML = "";
  const sale = { status: "done", number: "КА-1", error: "", left: true, base: "main" };
  await open({ stage: "cancelled", box: null, total: "8000.00", onec_sale: sale });
  expect(text()).toContain(t.orders.files);
});
