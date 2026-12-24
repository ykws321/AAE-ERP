// Отказ кнопки из строки списка стоит в этой же строке (T62, круг 45). Раньше он вставал вверху
// списка: в «Проверке оплат» не было видно, какая из 20 оплат не отметилась.
import { act, createElement } from "react";
import type { ComponentType } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { setAsker } from "./ask";
import type { Me } from "./api";
import { StartView } from "./nav";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const AT = "2026-12-01T10:00:00Z";
const two = [1, 2];
const pay = (id: number) => ({
  ...{ id, day: "2026-12-01", order_id: null, order_open: false, number: `00${id}` },
  ...{ client_id: null, client: `Строка ${id}`, total: "5000", state: "new", method: "" },
  ...{ source: "", wait_until: null, note: "", onec_paid: "0", hint: "", owner: "" },
  ...{ checked_by: "", checked_at: null, carried: false },
});
const task = (id: number) => ({
  ...{ id, deal_id: id, client: `Строка ${id}`, funnel: "new_client", kind: "call" },
  ...{ title: "Позвонить", due_at: AT, state: "open", overdue: false, assignee: "" },
});
const launch = (id: number) => ({
  ...{ id, name: `Строка ${id}`, skill: "answer", skills: [], probe: null, function: "answer" },
  ...{ circle: "all", channel_ids: [], channels: [], hours: "", max_messages: null, volume: null },
  ...{ daily_dialogs: 5, intro: "", model: "", effort: "", stop_on_complaint: false, state: "on" },
  ...{ reason: "", created_by: "", started_at: AT, updated_at: AT },
  stats: {
    ...{ dialogs: 0, dialogs_today: 0, answers: 0, handoffs: 0, drafts_used: 0, drafts_clean: 0 },
    ...{ requests: 0, cost: null },
  },
});
const state = { stopped: false, can_stop: true, learn: 0, draft: 1, auto: 0 };
const right = (id: number) => ({
  ...{ kind: "section", code: `Строка ${id}`, allowed: false, default: false },
  ...{ editable: true, locked: false },
});
const site = {
  ...{ url: "", key_set: true, price_type_id: null, price_types: [], problems: [] },
  draft: { layout: "palette", contacts: {}, company: {}, texts: {}, cats: [], products: [] },
  ...{ unpublished: [], draft_at: null, draft_by: "", draft_by_agent: false, version: null },
  versions: two.map((id) => ({ id, number: id, at: AT, by: `Строка ${id}`, note: "" })),
  ...{ pushed_at: null, push_error: "", leads_at: null, leads_error: "", can_publish: true },
  ...{ can_settings: false, photos: [], schema: {} },
};
const answers: Record<string, unknown> = {
  "/api/v1/site": site,
  "/payments/checks": {
    ...{ day: "2026-12-01", scope: "day", rows: two.map(pay) },
    counts: { new: 2, due: 0, waiting: 0, unpaid: 0, paid: 0 },
  },
  "/deals/my-day": {
    ...{ open: 2, later: 0, free: [], overdue: [], today: two.map(task), leads: [], idle: [] },
    ...{ risk: [], due: [] },
    totals: { free: 0, overdue: 0, today: 2, leads: 0, idle: 0, due: 0, risk: 0 },
  },
  "/today": { sales: true, dialogs: null, load: null, approvals: null, agent: null },
  "/products/groups": {
    ...{ total: 2, copies: 4 },
    items: two.map((id) => ({
      ...{ id, name: `Строка ${id}`, unit: "кг", chosen: false },
      items: two.map((n) => ({ id: id * 10 + n, code: `0${n}`, is_main: n === 1, prices: 0 })),
    })),
  },
  "/demand/pairs": {
    total: 2,
    items: two.map((id) => ({
      ...{ id, kind: "together", clients: 3 },
      ...{ product: { id, name: `Строка ${id}` }, other: { id: id + 10, name: "Мука" } },
    })),
  },
  "/products/price-check": {
    sheet: { file_name: "прайс.xlsx", uploaded_by: "Дана", uploaded_at: AT },
    counts: { rows: 2, question: 2 },
    rows: two.map((id) => ({
      ...{
        id,
        group: "",
        name: `Строка ${id}`,
        pack: "",
        status: "question",
        price: "100",
        price_docs: "100",
      },
      ...{ product: null, candidates: [] },
    })),
  },
  "/prices/setup": { industries: [], groups: [], price_types: [], names: {}, can_edit: true },
  "/prices/lists": two.map((id) => ({
    ...{ id, title: `Строка ${id}`, created_by: "Дана", updated_at: AT, mine: true, params: {} },
  })),
  "/agent/state": state,
  "/agent/launches": {
    ...{ items: two.map(launch), readiness: [], cross: [], channels: [], own: [], can_edit: true },
  },
  "/console/secrets": {
    items: two.map((id) => ({
      ...{ name: `Строка ${id}`, is_set: true, readable: true, updated_at: AT, updated_by: "" },
    })),
  },
  "/rights": { roles: [{ role: "manager", items: two.map(right) }] },
  "/account/logins": two.map((id) => ({
    ...{ id, device: `Строка ${id}`, ip: null, created_at: AT, active_at: AT },
    ...{ current: false, locked: false },
  })),
};
let posts: string[] = [];
let reply: unknown = null;
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  postJson: (path: string) => {
    posts.push(path);
    if (reply) return Promise.resolve(reply);
    return Promise.reject(new Error("нет связи"));
  },
  getJson: (path: string) => {
    const key = Object.keys(answers).find((end) => path.split("?")[0].endsWith(end));
    return Promise.resolve(key ? answers[key] : []);
  },
}));

