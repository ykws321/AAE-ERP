// Путь образца (T62, круг 91, D-309): склад говорит «образца нет» и снимает ошибочную выдачу,
// менеджер видит срок отзыва, исправляет отзыв и открывает сделку.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { ReactElement } from "react";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ApiError } from "./api";
import type { Me } from "./api";
import { needsSample, taskText } from "./deals";
import { StartView } from "./nav";
import { t } from "./strings";
import type { SampleRequest, TaskItem } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const s = t.samples;
const AT = "2026-12-20T05:00:00Z";
const salt = { product_id: 11, name: "Соль", quantity: "1.000", unit: "кг", missing: false };
const rice = { product_id: 12, name: "Рис", quantity: "2.000", unit: "кг", missing: false };
const base: SampleRequest = {
  ...{ id: 6, status: "requested", client: { id: 3, name: "Проба" }, deal_id: 5, owner: "Дана" },
  ...{ note: "", tech_note: "", result: "", result_note: "", created_at: AT, issued_at: null },
  ...{ done_at: null, feedback_due: null, deal_closed: false, lines: [salt, rice] },
} as SampleRequest;
const make = (part: Partial<SampleRequest> = {}): SampleRequest => ({ ...base, ...part });
const given = { status: "issued", issued_at: AT, feedback_due: "2999-01-01T05:00:00Z" } as const;

let reads: Record<string, unknown> = {};
let next: SampleRequest | ApiError = base;
const posts: [string, unknown][] = [];
const asked: string[] = [];
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) => {
    asked.push(path);
    return path in reads ? Promise.resolve(reads[path]) : new Promise(() => undefined);
  },
  postJson: (path: string, body: unknown) => {
    posts.push([path, body]);
    return next instanceof ApiError ? Promise.reject(next) : Promise.resolve(next);
  },
}));

let root: Root;
beforeEach(() => {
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
  reads = {};
  posts.length = 0;
  asked.length = 0;
});

const text = () => document.body.textContent ?? "";
const buttons = () => [...document.querySelectorAll("button")];
const labels = () => buttons().map((item) => item.textContent);
const show = (screen: ReactElement) => act(async () => root.render(screen));
const press = (label: string, at = 0) =>
  act(async () =>
    buttons()
      .filter((item) => item.textContent === label)
      [at]!.click(),
  );
const user = (...actions: string[]) =>
  ({ id: 5, actions, menu: ["samples", "clients"] }) as unknown as Me;
const store = user("samples.issue", "samples.all");
const manager = user("samples.request", "samples.result");

async function open(part: Partial<SampleRequest>, me: Me, props: object = {}) {
  const { SampleWindow } = await import("./sections/Samples");
  const row = make(part);
  reads["/api/v1/samples/6"] = row;
  const extra = me === store ? { store: true, sample: row } : {};
  await show(
    createElement(SampleWindow, { me, sampleId: 6, onClose: () => undefined, ...extra, ...props }),
  );
}

test("склад отмечает, какого образца нет, и снимает отметку", async () => {
  await open({}, store);
  expect(labels().filter((label) => label === s.missing)).toHaveLength(2);
  next = make({ lines: [salt, { ...rice, missing: true }] });
  await press(s.missing, 1);
  expect(posts.pop()).toEqual([
    "/api/v1/stock/samples/6/missing",
    { product_id: 12, missing: true },
  ]);
  expect(text()).toContain(s.missingLine);
  expect(text()).toContain(s.missingDone);
  expect(labels()).toContain(s.issue); // соль есть: её можно выдать
  expect(text()).not.toContain(s.missingHint); // подсказка — менеджеру
  next = base;
  await press(s.found);
  expect(posts.pop()?.[1]).toEqual({ product_id: 12, missing: false });
  expect(text()).toContain(s.foundDone);
});

test("нет ничего из заявки: кнопки «Образцы выданы» нет, сказано почему", async () => {
  await open({ lines: [{ ...salt, missing: true }] }, store);
  expect(labels()).not.toContain(s.issue);
  expect(text()).toContain(s.nothing);
  await open({ ...given, lines: [{ ...salt, missing: true }] }, store, { key: 2 });
  expect(text()).not.toContain(s.nothing); // уже выдано: выдавать нечего и не нужно
});

