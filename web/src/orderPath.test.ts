// @vitest-environment jsdom
// Путь «лид → оплаченный заказ» (T62, круг 73): из каждого окна виден следующий шаг.
import { act, createElement } from "react";
import type { ReactElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { ApiError } from "./api";
import type { Me } from "./api";
import App from "./App";
import { CardTurn, OpenClient } from "./nav";
import { mainAction, money, windowActions } from "./orders";
import Chat from "./sections/Chat";
import ClientCard from "./sections/ClientCard";
import DealWindow from "./sections/DealWindow";
import LeadForm from "./sections/LeadForm";
import OrderWindow from "./sections/OrderWindow";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const net = vi.hoisted(() => ({
  reads: {} as Record<string, unknown>,
  posts: [] as [string, unknown][],
  gets: [] as string[],
  answer: (path: string): unknown => path,
}));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  fetchMe: () =>
    Promise.resolve({ ...me(["deals.work"], ["my_day", "clients"]), email: "a@example.kz" }),
  getJson: (path: string) => {
    net.gets.push(path);
    const key = Object.keys(net.reads).find((end) => path.endsWith(end));
    return key ? Promise.resolve(net.reads[key]) : new Promise(() => undefined);
  },
  postJson: async (path: string, body: unknown) => {
    net.posts.push([path, body]);
    return net.answer(path);
  },
}));

const AT = "2026-12-01T08:05:00Z";
const me = (actions: string[] = [], menu = ["orders", "clients"]) =>
  ({ id: 1, menu, actions, role: "manager" }) as unknown as Me;
const codes = ["new", "qualify", "offer", "samples", "trial", "terms", "first_order"];
const deal = (values: object = {}) => ({
  ...{ id: 5, client: "Проба", client_id: 3, funnel: "new_client", stage: "new", owner: "" },
  ...{
    result: "open",
    due_at: AT,
    facts: {},
    tasks: [],
    events: [],
    next_stages: ["qualify"],
    needs_terms: "",
    closed_chat: null,
    missing: [],
  },
  ...{ lost_reason: "", lost_note: "", ...values },
});
const meta = {
  funnels: [{ code: "new_client", stages: codes.map((code) => ({ code, minutes: 60 })) }],
  ...{ system_funnels: [], facts: ["production", "volume"], reasons: [], sources: [], people: [] },
};
const row = (id: number) => ({
  ...{ id, stage: "reserve", deferral_days: 0, total: "36250.00", owner: "Дана", created_at: AT },
});
const check = (code: string, level: string, values: object = {}) => ({ code, level, ...values });
const line = {
  ...{ id: 1, product_id: 2, name: "Кунжут, мешок 25 кг", code: "001", unit: "кг", quantity: "25" },
  ...{ packs: "1", pack_label: "25 кг", pack_size: "25", price: null, list_price: null },
  ...{ amount: null, manual: false, missing: false, stock: null, free: null, swaps: [] },
};
const order = (values: object = {}) => ({
  ...{ id: 7, client_id: 3, client_name: "Проба", stage: "check", docs: "with", note: "" },
  ...{ price_type_id: null, deferral_days: 0, total: "0", checks: [], files: [], history: [] },
  ...{ actions: [], lines_items: [line], approved_at: null, approved_by: "", updated_at: AT },
  ...values,
});
const file = { id: 9, kind: "invoice", name: "a.pdf", added_by: "", added_at: AT, state: "" };

let root: Root;
beforeEach(() => {
  net.posts = [];
  net.gets = [];
  net.answer = (path) => path;
  net.reads = {
    "/deals/5": deal(),
    "/deals/meta": meta,
    "/orders/setup": { price_types: [{ id: 1, name: "Оптовая" }], reasons: [] },
    "/orders/clients/3": { orders: [], orders_total: 0, can_order: true, frequent: [] },
    "/orders/7": order(),
    "/demand/waiting": [],
  };
  Element.prototype.scrollIntoView = () => undefined;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});
const show = (screen: ReactElement) => act(async () => root.render(screen));
const buttons = (label: string) =>
  [...document.querySelectorAll("button")].filter((item) => item.textContent === label);
const press = (label: string) => act(async () => buttons(label)[0].click());
const page = () => document.body.textContent!.replaceAll("\u00a0", " ");
const none = () => undefined;

