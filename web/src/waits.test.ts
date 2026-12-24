// @vitest-environment jsdom
// Лист ожидания (D-312, T62, круг 93): менеджер видит, кто и чего ждёт, отвечает клиенту и создаёт
// заказ из записи, закупщик отвечает на спрос.
import { act, createElement } from "react";
import type { ComponentType } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ApiError } from "./api";
import type { Me } from "./api";
import { detailText } from "./audit";
import { MenuCodes, OpenDialog, OpenSection, StartView, ViewsSlot } from "./nav";
import type { SectionViews } from "./nav";
import { t } from "./strings";
import type { RoleDay, SupplyItem, WaitingItem } from "./types";
import { readUndo } from "./undo";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const w = t.waits;
const d = t.demand;
const AT = "2026-12-24T07:00:00Z";
const wait = (id: number, more: Partial<WaitingItem> = {}): WaitingItem => ({
  ...{ id, client_id: id, client: `Клиент ${id}`, product_id: 9, product: "Глазурь", unit: "кг" },
  ...{ quantity: "50.000", docs: "with", order_id: null, order_stage: "", rest: false },
  ...{ state: "waiting", created_at: AT, arrived_at: null, owner: "Тимур", mine: true },
  ...{ can_close: true, free: "0.000", gone: false, supply: "" as const, supply_note: "" },
  ...{ supply_at: null, supply_by: "" },
  ...more,
});
const demand = (id: number, more: Partial<SupplyItem> = {}): SupplyItem => ({
  ...{ product_id: id, product: `Товар ${id}`, code: "1", docs: "with", unit: "кг" },
  ...{ quantity: "80.000", clients: 2, since: AT, supply: "" as const, note: "" },
  ...{ supply_at: null, supply_by: "" },
  ...more,
});

const net = vi.hoisted(() => ({
  gets: [] as [string, Record<string, unknown>][],
  posts: [] as [string, unknown][],
  answers: {} as Record<string, unknown>,
  refuse: null as Error | null,
}));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string, query: Record<string, unknown> = {}) => {
    net.gets.push([path, query]);
    const found = Object.keys(net.answers).find((end) => path.endsWith(end));
    return Promise.resolve(found ? net.answers[found] : { items: [], total: 0, price_types: [] });
  },
  postJson: (path: string, body?: unknown) => {
    net.posts.push([path.replace("/api/v1", ""), body]);
    if (net.refuse) return Promise.reject(net.refuse);
    const found = Object.keys(net.answers).find((end) => `post ${path}`.endsWith(end));
    return Promise.resolve(found ? net.answers[found] : {});
  },
}));

let root: Root;
let views: SectionViews | null = null;
const opened: [string, unknown, unknown][] = [];
const keepViews = (next: SectionViews | null) => void (views = next);
beforeEach(() => {
  Element.prototype.scrollIntoView = () => undefined;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
    this.dispatchEvent(new Event("close"));
  };
  Object.assign(net, { gets: [], posts: [], answers: {}, refuse: null });
  opened.length = 0;
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  localStorage.clear();
  sessionStorage.clear();
});

const text = () => (document.body.textContent ?? "").replaceAll("\u00a0", " ");
const plain = (line: string) => line.replaceAll("\u00a0", " ");
const buttons = (name: string) =>
  [...document.querySelectorAll("button")].filter((item) => item.textContent === name);
const press = (name: string, at = 0) => act(async () => buttons(name)[at].click());
const names = () => [...document.querySelectorAll(".arrived-actions button")].map((b) => b.textContent); // prettier-ignore
const cards = () => [...document.querySelectorAll<HTMLElement>(".arrived-card")];
const late = () => [...document.querySelectorAll("small.late")].map((row) => plain(row.textContent!)); // prettier-ignore

function show(part: unknown, props: object, start: string | null = null) {
  const screen = createElement(part as ComponentType, { key: Math.random(), ...props } as never);
  return act(async () =>
    root.render(
      createElement(
        OpenDialog.Provider,
        { value: (id, line) => void opened.push(["dialog", id, line]) },
        createElement(
          OpenSection.Provider,
          { value: (section, view) => void opened.push(["section", section, view]) },
          createElement(
            StartView.Provider,
            { value: start },
            createElement(
              ViewsSlot.Provider,
              { value: keepViews },
              createElement(MenuCodes.Provider, { value: ["orders"] }, screen),
            ),
          ),
        ),
      ),
    ),
  );
}