test("выдача без вопроса: у неё есть путь назад", async () => {
  await open({}, store);
  next = make(given);
  await press(s.issue);
  expect(posts.pop()).toEqual(["/api/v1/stock/samples/6/issue", {}]);
  expect(labels()).not.toContain(s.missing);
  next = base;
  await press(s.back);
  expect(posts.pop()).toEqual(["/api/v1/stock/samples/6/back", {}]);
  expect(labels()).toContain(s.issue);
  expect(text()).toContain(s.backDone);
});

test("заявку отменили под рукой: окно склада перечитывает её по своему адресу", async () => {
  await open({}, store);
  reads["/api/v1/stock/samples/6"] = make({ status: "cancelled" });
  next = new ApiError(409, "sample_status");
  await press(s.issue);
  expect(asked).toEqual(["/api/v1/stock/samples/6"]);
  expect(text()).toContain(s.status.cancelled);
  expect(labels()).not.toContain(s.issue);
});

test("менеджер видит, чего нет, и что можно сделать", async () => {
  await open({ lines: [salt, { ...rice, missing: true }] }, manager);
  expect(text()).toContain(s.missingLine);
  expect(text()).toContain(s.missingHint);
  expect(labels()).not.toContain(s.missing); // отмечает склад
  expect(labels()).toContain(s.cancel);
  await open({}, manager, { key: 2 });
  expect(text()).not.toContain(s.missingHint); // всё на складе есть: решать нечего
});

test("выдали не всё: клиент этого товара не получил", async () => {
  await open({ ...given, lines: [salt, { ...rice, missing: true }] }, manager);
  expect(text()).toContain(s.notIssued);
  expect(text()).not.toContain(s.missingHint);
  expect(labels()).not.toContain(s.back); // снимает склад
});

test("отзыв можно исправить: форма открывается с прежним ответом", async () => {
  const done = { status: "done", result: "bad", result_note: "Горчит", done_at: AT } as const;
  await open(done, manager);
  expect(text()).toContain(s.next.bad);
  expect(document.querySelector("[type=radio]")).toBeNull();
  await press(s.fixResult);
  const picked = document.querySelector<HTMLInputElement>("[type=radio]:checked");
  expect(picked?.value).toBe("bad");
  await act(async () => document.querySelector<HTMLElement>("[type=radio][value=good]")!.click());
  next = make({ ...done, result: "good" });
  await act(async () =>
    picked!.closest("form")!.dispatchEvent(new Event("submit", { bubbles: true })),
  );
  expect(posts).toEqual([["/api/v1/samples/6/answer", { result: "good", note: "Горчит" }]]);
  expect(text()).toContain(s.next.good);
  expect(document.querySelector("[type=radio]")).toBeNull(); // исправил — форма закрылась
});

test("правка отзыва не прошла: форма открыта, ошибка стоит в ней", async () => {
  await open({ status: "done", result: "bad", done_at: AT }, manager);
  await press(s.fixResult);
  // Отзыв стоит 1 раз: в форме.
  expect(document.querySelectorAll(".card-part h3")).toHaveLength(0);
  next = new ApiError(500, "server_error");
  const form = document.querySelector<HTMLElement>("[type=radio]")!.closest("form")!;
  await act(async () => form.dispatchEvent(new Event("submit", { bubbles: true })));
  expect(form.isConnected).toBe(true);
  expect(form.querySelector(".error")?.textContent?.trim()).toBe(t.errors.server_error);
});

test("склад не видит отзыв клиента и его срок", async () => {
  await open({ ...given, feedback_due: "2026-01-05T05:00:00Z" }, store);
  expect(document.querySelector(".late")).toBeNull();
  expect(text()).not.toContain(s.feedbackDue("05.01.2026"));
  reads["/api/v1/stock/samples/6"] = make({ status: "done" });
  next = new ApiError(409, "sample_status");
  await press(s.back);
  expect(text()).toContain(s.status.done);
  expect(text()).not.toContain(s.result);
  expect(labels()).not.toContain(s.back);
  const { SampleCard } = await import("./sections/Samples");
  const past = make({ ...given, feedback_due: "2026-01-05T05:00:00Z" });
  await show(createElement(SampleCard, { row: past, store: true, onOpen: () => undefined }));
  expect(document.querySelector(".late")).toBeNull();
});