describe("сделка", () => {
  const open = (who = me()) =>
    show(createElement(DealWindow, { me: who, dealId: 5, onClose: none }));

  test("живые кнопки — только этапы, которые примет сервер, следующий назван", async () => {
    net.reads["/deals/5"] = deal({ stage: "offer", next_stages: ["new", "qualify", "samples", "terms"] }); // prettier-ignore
    await open();
    const live = [...document.querySelectorAll<HTMLButtonElement>(".stage-step")].map(
      (item) => !item.disabled,
    );
    expect(live).toEqual([true, true, false, true, false, true, false]);
    expect(page()).toContain("Следующий этап: «Образцы» или «Условия».");
    expect(page()).not.toContain("«Квалификация» или"); // прошлый этап — не следующий
  });

  test("закрытая сделка и последний этап следующего этапа не зовут", async () => {
    net.reads["/deals/5"] = deal({ stage: "first_order", next_stages: ["terms"] });
    await open();
    expect(page()).not.toContain("Следующий этап");
  });

  // Компания написала первой (D-259, круг 74): окно говорит, кого ждём, и дальше не торопит.
  test.each([true, false])("ждём ответа клиента: %s", async (waits) => {
    net.reads["/deals/5"] = deal({ waits });
    await open();
    expect(page().includes("ждём ответа клиента до")).toBe(waits);
    expect(page().includes("Следующий этап")).toBe(!waits);
  });

  test("заказы клиента стоят в сделке, новый создаётся тут же", async () => {
    net.reads["/orders/clients/3"] = { orders: [row(11), row(12)], orders_total: 7, can_order: true }; // prettier-ignore
    net.answer = () => ({ id: 7 });
    await open();
    expect(page()).toContain(t.orders.title(11).replaceAll("\u00a0", " "));
    expect(page()).toContain("Всего заказов: 7.");
    await press(t.orders.newOrder);
    expect(net.posts).toEqual([["/api/v1/orders", { client_id: 3, repeat_of: undefined }]]);
    // Открылся сам заказ, а после него список и сделка читаются заново.
    expect(net.gets.at(-1)).toMatch(/orders\/(7|setup)$/);
    const count = (end: string) => net.gets.filter((path) => path.endsWith(end)).length;
    expect([count("/orders/clients/3"), count("/deals/5")]).toEqual([1, 1]);
    const last = [...document.querySelectorAll("dialog")].at(-1)!;
    await act(async () => void last.dispatchEvent(new Event("close")));
    expect([count("/orders/clients/3"), count("/deals/5")]).toEqual([2, 2]);
  });

  test("отказ создания стоит в блоке заказов", async () => {
    net.answer = () => Promise.reject(new ApiError(403, "forbidden"));
    await open();
    expect(page()).toContain(t.orders.noneInDeal.replaceAll("\u00a0", " "));
    await press(t.orders.newOrder);
    const part = buttons(t.orders.newOrder)[0].closest("section")!;
    expect(part.querySelector("[role=alert]")!.textContent).toContain(t.errors.forbidden);
  });

  test("нового заказа нет: сделка закрыта, нет права, рекламация, нет раздела", async () => {
    net.reads["/deals/5"] = deal({ result: "won", next_stages: [] });
    await open();
    expect(page()).toContain(t.orders.noneInDeal.replaceAll("\u00a0", " "));
    expect(buttons(t.orders.newOrder)).toHaveLength(0);
    act(() => root.render(null));
    net.reads["/deals/5"] = deal();
    net.reads["/orders/clients/3"] = { orders: [], orders_total: 0, can_order: false };
    await open();
    expect(buttons(t.orders.newOrder)).toHaveLength(0);
    act(() => root.render(null));
    net.reads["/deals/5"] = deal({ funnel: "complaint", next_stages: [] });
    await open();
    expect(page()).not.toContain(t.orders.noneInDeal.replaceAll("\u00a0", " "));
    act(() => root.render(null));
    net.reads["/deals/5"] = deal();
    await open(me([], ["clients"]));
    expect(page()).not.toContain(t.orders.noneInDeal.replaceAll("\u00a0", " "));
  });
});

const field = (label: string) =>
  [...document.querySelectorAll("label")]
    .find((item) => item.textContent === label)!
    .querySelector("input")!;
