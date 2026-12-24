// Клиент берёт меньше, чем заказал (T62, круг 89, D-304): окно «Уменьшить» в подтверждённом заказе.
// Раньше строку «Товара нет» нельзя было убрать из заказа с документами, а оплаченный заказ —
// ни отгрузить, ни отменить.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Me } from "./api";
import { setAsker } from "./ask";
import { cutsOf, lessPlan, nextFileKind, onecSaleText, stageHint } from "./orders";
import { t } from "./strings";
import type { Order } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const r = t.orders.reduce;
const a = t.orders.actions;
const salt = {
  ...{ id: 1, position: 1, product_id: 11, code: "A1", name: "Соль", unit: "кг", packs: null },
  ...{ quantity: "100.000", price: "200.00", amount: "20000.00", missing: false, missing_note: "" },
  ...{ stock: null, free: null, unit_now: "", purchase_received: null, purchase_ordered_at: null },
};
const glaze = { ...salt, id: 2, position: 2, product_id: 12, code: "A2", name: "Глазурь" };
const paper = {
  ...{ id: 5, kind: "invoice", name: "Счёт 7.pdf", size: 1, added_by: "Бухгалтер", state: "" },
  ...{ added_at: "2026-12-24T05:00:00Z", sent_by: "", sent_at: null, outdated: false },
};
const base = {
  ...{ id: 7, client_id: 3, client_name: "Проба", stage: "documents", docs: "with", note: "" },
  ...{ deferral_days: 0, checks: [], files: [paper], history: [], total: "40000.00" },
  ...{ paid_at: null, packed_at: null, onec_sale: null, updated_at: "2026-12-24T05:00:00Z" },
  actions: ["cancel", "extend", "reduce", "send"],
  lines_items: [salt, glaze],
};
let order: object = base;
const posts: [string, unknown][] = [];
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) =>
    Promise.resolve(
      path.endsWith("/orders/7") ? order : path.includes("/recipients") ? [] : { price_types: [] },
    ),
  postJson: (path: string, body: unknown) => {
    posts.push([path, body]);
    return Promise.resolve(order);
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
  order = base;
  posts.length = 0;
});

async function open(part: object = {}) {
  order = { ...base, ...part };
  const { default: OrderWindow } = await import("./sections/OrderWindow");
  root = createRoot(document.body.appendChild(document.createElement("div")));
  const me = { id: 5, menu: ["orders"], actions: ["orders.work"], role: "manager" };
  const parts = { me: me as unknown as Me, orderId: 7, onClose: () => {} };
  await act(async () => root!.render(createElement(OrderWindow, parts)));
}

const buttons = (text: string) =>
  [...document.querySelectorAll("button")].filter((item) => item.textContent === text);
const press = (text: string, at = 0) => act(async () => buttons(text)[at].click());
const text = () => document.body.textContent ?? "";
async function menu(label: string) {
  if (buttons(label).length === 0) await press(t.shell.moreActions);
  await press(label);
}
const form = () => document.querySelector<HTMLFormElement>("dialog form.form")!;
const field = () => form().querySelector<HTMLInputElement>("input.num")!;
const box = () => form().querySelector<HTMLInputElement>("input[type=checkbox]");
const save = () => form().querySelector<HTMLButtonElement>("button[type=submit]")!;

async function type(value: string) {
  const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
  await act(async () => {
    set.call(field(), value);
    field().dispatchEvent(new Event("input", { bubbles: true }));
  });
}

test("«Уменьшить» стоит у каждой строки, пока сервер разрешает", async () => {
  await open();
  expect(buttons(a.reduce)).toHaveLength(2);
  await act(async () => root!.unmount());
  document.body.innerHTML = "";
  await open({ actions: ["send"] });
  expect(buttons(a.reduce)).toHaveLength(0);
});