test("сделка закрыта: совета про заказ нет", async () => {
  await open({ status: "done", result: "good", deal_closed: true }, manager);
  expect(text()).not.toContain(s.next.good);
});

test("из заявки открывают её сделку, а в окне самой сделки ссылки нет", async () => {
  await open({}, manager, { openDeal: true });
  expect(labels()).toContain(s.openDeal);
  await open({}, manager, { key: 2 });
  expect(labels()).not.toContain(s.openDeal);
  await open({ deal_id: null }, manager, { openDeal: true, key: 3 });
  expect(labels()).not.toContain(s.openDeal);
});

test("карточка: срок отзыва, красный — когда прошёл; закрытая сделка не торопит", async () => {
  const { SampleCard } = await import("./sections/Samples");
  const card = async (part: Partial<SampleRequest>) => {
    await show(createElement(SampleCard, { row: make(part), onOpen: () => undefined }));
    const late = document.querySelector(".late")?.textContent ?? "";
    return { all: text(), late };
  };
  expect((await card(given)).late).toBe("");
  expect((await card(given)).all).toContain(s.feedbackDue("01.01.2999"));
  const past = { ...given, feedback_due: "2026-01-05T05:00:00Z" };
  expect((await card(past)).late).toBe(s.feedbackDue("05.01.2026"));
  const closed = await card({ ...past, deal_closed: true });
  expect([closed.late, closed.all.includes(s.dealClosed)]).toEqual(["", true]);
  expect((await card({})).all).not.toContain(s.missingMark);
  const gone = [{ ...salt, missing: true }];
  expect((await card({ lines: gone })).all).toContain(s.missingMark);
  expect((await card({ ...given, lines: gone })).all).not.toContain(s.missingMark);
});

const task = (kind: string) =>
  ({
    ...{ id: 9, deal_id: 5, funnel: "new_client", kind, title: "", client: "Проба", state: "open" },
    ...{ due_at: AT, overdue: true, assignee: "Дана", can_reopen: false, claim_id: null },
  }) as unknown as TaskItem;

test("задачу об образцах закрывает заявка, а не «Готово»", () => {
  expect(["sample_feedback", "sample_missing"].map((kind) => needsSample({ kind }))).toEqual([
    true,
    true,
  ]);
  expect(["samples", "sample", "trial", ""].map((kind) => needsSample({ kind }))).toEqual([
    false,
    false,
    false,
    false,
  ]);
  expect(taskText(task("sample_missing"))).toBe(t.dealTasks.new_client_sample_missing);
});

const deal = {
  ...{ id: 5, funnel: "new_client", stage: "trial", result: "open", source: "", title: "" },
  ...{ next_stages: [], needs_terms: "", closed_chat: null, missing: [], events: [], facts: {} },
  ...{ client_id: 3, client: "Проба", city: "", owner_id: 5, owner: "Дана", due_at: null },
  overdue: false,
};

test("сделка: задача об образцах ведёт к заявкам ниже, «Готово» у неё нет", async () => {
  reads["/api/v1/deals/5"] = {
    ...deal,
    tasks: [
      task("sample_feedback"),
      { ...task("sample_feedback"), id: 11, state: "done" },
      { ...task(""), id: 10, title: "Позвонить" },
    ],
  };
  reads["/api/v1/deals/meta"] = {
    funnels: [{ code: "new_client", stages: [{ code: "trial", hours: 1 }] }],
    ...{ facts: [], system_funnels: [], managers: [], people: [], reasons: ["price"] },
  };
  reads["/api/v1/samples"] = { items: [], counts: {}, total: 0 };
  const { default: DealWindow } = await import("./sections/DealWindow");
  await show(createElement(DealWindow, { me: manager, dealId: 5, onClose: () => undefined }));
  expect(labels().filter((label) => label === t.deals.done)).toHaveLength(1);
  expect(labels().filter((label) => label === s.taskOpen)).toHaveLength(1);
  const moved: string[] = [];
  Element.prototype.scrollIntoView = function () {
    moved.push(this.querySelector("h3")?.textContent ?? "");
  };
  await press(s.taskOpen);
  expect(moved).toEqual([s.inDeal]);
  expect(posts).toEqual([]);
});