const type = (input: HTMLInputElement, value: string) =>
  act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });

describe("квалификация", () => {
  const names = meta.facts;
  const start = (values: object = {}) =>
    deal({ stage: "qualify", next_stages: ["new", "offer"], missing: [...names, "city"], ...values }); // prettier-ignore
  const open = (turn = 0) =>
    show(
      createElement(
        CardTurn.Provider,
        { value: turn },
        createElement(DealWindow, { me: me(), dealId: 5, onClose: none }),
      ),
    );
  const paths = () => net.posts.map(([path]) => path.split("/deals/5")[1]);
  const volume = () => field(t.dealFacts.volume);
  const go = (at: number) =>
    act(async () => document.querySelectorAll<HTMLElement>(".stage-step")[at].click());

  test("сделка говорит, чего не хватает; набранное поле не просит", async () => {
    net.reads["/deals/5"] = start();
    await open();
    const need = (list: string[], city: boolean) =>
      t.deals.stageNeeds(list, city).replaceAll("\u00a0", " ");
    expect(page()).toContain(need([t.dealFacts.production, t.dealFacts.volume], true));
    await type(volume(), "50 кг");
    expect(page()).toContain(need([t.dealFacts.production], true));
    await type(field(t.dealFacts.production), "кафе");
    expect(page()).toContain(need([], true));
    expect(page()).not.toContain("Сначала заполните");
    act(() => root.render(null));
    net.reads["/deals/5"] = start({ missing: [] });
    await open();
    expect(document.querySelector(".form-hint")).toBeNull();
  });

  test("следующий этап сначала пишет набранное, шаг назад и пустая правка — нет", async () => {
    net.reads["/deals/5"] = start({ missing: ["volume"] });
    net.answer = (path) =>
      path.endsWith("/facts")
        ? start({ facts: { volume: "50 кг" }, missing: [] })
        : start({ stage: "offer", facts: { volume: "50 кг" }, missing: [] });
    await open();
    await go(2);
    expect(paths()).toEqual(["/stage"]);
    act(() => root.render(null));
    net.posts = [];
    await open();
    await type(volume(), "50 кг");
    await go(2);
    expect(net.posts.map(([, body]) => body)).toEqual([{ volume: "50 кг" }, { stage: "offer" }]);
    act(() => root.render(null));
    net.posts = [];
    await open();
    await type(volume(), "50 кг");
    await go(0);
    expect(paths()).toEqual(["/stage"]);
  });

  test("квалификация не записалась — этап не меняется, отказ стоит у полей", async () => {
    net.reads["/deals/5"] = start({ missing: ["volume"] });
    net.answer = () => Promise.reject(new ApiError(422, "too_long"));
    await open();
    await type(volume(), "50 кг");
    await go(2);
    expect(paths()).toEqual(["/facts"]);
    const part = volume().closest("section")!;
    expect(part.querySelector("[role=alert]")!.textContent).toContain(t.errors.too_long);
  });

  test("закрыли карточку клиента — сделка читает себя заново, набранное цело", async () => {
    net.reads["/deals/5"] = start();
    await open(4); // карточки закрывали и раньше: открытие окна лишний раз не читает
    const reads = (end: string) => net.gets.filter((path) => path.endsWith(end)).length;
    expect([reads("/deals/5"), reads("/orders/clients/3")]).toEqual([1, 1]);
    await type(volume(), "50 кг");
    net.reads["/deals/5"] = start({ missing: names, facts: { production: "кафе" } });
    await open(5);
    expect([reads("/deals/5"), reads("/orders/clients/3")]).toEqual([2, 2]);
    expect(page()).not.toContain("Укажите город");
    expect([volume().value, field(t.dealFacts.production).value]).toEqual(["50 кг", "кафе"]);
  });
});