const changed = vi.fn();
async function card(row: WaitingItem, more: object = {}) {
  const { WaitCard } = await import("./sections/Waits");
  changed.mockClear();
  const onOpen = (id: number) => void opened.push(["order", id, undefined]);
  await show(WaitCard, { row, canWrite: true, onOpen, onChanged: changed, ...more });
}
async function draft(row: WaitingItem) {
  net.answers["post /api/v1/chat/dialogs"] = { dialog_id: 5 };
  await card(row);
  await press(t.chat.write);
  return plain(String(opened.at(-1)![2]));
}

test("товар пришёл: главный шаг — заказ, рядом «Сообщили» и «Снять»", async () => {
  net.answers["/waiting/4/order"] = { order_id: 341 };
  await card(wait(4, { state: "arrived", arrived_at: AT, free: "120.000" }));
  expect(text()).toContain("свободно 120 кг");
  expect(late()).toEqual([]);
  expect(names()).toEqual([t.chat.write, w.order, d.done, d.cancel]);
  expect(buttons(w.order)[0].className).toContain("primary");
  await press(w.order);
  expect(net.posts).toEqual([["/demand/waiting/4/order", undefined]]);
  expect(opened).toEqual([["order", 341, undefined]]);
  // Список под окном уже знает о заказе: вторая кнопка «Создать заказ» не ждёт.
  expect(changed).toHaveBeenCalledTimes(1);
  // Заказ уже есть: открывается он, второго не будет.
  await card(wait(4, { state: "arrived", order_id: 341, order_stage: "draft" }));
  expect(buttons(w.order)).toHaveLength(0);
  await press(t.orders.title(341));
  expect(opened.at(-1)).toEqual(["order", 341, undefined]);
});

test.each([
  ["закрыт", { order_id: 7, order_stage: "closed" }],
  ["отменён", { order_id: 7, order_stage: "cancelled" }],
  ["не виден", { order_id: null, order_stage: "" }],
  ["без остатка", { order_id: 7, order_stage: "reserve", rest: true }],
])("заказ %s: клиент ждёт новый заказ", async (_, more) => {
  await card(wait(4, more));
  expect(buttons(w.order)).toHaveLength(1);
  expect(buttons(t.orders.title(7))).toHaveLength(0);
});

test("что с товаром: 1 правда на каждый случай", async () => {
  await card(wait(1));
  expect(text()).toContain(w.silent);
  expect(names()).toEqual([t.chat.write, w.order, d.cancel]);
  expect(buttons(w.order)[0].className).not.toContain("primary");

  const answered = { supply_at: AT, supply_by: "Айдос" };
  await card(wait(1, { ...answered, supply: "ordered", supply_note: "Придёт 28.12" }));
  expect(text()).toMatch(/заказали .*Айдос.*Придёт 28\.12/);
  expect(late()).toEqual([]);

  // Закупать не будут: заказ ждал бы вечно, шаг менеджера — ответить клиенту.
  await card(wait(1, { ...answered, supply: "refused", supply_note: "Снят" }));
  expect(late()).toEqual([plain(w.refused("Снят"))]);
  expect(names()).toEqual([t.chat.write, d.done, d.cancel]);
  // Но остаток ещё есть — его можно продать.
  await card(wait(1, { ...answered, supply: "refused", supply_note: "Снят", free: "8.000" }));
  expect(text()).toContain(plain(w.now("8", "кг")));
  expect(buttons(w.order)).toHaveLength(1);

  await card(wait(1, { state: "arrived", arrived_at: AT, free: "8.000" }));
  expect(late()).toEqual([plain(w.part("8", "кг"))]);
  await card(wait(1, { state: "arrived", arrived_at: AT, free: "0.000" }));
  expect(late()).toEqual([w.sold]);
  expect(buttons(w.order)[0].className).not.toContain("primary");
  await card(wait(1, { state: "arrived", arrived_at: AT, free: null }));
  expect(late()).toEqual([]);
  expect(text()).not.toContain("свободно");
  await card(wait(1, { gone: true, state: "arrived", free: "9.000" }));
  expect(late()).toEqual([plain(w.gone)]);
  expect(buttons(w.order)).toHaveLength(0);
});

test("черновик сообщения говорит то же, что карточка", async () => {
  const here = { state: "arrived" as const, arrived_at: AT };
  expect(await draft(wait(1, { ...here, free: "90.000" }))).toBe(
    plain(d.draft("Глазурь", "50", "кг")),
  );
  expect(await draft(wait(1, { ...here, free: "8.000" }))).toBe(
    plain(w.draftPart("Глазурь", "8", "кг")),
  );
  // Товар разобрали: «товар пришёл» было бы неправдой.
  expect(await draft(wait(1, { ...here, free: "0.000" }))).toBe("");
  expect(await draft(wait(1, { supply: "refused" }))).toBe(plain(w.draftNone("Глазурь")));
  expect(await draft(wait(1, { supply: "ordered" }))).toBe(plain(w.draftSoon("Глазурь")));
  expect(await draft(wait(1))).toBe("");
});

