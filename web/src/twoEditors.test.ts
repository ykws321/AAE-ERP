// 1 запись правят 2 человека (T62, круг 63, D-236). Форма целиком уходит с временем правки, которое
// человек видел: сервер отказывает, если запись уже другая. Форма отдельных полей шлёт только
// изменённые. Запрос проверяем настоящий: заголовок X-Seen ставит api.ts.
import { act, createElement } from "react";
import type { FunctionComponent, ReactElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { setAsker } from "./ask";
import type { Me } from "./api";
import { StartView, ViewsSlot } from "./nav";
import type { SectionViews } from "./nav";
import { t } from "./strings";
import { onlyChanged } from "./typed";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

type Post = { path: string; body: Record<string, unknown>; seen: string | null };
let root: Root;
let posts: Post[];
let gets: string[];
let reads: Record<string, unknown>;
let answers: Record<string, unknown>;
const API = "/api/v1";
const conflict = { status: 409, error: "changed_elsewhere" };
const text = () => document.body.textContent ?? "";
const button = (name: string) =>
  [...document.querySelectorAll("button")].find((item) => item.textContent?.trim() === name);
const wait = (ms = 0) => act(async () => new Promise((done) => setTimeout(done, ms)));
const click = async (item?: HTMLElement | null) => {
  expect(item).toBeTruthy();
  act(() => item?.click());
  await wait();
};
let views: SectionViews | null = null;
const show = async (element: ReactElement, view = "") => {
  const start = createElement(StartView, { value: view }, element);
  const keep = (next: SectionViews | null) => void (views = next);
  act(() => root.render(createElement(ViewsSlot, { value: keep }, start)));
  await wait(20);
};
type Box = HTMLInputElement | HTMLTextAreaElement;
const fields = () => [...document.querySelectorAll<Box>("textarea, input:not([type=search])")];
const holding = (value: string) => fields().find((field) => field.value === value)!;
const put = async (value: string, next: string) => {
  const box = holding(value);
  expect(box, value).toBeTruthy();
  act(() => box.focus());
  const kind = box instanceof HTMLTextAreaElement ? HTMLTextAreaElement : HTMLInputElement;
  act(() => {
    Object.getOwnPropertyDescriptor(kind.prototype, "value")!.set!.call(box, next);
    box.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await wait();
};
const submit = () => click(document.querySelector<HTMLElement>("dialog button[type=submit]"));
const sent = () => posts.map((row) => [row.path.replace(API, ""), row.seen]);

beforeEach(() => {
  posts = [];
  gets = [];
  reads = {};
  answers = {};
  document.cookie = "csrftoken=probe";
  HTMLDialogElement.prototype.showModal = function open() {
    this.setAttribute("open", "");
  };
  HTMLDialogElement.prototype.close = function close() {
    this.removeAttribute("open");
    this.dispatchEvent(new Event("close"));
  };
  Element.prototype.scrollIntoView = () => undefined;
  setAsker(async () => true);
  vi.stubGlobal("fetch", async (path: string, options?: RequestInit) => {
    const place = path.replace(API, "").split("?")[0];
    const headers = { "content-type": "application/json" };
    if (options?.method !== "POST") {
      gets.push(place);
      return new Response(JSON.stringify(reads[place] ?? {}), { headers });
    }
    const seen = new Headers(options.headers).get("X-Seen");
    posts.push({ path, body: JSON.parse(String(options.body)), seen });
    const answer = (answers[place] ?? {}) as { status?: unknown };
    const status = typeof answer.status === "number" ? answer.status : 200;
    return new Response(JSON.stringify(answer), { headers, status });
  });
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(() => {
  act(() => root.unmount());
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

// ---------- План месяца ----------

const line = { owner_id: 2, group: "", metric: "shipped_sum", target: "500.00" };
const plan = (version: string | null, target = "500.00") => ({
  ...{ month: "2026-12-01", status: "approval", can_edit: true, can_approve: true, groups: [] },
  ...{ people: [{ id: 2, name: "Проба" }], updated_by: "", updated_at: version, approved_by: "" },
  ...{ approved_at: null, lines: [{ ...line, target }], before: [] },
});
async function openPlan() {
  const { default: PlanWindow } = await import("./sections/PlanWindow");
  await show(
    createElement(PlanWindow, {
      month: "2026-12-01",
      today: "2026-12-24",
      onClose: () => undefined,
    }),
  );
}

test("план: запись и утверждение называют версию на экране", async () => {
  reads["/plans/2026-12-01"] = plan("v1");
  answers["/plans/2026-12-01"] = plan("v2", "700.00");
  answers["/plans/2026-12-01/approve"] = plan("v3", "700.00");
  await openPlan();
  await click(button(t.plans.approve));
  await put("700", "900");
  await click(button(t.plans.approve));
  expect(sent()).toEqual([
    ["/plans/2026-12-01/approve", "v1"],
    ["/plans/2026-12-01", "v3"],
    ["/plans/2026-12-01/approve", "v2"],
  ]);
});

test("плана ещё нет: запись говорит об этом", async () => {
  reads["/plans/2026-12-01"] = plan(null);
  answers["/plans/2026-12-01"] = plan("v1");
  await openPlan();
  await click(button(t.plans.save));
  expect(sent()).toEqual([["/plans/2026-12-01", "none"]]);
});

test("план изменил другой: набранное цело, без набранного — свежие цели на экране", async () => {
  reads["/plans/2026-12-01"] = plan("v1");
  answers["/plans/2026-12-01"] = conflict;
  answers["/plans/2026-12-01/approve"] = conflict;
  await openPlan();
  reads["/plans/2026-12-01"] = plan("v2", "800.00");
  await put("500", "650");
  await click(button(t.plans.save));
  expect(holding("650")).toBeTruthy();
  expect(text()).toContain(t.errors.changed_elsewhere);
  await put("650", "500");
  await click(button(t.plans.approve));
  expect(holding("800")).toBeTruthy();
  expect(text()).toContain(t.changedShown);
  answers["/plans/2026-12-01/approve"] = plan("v3", "800.00");
  await click(button(t.plans.approve));
  expect(sent().at(-1)).toEqual(["/plans/2026-12-01/approve", "v2"]);
});

// ---------- Сетка бонусов ----------

const rule = {
  ...{ name: "", kind: "percent", base: "shipped", who: "all", people: [], gate: "0", cap: "0" },
  ...{ scope: "own", rate: "3", rates: {}, threshold: "0" },
};
const grid = (version: string, name = "Сетка") => ({
  ...{ id: 3, name, status: "draft", rules: [rule], since: null, until: null },
  updated_at: version,
});
const grids = (row: object) => ({
  ...{ grids: [row], people: [], can_edit: true, can_activate: true },
});
async function openGrid() {
  const { default: BonusGrids } = await import("./sections/BonusGrids");
  await show(createElement(BonusGrids, { today: "2026-12-23", onClose: () => undefined }));
  await click(button(t.bonus.open));
}

test("сетка: запись и ввод в работу называют версию на экране", async () => {
  reads["/plans/grids"] = grids(grid("v1"));
  answers["/plans/grids/3"] = grid("v2");
  answers["/plans/grids/3/activate"] = { ...grid("v3"), status: "active" };
  await openGrid();
  await click(button(t.bonus.save));
  await click(button(t.bonus.activate));
  expect(sent()).toEqual([
    ["/plans/grids/3", "v1"],
    ["/plans/grids/3", "v2"],
    ["/plans/grids/3/activate", "v2"],
  ]);
});

test("сетку изменил другой: набранное цело, без набранного — свежая сетка", async () => {
  reads["/plans/grids"] = grids(grid("v1"));
  answers["/plans/grids/3"] = conflict;
  await openGrid();
  reads["/plans/grids"] = grids(grid("v2", "Сетка РОП"));
  await put("Сетка", "Моя");
  await click(button(t.bonus.save));
  expect(holding("Моя")).toBeTruthy();
  expect(text()).toContain(t.errors.changed_elsewhere);
  await put("Моя", "Сетка");
  await click(button(t.bonus.save));
  expect(holding("Сетка РОП")).toBeTruthy();
  expect(text()).toContain(t.changedShown);
  expect(sent().map(([, seen]) => seen)).toEqual(["v1", "v1"]);
});

// ---------- Сайт ----------

const site = (version: string | null, extra: object = {}) => ({
  ...{ url: "https://a.kz", key_set: true, price_type_id: null, price_types: [], problems: [] },
  draft: { layout: "palette", contacts: {}, company: {}, texts: {}, cats: [], products: [] },
  ...{ unpublished: ["texts"], draft_at: version, draft_by: "", draft_by_agent: false },
  ...{ version: null, versions: [], pushed_at: null, push_error: "", leads_at: null },
  ...{ leads_error: "", can_publish: true, can_settings: true, photos: [] },
  schema: { layouts: ["palette", "task"], contacts: [], company: [], texts: [] },
  ...extra,
});
const layouts = () => [...document.querySelectorAll<HTMLElement>(".site-layout")];
async function openSite() {
  const { default: Site } = await import("./sections/Site");
  await show(
    createElement(Site as FunctionComponent<{ me: Me }>, { me: { actions: [] } as unknown as Me }),
    "main",
  );
}

test("сайт: черновик и публикация уходят с версией, настройки её не подменяют", async () => {
  reads["/site"] = site("v1");
  answers["/site/settings"] = site("v5");
  answers["/site/draft"] = site("v2");
  answers["/site/publish"] = site("v2");
  await openSite();
  await click(layouts()[1]);
  act(() => views!.pick("settings"));
  await click(button(t.site.saveSettings));
  act(() => views!.pick("main"));
  await click(button(t.site.publish));
  await submit();
  expect(sent()).toEqual([
    ["/site/settings", null],
    ["/site/draft", "v1"],
    ["/site/publish", "v2"],
  ]);
});

test("сайт: ушли из раздела с правкой — черновик тоже уходит с версией", async () => {
  reads["/site"] = site("v1");
  answers["/site/draft"] = conflict;
  await openSite();
  await click(layouts()[1]);
  act(() => root.render(null));
  await wait();
  expect(sent()).toEqual([["/site/draft", "v1"]]);
});

test("черновик сайта изменил другой: публикация показывает его, а не выпускает вслепую", async () => {
  reads["/site"] = site("v1");
  answers["/site/publish"] = conflict;
  await openSite();
  reads["/site"] = site("v2");
  await click(button(t.site.publish));
  await submit();
  expect(text()).toContain(t.changedShown);
  answers["/site/publish"] = site("v2");
  await submit();
  expect(sent()).toEqual([
    ["/site/publish", "v1"],
    ["/site/publish", "v2"],
  ]);
});

// ---------- Условия клиента, кампании, прайсы ----------

test("условия клиента уходят с версией, «Отмена» после отказа перечитывает их", async () => {
  const { default: OrdersPart } = await import("./sections/OrdersPart");
  const terms = (version: string, days: number) => ({
    ...{
      rhythm: null,
      orders: [],
      orders_total: 0,
      debt: "0",
      overdue: "0",
      overdue_orders: 0,
      free_limit: null,
    },
    ...{ can_terms: true, can_order: false, frequent: [] },
    terms: {
      ...{ price_type_id: null, price_type: "", deferral_days: days, credit_limit: "0.00" },
      ...{ docs: "with", updated_by: "", updated_at: version },
    },
  });
  reads["/orders/setup"] = { price_types: [], reasons: [] };
  reads["/orders/clients/7"] = terms("v1", 10);
  answers["/orders/clients/7/terms"] = conflict;
  await show(createElement(OrdersPart, { clientId: 7, turn: 0, onOpen: () => undefined }));
  await click(button(t.orders.termsEdit));
  await put("10", "14");
  await click(button(t.save));
  expect(sent()).toEqual([["/orders/clients/7/terms", "v1"]]);
  expect(text()).toContain(t.errors.changed_elsewhere);
  reads["/orders/clients/7"] = terms("v2", 30);
  await click(button(t.cancel));
  await wait(20);
  await click(button(t.orders.termsEdit));
  expect(holding("30")).toBeTruthy();
  await click(button(t.save));
  expect(sent().at(-1)).toEqual(["/orders/clients/7/terms", "v2"]);
});

const campaign = (version: string, words = "Новая глазурь") => ({
  ...{ id: 3, name: "Проба", segment: "all", city: "", product: "", product_id: null, group: "" },
  ...{ group_without: "", channel_id: 1, channel: "Номер", text: words, text_b: "", subject: "" },
  ...{ channel_kind: "whatsapp", status: "draft", held: false, size: 10, control_size: 0, sent: 0 },
  ...{ created_by: "", created_at: "2026-12-23T05:00:00Z", approved_by: "", started_at: null },
  ...{ finished_at: null, actions: ["edit", "launch"], updated_at: version },
});
const campaigns = {
  segments: ["all"],
  channels: [{ id: 1, title: "Номер", kind: "whatsapp" }],
  ...{ groups: [], stop_line: "" },
};
async function openCampaigns(view: string) {
  reads["/campaigns/setup"] = campaigns;
  const { default: Campaigns } = await import("./sections/Campaigns");
  await show(createElement(Campaigns), view);
}

test("кампания: запускают тот текст, который видят", async () => {
  reads["/campaigns"] = { items: [campaign("v1")], counts: { draft: 1 } };
  reads["/campaigns/3"] = campaign("v1");
  answers["/campaigns/preview"] = { recipients: 5, items: [] };
  answers["/campaigns/3/launch"] = conflict;
  await openCampaigns("draft");
  await click(document.querySelector<HTMLElement>(".campaign-card"));
  await wait(20);
  await click(button(t.campaigns.launch));
  reads["/campaigns/3"] = campaign("v2", "Текст РОП");
  await click(button(t.campaigns.launch));
  expect(sent().at(-1)).toEqual(["/campaigns/3/launch", "v1"]);
  expect(text()).toContain("Текст РОП");
  expect(text()).toContain(t.changedShown);
});

test("правка кампании уходит с версией", async () => {
  reads["/campaigns"] = { items: [campaign("v1")], counts: { draft: 1 } };
  reads["/campaigns/3"] = campaign("v1");
  answers["/campaigns/3"] = campaign("v2");
  await openCampaigns("draft");
  await click(document.querySelector<HTMLElement>(".campaign-card"));
  await wait(20);
  await click(button(t.campaigns.edit));
  await put("Проба", "Проба 2");
  await submit();
  expect(sent().filter(([path]) => path === "/campaigns/3")).toEqual([["/campaigns/3", "v1"]]);
});

const auto = (version: string | null, words: string) => ({
  items: [
    {
      ...{ kind: "order_packed", enabled: false, text: words, channel_id: null, channel: "" },
      ...{ held: false, ads: false, fields: [], sent: 0, skipped: 0, last_sent_at: null },
      ...{ drafts: null, updated_by: "", updated_at: version },
    },
  ],
  ...{ days: 30, can_work: true },
});
const chain = (version: string, name: string) => ({
  items: [
    {
      ...{ id: 1, name, trigger: "return", channel_id: null, channel: "", held: false },
      steps: [{ day: 0, if: "always", do: "task", to: "owner", text: "Позвонить" }],
      ...{ enabled: true, runs: {}, updated_by: "", updated_at: version },
    },
  ],
  ...{ sample: { name: "", trigger: "return", steps: [] }, can_work: true },
});

test.each([
  ["auto", "/campaigns/auto", "/campaigns/auto/order_packed", auto, null, "none"],
  ["chains", "/campaigns/chains", "/campaigns/chains/1", chain, "v1", "v1"],
] as const)(
  "%s: правка уходит с версией, закрытое окно перечитывает список",
  async (view, list, path, make, version, seen) => {
    reads[list] = make(version as string, "Было");
    answers[path] = conflict;
    await openCampaigns(view);
    const card = () => document.querySelector<HTMLElement>(".order-attention button");
    await click(card());
    await submit();
    expect(sent()).toEqual([[path, seen]]);
    expect(text()).toContain(t.errors.changed_elsewhere);
    reads[list] = make("v2", "Стало");
    await click(document.querySelector<HTMLElement>("dialog .modal-head button:last-of-type"));
    await wait(20);
    await click(card());
    expect(holding("Стало")).toBeTruthy();
    await submit();
    expect(sent().at(-1)).toEqual([path, "v2"]);
  },
);

const industry = (version: string, name: string) => ({
  ...{ id: 1, name, keywords: "", groups: [], products: [], excluded: [], related: [], count: 0 },
  ...{ gone_groups: [], gone_products: [], updated_at: version },
});
const prices = (row: object) => ({
  ...{ can_edit: true, can_history: false, industries: [row], groups: [], names: {} },
  ...{ price_types: [{ id: 1, name: "Опт", currency: "KZT" }] },
});
const template = (version: string, title: string) => ({
  ...{ id: 5, title, gone_products: [], created_by: "", mine: true, updated_at: version },
  spec: {
    ...{ industries: [], groups: [], added: [], removed: [], price_types: [1], columns: [] },
    ...{ hide_empty: true, sort: "group", note: "", discount: "0" },
  },
});
const card = (version: string, name: string) => ({
  ...{ id: 4, name, industry_id: null, industry: "", sale_price: "500.00", units_per_day: "100" },
  ...{ other_share: "0", extra_cost: "0", price_type_id: null, missing: 0, updated_at: version },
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
});
async function openPrices(view: string) {
  reads["/prices/lists"] ??= [];
  reads["/prices/hints"] = { items: [], running: false, finished_at: null };
  const { default: Prices } = await import("./sections/Prices");
  await show(createElement(Prices, { me: { actions: [] } as unknown as Me }), view);
}

test("индустрия: правка уходит с версией, закрытое окно перечитывает список", async () => {
  reads["/prices/setup"] = prices(industry("v1", "Было"));
  answers["/prices/industries/1"] = conflict;
  await openPrices("industries");
  await click(document.querySelector<HTMLElement>(".file-row"));
  await submit();
  expect(sent()).toEqual([["/prices/industries/1", "v1"]]);
  reads["/prices/setup"] = prices(industry("v2", "Стало"));
  await click(document.querySelector<HTMLElement>("dialog .modal-head button:last-of-type"));
  await wait(20);
  await click(document.querySelector<HTMLElement>(".file-row"));
  await submit();
  expect(sent().at(-1)).toEqual(["/prices/industries/1", "v2"]);
});

test("техкарта: правка уходит с версией, закрытое окно перечитывает список", async () => {
  reads["/prices/setup"] = prices(industry("v1", "Проба"));
  reads["/prices/cards"] = { items: [card("v1", "Было")], can_edit: true };
  answers["/prices/cards/4"] = conflict;
  await openPrices("cards");
  await click(button(t.priceCards.change));
  await submit();
  expect(sent()).toEqual([["/prices/cards/4", "v1"]]);
  reads["/prices/cards"] = { items: [card("v2", "Стало")], can_edit: true };
  await click(document.querySelector<HTMLElement>("dialog .modal-head button:last-of-type"));
  await wait(20);
  await click(button(t.priceCards.change));
  expect(holding("Стало")).toBeTruthy();
  await submit();
  expect(sent().at(-1)).toEqual(["/prices/cards/4", "v2"]);
});

test("шаблон прайса: свежий список не подменяет версию под набранной сборкой", async () => {
  reads["/prices/setup"] = prices(industry("v1", "Проба"));
  reads["/prices/lists"] = [template("v1", "Было")];
  answers["/prices/preview"] = { items: [], total: 0, hidden: 0, price_types: [], industries: [] };
  answers["/prices/lists/5"] = conflict;
  await openPrices("lists");
  await click(button(t.prices.open));
  act(() => views!.pick("build"));
  await wait(300);
  reads["/prices/lists"] = [template("v2", "Стало")];
  const saves = () => sent().filter(([path]) => path === "/prices/lists/5");
  await click(button(t.prices.saveList));
  await wait(20);
  expect(text()).toContain(t.errors.changed_elsewhere);
  await click(button(t.prices.saveList)); // второе нажатие чужую правку тоже не стирает
  expect(saves().map(([, seen]) => seen)).toEqual(["v1", "v1"]);
});

// ---------- Формы отдельных полей: уходит только изменённое ----------

test("onlyChanged: списки сравнивает по составу, лишних полей записи не берёт", () => {
  const saved = { name: "а", ids: [1, 2], on: true, extra: 5 };
  expect(onlyChanged({ name: "а", ids: [1, 2], on: true }, saved)).toEqual({});
  expect(onlyChanged({ name: "б", ids: [1], on: true }, saved)).toEqual({ name: "б", ids: [1] });
  expect(onlyChanged({ name: "а", note: null }, { name: "а" })).toEqual({ note: null });
});

test("сотрудник: правка имени не возвращает доступ, закрытый другим руководителем", async () => {
  const anna = {
    ...{ id: 4, email: "a@example.kz", first_name: "Анна", last_name: "", role: "manager" },
    ...{ is_active: true, last_login: null, totp_on: null },
  };
  reads["/users"] = { total: 1, roles: ["manager"], me: 1, items: [anna] };
  const { default: Access } = await import("./sections/Access");
  await show(createElement(Access), "people");
  const row = [...document.querySelectorAll("button")].find((item) =>
    item.textContent?.includes("Анна"),
  );
  await click(row);
  await put("Анна", "Анна-Мария");
  await submit();
  expect(posts).toEqual([
    { path: `${API}/users/4`, body: { first_name: "Анна-Мария" }, seen: null },
  ]);
});

test("номер: правка паузы не возвращает сотрудников, которых убрал другой", async () => {
  const channel = {
    ...{ id: 5, kind: "whatsapp", title: "Офис", phone: "", state: "working", mode: "send" },
    ...{ lead_rule: "owner", owner_id: 1, dialogs: 1, send_days: "12345", hours_from: "10:00" },
    ...{ hours_to: "18:00", history_progress: null, paused: false, mailing_pause_from: 2 },
    members: [{ id: 1, name: "Анна", role: "manager", works: true }],
  };
  const { default: Numbers } = await import("./sections/Numbers");
  const people = [{ id: 1, name: "Анна", role: "manager", works: true }];
  await show(
    createElement(Numbers, {
      me: { menu: ["chat"], actions: ["chat.numbers"] } as unknown as Me,
      data: { items: [channel], people, rules: ["owner", "turn", "manual"] },
      loading: false,
      onChange: () => undefined,
    } as never),
  );
  await click(button(t.chat.edit));
  await put("2", "3");
  await submit();
  expect(posts.map((row) => row.body)).toEqual([{ mailing_pause_from: 3 }]);
});

test("файл: правка названия не возвращает товары, которые снял другой", async () => {
  const file = {
    ...{ id: 2, title: "Прайс", kind: "price", note: "", valid_until: null, expired: false },
    ...{ name: "a.pdf", mime: "application/pdf", size: 10, sent: 0, archived: false },
    ...{ created_at: "2026-12-01T08:05:00Z", text_state: "ok", text_chars: 1 },
    products: [{ id: 9, name: "Глазурь" }],
  };
  reads["/library"] = { total: 1, items: [file] };
  const { default: Documents } = await import("./sections/Documents");
  const me = { menu: ["documents"], actions: ["library.edit"] } as unknown as Me;
  const open = async () => {
    await show(createElement(Documents as FunctionComponent<{ me: Me }>, { me }), "active");
    await click(document.querySelector<HTMLElement>(".file-row"));
    await put("Прайс", "Прайс декабрь");
  };
  await open();
  await submit();
  expect(posts.map((row) => row.body)).toEqual([{ title: "Прайс декабрь" }]);
  posts = [];
  await act(async () => root.render(null));
  await open();
  await click(button(t.library.toArchive));
  expect(posts.map((row) => row.body)).toEqual([{ title: "Прайс декабрь" }, { archived: true }]);
});

test("запуск агента: правка названия не возвращает прежнюю модель и номера", async () => {
  const launch = {
    ...{ id: 2, name: "Проба", skill: Object.keys(t.agentSkills)[0], skills: [], probe: null },
    ...{ function: "learn", circle: "all", channel_ids: [1], channels: ["Офис"], hours: "always" },
    ...{ max_messages: null, volume: 50, daily_dialogs: 30, intro: "", stop_on_complaint: true },
    ...{ model: "", effort: "", state: "on", reason: "", created_by: "", started_at: null },
    stats: { dialogs: 0, dialogs_today: 0, answers: 0, handoffs: 0, drafts_used: 0 },
  };
  reads["/agent/state"] = { stopped: false, can_stop: true, learn: 1, draft: 0, auto: 0 };
  reads["/agent/launches"] = {
    ...{ items: [launch], readiness: [], cross: [], own: [], can_edit: true },
    channels: [{ id: 1, title: "Офис" }],
  };
  const { default: Agent } = await import("./sections/Agent");
  const boss = { menu: ["agent"], actions: ["agent.launch"] } as unknown as Me;
  await show(createElement(Agent, { me: boss }), "launches");
  await click(button(t.agentPage.edit));
  await put("Проба", "Проба 2");
  await submit();
  expect(posts.map((row) => [row.path, row.body])).toEqual([
    [`${API}/agent/launches/2`, { name: "Проба 2" }],
  ]);
});

test("сроки воронки: уходит только изменённая строка", async () => {
  const stage = (code: string) => ({
    ...{ funnel: "new_client", stage: code, minutes: 1440, default: 1440 },
  });
  const rhythm = { factor: "1.5", days: 30 };
  reads["/deals/settings"] = {
    ...{ stages: [stage("lead"), stage("qualify")], rhythm, rhythm_default: rhythm },
    can_edit: true,
  };
  answers["/deals/settings"] = reads["/deals/settings"];
  const { default: FunnelSettings } = await import("./sections/FunnelSettings");
  await show(createElement(FunnelSettings, { onClose: () => undefined }));
  await put("1", "2");
  await click(button(t.save));
  expect(posts.map((row) => row.body)).toEqual([
    { stages: [{ funnel: "new_client", stage: "lead", minutes: 2880 }], rhythm: {} },
  ]);
});