test("окно считает остаток и новую сумму до нажатия, а потом пишет число", async () => {
  await open();
  await press(a.reduce, 1);
  expect(text()).toContain(r.now("100\u00a0кг"));
  expect(save().disabled).toBe(true);
  await type("62,5");
  expect(form().textContent).toContain(r.waitQty("37,5\u00a0кг"));
  expect(form().textContent).toContain(r.total("32\u00a0500\u00a0₸"));
  expect(save().textContent).toBe(a.reduce);
  await act(async () => save().click());
  expect(posts).toEqual([
    ["/api/v1/orders/7/reduce", { line_id: 2, quantity: "62.500", wait: false }],
  ]);
});

test.each(["100", "101", "", "много", "1,2345"])(
  "«%s» не меньше заказанного: кнопка ждёт",
  async (value) => {
    await open();
    await press(a.reduce);
    await type(value);
    expect(save().disabled).toBe(true);
    expect(form().textContent).not.toContain(r.more);
  },
);

test("товара нет: окно само предлагает убрать строку и записать ожидание", async () => {
  await open({ lines_items: [{ ...salt, missing: true }, glaze] });
  expect(text()).toContain(t.orders.supplyMine);
  await press(a.reduceMissing);
  expect([field().value, box()!.checked, save().textContent]).toEqual(["0", true, r.remove]);
  await act(async () => save().click());
  expect(posts[0][1]).toEqual({ line_id: 1, quantity: "0.000", wait: true });
});

test("товар в упаковках: рядом с числом стоит, сколько это упаковок", async () => {
  const boxed = { pack_base: "10.000", pack_label: "10\u00a0кг", packs: "10.000" };
  await open({ lines_items: [{ ...salt, ...boxed }, glaze] });
  await press(a.reduce);
  await type("30");
  expect(form().textContent).toContain(t.orders.packsLine("3", "10\u00a0кг", "30", "кг"));
  await type("35");
  expect(form().textContent).toContain(r.partPack("10\u00a0кг"));
  expect(save().disabled).toBe(false);
  await type("0");
  expect(form().textContent).toContain(r.zero);
});

test("товара не хватает: главной кнопки нет, пока менеджер не решил про строку", async () => {
  const main = () => document.querySelector(".order-actions .primary")?.textContent;
  await open();
  expect(main()).toBe(a.send);
  await act(async () => root!.unmount());
  document.body.innerHTML = "";
  const lines_items = [{ ...salt, missing: true }, glaze];
  await open({ lines_items });
  expect(main()).toBeUndefined();
  // Бухгалтер строку не меняет: его шаг прежний.
  await act(async () => root!.unmount());
  document.body.innerHTML = "";
  await open({ lines_items, stage: "reserve", files: [], actions: ["upload", "pay"] });
  expect(main()).toBe(a.upload);
});

test("накладная уже в 1С, а файла ещё нет: окно тоже говорит о новых документах", async () => {
  await open({ files: [], onec_sale: { base: "main", status: "taken", number: "", error: "" } });
  await press(a.reduce);
  await type("50");
  expect(form().textContent).toContain(r.docs);
});

test.each([
  [[paper], "draftDocs"],
  [[], "draft"],
] as const)(
  "возврат в черновик, документов %#: вопрос говорит, что с ними станет",
  async (files, key) => {
    const asked: string[] = [];
    setAsker(async (item) => {
      asked.push(item.text ?? "");
      return false;
    });
    await open({ stage: "reserve", files, actions: ["draft", "reduce"] });
    await menu(a.draft);
    setAsker(null);
    expect(asked).toEqual([t.orders.asks[key].text]);
  },
);

test("список заказов: «Отмена: возврат денег» стоит 1 раз", async () => {
  const { OrderMarks } = await import("./sections/Orders");
  const marks = async (part: object) => {
    const box = document.body.appendChild(document.createElement("div"));
    const row = { reasons: [], refund_asked: true, stage: "shipment", missing: 0, ...part };
    const own = createRoot(box);
    await act(async () => own.render(createElement(OrderMarks, { row: row as never })));
    const text = [...box.querySelectorAll(".badge")].map((item) => item.textContent);
    await act(async () => own.unmount());
    return text;
  };
  expect(await marks({})).toEqual([t.orders.refundMark]);
  expect(await marks({ reasons: ["refund"] })).toEqual([t.orderAttention.refund]);
  expect(await marks({ refund_asked: false })).toEqual([]);
});