test("чужая запись: видно, чья она, а писать и заказывать за другого нельзя", async () => {
  await card(wait(1, { mine: false }));
  expect(text()).toContain("Тимур");
  expect(names()).toEqual([d.cancel]);
  await card(wait(1, { mine: false, can_close: false, owner: "" }));
  expect(text()).toContain(w.noOwner);
  expect(names()).toEqual([]);
  await card(wait(1, { mine: false, can_close: false, state: "arrived" }));
  expect(names()).toEqual([]);
  await card(wait(1));
  expect(text()).not.toContain("Тимур");
  // Без права писать клиентам кнопки «Написать» нет.
  await card(wait(1), { canWrite: false });
  expect(names()).toEqual([w.order, d.cancel]);
  // В карточке клиента его имя уже стоит в шапке.
  await card(wait(1), { inClient: true });
  expect(text()).not.toContain("Клиент 1");
});

test("отказ стоит в карточке, а снятая запись возвращается", async () => {
  net.refuse = new ApiError(422, "unit_changed");
  await card(wait(4));
  await press(w.order);
  expect(cards()[0].textContent).toContain(t.errors.unit_changed);
  net.refuse = null;
  await press(d.cancel);
  expect(net.posts.at(-1)![0]).toBe("/demand/waiting/4/cancel");
  expect(changed).toHaveBeenCalledTimes(1);
  await act(async () => void (await readUndo()!.back()));
  expect(net.posts.at(-1)![0]).toBe("/demand/waiting/4/reopen");
});

test("«Ждут товар»: поиск по клиенту, товару и менеджеру", async () => {
  const { WaitsTab } = await import("./sections/Waits");
  net.answers["/waiting/all"] = [
    wait(1, { client: "Кафе «Арай»" }),
    wait(2, { product: "Соль", mine: false, owner: "Алия" }),
  ];
  const props = { turn: 0, canWrite: true, onOpen: () => {}, onChanged: () => {} };
  await show(WaitsTab, props);
  expect(cards()).toHaveLength(2);
  const input = document.querySelector<HTMLInputElement>("input[type=search]")!;
  const type = (value: string) =>
    act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, value);
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
  for (const [words, client] of [
    ["арай глаз", "Кафе"],
    ["соль", "Клиент 2"],
    ["АЛИЯ", "Клиент 2"],
  ]) {
    await type(words);
    expect(cards()).toHaveLength(1);
    expect(cards()[0].textContent).toContain(client);
  }
  await type("нет такого");
  expect(text()).toContain(w.notFound);
  net.answers["/waiting/all"] = [];
  await show(WaitsTab, props);
  expect(text()).toContain(w.none);
  expect(document.querySelector("input[type=search]")).toBeNull();
});

test("карточка клиента читает записи только этого клиента, без записей стоит только «Добавить»", async () => {
  const { ClientWaits } = await import("./sections/Waits");
  net.answers["/demand/waiting"] = [wait(3)];
  await show(ClientWaits, { clientId: 3, client: "Кафе", turn: 0, onOpen: () => {} });
  expect(net.gets).toEqual([["/api/v1/demand/waiting", { client_id: 3 }]]);
  expect(text()).toContain(w.inClient);
  net.answers["/demand/waiting"] = [];
  await press(d.cancel);
  expect(net.gets).toHaveLength(2);
  expect(text()).toBe(plain(w.add));
  // Блок стоит в «Заказах» карточки у того, кто ведёт заказы.
  const { default: OrdersPart } = await import("./sections/OrdersPart");
  net.answers["/demand/waiting"] = [wait(3)];
  const orders = {
    ...{ terms: null, rhythm: null, debt: "0", overdue: "0", overdue_orders: 0 },
    ...{ free_limit: null, can_terms: false, orders: [], orders_total: 0, client_name: "Кафе" },
  };
  for (const can_order of [true, false]) {
    net.answers["/orders/clients/3"] = { ...orders, can_order };
    await show(OrdersPart, { clientId: 3, turn: 0, onOpen: () => {} });
    expect(cards()).toHaveLength(can_order ? 1 : 0);
    if (!can_order) continue;
    await press(w.add);
    expect(text()).toContain(plain(d.waitTitle("Кафе")));
  }
});