test("«Мой день»: задача об образцах открывает сделку", async () => {
  const lists = { terms: [], free: [], today: [], leads: [], idle: [], due: [], risk: [] };
  const totals = { free: 0, overdue: 1, today: 0, leads: 0, idle: 0, due: 0, risk: 0 };
  reads["/api/v1/today"] = { sales: true };
  const overdue = [task("sample_missing")];
  reads["/api/v1/deals/my-day"] = { ...lists, overdue, totals, open: 1, later: 0 };
  const { default: MyDay } = await import("./sections/MyDay");
  await show(createElement(MyDay, { me: { ...manager, role: "manager" } as never }));
  expect(labels()).not.toContain(t.deals.done);
  asked.length = 0;
  await press(s.taskOpen);
  expect(asked).toContain("/api/v1/deals/5");
});

test("раздел «Образцы»: сделка открывается поверх заявки", async () => {
  reads["/api/v1/samples"] = { items: [base], counts: { requested: 1 }, total: 1 };
  reads["/api/v1/samples/6"] = base;
  const { default: Samples } = await import("./sections/Samples");
  await show(createElement(Samples, { me: manager }));
  await act(async () => document.querySelector<HTMLElement>(".deal-card")!.click());
  await press(s.openDeal);
  expect(asked).toContain("/api/v1/deals/5");
  expect(text()).toContain(s.title(6));
  // Технолог сделок не видит: ссылки у него нет.
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  root = createRoot(document.body.appendChild(document.createElement("div")));
  await show(createElement(Samples, { me: { ...manager, menu: ["samples"] } as never }));
  await act(async () => document.querySelector<HTMLElement>(".deal-card")!.click());
  expect(text()).toContain(s.title(6));
  expect(labels()).not.toContain(s.openDeal);
});

test("раздел «Склад»: окно работает по адресам склада, срока отзыва нет", async () => {
  const past = make({ ...given, feedback_due: "2026-01-05T05:00:00Z" });
  reads["/api/v1/stock/orders"] = { items: [], counts: {}, total: 0 };
  reads["/api/v1/stock/samples"] = { items: [past], counts: { issued: 1 }, total: 1 };
  const { default: Stock } = await import("./sections/Stock");
  const screen = createElement(Stock, { me: store });
  await show(createElement(StartView, { value: "samples_issued" }, screen));
  expect(text()).toContain(s.short(6));
  expect(document.querySelector(".late")).toBeNull();
  await act(async () => document.querySelector<HTMLElement>(".deal-card")!.click());
  next = base;
  await press(s.back);
  expect(posts.pop()?.[0]).toBe("/api/v1/stock/samples/6/back");
});

test("карточка клиента: из заявки открывается её сделка", async () => {
  reads["/api/v1/samples"] = { items: [base], counts: {}, total: 1 };
  reads["/api/v1/samples/6"] = base;
  reads["/api/v1/deals/5"] = { ...deal, tasks: [] };
  const { default: ClientCard } = await import("./sections/ClientCard");
  const client = { id: 3, name: "Проба", bin: "", contacts: [], mailing_consent: false };
  const props = { me: manager, client, canEdit: false, canUndo: false };
  const card = createElement(ClientCard, {
    ...props,
    ...{ onChange: () => undefined, onClose: () => undefined },
  } as never);
  await show(card);
  await act(async () => document.querySelector<HTMLElement>(".merges button")!.click());
  await press(s.openDeal);
  expect(asked).toContain("/api/v1/deals/5");
  // Закрыли сделку — на экране заявка, из которой её открыли, затем карточка (T62, круг 100).
  const titles = () => [...document.querySelectorAll("dialog h2")].map((item) => item.textContent);
  const close = async () => {
    const top = [...document.querySelectorAll("dialog")].at(-1)!;
    await act(async () => void top.dispatchEvent(new Event("close")));
  };
  expect(titles()).toEqual([s.title(6), "Проба"]);
  await close();
  expect(titles()).toEqual([s.title(6)]);
  await close();
  expect(titles()).toEqual(["Проба"]);
});