let root: Root;
beforeEach(() => {
  posts = [];
  reply = null;
  Element.prototype.scrollIntoView = () => undefined;
  setAsker(async () => true);
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

const me = { menu: ["prices"], actions: ["payments.check"], role: "manager" } as unknown as Me;
type Screen = () => Promise<{ [name: string]: unknown }>;
// Экран, его представление, имя компонента, кнопка строки и куда уходит запись 2-й строки.
const SCREENS: [string, Screen, string, string, string][] = [
  ["day", () => import("./sections/Payments"), "default", t.payments.markUnpaid, "/2"],
  ["all", () => import("./sections/MyDay"), "default", t.deals.done, "/tasks/2/done"],
  ["codes", () => import("./sections/CatalogQueue"), "default", t.queue.makeMain, "/main"],
  ["pairs", () => import("./sections/Demand"), "PairsView", t.demand.pairReject, "/pairs/2"],
  ["price", () => import("./sections/CatalogQueue"), "default", t.priceCheck.absent, "/2"],
  ["lists", () => import("./sections/Prices"), "default", t.prices.archive, "/lists/2/archive"],
  ["launches", () => import("./sections/Agent"), "default", t.agentPage.pause, "/2/state"],
  ["keys", () => import("./sections/Console"), "default", t.console.clear, "/clear"],
  ["versions", () => import("./sections/Site"), "default", t.site.restore, "/2/restore"],
  ["", () => import("./sections/Sessions"), "Sessions", t.sessions.close, "/close"],
];

test.each(SCREENS)("«%s»: отказ стоит в нажатой строке", async (view, load, name, label, path) => {
  const screen = createElement((await load())[name] as ComponentType<{ me: Me }>, { me });
  await act(async () => root.render(createElement(StartView, { value: view || null }, screen)));
  const buttons = [...document.querySelectorAll<HTMLElement>("li button")].filter(
    (item) => item.textContent === label,
  );
  expect(buttons).toHaveLength(2);
  await act(async () => buttons[1].click());
  expect(posts).toHaveLength(1);
  expect(posts[0].endsWith(path)).toBe(true);
  const errors = [...document.querySelectorAll(".error")];
  expect(errors).toHaveLength(1);
  const row = errors[0].closest("li")!;
  expect(row.textContent).toContain("Строка 2");
  expect(row.contains(buttons[1])).toBe(true);
});

test("права ролей: отказ стоит под нажатым правом", async () => {
  const { default: Access } = await import("./sections/Access");
  await act(async () =>
    root.render(createElement(StartView, { value: "rights" }, createElement(Access))),
  );
  const boxes = document.querySelectorAll<HTMLInputElement>(".checks input");
  expect(boxes).toHaveLength(2);
  await act(async () => boxes[0].click());
  expect(posts).toEqual(["/api/v1/rights"]);
  const error = document.querySelector(".error")!;
  expect(error.previousElementSibling!.contains(boxes[0])).toBe(true);
});

test("отказ агента сайта стоит под его полем, а не в шапке раздела", async () => {
  const ask = { id: 1, text: "Телефон", say: "", changes: [], state: "refused", at: AT, by: "" };
  reply = { ask, problems: [{ path: "contacts.phone", code: "bad_phone" }], state: site };
  const { default: Site } = await import("./sections/Site");
  await act(async () =>
    root.render(createElement(StartView, { value: "agent" }, createElement(Site))),
  );
  const field = document.querySelector("textarea")!;
  const set = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!;
  await act(async () => {
    set.call(field, "Поставь телефон");
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => document.querySelector<HTMLElement>(".site-agent button")!.click());
  expect(posts).toEqual(["/api/v1/site/ask"]);
  const errors = document.querySelectorAll(".error");
  expect(errors).toHaveLength(1);
  expect(errors[0].previousElementSibling!.contains(field)).toBe(true);
  expect(errors[0].textContent).toContain(t.siteContacts.phone);
});

test("версия сайта: пока идёт запись, второе нажатие ничего не отправляет", async () => {
  reply = new Promise(() => undefined);
  const { default: Site } = await import("./sections/Site");
  await act(async () =>
    root.render(createElement(StartView, { value: "versions" }, createElement(Site))),
  );
  const buttons = document.querySelectorAll<HTMLButtonElement>(".site-versions button");
  await act(async () => buttons[1].click());
  await act(async () => buttons[0].click());
  expect(posts).toEqual(["/api/v1/site/versions/2/restore"]);
});