test("заявка на образцы обновляет сделку, а прошлый отказ уходит", async () => {
  vi.useFakeTimers();
  net.reads["/samples"] = { items: [], total: 0, counts: {} };
  net.reads["/api/v1/products"] = { items: [{ id: 2, name: "Кунжут", unit: "кг" }], total: 1 };
  net.reads["/deals/5"] = deal({ stage: "offer", next_stages: ["samples"] });
  await show(
    createElement(DealWindow, {
      ...{ me: me(["samples.request"], ["samples"]), dealId: 5, onClose: none },
    }),
  );
  net.answer = () => Promise.reject(new ApiError(403, "forbidden"));
  await act(async () => document.querySelectorAll<HTMLElement>(".stage-step")[3].click());
  expect(page()).toContain(t.errors.forbidden);
  const now = () => document.querySelector(".stage-step.now")!.textContent;
  const before = now();

  await press(t.samples.ask);
  await type(document.querySelector<HTMLInputElement>("dialog input[type=search]")!, "кун");
  await act(async () => vi.advanceTimersByTimeAsync(1000));
  await press("Кунжут");
  net.answer = () => ({ id: 8 });
  net.reads["/deals/5"] = deal({ stage: "samples", next_stages: ["trial"] });
  await press(t.samples.send);
  await act(async () => vi.advanceTimersByTimeAsync(10));
  vi.useRealTimers();
  expect(now()).not.toBe(before);
  expect(page()).not.toContain(t.errors.forbidden);
  const count = (end: string) => net.gets.filter((path) => path.endsWith(end)).length;
  expect([count("/deals/5"), count("/samples")]).toEqual([2, 2]);
});

test("карточка рядом с диалогом обновляет заказы и клиента после своего окна", async () => {
  const change = vi.fn();
  const client = { id: 3, name: "Проба", lead: true, contacts: [], mailing_consent: false };
  net.reads["/orders/clients/3"] = {
    ...{ orders: [row(11)], orders_total: 1, can_order: false, frequent: [], terms: null },
    ...{ rhythm: null, debt: "0", overdue: "0", overdue_orders: 0, free_limit: null },
  };
  net.reads["/orders/11"] = order({ id: 11 });
  net.reads["/clients/3"] = client;
  const open = () =>
    show(
      createElement(ClientCard, {
        ...{ me: me(), client: client as never, frame: "panel" as const },
        ...{ canEdit: false, canUndo: false, onChange: change, onClose: none },
      }),
    );
  const count = (end: string) => net.gets.filter((path) => path.endsWith(end)).length;
  const closeOrder = async () => {
    await press(t.open);
    await act(async () => void document.querySelector("dialog")!.dispatchEvent(new Event("close")));
  };
  await open();
  expect([count("/orders/clients/3"), count("/api/v1/clients/3")]).toEqual([1, 0]);
  net.reads["/clients/3"] = { ...client, lead: false };
  await closeOrder();
  expect([count("/orders/clients/3"), count("/api/v1/clients/3")]).toEqual([2, 1]);
  expect(change.mock.calls).toEqual([[{ ...client, lead: false }]]);
  // Карточку закрыли раньше ответа: он её не открывает.
  let late = none as (value?: unknown) => void;
  net.reads["/clients/3"] = new Promise((done) => (late = done));
  await closeOrder();
  act(() => root.render(null));
  await act(async () => late(client));
  expect(change).toHaveBeenCalledTimes(1);
});

