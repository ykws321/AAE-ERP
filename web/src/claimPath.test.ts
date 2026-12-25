// @vitest-environment jsdom
// Путь претензии (T62, круг 74): приём из заказа, число ждущих в меню, ответ клиенту.
import { act, createElement } from "react";
import type { ReactElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Me } from "./api";
import App from "./App";
import { CLAIMS_MS, claimsMoved } from "./hooks";
import { MenuCodes, OpenDialog } from "./nav";
import { payDraft, payParts } from "./orders";
import CarePart from "./sections/CarePart";
import Claims, { ClaimStart, ClaimWindow } from "./sections/Claims";
import DealWindow from "./sections/DealWindow";
import MyDay from "./sections/MyDay";
import OrderWindow from "./sections/OrderWindow";
import { SampleWindow } from "./sections/Samples";
import { sectionName, t } from "./strings";
import type { Order } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const net = vi.hoisted(() => ({
  me: {} as unknown,
  reads: {} as Record<string, unknown>,
  gets: [] as [string, unknown][],
  posts: [] as [string, unknown][],
  answer: {} as Record<string, unknown>,
}));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  fetchMe: () => Promise.resolve(net.me),
  getJson: (path: string, query?: unknown) => {
    net.gets.push([path.replace("/api/v1", ""), query]);
    const key = Object.keys(net.reads).find((end) => path.endsWith(end));
    return key ? Promise.resolve(net.reads[key]) : new Promise(() => undefined);
  },
  postJson: async (path: string, body: unknown) => {
    net.posts.push([path.replace("/api/v1", ""), body]);
    const key = Object.keys(net.answer).find((end) => path.endsWith(end));
    return key ? net.answer[key] : {};
  },
}));

const AT = "2026-12-01T08:05:00Z";
const ALL = ["claims.create", "chat.work", "deals.work"];
const me = (actions = ALL, menu = ["my_day", "orders", "clients", "claims", "chat"]) =>
  ({ id: 1, email: "a@example.kz", menu, actions, role: "manager" }) as unknown as Me;
const claim = (values: object = {}) => ({
  ...{ id: 4, status: "accepted", client: { id: 3, name: "Проба" }, deal_id: 5, owner: "Дана" },
  ...{ order_id: 7, order_open: true, product: null, batch: "", problem: "Комки", photos: [] },
  ...{ check_note: "", checked_at: null, decision: "", source: "", decision_note: "" },
  ...{ decided_at: null, execution_note: "", executed_at: null, told_at: null, to_tell: "" },
  ...{ created_at: AT, due_at: AT, late: false, ...values },
});
const line = (id: number, name: string) => ({
  ...{ id, product_id: id, name, code: "001", unit: "кг", quantity: "25", packs: "1" },
  ...{ pack_label: "25 кг", pack_size: "25", price: null, list_price: null, amount: null },
  ...{ manual: false, missing: false, stock: null, free: null, swaps: [] },
});
const order = (values: object = {}) => ({
  ...{ id: 7, client_id: 3, client_name: "Проба", stage: "closed", docs: "with", note: "" },
  ...{ price_type_id: null, deferral_days: 0, total: "0", checks: [], files: [], history: [] },
  ...{ actions: [], lines_items: [line(2, "Кунжут")], approved_at: null, approved_by: "" },
  ...{ updated_at: AT, shipped_at: AT, shipped_by: "Склад", ...values },
});
const listRow = (id: number) => ({ id, created_at: AT });
const page = (items: object[], waits: object = {}) => ({
  ...{ items, counts: { accepted: 1, tell: 1, execution: 1 }, waits, total: items.length },
});