test("последний товар в ноль не убирают: для этого есть отмена", async () => {
  await open({ lines_items: [salt] });
  await press(a.reduce);
  expect(form().textContent).toContain(t.errors.last_line);
  expect(form().textContent).not.toContain(r.zero);
  await type("0");
  expect(save().disabled).toBe(true);
});

test("единица сменилась в 1С: ждать остаток в прежней нельзя", async () => {
  await open({ lines_items: [{ ...salt, missing: true, unit_now: "шт" }, glaze] });
  await press(a.reduceMissing);
  expect(box()).toBeNull();
  await act(async () => save().click());
  expect(posts[0][1]).toMatchObject({ wait: false });
});

test("последствия называет только те, что будут", async () => {
  await open({ files: [] });
  await press(a.reduce);
  await type("50");
  expect([...form().querySelectorAll("li")].map((item) => item.textContent)).toEqual([r.more]);
  await act(async () => root!.unmount());
  document.body.innerHTML = "";
  await open({ paid_at: "2026-12-24T05:00:00Z", packed_at: "2026-12-24T06:00:00Z" });
  await press(a.reduce);
  await type("50");
  expect([...form().querySelectorAll("li")].map((item) => item.textContent)).toEqual([
    r.docs,
    r.paid("10\u00a0000\u00a0₸"),
    r.packed,
    r.more,
  ]);
});

test("документ на прежний состав помечен и клиенту не предлагается", async () => {
  await open({ files: [{ ...paper, outdated: true }] });
  expect(text()).toContain(t.orders.fileOld);
  await press(a.send);
  const options = [...document.querySelectorAll("select option")].map((item) => item.textContent);
  expect(options).toContain(t.orders.copy);
  expect(options).not.toContain("Счёт 7.pdf");
});

const paid = { stage: "shipment", files: [], paid_at: "2026-12-24T05:00:00Z" };

test("оплаченный заказ не отменяют сразу: менеджер просит отмену с причиной", async () => {
  await open({ ...paid, actions: ["ask_cancel", "extend", "reduce"] });
  await menu(a.ask_cancel);
  expect(text()).toContain(t.orders.askCancelHint);
  await press(a.ask);
  expect(posts).toEqual([["/api/v1/orders/7/ask-cancel", { reason: "client_refused", note: "" }]]);
});

test("отмену попросили: менеджер видит, чей шаг, и может забрать просьбу", async () => {
  const asked = { refund_asked: true, cancel_reason: "client_refused", cancel_note: "Закрылись" };
  await open({ ...paid, ...asked, actions: ["keep"] });
  expect(text()).toContain(t.orders.refund.waits);
  expect(text()).toContain(t.orders.refund.why(t.orderCancel.client_refused, "Закрылись"));
  expect(document.querySelector(".order-actions .primary")).toBeNull();
  // «Склад собирает заказ» у остановленного заказа — неправда.
  expect(text()).not.toContain(stageHint({ stage: "shipment", due_on: null, left_sum: null }));
  await press(a.keep);
  expect(posts).toEqual([["/api/v1/orders/7/ask-cancel", { asked: false }]]);
});