describe("сделка ждёт условий клиента", () => {
  const wait = {
    stage: "terms",
    next_stages: ["trial"],
    needs_terms: "first_order",
    closed_chat: null,
  };
  const orders = { orders: [], orders_total: 0, can_order: true, frequent: [], terms: null };
  const first = t.dealStages.new_client_first_order;
  const window = (who: Me) =>
    show(createElement(DealWindow, { me: who, dealId: 5, onClose: none }));

  test("менеджер видит, кого ждёт, а кнопка этапа выключена", async () => {
    net.reads["/deals/5"] = deal(wait);
    net.reads["/orders/clients/3"] = { ...orders, can_terms: false };
    await window(me());
    const name = `«${first}»`;
    expect(page()).toContain(t.deals.stageAwaits(name).replaceAll("\u00a0", " "));
    expect(page()).not.toContain("Нажмите на него");
    expect(buttons(first)[0].disabled).toBe(true);
    expect(page()).not.toContain(t.orders.noTerms); // то же самое сказано под этапом
  });

  test("РОП задаёт условия в сделке, и она идёт дальше", async () => {
    net.reads["/deals/5"] = deal({ ...wait, next_stages: ["trial", "first_order"] });
    net.reads["/orders/clients/3"] = { ...orders, can_terms: true };
    await window(me(["orders.terms"]));
    const name = `«${first}»`;
    expect(page()).toContain(t.deals.stageTerms(name).replaceAll("\u00a0", " "));
    // Форма стоит под этапом, выше задач и заказов.
    const parts = [...document.querySelectorAll(".card-part")];
    expect(parts.findIndex((part) => part.querySelector(".order-terms"))).toBe(0);
    await press(t.orders.termsSet);
    net.reads["/deals/5"] = deal({ stage: "first_order", next_stages: ["terms"] });
    const terms = { price_type_id: 1, price_type: "Оптовая", deferral_days: 0, credit_limit: "0", docs: "always" }; // prettier-ignore
    net.reads["/orders/clients/3"] = { ...orders, can_terms: true, terms };
    net.answer = () => net.reads["/orders/clients/3"];
    await press(t.save);
    expect(net.posts.map(([path]) => path)).toEqual(["/api/v1/orders/clients/3/terms"]);
    expect(document.querySelector(".stage-step.now")!.textContent).toBe(first);
    expect(page()).not.toContain(t.orders.terms); // условия дальше живут в карточке клиента
  });

  test("прошлые задачи свёрнуты, «Вернуть» и открытые стоят на виду", async () => {
    const task = { kind: "", deal_id: 5, due_at: AT, assignee: "Дана", overdue: false };
    const rows = [
      { ...task, id: 1, title: "Открыта", state: "open", can_reopen: false },
      { ...task, id: 2, title: "Только что", state: "done", can_reopen: true },
      { ...task, id: 3, title: "Давно", state: "done", can_reopen: false },
      { ...task, id: 4, title: "Снята", state: "cancelled", can_reopen: false },
    ];
    net.reads["/deals/5"] = deal({ tasks: rows });
    await window(me());
    const names = (box: string) =>
      [...document.querySelectorAll(`${box} > li b`)].map((item) => item.textContent);
    const past = document.querySelector<HTMLDetailsElement>("details.past-tasks")!;
    expect(past.open).toBe(false);
    expect(past.querySelector("summary")!.textContent).toBe(t.deals.pastTasks(2));
    expect(names(".past-tasks > .task-list")).toEqual(["Давно", "Снята"]);
    expect(names(".card-part > .task-list")).toEqual(["Открыта", "Только что"]);
    await act(async () => root.render(null));
    net.reads["/deals/5"] = deal({ tasks: rows.slice(0, 2) });
    await window(me());
    expect(document.querySelector("details.past-tasks")).toBeNull();
  });

  test("«Мой день» РОП показывает такие сделки первыми и с менеджером", async () => {
    const row = { ...deal(wait), owner: "Дана", city: "", overdue: false, has_task: true, stage_at: AT }; // prettier-ignore
    net.reads["/today"] = { sales: true, role: "sales_head", blocks: [], arrived: 0, asks: 0, payments: 0 }; // prettier-ignore
    net.reads["/deals/my-day"] = {
      ...{
        free: [],
        overdue: [],
        today: [],
        leads: [],
        idle: [],
        later: 0,
        open: 0,
        due: [],
        risk: [],
      },
      terms: [row],
      totals: { free: 0, terms: 1, leads: 0, idle: 0, overdue: 0, today: 0, due: 0, risk: 0 },
    };
    globalThis.window.history.replaceState(null, "", "#/my_day/deals");
    await show(createElement(App));
    await act(() => new Promise((done) => setTimeout(done, 30)));
    const block = document.querySelector(".day-block")!;
    expect(block.textContent).toContain(t.day.terms);
    expect(block.querySelector(".deal-card")!.textContent).toContain("Дана");
  });
});