let root: Root;
beforeEach(() => {
  Object.assign(net, { me: me(), gets: [], posts: [], answer: {} });
  net.reads = {
    "/orders/setup": { price_types: [], reasons: [] },
    "/orders/list": { items: [listRow(7), listRow(8)], total: 2 },
    "/orders/7": order(),
    "/orders/8": order({ id: 8, lines_items: [line(5, "Мак"), line(6, "Изюм")] }),
    "/claims": page([]),
    "/claims/4": claim(),
  };
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
  Element.prototype.scrollIntoView = () => undefined;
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
  vi.useRealTimers();
  vi.unstubAllGlobals();
});
const show = (screen: ReactElement, menu = me().menu) =>
  act(async () => root.render(createElement(MenuCodes.Provider, { value: menu }, screen)));
const buttons = (label: string) =>
  [...document.querySelectorAll("button")].filter((item) => item.textContent?.trim() === label);
const press = (label: string) => act(async () => buttons(label)[0].click());
const text = () => document.body.textContent!.replaceAll("\u00a0", " ");
const titles = () =>
  [...document.querySelectorAll(".modal h2")].map((item) =>
    item.textContent!.replaceAll("\u00a0", " "),
  );
const none = () => undefined;
const field = (label: string) =>
  [...document.querySelectorAll<HTMLLabelElement>("label.field")].find((item) =>
    item.textContent!.startsWith(label),
  )!;
const pick = (label: string, value: string) =>
  act(async () => {
    const select = field(label).querySelector("select")!;
    select.value = value;
    select.dispatchEvent(new Event("change", { bubbles: true }));
  });
const options = (label: string) =>
  [...field(label).querySelectorAll("option")].map((item) => item.textContent);
const write = (label: string, value: string) =>
  act(async () => {
    const area = field(label).querySelector("textarea")!;
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(area, value);
    area.dispatchEvent(new Event("input", { bubbles: true }));
  });

test("претензия из отгруженного заказа: клиент, заказ и единственный товар уже стоят", async () => {
  await show(createElement(OrderWindow, { me: me(), orderId: 7, onClose: none }));
  // Лента закрытого заказа стоит на последнем шаге: на телефоне он был за краем.
  const step = document.querySelector('.order-steps [aria-current="step"], [aria-current="step"]');
  expect(step?.textContent).toContain(t.orderStages.closed);
  await press(t.claims.add);
  expect(titles().at(-1)).toBe(`${t.claims.add} · Проба`);
  expect(field(t.claims.order).querySelector("select")!.value).toBe("7");
  expect(options(t.claims.product)).toEqual([t.claims.noProduct, "Кунжут", t.claims.otherProduct]);
  await write(t.claims.problem, "Комки");
  net.answer["/claims"] = claim();
  await press(t.claims.create);
  const body = { client_id: 3, order_id: 7, product_id: 2, batch: "", problem: "Комки" };
  expect(net.posts).toEqual([["/claims", body]]);
  // Принятая претензия открыта: к ней сразу добавляют фото.
  expect(titles().at(-1)).toBe(t.claims.title(4).replaceAll("\u00a0", " "));
});

test("заказ ещё не отгружен или претензии не принимают — пункта нет", async () => {
  const rows = [
    [order({ shipped_at: null }), me()],
    [order(), me(["claims.check"])],
    [order(), me(ALL, ["orders"])],
  ] as const;
  for (const [data, who] of rows) {
    net.reads["/orders/7"] = { ...data, actions: ["copy", "repeat", "cancel"] };
    await show(createElement(OrderWindow, { me: who, orderId: 7, onClose: none }));
    if (buttons(t.shell.moreActions).length > 0) await press(t.shell.moreActions);
    expect(buttons(t.orders.actions.cancel)).toHaveLength(1);
    expect(buttons(t.claims.add)).toHaveLength(0);
    await act(async () => root.unmount());
    root = createRoot(document.body.appendChild(document.createElement("div")));
  }
});

test("заказ показывает свои претензии, чужих по этому клиенту — нет", async () => {
  net.reads["/claims"] = page([claim(), claim({ id: 9, order_id: 8 })]);
  await show(createElement(OrderWindow, { me: me(), orderId: 7, onClose: none }));
  expect(net.gets).toContainEqual(["/claims", { client_id: 3, view: "all" }]);
  expect(text()).toContain("Претензия № 4");
  expect(text()).not.toContain("Претензия № 9");
  await press(t.open);
  expect(titles().at(-1)).toBe("Претензия № 4");
});