test("«Мой день»: только то, о чём клиенту есть что сказать", async () => {
  const { ArrivedBlock } = await import("./sections/Waits");
  net.answers["/demand/waiting"] = [
    wait(1, { state: "arrived", free: "90" }),
    wait(2),
    wait(3, { supply: "refused", supply_note: "Снят" }),
    wait(4, { supply: "ordered" }),
  ];
  const props = { turn: 0, canWrite: true, onOpen: () => {}, onChanged: () => {} };
  await show(ArrivedBlock, props);
  expect(cards().map((row) => row.querySelector("b")!.textContent)).toEqual([
    "Клиент 1",
    "Клиент 3",
  ]);
  expect(document.querySelector("h2 .num")!.textContent).toBe("2");
});

test("«Отдел сегодня»: число листа ожидания ведёт к самому списку", async () => {
  const { DayBlocks } = await import("./sections/RoleDay");
  const day = { missing: [], missing_days: 30, waiting: 7 } as unknown as RoleDay;
  await show(DayBlocks, { day, onChanged: () => {} });
  expect(text()).toContain(plain(t.roleDay.waitingList(7)));
  const link = [...document.querySelectorAll<HTMLElement>("button, a")].find((item) =>
    item.textContent!.includes(t.orders.tabs.waiting),
  )!;
  await act(async () => link.click());
  expect(opened).toEqual([["section", "orders", "waiting"]]);
});

test("вкладка «Ждут товар» стоит у отдела продаж, число — у вкладки", async () => {
  const { default: Orders } = await import("./sections/Orders");
  const me = { id: 1, role: "manager", menu: ["orders", "chat"], actions: [] } as unknown as Me;
  const setup = (can_work: boolean) => ({
    ...{ can_work, can_all: false, can_settings: false, can_onec_post: false },
    ...{ price_types: [], stages: [], docs: [] },
  });
  net.answers["/orders/counts"] = { attention: 0, mine: 0, all: 5, waiting: 2 };
  net.answers["/waiting/all"] = [wait(1), wait(2)];
  net.answers["/orders/setup"] = setup(true);
  await show(Orders, { me }, "waiting");
  expect(views!.items.find((row) => row.key === "waiting")).toMatchObject({
    ...{ label: t.orders.tabs.waiting, count: 2 },
  });
  expect(cards()).toHaveLength(2);
  // Пояснение раздела — про лист ожидания, а не про этапы заказа.
  expect(text()).toContain(plain(w.hint));
});

test("закупщик отвечает на спрос: заказали с датой, не закупаем — с причиной", async () => {
  const { SupplyBlock } = await import("./sections/Demand");
  net.answers["/demand/supply"] = [
    demand(1),
    demand(2, { supply: "refused", note: "Снят", supply_at: AT, supply_by: "Айдос" }),
    demand(3, { quantity: null, unit: "" }),
  ];
  await show(SupplyBlock, { turn: 0, onChanged: changed });
  expect(cards()[0].textContent!.replaceAll("\u00a0", " ")).toContain("Товар 1: 80 кг");
  expect(plain(cards()[0].textContent!)).toContain(plain(d.supplyClients(2)));
  expect(late()[0]).toContain("Снят");
  // Клиенты ждут товар в разных единицах: числа нет, а не «0».
  expect(cards()[2].querySelector("b")!.textContent).toBe("Товар 3");

  changed.mockClear();
  await press(d.supplyNo);
  const dialog = () => document.querySelector("dialog")!;
  expect(dialog().querySelector("select")!.value).toBe("refused");
  expect(buttons(d.supplySave)[0].disabled).toBe(true);
  const area = dialog().querySelector("textarea")!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(area, "Нет"); // prettier-ignore
    area.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await press(d.supplySave);
  expect(net.posts).toEqual([
    ["/demand/supply/1", { docs: "with", supply: "refused", note: "Нет" }],
  ]);
  expect(changed).toHaveBeenCalledTimes(1);
  expect(document.querySelector("dialog")).toBeNull();

  // Прежний ответ можно снять, у нового снимать нечего.
  await press(d.purchaseDone);
  expect(buttons(d.purchaseUndo)).toHaveLength(0);
  expect(buttons(d.supplySave)[0].disabled).toBe(false);
  await act(async () => dialog().dispatchEvent(new Event("close")));
  await press(d.purchaseEdit);
  expect(dialog().querySelector("textarea")!.value).toBe("Снят");
  await press(d.purchaseUndo);
  expect(net.posts.at(-1)![1]).toMatchObject({ supply: "" });
  net.answers["/demand/supply"] = [];
  await show(SupplyBlock, { turn: 1, onChanged: changed });
  expect(text()).toBe("");
});