test("«Мой день» ведёт от числа сделок к воронке, карточка клиента обновляет сделку", async () => {
  const lead = { ...deal(), city: "", overdue: false, has_task: true, stage_at: AT };
  net.reads["/today"] = { sales: true, role: "manager", blocks: [], arrived: 0, asks: 0, payments: 0 }; // prettier-ignore
  net.reads["/deals/my-day"] = {
    ...{ free: [], overdue: [], today: [], leads: [lead], idle: [], later: 0, open: 4 },
    ...{ due: [], risk: [], terms: [] },
    totals: { free: 0, terms: 0, leads: 1, idle: 0, overdue: 0, today: 0, due: 0, risk: 0 },
  };
  net.reads["/clients/3"] = { id: 3, name: "Проба", contacts: [], mailing_consent: false };
  window.history.replaceState(null, "", "#/my_day/deals");
  await show(createElement(App));
  await act(() => new Promise((done) => setTimeout(done, 30)));
  const way = t.shell.openPlace(t.clients.views.board);
  expect(page()).toContain(t.day.summary(4, 0).replaceAll("\u00a0", " "));
  expect(buttons(way)).toHaveLength(1);
  await act(async () => document.querySelector<HTMLElement>(".deal-card")!.click());
  const reads = () => net.gets.filter((path) => path.endsWith("/deals/5")).length;
  expect(reads()).toBe(1);
  await press(t.clients.openCard);
  const card = [...document.querySelectorAll("dialog")].at(-1)!;
  await act(async () => void card.dispatchEvent(new Event("close")));
  expect(reads()).toBe(2);
  await act(async () => void document.querySelector("dialog")!.dispatchEvent(new Event("close")));
  await press(way);
  expect(window.location.hash).toBe("#/clients/board");
});

describe("новый лид", () => {
  test("без телефона имя обязательно, с телефоном клиента ищет CRM", async () => {
    await show(createElement(LeadForm, { me: me(), onClose: none }));
    expect(field(t.deals.name).required).toBe(true);
    await type(field(t.deals.phone), "8 700 000 73 73");
    expect(field(t.deals.name).required).toBe(false);
    net.answer = () => Promise.reject(new ApiError(422, "name_required"));
    await press(t.deals.create);
    expect(page()).toContain(t.deals.nameNeeded);
    expect(document.activeElement).toBe(field(t.deals.name));
  });
});