test("бухгалтер: главный шаг — «Деньги вернули», с вопросом", async () => {
  const asked: string[] = [];
  setAsker(async (item) => {
    asked.push(item.title);
    return true;
  });
  await open({ ...paid, refund_asked: true, actions: ["unpay"] });
  expect(text()).toContain(t.orders.refund.mine);
  const main = document.querySelector<HTMLButtonElement>(".order-actions .primary")!;
  expect(main.textContent).toBe(a.unpayBack);
  await act(async () => main.click());
  // Без просьбы об отмене та же кнопка называется иначе и стоит в меню.
  await act(async () => root!.unmount());
  document.body.innerHTML = "";
  await open({ ...paid, actions: ["upload", "unpay", "picking"] });
  expect(document.querySelector(".order-actions .primary")?.textContent).not.toBe(a.unpay);
  await menu(a.unpay);
  expect(asked).toEqual([t.orders.asks.unpayBack.title, t.orders.asks.unpay.title]);
  expect(posts.map(([path]) => path)).toEqual(Array(2).fill("/api/v1/orders/7/unpaid"));
  setAsker(null);
});

test("бухгалтер видит, что изменилось с прошлого счёта", async () => {
  const cut = { product: "Соль", was: "100.000", now: "60.000", unit: "кг" };
  const event = { action: "orders.line_reduced", actor: "Тимур", cut };
  const history = [
    { ...event, at: "2026-12-24T07:00:00Z", cut: { ...cut, product: "Мёд", now: "0" } },
    { ...event, at: "2026-12-24T06:00:00Z" },
    { ...event, at: "2026-12-24T04:00:00Z", cut: { ...cut, product: "Рис" } },
  ];
  const now = { stage: "reserve", history, files: [{ ...paper, outdated: true }] };
  await open(now);
  const note = document.querySelector("div.order-note")!.textContent ?? "";
  expect(note).toContain(t.orders.changed.title);
  expect(note).toContain(t.orders.changed.cut("Соль", "100\u00a0кг", "60\u00a0кг"));
  expect(note).toContain(t.orders.changed.gone("Мёд", "100\u00a0кг"));
  // Это было до счёта: в нём оно уже учтено.
  expect(note).not.toContain("Рис");
  const names = (part: object) => cutsOf({ ...base, ...now, ...part } as never)?.map((r) => r.at);
  expect(names({})).toEqual(["2026-12-24T06:00:00Z", "2026-12-24T07:00:00Z"]);
  // Новый счёт уже лежит, накладная 1С верна: предупреждать не о чем.
  expect(
    names({
      files: [
        { ...paper, outdated: true },
        { ...paper, id: 6 },
      ],
    }),
  ).toBeUndefined();
  expect(names({ files: [], onec_sale: { old: true } })).toHaveLength(3);
});

test("отмена говорит о накладной, которая останется в 1С", async () => {
  const sale = { base: "main", status: "done", number: "7", posted: true, error: "" };
  await open({ onec_sale: sale });
  await menu(a.cancel);
  expect(text()).toContain(t.orders.cancelWaybill);
});

test("накладная: удалена, осталась после отмены, на прежний состав", () => {
  const s = t.orders.onecSale;
  const sale = { base: "main", status: "done", number: "7", posted: true, error: "" };
  const label = s.label.main;
  const said = (part: object) => onecSaleText({ ...sale, ...part } as never);
  expect(said({ old: true })).toBe(s.old(label, "7"));
  expect(said({ left: true })).toBe(s.left(label, "7"));
  expect(said({ gone: true })).toBe(s.gone(label, "7"));
  expect(said({ old: false, left: false, gone: false })).toBe(s.posted(label, "7"));
});

test("после уменьшения бухгалтер кладёт сначала новый счёт", () => {
  const files = (outdated: boolean) => ({ deferral_days: 0, files: [{ ...paper, outdated }] });
  expect(nextFileKind(files(false) as never)).toBe("waybill");
  expect(nextFileKind(files(true) as never)).toBe("invoice");
});

test("сумма считается до копейки, как на сервере", () => {
  const line = { ...salt, price: "33.33", amount: "3333.00" };
  const now = { lines_items: [line, glaze], total: "23333.00" } as unknown as Order;
  expect(lessPlan(now, line as never, "0,5")).toEqual({
    ...{ left: "0.500", rest: "99.500", none: false, cut: "3316.33", total: "20016.67" },
    packs: null,
  });
});