test("другой заказ — другие товары: товар прошлого заказа не остаётся", async () => {
  const start = { me: me(), client: { id: 3, name: "Проба" }, orderId: 7, onClose: none };
  await show(createElement(ClaimStart, start));
  await pick(t.claims.order, "8");
  // В заказе 2 товара: какой из них плохой, скажет человек.
  expect(field(t.claims.product).querySelector("select")!.value).toBe("");
  expect(options(t.claims.product)).toEqual([
    ...[t.claims.noProduct, "Мак", "Изюм", t.claims.otherProduct],
  ]);
  // Без заказа товар ищут по каталогу.
  expect(document.querySelector('input[type="search"]')).toBeNull();
  await pick(t.claims.order, "");
  expect(document.querySelector('input[type="search"]')).not.toBeNull();
  await pick(t.claims.order, "8");
  await pick(t.claims.product, "6");
  await write(t.claims.problem, "Сырой");
  net.answer["/claims"] = claim();
  await press(t.claims.create);
  expect(net.posts[0][1]).toMatchObject({ order_id: 8, product_id: 6 });
});

test("«Другой товар» не повторяет подпись «Товар» над поиском", async () => {
  const start = { me: me(), client: { id: 3, name: "Проба" }, orderId: 8, onClose: none };
  await show(createElement(ClaimStart, start));
  await pick(t.claims.product, "other");
  const captions = [...document.querySelectorAll(".field")].filter(
    (item) => item.firstChild?.textContent === t.claims.product,
  );
  expect(captions).toHaveLength(1);
  expect(document.querySelector('input[type="search"]')).not.toBeNull();
  // Без заказа список не стоит: подпись даёт сам поиск.
  await pick(t.claims.order, "");
  expect(text()).toContain(t.claims.product);
});

test("без раздела «Заказы» претензия не просит заказов, а товар ищут по каталогу", async () => {
  const start = { me: me(), client: { id: 3, name: "Проба" }, onClose: none };
  await show(createElement(ClaimStart, start), ["claims"]);
  expect(field(t.claims.order)).toBeUndefined();
  expect(document.querySelector('input[type="search"]')).not.toBeNull();
  await act(async () => root.unmount());
  root = createRoot(document.body.appendChild(document.createElement("div")));
  // Претензию начали из заказа 7: он стоит в поле, но состав заказа закрыт.
  await show(createElement(ClaimStart, { ...start, orderId: 7 }), ["claims"]);
  expect(field(t.claims.order).querySelector("select")!.value).toBe("7");
  expect(net.gets.filter(([path]) => path.startsWith("/orders"))).toEqual([]);
  await write(t.claims.problem, "Комки");
  net.answer["/claims"] = claim();
  await press(t.claims.create);
  expect(net.posts[0][1]).toMatchObject({ client_id: 3, order_id: 7, problem: "Комки" });
});

test("карточка клиента: «Новая претензия» стоит и без прежних претензий", async () => {
  net.reads["/samples"] = { items: [] };
  const opened = vi.fn();
  const props = { me: me(), clientId: 3, turn: 0, onSample: none, onClaim: none };
  await show(createElement(CarePart, { ...props, onNewClaim: opened }));
  await press(t.claims.add);
  expect(opened).toHaveBeenCalledOnce();
  await show(createElement(CarePart, props));
  expect(text()).not.toContain(t.claims.inCard);
});

const tell = (who: string, values: object = {}) =>
  claim({ status: "closed", decision: "refuse", source: "none", decided_at: AT, to_tell: who,
          ...values }); // prettier-ignore

