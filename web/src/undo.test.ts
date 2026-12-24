// «Ошибся — как вернуть» (T62, круг 64, D-237). Частый шаг в 1 нажатие даёт «Вернуть», шаг без пути
// назад спрашивает. Раньше промах по соседней кнопке закрывал задачу или вопрос навсегда.
import { act, createElement } from "react";
import type { ReactElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { setAsker } from "./ask";
import type { Question } from "./ask";
import type { Me } from "./api";
import { StartView } from "./nav";
import { t } from "./strings";
import { UNDO_SHOWN, dropUndo, offerUndo } from "./undo";
import { UndoBar } from "./UndoBar";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

type Post = { path: string; body: Record<string, unknown> };
type Reader = (query: string) => unknown;
const API = "/api/v1";
const AT = "2026-12-23T05:00:00Z";
let root: Root;
let posts: Post[];
let gets: string[];
let reads: Record<string, unknown>;
let answers: Record<string, unknown>;
let agrees: boolean;
let asked: Question[];

const text = () => document.body.textContent ?? "";
const bar = () => document.querySelector(".undo-bar");
const buttons = (name: string) =>
  [...document.querySelectorAll("button")].filter((item) => item.textContent?.trim() === name);
const wait = (ms = 0) => act(async () => new Promise((done) => setTimeout(done, ms)));
const click = async (item?: HTMLElement | null) => {
  expect(item).toBeTruthy();
  act(() => item?.click());
  await wait(5);
};
const press = (name: string, index = 0) => click(buttons(name)[index]);
const show = async (element: ReactElement, view = "") => {
  const start = createElement(StartView, { value: view }, element);
  act(() => root.render(createElement("div", null, start, createElement(UndoBar, { place: "a" }))));
  await wait(20);
};
const paths = () => posts.map((row) => row.path);

beforeEach(() => {
  [posts, gets, asked] = [[], [], []];
  [reads, answers, agrees] = [{}, {}, true];
  document.cookie = "csrftoken=probe";
  HTMLDialogElement.prototype.showModal = function open() {
    this.setAttribute("open", "");
  };
  HTMLDialogElement.prototype.close = function close() {
    this.removeAttribute("open");
    this.dispatchEvent(new Event("close"));
  };
  Element.prototype.scrollIntoView = () => undefined;
  setAsker(async (question) => {
    asked.push(question);
    return agrees;
  });
  vi.stubGlobal("fetch", async (path: string, options?: RequestInit) => {
    const [place] = path.replace(API, "").split("?");
    const headers = { "content-type": "application/json" };
    if (options?.method !== "POST") {
      gets.push(path.replace(API, ""));
      const read = reads[place] ?? {};
      const page = typeof read === "function" ? (read as Reader)(path.split("?")[1] ?? "") : read;
      return new Response(JSON.stringify(page), { headers });
    }
    posts.push({ path: place, body: JSON.parse(String(options.body ?? "{}")) });
    const answer = (answers[place] ?? {}) as { status?: unknown };
    const status = typeof answer.status === "number" ? answer.status : 200;
    return new Response(JSON.stringify(answer), { headers, status });
  });
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(() => {
  act(() => root.unmount());
  document.body.innerHTML = "";
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

// ---------- Полоса ----------

test("полоса возвращает шаг и просит прочитать список", async () => {
  await show(createElement("p"));
  expect(bar()).toBeNull();
  const steps: string[] = [];
  const back = () => Promise.resolve(steps.push("back"));
  act(() => offerUndo("Готово: Проба", back, () => steps.push("after")));
  expect(bar()?.textContent).toContain("Готово: Проба");
  await press(t.undo.back);
  expect(steps).toEqual(["back", "after"]);
  expect(bar()).toBeNull();
});

test("возврат не прошёл: полоса говорит почему и остаётся", async () => {
  await show(createElement("p"));
  const after = vi.fn();
  act(() => offerUndo("Готово: Проба", () => Promise.reject(new Error("нет")), after));
  await press(t.undo.back);
  // Причина отказа не режется до 2 строк, как длинное имя.
  expect(bar()?.querySelector("span.error")?.textContent).toBe(t.errors.server_error);
  expect(bar()?.querySelector(".undo-text")).toBeNull();
  expect(after).not.toHaveBeenCalled();
  await click(bar()?.querySelector<HTMLElement>(`[aria-label="${t.close}"]`));
  expect(bar()).toBeNull();
});

test("полоса уходит через минуту и вместе с разделом, новый шаг заменяет прежний", async () => {
  vi.useFakeTimers();
  const at = (place: string) =>
    act(async () => root.render(createElement(UndoBar, { place }))).then(() => undefined);
  await at("today");
  const offer = (name: string) =>
    act(() =>
      offerUndo(
        name,
        () => Promise.resolve(),
        () => {},
      ),
    );
  offer("Первый");
  await act(async () => vi.advanceTimersByTime(40_000));
  offer("Второй");
  expect(document.querySelectorAll(".undo-bar")).toHaveLength(1);
  await act(async () => vi.advanceTimersByTime(59_000)); // время первого вышло, второй стоит
  expect(bar()?.textContent).toContain("Второй");
  await act(async () => vi.advanceTimersByTime(1_000));
  expect(bar()).toBeNull();
  expect(UNDO_SHOWN).toBe(60_000);
  offer("Третий");
  await at("orders");
  expect(bar()).toBeNull();
});

test("пока возврат шёл, появился новый шаг: его полоса остаётся", async () => {
  await show(createElement("p"));
  let finish = () => {};
  act(() =>
    offerUndo(
      "Первый",
      () => new Promise<void>((done) => (finish = done)),
      () => {},
    ),
  );
  await press(t.undo.back);
  act(() =>
    offerUndo(
      "Второй",
      () => Promise.resolve(),
      () => {},
    ),
  );
  await act(async () => finish());
  expect(bar()?.textContent).toContain("Второй");
  act(() => dropUndo());
});

// ---------- Списки раздела ----------

const task = (id: number) => ({
  ...{ id, deal_id: 5, client: `Клиент ${id}`, funnel: "new_client", kind: "", title: "Позвонить" },
  ...{ due_at: AT, state: "open", overdue: true, assignee: "", can_reopen: false },
});

test("«Мой день»: «Готово» у задачи возвращается", async () => {
  const day = (ids: number[]) => ({
    ...{
      free: [],
      overdue: ids.map(task),
      today: [],
      leads: [],
      idle: [],
      risk: [],
      due: [],
      returns: [],
    },
    ...{ open: 2, later: 0 },
    totals: {
      free: 0,
      overdue: ids.length,
      today: 0,
      leads: 0,
      idle: 0,
      risk: 0,
      due: 0,
      returns: 0,
    },
  });
  reads["/today"] = { sales: true, role: "manager", blocks: [], arrived: 0, asks: 0, payments: 0 };
  reads["/deals/my-day"] = day([1, 2]);
  const { default: MyDay } = await import("./sections/MyDay");
  const me = { role: "manager", menu: ["today"], actions: [] } as unknown as Me;
  await show(createElement(MyDay as never, { me }));
  reads["/deals/my-day"] = day([1]);
  await press(t.deals.done, 1);
  expect(paths()).toEqual(["/deals/tasks/2/done"]);
  expect(text()).not.toContain("Клиент 2Позвонить");
  expect(bar()?.textContent).toContain(t.undo.task("Клиент 2", "Позвонить"));
  reads["/deals/my-day"] = day([1, 2]);
  await press(t.undo.back);
  expect(paths().at(-1)).toBe("/deals/tasks/2/reopen");
  await wait(20);
  expect(buttons(t.deals.done)).toHaveLength(2);
});

test.each([
  [t.demand.done, "done", t.undo.told],
  [t.demand.cancel, "cancel", t.undo.waitingOff],
] as const)("товар пришёл: «%s» возвращается", async (name, step, said) => {
  reads["/demand/waiting"] = [
    {
      ...{ id: 4, client_id: 3, client: "Проба", product_id: 9, product: "Глазурь", unit: "кг" },
      ...{ quantity: "5.000", docs: "with", state: "arrived", arrived_at: AT, owner: "" },
    },
  ];
  const { ArrivedBlock } = await import("./sections/Demand");
  const changed = vi.fn();
  await show(createElement(ArrivedBlock, { turn: 0, onChanged: changed }));
  await press(name);
  expect(bar()?.textContent).toContain(said("Проба", "Глазурь"));
  await press(t.undo.back);
  expect(paths()).toEqual([`/demand/waiting/4/${step}`, "/demand/waiting/4/reopen"]);
  expect(changed).toHaveBeenCalledTimes(2);
});

test("вопрос клиента: «Не спрос» возвращается", async () => {
  reads["/demand/asks"] = [
    {
      ...{ id: 6, dialog_id: 2, client_id: 3, client: "Проба", name: "кокос", product: "" },
      ...{ unit: "", text: "Есть кокос?", sent_at: AT },
    },
  ];
  answers["/demand/asks/6"] = [];
  const { AskBlock } = await import("./sections/Demand");
  const changed = vi.fn();
  await show(createElement(AskBlock, { turn: 0, onChanged: changed }));
  await press(t.demand.askDrop);
  expect(bar()?.textContent).toContain(t.undo.ask("Проба", "кокос"));
  await press(t.undo.back);
  expect(paths()).toEqual(["/demand/asks/6", "/demand/asks/6/reopen"]);
  expect(changed).toHaveBeenCalledTimes(2);
});

test("пара товаров: ответ возвращается, список читается заново", async () => {
  const pair = {
    ...{ id: 8, kind: "swap", clients: 3, product: { id: 1, name: "Какао" } },
    other: { id: 2, name: "Кокос" },
  };
  reads["/demand/pairs"] = { total: 1, items: [pair] };
  answers["/demand/pairs/8"] = { total: 0, items: [] };
  const { PairsView } = await import("./sections/Demand");
  await show(createElement(PairsView));
  await press(t.demand.pairReject);
  expect(text()).toContain(t.demand.pairsNone);
  expect(bar()?.textContent).toContain(t.demand.pairLabel(t.demand.pairReject, "Какао", "Кокос"));
  await press(t.undo.back);
  expect(paths().at(-1)).toBe("/demand/pairs/8/reopen");
  await wait(20);
  expect(buttons(t.demand.pairReject)).toHaveLength(1);
  await press(t.demand.pairAccept.swap);
  expect(bar()?.textContent).toContain(t.demand.pairAccept.swap);
});

const setup = {
  ...{ can_edit: true, can_history: false, groups: [], names: {}, price_types: [] },
  industries: [
    {
      ...{ id: 1, name: "Торты", keywords: "", groups: [], products: [], excluded: [] },
      ...{ related: [], count: 0, gone_groups: [], gone_products: [], updated_at: AT },
    },
  ],
};
const hints = (items: object[]) => ({
  ...{ items, running: false, started_at: AT, finished_at: AT, error: "", made: 1 },
});

test("подсказка прайса: отклонённая возвращается, у принятой возврата нет", async () => {
  const hint = { group: "Глазури", count: 2, industries: [1], why: "" };
  reads["/prices/hints"] = hints([hint]);
  answers["/prices/hints/decide"] = hints([]);
  const { default: PriceIndustries } = await import("./sections/PriceIndustries");
  const props = { setup, onChanged: () => {}, onReload: () => {} } as never;
  await show(createElement(PriceIndustries, props));
  await press(t.prices.decline);
  expect(bar()?.textContent).toContain(t.undo.hint("Глазури"));
  await press(t.undo.back);
  expect(posts.at(-1)).toEqual({ path: "/prices/hints/reopen", body: { group: "Глазури" } });
  await wait(20);
  await press(t.prices.accept);
  expect(posts.at(-1)?.body.accept).toBe(true);
  expect(bar()).toBeNull();
});

// ---------- Окна: строка стоит на месте ----------

const client = (id: number) => ({
  ...{ id, name: `Клиент ${id}`, city: "", contact_person: "", activity: "", status: "" },
  ...{ last_contact_on: null, manager_name: "", owner_name: "", contacts: [], phones: [] },
});
const pairs = (from: number, to: number, total: number) => ({
  total,
  items: Array.from({ length: to - from + 1 }, (_, at) => ({
    ...{ id: from + at, score: 0.8, reasons: [], needs_head: false },
    ...{ low: client(100 + from + at), high: client(200 + from + at) },
  })),
});

test("похожие клиенты: «разные» возвращается, «Показать ещё» вопросы не пропускает", async () => {
  reads["/clients/pairs"] = pairs(1, 20, 25);
  const { default: Pairs } = await import("./sections/Pairs");
  await show(createElement(Pairs, { head: true, onClose: () => undefined }));
  expect(text()).toContain(t.pairs.left(25));
  await press(t.pairs.different);
  await press(t.pairs.different);
  expect(text()).toContain(t.pairs.left(23));
  expect(text()).toContain(t.undo.different("Клиент 101", "Клиент 201"));
  await press(t.undo.back, 1);
  expect(paths()).toEqual(["/clients/pairs/1", "/clients/pairs/2", "/clients/pairs/2/reopen"]);
  expect(text()).toContain(t.pairs.left(24));
  // Вернули 1 ответ: другой закрытый вопрос остаётся закрытым.
  expect(document.querySelectorAll(".undo-row")).toHaveLength(1);
  // Закрыт 1 вопрос: на сервере 21-й стал 20-м. Список читается заново и его не пропускает.
  const left = pairs(2, 25, 24);
  reads["/clients/pairs"] = (query: string) => {
    const from = Number(new URLSearchParams(query).get("offset"));
    return { total: 24, items: left.items.slice(from, from + 20) };
  };
  await press(t.more);
  expect(text()).toContain(t.pairs.left(24));
  expect(document.querySelectorAll(".pairs > li")).toHaveLength(24);
  expect(text()).toContain("Клиент 121");
  expect(buttons(t.more)).toHaveLength(0);
});

test.each([
  [0, "Клиент 101", "Клиент 201"],
  [1, "Клиент 201", "Клиент 101"],
])("похожие клиенты: слияние говорит, где его отменить (%s)", async (side, kept, gone) => {
  reads["/clients/pairs"] = pairs(1, 2, 2);
  const { default: Pairs } = await import("./sections/Pairs");
  await show(createElement(Pairs, { head: true, onClose: () => undefined }));
  await press(t.pairs.keep, side);
  expect(posts[0].body).toEqual({ verdict: "same", keep: side ? 201 : 101 });
  expect(document.querySelector(".ok-line")?.textContent).toBe(t.pairs.merged(kept, gone));
});

test("похожие клиенты: ответили на всю страницу — «Показать ещё» остаётся", async () => {
  reads["/clients/pairs"] = { ...pairs(1, 1, 2) };
  const { default: Pairs } = await import("./sections/Pairs");
  await show(createElement(Pairs, { head: true, onClose: () => undefined }));
  await press(t.pairs.different);
  expect(buttons(t.more)).toHaveLength(1);
  expect(text()).not.toContain(t.pairs.empty);
  // Ответили на всё: «не нашла» было бы неправдой, строка с «Вернуть» стоит на месте.
  act(() => root.render(null));
  reads["/clients/pairs"] = pairs(1, 1, 1);
  await show(createElement(Pairs, { head: true, onClose: () => undefined }));
  await press(t.pairs.different);
  expect(text()).toContain(t.pairs.left(0));
  expect(text()).not.toContain(t.pairs.empty);
});

test("история покупок: обмен добавил продажу — история читается заново, без повторов", async () => {
  const sale = (id: number) => ({
    ...{ id, day: "2026-12-01", number: `П-${id}`, kind: "sale", total: "10", base: "main" },
    ...{ lines: [], products: [], docs: "with", returned: false },
  });
  const page = (ids: number[], count: number, more: boolean) => ({
    ...{ count, more, years: [], first: null, last: null, total: "0", rows: ids.map(sale) },
  });
  reads["/orders/clients/3/sales"] = (query: string) =>
    query.includes("offset=2") ? page([2, 1], 4, false) : page([3, 2], 3, true);
  const { default: SalesPart } = await import("./sections/SalesPart");
  await show(createElement(SalesPart as never, { clientId: 3 }));
  reads["/orders/clients/3/sales"] = (query: string) =>
    query.includes("offset=2") ? page([2, 1], 4, false) : page([4, 3], 4, true);
  await press(t.orders.sales1c.more);
  expect(text()).toContain("П-4");
  expect(text().split("П-3")).toHaveLength(2);
});

test("профиль клиента: убранный факт стоит на месте и возвращается прежним", async () => {
  const fact = (state: string) => ({
    ...{ id: 7, field: "needs", value: "мука", state, sources: [], by: "", changed_at: null },
  });
  reads["/agent/clients/3/profile"] = {
    ...{ state: "ready", built_at: AT, messages: 5, facts: [fact("new")] },
  };
  const { default: ProfilePart } = await import("./sections/ProfilePart");
  await show(createElement(ProfilePart, { clientId: 3, canEdit: true }));
  const read = gets.length;
  await click(document.querySelector<HTMLElement>(`[aria-label="${t.clientProfile.remove}"]`));
  expect(document.querySelector(".profile-fact")?.textContent).toContain(t.undo.fact("мука"));
  expect(gets).toHaveLength(read); // список не перечитан: строка на месте
  await press(t.undo.back);
  expect(posts.map((row) => row.body)).toEqual([{ state: "removed" }, { state: "new" }]);
  expect(document.querySelector(".undo-row")).toBeNull();
});

const deal = (result = "open") => ({
  ...{ id: 5, client: "Проба", client_id: 3, funnel: "new_client", stage: "second", owner: "" },
  next_stages: ["first"],
  needs_terms: "",
  closed_chat: null,
  missing: [],
  ...{ owner_id: 1, result, due_at: AT, facts: {}, events: [], lost_reason: "", lost_note: "" },
  tasks: [
    { ...task(8), title: "Моя", state: "done", can_reopen: true },
    { ...task(9), title: "Чужая", state: "done", can_reopen: false },
  ],
});
const meta = {
  funnels: [
    { code: "new_client", stages: ["first", "second"].map((code) => ({ code, minutes: 60 })) },
  ],
  ...{ system_funnels: [], facts: [], reasons: [], sources: [], people: [] },
};
const noOrders = { orders: [], orders_total: 0, can_order: true };
const boss = {
  menu: ["samples", "orders"],
  actions: ["deals.work", "samples.issue", "prices.edit", "campaigns.approve"],
} as unknown as Me;

test("окно сделки: свою отметку «Готово» снимают, чужую нет", async () => {
  reads["/deals/5"] = deal();
  reads["/deals/meta"] = meta;
  reads["/orders/clients/3"] = noOrders;
  const { default: DealWindow } = await import("./sections/DealWindow");
  await show(createElement(DealWindow as never, { me: boss, dealId: 5, onClose: () => undefined }));
  expect(buttons(t.undo.back)).toHaveLength(1);
  await press(t.undo.back);
  expect(paths()).toEqual(["/deals/tasks/8/reopen"]);
});

// ---------- Шаг без пути назад спрашивает ----------

// «Нет» ничего не шлёт, «Да» шлёт. Вопрос называет последствие.
async function asks(open: () => HTMLElement | undefined, question: Question, path: string) {
  agrees = false;
  await click(open());
  expect(asked).toEqual([question]);
  expect(posts.filter((row) => row.path === path)).toEqual([]);
  agrees = true;
  await click(open());
  expect(posts.map((row) => row.path)).toContain(path);
}

test("успех сделки спрашивает", async () => {
  reads["/deals/5"] = deal();
  reads["/deals/meta"] = meta;
  reads["/orders/clients/3"] = noOrders;
  answers["/deals/5/won"] = deal("won");
  const { default: DealWindow } = await import("./sections/DealWindow");
  await show(createElement(DealWindow as never, { me: boss, dealId: 5, onClose: () => undefined }));
  await asks(() => buttons(t.deals.won)[0], t.deals.wonAsk, "/deals/5/won");
});

const list = {
  ...{ id: 5, title: "Опт", gone_products: [], created_by: "", mine: true, updated_at: AT },
  spec: { price_types: [1] },
};
const card = {
  ...{ id: 4, name: "Торт", industry_id: null, industry: "", sale_price: "500.00", missing: 0 },
  ...{ units_per_day: "100", other_share: "0", extra_cost: "0", price_type_id: null },
  updated_at: AT,
  lines: [
    {
      product_id: 1,
      name: "Соль",
      unit: "кг",
      qty: "0.1",
      month_qty: "1",
      price: "9.00",
      gone: false,
    },
  ],
};
async function openPrices(view: string) {
  reads["/prices/setup"] = setup;
  reads["/prices/lists"] = [list];
  reads["/prices/cards"] = { items: [card], can_edit: true };
  reads["/prices/hints"] = hints([]);
  answers["/prices/industries/1/archive"] = setup;
  answers["/prices/cards/4/archive"] = { items: [], can_edit: true };
  const { default: Prices } = await import("./sections/Prices");
  await show(createElement(Prices, { me: boss }), view);
}

test("«В архив» спрашивает: шаблон, индустрия, техкарта", async () => {
  await openPrices("lists");
  const archive = () => buttons(t.prices.archive)[0];
  await asks(archive, t.prices.listArchiveAsk("Опт"), "/prices/lists/5/archive");
  asked = [];
  act(() => root.render(null));
  await openPrices("industries");
  await click(document.querySelector<HTMLElement>(".file-row"));
  await asks(archive, t.prices.industryArchiveAsk("Торты"), "/prices/industries/1/archive");
  asked = [];
  act(() => root.render(null));
  await openPrices("cards");
  await press(t.priceCards.change);
  const cards = () => buttons(t.priceCards.archive)[0];
  await asks(cards, t.priceCards.archiveAsk("Торт"), "/prices/cards/4/archive");
});

test("удаление сетки бонусов спрашивает", async () => {
  const grid = { id: 3, name: "Сетка", status: "draft", rules: [], since: null, until: null };
  reads["/plans/grids"] = {
    ...{ grids: [{ ...grid, updated_at: AT }], people: [], can_edit: true, can_activate: true },
  };
  const { default: BonusGrids } = await import("./sections/BonusGrids");
  await show(createElement(BonusGrids, { today: "2026-12-23", onClose: () => undefined }));
  const remove = () => buttons(t.bonus.remove)[0];
  await asks(remove, t.bonus.removeAsk("Сетка"), "/plans/grids/3/delete");
});

test("«Утвердить» кампанию называет число получателей", async () => {
  const campaign = {
    ...{ id: 3, name: "Проба", segment: "all", city: "", product: "", product_id: null, group: "" },
    ...{ group_without: "", channel_id: 1, channel: "Номер", text: "Текст", text_b: "" },
    ...{ subject: "", channel_kind: "whatsapp", status: "approval", held: false, size: 120 },
    ...{ control_size: 0, sent: 0, created_by: "", created_at: AT, approved_by: "" },
    ...{ started_at: null, finished_at: null, actions: ["approve"], updated_at: AT },
  };
  reads["/campaigns/setup"] = { segments: ["all"], channels: [], groups: [], stop_line: "" };
  reads["/campaigns"] = { items: [campaign], counts: { approval: 1 } };
  reads["/campaigns/3"] = campaign;
  answers["/campaigns/3/approve"] = { ...campaign, status_: "running" };
  const { default: Campaigns } = await import("./sections/Campaigns");
  await show(createElement(Campaigns), "approval");
  await click(document.querySelector<HTMLElement>(".campaign-card"));
  await wait(20);
  const approve = () => buttons(t.campaigns.approve)[0];
  await asks(approve, t.campaigns.approveAsk(120), "/campaigns/3/approve");
});

test("выдача образцов спрашивает", async () => {
  const sample = {
    ...{ id: 6, status: "requested", client: { id: 3, name: "Проба" }, deal_id: 5, owner: "" },
    ...{ note: "", tech_note: "", result: "", result_note: "", created_at: AT, issued_at: null },
    ...{ done_at: null, lines: [] },
  };
  reads["/stock/samples/6"] = sample;
  answers["/stock/samples/6/issue"] = { ...sample, issued_at: AT };
  const { SampleWindow } = await import("./sections/Samples");
  const props = { me: boss, sampleId: 6, sample, issuePath: `${API}/stock/samples/6/issue` };
  await show(createElement(SampleWindow as never, { ...props, onClose: () => undefined }));
  const issue = () => buttons(t.samples.issue)[0];
  await asks(issue, t.samples.issueAsk("Проба"), "/stock/samples/6/issue");
});

const order = (stage: string) => ({
  ...{ id: 7, client_id: 3, client_name: "Проба", stage, docs: "with", checks: [], note: "" },
  ...{ deferral_days: 0, files: [], history: [], total: "20.00", price_type_id: null },
  ...{ updated_at: AT, actions: ["handed", "onec_sale", "draft"], lines_items: [] },
});
async function openOrder(stage: string) {
  reads["/orders/7"] = order(stage);
  reads["/orders/setup"] = { price_types: [], reasons: [] };
  for (const path of ["handed", "onec-sale", "draft"]) answers[`/orders/7/${path}`] = order(stage);
  const { default: OrderWindow } = await import("./sections/OrderWindow");
  await show(createElement(OrderWindow, { me: boss, orderId: 7, onClose: () => undefined }));
}
const step = (name: string) => () =>
  [...document.querySelectorAll("button")].find((item) => item.textContent?.includes(name));

test("заказ: документы, накладная 1С и снятие резерва спрашивают", async () => {
  await openOrder("reserve");
  const { actions, asks: questions } = t.orders;
  await asks(step(actions.handed), questions.handed, "/orders/7/handed");
  asked = [];
  await asks(step(actions.onec_sale), questions.onec_sale, "/orders/7/onec-sale");
  asked = [];
  await asks(step(actions.draft), questions.draft, "/orders/7/draft");
});

test("заказ без резерва возвращается в черновик без вопроса", async () => {
  await openOrder("check");
  agrees = false;
  await click(step(t.orders.actions.draft)());
  expect(asked).toEqual([]);
  expect(paths()).toEqual(["/orders/7/draft"]);
});
