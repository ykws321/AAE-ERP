// Пустая компания (T62, круг 40): на экране без данных 1 сообщение, а не 2, и нет заголовков, под
// которыми пусто. Здесь же разметка для чтения вслух, которую нашла проба axe.
import { act, createElement } from "react";
import type { ComponentType } from "react";
import { createRoot } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { MenuCodes, OpenSection, StartView } from "./nav";
import { SampleCard } from "./sections/Samples";
import { formatMoment, momentFact } from "./format";
import { t } from "./strings";
import { ActionMenu, StageBoard } from "./ui";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let answers: Record<string, unknown> = {};
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  // Чего тест не назвал, то ещё читается. Error — связь оборвалась.
  getJson: (path: string) => {
    if (!(path in answers)) return new Promise(() => undefined);
    const answer = answers[path];
    return answer instanceof Error ? Promise.reject(answer) : Promise.resolve(answer);
  },
}));

let root: Root;
beforeEach(() => {
  Element.prototype.scrollIntoView = () => undefined;
  answers = {};
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});

const API = "/api/v1";
const empties = () => [...document.querySelectorAll(".empty b")].map((line) => line.textContent);
const text = () => document.body.textContent!;
const open = async (
  load: () => Promise<{ default: unknown }>,
  view: string | null,
  actions: string[] = [],
) => {
  const { default: Section } = await load();
  const me = { actions, menu: ["chat"] };
  const screen = createElement(Section as ComponentType<{ me: object }>, { me });
  await act(async () => root.render(createElement(StartView, { value: view }, screen)));
};

const campaigns = (channels: object[], items: object[]) => ({
  [`${API}/campaigns/setup`]: { can_work: true, channels },
  [`${API}/campaigns`]: { items, counts: {} },
  [`${API}/campaigns/chains`]: { items: [], can_work: true, sample: {} },
});
const draft = { id: 1, status: "draft", name: "Черновик пробы", segment: "all", channel: "Проба" };

test("«Кампании» без номера: 1 сообщение на пустом экране", async () => {
  answers = campaigns([], []);
  await open(() => import("./sections/Campaigns"), "draft");
  expect(empties()).toEqual([t.campaigns.noChannels]);
});

test("«Кампании» без номера, но с черновиком: строка над списком", async () => {
  answers = campaigns([], [draft]);
  await open(() => import("./sections/Campaigns"), "draft");
  expect(empties()).toEqual([]);
  expect(document.querySelector(".notice-warn")!.textContent).toContain(t.campaigns.noChannels);
  expect(text()).toContain(draft.name);
});

test("«Кампании» с номером: пустой список говорит о себе, строки о номере нет", async () => {
  answers = campaigns([{ id: 1 }], []);
  await open(() => import("./sections/Campaigns"), "draft");
  expect(empties()).toEqual([t.campaigns.empty.draft]);
  expect(text()).not.toContain(t.campaigns.noChannels);
});

test.each([
  ["build", t.prices.noTypes],
  ["lists", t.prices.listsEmpty],
])("«Прайс» без цен 1С, %s: 1 сообщение", async (view, line) => {
  answers = {
    [`${API}/prices/setup`]: { industries: [], groups: [], price_types: [], names: {} },
    [`${API}/prices/lists`]: [],
  };
  await open(() => import("./sections/Prices"), view);
  expect(empties()).toEqual([line]);
});

test.each([
  [["chat.numbers"], t.chat.noNumbers, t.chat.noNumbersHint, true],
  [[], t.chat.noNumbersForYou, t.chat.noNumbersForYouHint, false],
])(
  "«Сообщения» без номеров, права %j: кто может, того ведём к номерам",
  async (rights, line, hint, leads) => {
    answers = {
      [`${API}/chat/channels`]: { items: [], people: [] },
      [`${API}/chat/dialogs`]: { items: [], waiting: 0 },
    };
    await open(() => import("./sections/Chat"), null, rights as string[]);
    // Пустое место выглядит как в других разделах: крупная строка и подсказка по центру.
    expect(empties()).toEqual([line]);
    expect(document.querySelector(".chat-list .empty p")!.textContent).toBe(hint);
    expect(text().includes(t.chat.toNumbers)).toBe(leads);
    // Пустой список рисовал под сообщением линию.
    expect(document.querySelector(".chat-rows")).toBeNull();
  },
);

test("доска: имена этапов идут сразу после заголовка раздела", async () => {
  const columns = ["Новый", "Готов"].map((title) => ({ key: title, title, total: 0, body: null }));
  await act(async () => root.render(createElement(StageBoard, { label: "Этапы", columns })));
  const heads = [...document.querySelectorAll(".board-column h2")];
  expect(heads.map((head) => head.firstChild!.textContent)).toEqual(["Новый", "Готов"]);
});