test("менеджер сообщает клиенту решение и может вернуть отметку", async () => {
  net.reads["/claims/4"] = tell("me", { product: { id: 2, name: "Кунжут" } });
  net.answer["/told"] = tell("", { told_at: AT });
  net.me = me();
  window.history.replaceState(null, "", "#/claims/tell");
  net.reads["/claims"] = page([tell("me")], { tell: 1 });
  net.reads["/claims/waiting"] = { count: 1 };
  await act(async () => root.render(createElement(App)));
  await act(async () => document.querySelector<HTMLButtonElement>(".deal-card")!.click());
  expect(text()).toContain(t.claims.tellHint);
  // «Закрыта» рядом с шагом «Сообщите клиенту» — ещё не конец: это видно в шапке окна.
  const head = () => document.querySelector("dialog .card-line")!.textContent;
  expect(head()).toContain(t.claims.untold);
  const before = net.gets.filter(([path]) => path === "/claims/waiting").length;
  await press(t.claims.told);
  expect(net.posts).toEqual([["/claims/4/told", {}]]);
  expect(text()).not.toContain(t.claims.tellHint);
  expect(head()).not.toContain(t.claims.untold);
  // Число в меню читается сразу, а не через минуту.
  expect(net.gets.filter(([path]) => path === "/claims/waiting").length).toBe(before + 1);
  await press(t.undo.back);
  expect(net.posts.at(-1)).toEqual(["/claims/4/told", { done: false }]);
});

test.each<[keyof typeof t.claims.hints, string]>([
  ["accepted", "claims.create"],
  ["check", "claims.check"],
  ["decision", "claims.decide"],
  ["execution", "claims.execute"],
])("претензия «%s»: у кого шага нет, тот видит, чей он", async (status, right) => {
  const open = async (actions: string[]) => {
    net.reads["/claims/4"] = claim({ status });
    const props = { key: actions.join(), me: me(actions), claimId: 4, onClose: none };
    await show(createElement(ClaimWindow, props));
    return document.body.textContent!.includes(t.claims.hints[status]);
  };
  expect(await open(["chat.work"])).toBe(true);
  expect(await open(["chat.work", right])).toBe(false);
});

test("РОП видит, кто сообщит клиенту. Кто с клиентами не говорит — вопроса не видит", async () => {
  const open = (who: string) => {
    net.reads["/claims/4"] = tell(who);
    return show(createElement(ClaimWindow, { key: who, me: me(), claimId: 4, onClose: none }));
  };
  await open("manager");
  expect(text()).toContain(t.claims.tellWait("Дана"));
  expect(text()).not.toContain(t.claims.tellHint);
  expect(buttons(t.claims.told)[0].className).toBe("ghost");
  await open("");
  expect(buttons(t.claims.told)).toHaveLength(0);
});

test("черновик ответа называет товар и решение", () => {
  const draft = t.claims.answerDraft;
  expect(draft("Кунжут", "replace")).toContain("по товару «Кунжут». Решение: заменим товар.");
  expect(draft("", "refuse")).toBe(
    "Здравствуйте! Мы разобрали вашу претензию. К сожалению, удовлетворить её не можем.",
  );
  const all = ["replace", "return", "discount", "refuse"].map((code) => draft("", code));
  expect(new Set(all).size).toBe(4);
});

const badge = (place: string) =>
  [...document.querySelectorAll(`${place} .nav-count`)].map((item) =>
    item.getAttribute("aria-label"),
  );

test("число ждущих претензий стоит в меню и растёт само", async () => {
  vi.useFakeTimers();
  net.me = me(["claims.check"], ["stock", "clients", "claims"]);
  net.reads["/claims/waiting"] = { count: 2 };
  window.history.replaceState(null, "", "#/clients/list");
  const wait = (ms = 0) => act(() => vi.advanceTimersByTimeAsync(ms));
  await act(async () => root.render(createElement(App)));
  await wait();
  expect(badge(".tabbar")).toEqual([t.claims.waitYou(2)]);
  net.reads["/claims/waiting"] = { count: 3 };
  await wait(CLAIMS_MS);
  expect(badge(".tabbar")).toEqual([t.claims.waitYou(3)]);
  net.reads["/claims/waiting"] = { count: 0 };
  await act(async () => claimsMoved());
  expect(badge(".tabbar")).toEqual([]);
});