test("вопрос клиента: товар каталога можно ждать, чужой — только записать отказ", async () => {
  const { AskBlock } = await import("./sections/Demand");
  const ask = (id: number, product: string) => ({
    ...{ id, dialog_id: 2, client_id: 3, client: "Проба", name: "соль", product, unit: "кг" },
    ...{ text: "Есть соль?", sent_at: AT },
  });
  net.answers["/demand/asks"] = [ask(6, "Соль"), ask(7, "")];
  net.answers["/asks/6"] = [];
  await show(AskBlock, { turn: 0, onChanged: changed });
  expect(buttons(d.wait)).toHaveLength(1);
  expect(buttons(d.askLog)).toHaveLength(2);
  await press(d.wait);
  expect(text()).toContain(d.waitTitle("Соль"));
  const input = document.querySelector<HTMLInputElement>("dialog input")!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, "25");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await press(d.waitSave);
  expect(net.posts).toEqual([
    ["/demand/asks/6", { log: false, wait: true, quantity: "25", docs: "with" }],
  ]);
});

test("заказ: метку «В листе ожидания» можно снять", async () => {
  const { LineDemand } = await import("./sections/Demand");
  const off = vi.fn();
  const none = () => {};
  const item = { product_id: 9, name: "Глазурь", unit: "кг", substitutes: [] };
  const base = { item, busy: false, onReplace: none, onWait: none, onLost: none, onUnwait: off };
  const row = wait(4);
  await show(LineDemand, { ...base, waiting: row });
  expect(buttons(d.wait)).toHaveLength(0);
  await press(d.cancel);
  expect(off).toHaveBeenCalledWith(row);
  await show(LineDemand, { ...base, waiting: wait(4, { can_close: false }) });
  expect(buttons(d.cancel)).toHaveLength(0);
  await show(LineDemand, { ...base, waiting: undefined });
  expect(buttons(d.wait)).toHaveLength(1);
});

test("черновик заказа: «Снять» закрывает запись, и строку снова можно поставить", async () => {
  const { default: OrderWindow } = await import("./sections/OrderWindow");
  const line = {
    ...{ id: 1, product_id: 9, name: "Глазурь", code: "1", unit: "кг", quantity: "50.000" },
    ...{ price: "10.00", amount: "500.00", stock: "0", free: "0", substitutes: [], missing: false },
    ...{ missing_note: "", packs: "5", pack_label: "10 кг", manual: false },
  };
  net.answers["/orders/7"] = {
    ...{ id: 7, client_id: 3, client_name: "Проба", stage: "draft", docs: "with", note: "" },
    ...{ deferral_days: 0, checks: [], files: [], history: [], total: "500.00", paid_at: null },
    ...{ packed_at: null, onec_sale: null, updated_at: AT, changed_at: AT, box: null },
    ...{ reserve_released: false, reserved_until: null, shipped: false, due_on: null },
    ...{ actions: ["edit", "submit"], lines_items: [line], price_type_id: 1 },
  };
  net.answers["/demand/waiting"] = [wait(4, { client_id: 3 })];
  net.answers["/orders/clients/3"] = { frequent: [], items: [] };
  net.answers["/demand/companions?ids=9"] = [];
  const me = {
    id: 1,
    role: "manager",
    menu: ["orders"],
    actions: ["orders.work"],
  } as unknown as Me;
  await show(OrderWindow, { me, orderId: 7, onClose: () => {} });
  expect(text()).toContain(plain(d.waiting));
  await press(d.cancel);
  expect(net.posts).toEqual([["/demand/waiting/4/cancel", undefined]]);
  expect(text()).not.toContain(plain(d.waiting));
  expect(buttons(d.wait)).toHaveLength(1);
});

test("экран закупа зовёт список, только когда закупу есть что ответить", async () => {
  const { default: MyDay } = await import("./sections/MyDay");
  const me = { id: 1, role: "manager", menu: ["my_day"], actions: [] } as unknown as Me;
  net.answers["/demand/supply"] = [demand(1)];
  for (const supply of [2, 0, null]) {
    net.answers["/today"] = { sales: false, role: "sales_head", blocks: [], supply };
    await show(MyDay, { me });
    expect(cards()).toHaveLength(supply ? 1 : 0);
  }
});

test("журнал говорит словами: ответ закупа и чем кончилась запись", () => {
  expect(detailText("demand.supply", "supply", "refused")).toBe(d.supplyAnswers.refused);
  expect(detailText("demand.supply", "supply", "off")).toBe(w.answerOff.off);
  expect(detailText("demand.waiting_closed", "state", "done")).toBe(w.ends.done);
  expect(detailText("demand.waiting_ordered", "left", "40.000")).toBe("40");
});