test("кнопка «Ещё» названа своей подписью, кнопка без подписи — «Другие действия»", async () => {
  const items = [{ label: "Повторить", onPick: () => undefined }];
  await act(async () => root.render(createElement(ActionMenu, { items, text: "Ещё" })));
  expect(document.querySelector("button")!.getAttribute("aria-label")).toBeNull();
  await act(async () => root.render(createElement(ActionMenu, { items })));
  expect(document.querySelector("button")!.getAttribute("aria-label")).toBe(t.shell.actions);
});

const setup = { docs_panels: [], undated_panels: ["debts"], today: "2026-12-23" };
test("«Отчёты» без данных: 1 строка, полос с нулями и их заголовков нет", async () => {
  const zero = { key: "debt_age", kind: "money", items: [{ key: "a", value: "0", count: 0 }] };
  const panel = { tiles: [{ key: "debt", kind: "money", value: "0" }], bars: [zero], tables: [] };
  answers = {
    [`${API}/reports/setup`]: { ...setup, panels: ["debts"] },
    [`${API}/reports/debts`]: { ...panel, panel: "debts", docs: "" },
  };
  await open(() => import("./sections/Reports"), null);
  expect(text()).toContain(t.reports.noDataYet);
  expect(document.querySelectorAll(".bars, .report-bars, h2")).toHaveLength(0);
});

// Сотрудник без имени назван почтой: длинное слово держало ширину колонки, и последняя колонка
// отчёта уходила за край на экране 1100 px (круг 47).
test("отчёт: почта сотрудника переносится перед «@», имя — как есть", async () => {
  const columns = [
    { key: "owner", kind: "text" },
    { key: "tasks_done", kind: "count" },
  ];
  const rows = ["person.name@example.test", "Имя Фамилия"].map((owner) => ({
    owner,
    tasks_done: 5,
  }));
  answers = {
    [`${API}/reports/setup`]: { ...setup, panels: ["work"] },
    [`${API}/reports/work`]: {
      ...{ panel: "work", docs: "", tiles: [], bars: [] },
      tables: [{ key: "owners", columns, rows }],
    },
  };
  await open(() => import("./sections/Reports"), null);
  const names = [...document.querySelectorAll("td:first-child")].map((cell) => cell.innerHTML);
  expect(names).toEqual(["person.name<wbr>@example.test", "Имя Фамилия"]);
});

// День бухгалтера: списков сделок нет, дела — заказы и оплаты.
const today = { sales: false, load: null, funnel: null, missing: null, payments: 0 };
const myDay = async (role: string, menu: string[], pick = vi.fn()) => {
  const { default: MyDay } = await import("./sections/MyDay");
  const me = { role, menu, actions: [] } as unknown as Parameters<typeof MyDay>[0]["me"];
  const screen = createElement(MyDay, { me });
  const inside = createElement(MenuCodes, { value: menu }, screen);
  await act(async () => root.render(createElement(OpenSection, { value: pick }, inside)));
  return pick;
};

test("«Мой день» без дел говорит об этом", async () => {
  answers = { [`${API}/today`]: today, [`${API}/orders/attention`]: [] };
  await myDay("accountant", ["my_day", "orders"]);
  expect(empties()).toEqual([t.day.nothing]);
  expect(text()).not.toContain(t.loading);
});

test("«Мой день»: заказы ещё идут — «Загрузка…», а не «Дел нет»", async () => {
  answers = { [`${API}/today`]: today };
  await myDay("accountant", ["my_day", "orders"]);
  expect(text()).toContain(t.loading);
  expect(empties()).toEqual([]);
});

test("«Мой день»: заказы не прочитаны — строка об ошибке с «Повторить»", async () => {
  answers = { [`${API}/today`]: today, [`${API}/orders/attention`]: new Error("связь") };
  await myDay("accountant", ["my_day", "orders"]);
  expect(document.querySelectorAll(".error")).toHaveLength(1);
  expect(document.querySelector(".error button")!.textContent).toBe(t.retry);
  expect(empties()).toEqual([]);
});

// Один заказ ждёт документы и резерв: раньше он стоял 2 карточками, а «Резерв снят» — дважды.
test("«Мой день»: у заказа 1 карточка со всеми поводами, без повторов", async () => {
  const order = {
    ...{ id: 325, client_id: 1, client_name: "ТОО", owner: "", stage: "documents", docs: "with" },
    ...{ stage_at: "2026-12-04T16:45:00Z", created_at: "2026-12-01T09:10:00Z", total: "62000.00" },
    ...{ deferral_days: 0, lines: 1, missing: 1, packed: false, shipped: false, due_on: null },
    ...{ reserved_until: null, reserve_released: true, returned: false },
    reasons: ["send_documents", "reserve_released", "missing"],
  };
  answers = { [`${API}/today`]: today, [`${API}/orders/attention`]: [order] };
  await myDay("accountant", ["my_day", "orders"]);
  expect(document.querySelectorAll(".order-card")).toHaveLength(1);
  const marks = [...document.querySelectorAll(".deal-marks .badge")].map(
    (mark) => mark.textContent,
  );
  expect(marks).toEqual(order.reasons.map((reason) => t.orderAttention[reason]));
  // Дата карточки — начало этапа, в списке заказов — создание: без слова это 2 разные даты у 1 заказа.
  const since = t.orders.stageSince(formatMoment(order.stage_at));
  expect(document.querySelector(".order-card small")!.textContent).toContain(since);
});