test("раздел в свёрнутой группе и за «Ещё»: число стоит на них вместе с диалогами", async () => {
  net.me = me(ALL, [
    ...["my_day", "chat", "clients", "orders", "payments", "products", "prices", "stock"],
    ...["samples", "claims", "reports"],
  ]);
  net.reads["/claims/waiting"] = { count: 2 };
  net.reads["/chat/unread"] = { dialogs: 5 };
  window.history.replaceState(null, "", "#/clients/list");
  await act(async () => root.render(createElement(App)));
  const names = [...document.querySelectorAll(".rail button")]
    .filter((item) => item.querySelector(".nav-count"))
    .map((item) => item.textContent);
  expect(names).toEqual([`${sectionName("chat", "")}5`, `${t.shell.groups.goods}2`]);
  expect(badge(".tabbar")).toEqual([t.chat.unreadDialogs(5), t.claims.waitYou(2)]);
});

test("чужой экран глазами владельца чисел не спрашивает, раздела нет — тоже", async () => {
  for (const who of [
    me(ALL, ["orders", "clients"]),
    { ...me(), viewed: { id: 2, name: "Дана" } },
  ]) {
    net.me = who;
    net.gets = [];
    await act(async () => root.render(createElement(App)));
    expect(net.gets.map(([path]) => path)).not.toContain("/claims/waiting");
    await act(async () => root.unmount());
    root = createRoot(document.body.appendChild(document.createElement("div")));
  }
});

const day = {
  ...{
    terms: [],
    free: [],
    overdue: [],
    today: [],
    leads: [],
    idle: [],
    due: [],
    risk: [],
    later: 0,
  },
  ...{ open: 0, totals: {} },
};
const task = {
  ...{ id: 1, deal_id: 5, claim_id: 4, client: "Проба", funnel: "complaint", kind: "accepted" },
  ...{ title: "", due_at: AT, state: "open", overdue: true, assignee: "Дана", can_reopen: false },
};

test("«Мой день»: ответ клиенту и задача претензии открывают саму претензию", async () => {
  net.reads["/today"] = {
    sales: true,
    answers: [
      {
        id: 4,
        client: { id: 3, name: "Проба" },
        product: { id: 2, name: "Мак" },
        decision: "return",
      },
    ],
  };
  net.reads["/deals/my-day"] = { ...day, free: [], overdue: [task], totals: { overdue: 1 } };
  net.reads["/orders/attention"] = { items: [], total: 0 };
  await show(createElement(MyDay, { me: me() }));
  const rows = [...document.querySelectorAll<HTMLButtonElement>(".task-open")];
  const answer = rows.find((item) => item.textContent!.includes(t.claims.decisions.return))!;
  expect(text()).toContain(t.claims.answers);
  expect(answer.textContent).toContain("Мак");
  await act(async () => answer.click());
  expect(titles()).toEqual(["Претензия № 4"]);
  await act(async () =>
    document.querySelector<HTMLButtonElement>(".modal-head button:last-of-type")!.click(),
  );
  const own = rows.find((item) => !item.textContent!.includes(t.claims.decisions.return))!;
  await act(async () => own.click());
  expect(titles()).toEqual(["Претензия № 4"]);
});

test("сделка претензии ведёт в претензию", async () => {
  net.reads["/deals/meta"] = {
    funnels: [{ code: "complaint", stages: [{ code: "accepted", minutes: 60 }] }],
    ...{ system_funnels: ["complaint"], facts: [], reasons: [], sources: [], people: [] },
  };
  net.reads["/deals/5"] = {
    ...{ id: 5, client: "Проба", client_id: 3, funnel: "complaint", stage: "accepted", owner: "" },
    ...{ result: "open", due_at: AT, facts: {}, tasks: [], events: [], next_stages: [] },
    ...{
      needs_terms: "",
      closed_chat: null,
      missing: [],
      lost_reason: "",
      lost_note: "",
      claim_id: 4,
    },
  };
  await show(createElement(DealWindow, { me: me(), dealId: 5, onClose: none }));
  await act(async () => buttons(t.claims.title(4))[0].click());
  expect(titles().at(-1)).toBe("Претензия № 4");
});