describe("окно заказа", () => {
  const open = (who = me(), client: ((id: number) => void) | null = null) =>
    show(
      createElement(
        OpenClient.Provider,
        { value: client },
        createElement(OrderWindow, { me: who, orderId: 7, onClose: none }),
      ),
    );
  const checks = () => document.querySelector(".order-checks")!;

  test("«Документы»: главное — отправить клиенту, если документ есть", () => {
    const at = (stage: string, files: object[], actions = ["send", "handed"]) =>
      mainAction(stage, windowActions({ stage, files, actions } as never));
    expect(at("documents", [file])).toBe("deliver");
    expect(at("documents", [{ ...file, kind: "order" }])).toBe("handed"); // только копия заказа
    expect(at("documents", [file], ["handed"])).toBe("handed");
    expect(at("reserve", [file], ["send", "upload"])).toBe("upload");
    expect(at("payment", [file], ["send"])).toBeNull();
    // На других этапах «Отправить клиенту» стоит 1 раз, у файлов заказа.
    expect(windowActions({ stage: "payment", files: [file], actions: ["send"] } as never)).toEqual([
      "send",
    ]);
  });

  test("главная кнопка открывает «Файл клиенту»", async () => {
    net.reads["/orders/7"] = order({ stage: "documents", files: [file], actions: ["send", "handed"] }); // prettier-ignore
    await open();
    const main = document.querySelector<HTMLButtonElement>("button.primary")!;
    expect(main.textContent).toBe(t.orders.actions.send);
    await act(async () => main.click());
    expect(document.querySelectorAll("dialog")).toHaveLength(2);
    expect(page()).toContain(t.orders.sendTitle);
  });

  test("согласованный заказ не предупреждает, а помнит причины", async () => {
    const asked = [check("no_terms", "approval")];
    net.reads["/orders/7"] = order({ checks: asked });
    await open();
    expect(checks().className).toBe("order-checks approval");
    // Заказ у РОП: проверка на сейчас, а не на день отправки (круг 81).
    expect(checks().textContent).toContain(t.orders.checksWaitApproval);
    act(() => root.render(null));
    net.reads["/orders/7"] = order({ stage: "reserve", checks: asked, approved_at: AT });
    await open();
    expect(checks().className).toBe("order-checks ok");
    expect(checks().textContent).toContain(t.orders.checksApproved);
    expect(checks().querySelector("li")!.className).toBe("info");
    expect(checks().textContent).toContain(t.orderChecks.no_terms({}));
    act(() => root.render(null));
    // Вернули в черновик: прошлое согласие новую проверку не гасит.
    net.reads["/orders/7"] = order({ stage: "draft", checks: asked, approved_at: AT });
    await open();
    expect(checks().className).toBe("order-checks approval");
  });

  // Первый заказ новичка (круг 103): отказ говорил «в проверке есть запрет», а причина лежала
  // ниже экрана телефона. Запрет мог появиться, пока заказ собирали, — читаем свежую проверку.
  test("заказ не ушёл: отказ называет причины из свежей проверки", async () => {
    net.reads["/orders/7"] = order({ stage: "draft", actions: ["edit", "submit"], checks: [] });
    await open();
    const found = [check("no_price_type", "block", { lines: 1 }), check("no_terms", "approval")];
    net.reads["/orders/7"] = order({ stage: "draft", actions: ["edit", "submit"], checks: found });
    net.answer = () => Promise.reject(new ApiError(422, "order_blocked"));
    await press(t.orders.actions.submit);
    const why = t.orders.blocked(t.orderChecks.no_price_type({ lines: 1 }));
    const said = document.querySelector("dialog [role=alert]")!.textContent!.trim();
    expect(said).toBe(why);
    // Решение РОП заказ не держит: в отказе его нет.
    expect(said).not.toContain(t.orderChecks.no_terms({}));
    expect(checks().className).toBe("order-checks block");
  });

  // Отсрочка (круг 74): деньги придут после отгрузки, документ заказа — накладная.
  test("отсрочка: до отгрузки «Оплата получена» не главная, документ — накладная", async () => {
    const late = { deferral_days: 14, actions: ["pay", "upload"], stage: "documents" };
    net.reads["/orders/7"] = order(late);
    await open();
    const main = () => document.querySelector("button.primary")?.textContent;
    expect(main()).not.toBe(t.orders.actions.pay);
    await press(t.orders.actions.upload);
    const kind = () => document.querySelector<HTMLSelectElement>("dialog dialog select, dialog ~ dialog select")!; // prettier-ignore
    expect(kind().value).toBe("waybill");
    act(() => root.render(null));
    net.reads["/orders/7"] = order({ ...late, deferral_days: 0 });
    await open();
    expect(main()).toBe(t.orders.actions.pay);
    await press(t.orders.actions.upload);
    expect(kind().value).toBe("invoice");
  });

  test("окно решения РОП: поводы и долг по 1С, без других фактов", async () => {
    const debt = check("onec_debt", "info", { sum: "2500.00" });
    const checks = [check("no_terms", "approval"), debt, check("stock_unknown", "info")];
    net.reads["/orders/7"] = order({ actions: ["approve"], checks });
    await open(me(["orders.terms"]));
    await press(t.orders.decideTitle);
    const facts = [...document.querySelectorAll(".order-facts li")].map((li) => li.textContent);
    expect(facts).toEqual([
      t.orderChecks.no_terms({}),
      t.orderChecks.onec_debt({ sum: money("2500.00") }),
    ]);
  });

  test("РОП видит, где задать условия клиента", async () => {
    const opened = vi.fn();
    net.reads["/orders/7"] = order({ actions: ["approve"], checks: [check("no_terms", "approval")] }); // prettier-ignore
    await open(me(["orders.terms"]), opened);
    await press(t.orders.decideTitle);
    await press(t.orders.decideTermsOpen);
    expect(opened.mock.calls).toEqual([[3]]);
    for (const [who, client, code] of [
      [me(), opened, "no_terms"],
      [me(["orders.terms"]), null, "no_terms"],
      [me(["orders.terms"]), opened, "manual_price"],
    ] as const) {
      act(() => root.render(null));
      net.reads["/orders/7"] = order({ actions: ["approve"], checks: [check(code, "approval")] });
      await open(who, client);
      await press(t.orders.decideTitle);
      expect(buttons(t.orders.decideTermsOpen)).toHaveLength(0);
    }
  });

  test("закрыли карточку клиента — заказ читает себя заново, правка черновика цела", async () => {
    const at = (turn: number) =>
      show(
        createElement(
          CardTurn.Provider,
          { value: turn },
          createElement(OrderWindow, { me: me(), orderId: 7, onClose: none }),
        ),
      );
    const asked = [check("no_terms", "approval"), check("manual_price", "approval", { lines: 1 })];
    net.reads["/orders/7"] = order({ checks: asked });
    await at(0);
    expect(checks().textContent).toContain(t.orderChecks.no_terms({}));
    net.reads["/orders/7"] = order({ checks: asked.slice(1) });
    await at(1);
    expect(checks().textContent).not.toContain(t.orderChecks.no_terms({}));
    act(() => root.render(null));

    const draft = { stage: "draft", actions: ["edit", "submit"] };
    net.reads["/orders/7"] = order({ ...draft, checks: asked });
    await at(1);
    const note = () => document.querySelector("textarea")!;
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(note(), "звонить"); // prettier-ignore
      note().dispatchEvent(new Event("input", { bubbles: true }));
    });
    net.reads["/orders/7"] = order({ ...draft, checks: asked.slice(1) });
    await at(2);
    expect(note().value).toBe("звонить");
    expect(checks().textContent).not.toContain(t.orderChecks.no_terms({}));
  });

  test("тип цены не выбран — строка зовёт выбрать его, а не винит прайс", async () => {
    const draft = { stage: "draft", actions: ["edit", "submit"] };
    net.reads["/orders/7"] = order(draft);
    await open();
    const price = () => document.querySelector(".order-line-price small")!.textContent;
    expect(price()).toBe(t.orders.pickPriceType);
    act(() => root.render(null));
    net.reads["/orders/7"] = order({ ...draft, price_type_id: 1 });
    await open();
    expect(price()).toBe(t.orders.noListPrice);
  });
});