test("карточка образцов называет дату: создана или выдано", () => {
  const row = {
    ...{ id: 6, status: "requested", client: { id: 3, name: "Проба" }, owner: "", lines: [] },
    ...{ created_at: "2026-12-01T09:10:00Z", issued_at: null },
  };
  const card = (over: object) =>
    renderToStaticMarkup(
      createElement(SampleCard, { row: { ...row, ...over } as never, onOpen: () => undefined }),
    );
  expect(card({})).toContain(momentFact(t.samples.created, row.created_at));
  const issued = card({ issued_at: "2026-12-04T16:45:00Z" });
  expect(issued).toContain(momentFact(t.samples.issuedAt, "2026-12-04T16:45:00Z"));
  expect(issued).not.toContain(t.samples.created);
});

test("претензия: до решения стоит срок, после — когда решили", async () => {
  const at = { created_at: "2026-12-01T09:10:00Z", due_at: "2026-12-04T09:10:00Z", late: false };
  const row = {
    ...{ id: 4, status: "decision", client: { id: 3, name: "Проба" }, owner: "", batch: "" },
    ...{ ...at, product: null, problem: "", decided_at: null as string | null },
  };
  const done = { ...row, id: 5, status: "execution", decided_at: "2026-12-05T11:00:00Z" };
  answers = {
    [`${API}/claims`]: { items: [row, done], counts: { decision: 2 }, waits: {}, total: 2 },
  };
  await open(() => import("./sections/Claims"), "decision");
  const [waits, decided] = [...document.querySelectorAll(".deal-card")].map(
    (card) => card.textContent,
  );
  expect(waits).toContain(momentFact(t.claims.due, row.due_at));
  expect(decided).toContain(momentFact(t.claims.decided, done.decided_at));
  expect(decided).not.toContain(t.claims.due);
});

test("«Закуп» ведёт в отчёт «Что закупить», даже когда задач нет", async () => {
  answers = {
    [`${API}/today`]: { ...today, purchases: 0, to_buy: { count: 0, rows: [] } },
    [`${API}/orders/attention`]: [],
    [`${API}/orders/purchases`]: [],
  };
  const pick = await myDay("purchaser", ["my_day", "orders", "reports"]);
  const button = [...document.querySelectorAll("button")].find(
    (item) => item.textContent === t.day.openPurchase,
  )!;
  await act(async () => button.click());
  expect(pick).toHaveBeenCalledWith("reports", "purchase");
  expect(empties()).toEqual([]);
  expect(document.body.textContent).toContain(t.demand.buyNone);
  // Раздел «Отчёты» у человека снят: список остаётся, ссылки в закрытый раздел нет.
  await myDay("purchaser", ["my_day", "orders"]);
  expect(document.body.textContent).toContain(t.demand.buyNone);
  expect(document.body.textContent).not.toContain(t.day.openPurchase);
});

// Маркетолог правит черновик, но не публикует: кнопки «Опубликовать» у него нет (круг 41).
test.each([true, false])("агент сайта называет того, кто выпускает правку: %s", async (can) => {
  const site = {
    version: null,
    unpublished: [],
    problems: [],
    schema: {},
    draft: { contacts: {} },
  };
  answers = {
    [`${API}/site`]: { ...site, can_publish: can, can_settings: false },
    [`${API}/site/asks`]: [],
  };
  await open(() => import("./sections/Site"), "agent");
  const button = [...document.querySelectorAll("button")].some(
    (item) => item.textContent === t.site.publish,
  );
  expect(button).toBe(can);
  expect(text().includes(`«${t.site.publish}»`)).toBe(can);
  expect(text().includes("выпускает директор")).toBe(!can);
});

// Экран держит последние команды и говорит об этом. Пока команд нет, говорить не о чем (круг 51).
test.each([0, 1])("агент сайта называет предел списка только над командами: %s", async (count) => {
  const site = {
    version: null,
    unpublished: [],
    problems: [],
    schema: {},
    draft: { contacts: {} },
  };
  const ask = { id: 1, text: "Проба", say: "", changes: [], state: "", at: "", by: "" };
  answers = {
    [`${API}/site`]: { ...site, can_publish: true, can_settings: false },
    [`${API}/site/asks`]: [ask].slice(0, count),
  };
  await open(() => import("./sections/Site"), "agent");
  expect(document.querySelectorAll(".site-asks > li")).toHaveLength(count);
  expect(text().includes(t.site.agentLast)).toBe(count > 0);
});