test("представление «Сообщить клиенту» — у тех, кто говорит с клиентами; метка — у строки", async () => {
  net.reads["/claims"] = page([tell("me")], { tell: 1 });
  window.history.replaceState(null, "", "#/claims/closed");
  net.me = me(["claims.check"]);
  await act(async () => root.render(createElement(App)));
  expect(text()).toContain(t.claims.untold);
  expect(text()).not.toContain(t.claims.views.tell);
  await act(async () => root.unmount());
  root = createRoot(document.body.appendChild(document.createElement("div")));
  net.me = me();
  await act(async () => root.render(createElement(App)));
  expect(text()).toContain(t.claims.views.tell);
  // Цветное число — у представления, где ждут этого человека.
  const alarms = [...document.querySelectorAll(".view-list .alarm")];
  expect(alarms.map((item) => item.parentElement!.textContent)).toEqual([
    `${t.claims.views.tell}1`,
  ]);
});

test("раздел открывается с ответа клиенту, если ждут только его", async () => {
  net.reads["/claims"] = page([tell("me")], { tell: 1 });
  await show(createElement(Claims, { me: me() }));
  expect(net.gets.filter(([path]) => path === "/claims").map(([, query]) => query)).toEqual([
    { view: "accepted", limit: 50 },
    { view: "tell", limit: 50 },
  ]);
});

// Полоса кнопок прилипает к краю окна и закрывала то, что стоит под ней: «Сохранено.» и номер
// документа 1С.
const lastBar = () => [...document.querySelectorAll(".modal .actions")].at(-1)!;
const above = (item: Element | undefined | null) =>
  Boolean(item && item.compareDocumentPosition(lastBar()) & Node.DOCUMENT_POSITION_FOLLOWING);

test("претензия: итог шага и документ 1С стоят над следующим шагом", async () => {
  const sealed = { ...tell("me"), decision: "return", execution_note: "Возврат 15" };
  net.reads["/claims/4"] = sealed;
  const window4 = (who: Me) => createElement(ClaimWindow, { me: who, claimId: 4, onClose: none });
  await show(window4(me()));
  const part = [...document.querySelectorAll(".card-part")].find((item) =>
    item.textContent!.includes("Возврат 15"),
  );
  expect(above(part)).toBe(true);
  expect(document.querySelectorAll(".card-part.step")).toHaveLength(1);
  await act(async () => root.unmount());
  root = createRoot(document.body.appendChild(document.createElement("div")));

  // РОП решил: «Сохранено.» видно, хотя ниже встал ответ клиенту.
  net.reads["/claims/4"] = claim({ status: "decision", check_note: "Влажная" });
  net.answer["/decide"] = tell("manager", { status: "execution", decision: "return" });
  await show(window4(me([...ALL, "claims.decide"])));
  await press(t.claims.decide);
  expect(buttons(t.claims.told)).toHaveLength(1);
  expect(document.querySelector(".ok-line")!.textContent).toBe(t.saved);
  expect(above(document.querySelector(".ok-line"))).toBe(true);
  await act(async () => root.unmount());
  root = createRoot(document.body.appendChild(document.createElement("div")));

  // Владелец и исполняет, и отвечает: у края окна 1 полоса, а не 2 друг на друге.
  net.reads["/claims/4"] = tell("manager", { status: "execution", decision: "return" });
  await show(window4(me([...ALL, "claims.execute"])));
  expect(buttons(t.claims.executed)).toHaveLength(1);
  expect(buttons(t.claims.told)).toHaveLength(1);
  expect(document.querySelectorAll(".card-part.step")).toHaveLength(1);
});