test("«Сообщения» без номеров не предлагают искать и отбирать", async () => {
  net.reads["/chat/channels"] = { items: [], can_connect: false };
  net.reads["/chat/dialogs"] = { items: [], total: 0 };
  await show(createElement(Chat, { me: me(["chat.reply"], ["chat"]) }));
  expect(page()).toContain(t.chat.noNumbersForYou);
  expect(document.querySelectorAll(".chat-list .toolbar")).toHaveLength(0);
  act(() => root.render(null));
  net.reads["/chat/channels"] = { items: [{ id: 1, title: "Отдел", kind: "whatsapp" }] };
  await show(createElement(Chat, { me: me(["chat.reply"], ["chat"]) }));
  expect(document.querySelectorAll(".chat-list .toolbar")).toHaveLength(1);
});

test("акт сверки: лиду без БИН сверять нечего, остальным — предлагают", async () => {
  const acts = async (values: object) => {
    const client = { id: 3, name: "Проба", contacts: [], mailing_consent: false, ...values };
    await show(
      createElement(ClientCard, {
        ...{ me: me(["clients.act"], ["clients"]), client: client as never },
        ...{ canEdit: false, canUndo: false, onChange: none, onClose: none },
      }),
    );
    const found = document.querySelectorAll(".act-part").length;
    act(() => root.render(null));
    return found;
  };
  expect(await acts({ lead: true, bin: "" })).toBe(0);
  expect(await acts({ lead: true, bin: "123456789012" })).toBe(1); // покупатель 1С без заказов в CRM
  expect(await acts({ lead: false, bin: "" })).toBe(1);
});

test("поиск товара: без типа цены зовёт выбрать его, с типом — винит прайс", async () => {
  vi.useFakeTimers();
  const found = { ...{ id: 2, name: "Кунжут", code: "1", unit: "кг", price: null, group: "" } };
  net.reads["/orders/products"] = [{ ...found, pack_label: "", stock: null, free: null }];
  for (const [type, text] of [
    [null, t.orders.pickPriceType],
    [1, t.orders.noListPrice],
  ] as const) {
    net.reads["/orders/7"] = order({
      ...{ stage: "draft", actions: ["edit"], lines_items: [], price_type_id: type },
    });
    await show(createElement(OrderWindow, { me: me(), orderId: 7, onClose: none }));
    const input = document.querySelector<HTMLInputElement>(".order-search input")!;
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, "кун");
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await act(async () => vi.advanceTimersByTimeAsync(1000));
    expect(document.querySelector(".order-found-price")!.textContent).toBe(text);
    act(() => root.render(null));
  }
  vi.useRealTimers();
});