test("образцы: «Сохранено.» после заметки технолога стоит над шагом менеджера", async () => {
  const sample = {
    ...{ id: 6, status: "issued", client: { id: 3, name: "Проба" }, deal_id: 5, owner: "Дана" },
    ...{ lines: [], note: "", tech_note: "", result: "", result_note: "", created_at: AT },
    ...{ issued_at: AT, done_at: null },
  };
  net.reads["/samples/6"] = sample;
  net.answer["/tech-note"] = { ...sample, tech_note: "Мешать дольше" };
  const who = me(["samples.tech", "samples.result", "samples.request"]);
  await show(createElement(SampleWindow, { me: who, sampleId: 6, onClose: none }));
  await press(t.samples.saveTech);
  expect(document.querySelector(".ok-line")!.textContent).toBe(t.saved);
  expect(above(document.querySelector(".ok-line"))).toBe(true);
});

test("оплата просрочена: менеджеру видно срок и готовый черновик напоминания", async () => {
  const late = { stage: "payment", due_on: "2026-01-07", deferral_days: 14, total: "72500.00" };
  net.reads["/orders/7"] = order({ ...late, actions: ["picking", "send", "repeat"] });
  await show(createElement(OrderWindow, { me: me(), orderId: 7, onClose: none }));
  expect(document.querySelector(".late-line")!.textContent).toBe(t.orders.payLate("07.01.2026"));
  // Просто написать — у имени клиента, с готовым текстом — под сроком.
  expect([buttons(t.chat.write), buttons(t.orders.payRemind)].map((list) => list.length)).toEqual([
    ...[1, 1],
  ]);
  // Товар у клиента: лист сборки стоит последним.
  const bar = [...document.querySelectorAll(".order-actions > *")].map((item) => item.textContent);
  expect(bar.indexOf(t.orders.actions.picking)).toBe(bar.length - 1);
  await act(async () => root.unmount());
  root = createRoot(document.body.appendChild(document.createElement("div")));
  net.reads["/orders/7"] = order({ ...late, due_on: "2126-01-07" });
  await show(createElement(OrderWindow, { me: me(), orderId: 7, onClose: none }));
  expect(document.querySelector(".late-line")).toBeNull();
  expect(buttons(t.orders.payRemind)).toHaveLength(0);
  // Клиент заплатил часть (T78): черновик в чате называет остаток.
  await act(async () => root.unmount());
  root = createRoot(document.body.appendChild(document.createElement("div")));
  const part = order({ ...late, paid_sum: "70000.00", left_sum: "2500.00" });
  net.reads["/orders/7"] = part;
  net.answer["/dialogs"] = { dialog_id: 9 };
  const opened: unknown[] = [];
  const sheet = createElement(OrderWindow, { me: me(), orderId: 7, onClose: none });
  const open = (...what: unknown[]) => void opened.push(what);
  await show(createElement(OpenDialog.Provider, { value: open }, sheet));
  // Из чего остаток — своей строкой, срок красным под ней.
  expect(document.querySelector(".late-line")!.textContent).toBe(t.orders.payLate("07.01.2026"));
  expect(document.body.textContent).toContain(payParts(part as unknown as Order));
  await press(t.orders.payRemind);
  expect(opened).toEqual([[9, payDraft(part as unknown as Order)]]);
  await act(async () => root.unmount());
  root = createRoot(document.body.appendChild(document.createElement("div")));
  // Клиент вернул весь товар (T78): срок прошёл, но напоминать не о чем.
  net.reads["/orders/7"] = order({ ...late, paid_sum: "0.00", left_sum: "0.00" });
  await show(createElement(OrderWindow, { me: me(), orderId: 7, onClose: none }));
  expect(document.querySelector(".late-line")).toBeNull();
  expect(buttons(t.orders.payRemind)).toHaveLength(0);
  expect(document.body.textContent).toContain(t.orders.payNothing);
});
