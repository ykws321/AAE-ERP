// Подсказки в окнах говорят правду о своём экране (T62, круг 37).
import { act, createElement } from "react";
import type { ReactElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Me } from "./api";
import { StartView } from "./nav";
import { t } from "./strings";
import type { Client } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let stage = "reserve";
const order = () => ({
  id: 7,
  client_id: 3,
  client_name: "Проба",
  stage,
  docs: "with",
  price_type_id: null,
  deferral_days: 0,
  note: "",
  total: "0.00",
  checks: [],
  files: [],
  history: [],
  actions: ["upload", "send"],
  lines_items: [],
});
let events: object[] = [];
const deal = () => ({
  id: 4,
  funnel: "return",
  stage: "signal",
  next_stages: [],
  needs_terms: "",
  closed_chat: null,
  missing: [],
  result: "open",
  source: "",
  title: "",
  client_id: 3,
  client: "Проба",
  city: "",
  owner_id: null,
  owner: "",
  facts: {},
  tasks: [],
  events,
});
const step = { day: 0, if: "always", do: "task", to: "owner", text: "Позвонить" };
const chains = {
  items: [
    {
      id: 1,
      name: "Проба цепочки",
      trigger: "return",
      channel_id: null,
      channel: "",
      steps: [step],
      enabled: true,
      runs: {},
    },
  ],
  sample: { name: "", trigger: "return", steps: [step] },
  can_work: true,
};

vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) => {
    if (path.endsWith("/orders/setup")) return Promise.resolve({ price_types: [], reasons: [] });
    if (path.endsWith("/orders/7")) return Promise.resolve(order());
    if (path.endsWith("/deals/4")) return Promise.resolve(deal());
    if (path.endsWith("/orders/clients/3"))
      return Promise.resolve({ orders: [], orders_total: 0, can_order: false });
    if (path.endsWith("/deals/meta"))
      return Promise.resolve({ funnels: [], facts: [], system_funnels: [], managers: [] });
    if (path.endsWith("/campaigns/setup"))
      return Promise.resolve({ segments: [], channels: [], groups: [], can_work: true });
    if (path.endsWith("/campaigns/chains")) return Promise.resolve(chains);
    if (path.endsWith("/campaigns")) return Promise.resolve({ items: [], counts: {} });
    return Promise.resolve([]);
  },
}));

const me = { menu: ["orders", "deals"], actions: [], role: "manager" } as unknown as Me;
let root: Root;
const scrolled: Element[] = [];

beforeEach(() => {
  Element.prototype.scrollIntoView = function () {
    scrolled.push(this);
  };
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  root = createRoot(document.body.appendChild(document.createElement("div")));
});

afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  scrolled.length = 0;
  events = [];
});

const show = (screen: ReactElement) => act(async () => root.render(screen));
const press = (name: string) =>
  act(async () =>
    [...document.querySelectorAll<HTMLElement>("button")]
      .filter((item) => item.textContent?.includes(name))
      .at(-1)!
      .click(),
  );
const seen = (words: string) => document.body.textContent!.includes(words);

async function openOrder(at: string) {
  stage = at;
  const { default: OrderWindow } = await import("./sections/OrderWindow");
  await show(createElement(OrderWindow, { me, orderId: 7, onClose: () => undefined }));
}

test.each([
  ["reserve", true],
  ["closed", false],
])("«Документ 1С» на этапе %s: про смену этапа сказано — %s", async (at, said) => {
  await openOrder(at);
  await press(t.orders.actions.upload);
  expect(seen(t.orders.uploadKind)).toBe(true);
  expect(seen(t.orders.uploadHint)).toBe(said);
});

test.each([
  ["documents", true],
  ["closed", false],
])("«Файл клиенту» на этапе %s: про смену этапа сказано — %s", async (at, said) => {
  await openOrder(at);
  await press(t.orders.actions.send);
  expect(seen(t.orders.sendHint)).toBe(true);
  expect(seen(t.orders.sendMovesHint)).toBe(said);
});

test.each([
  [[], false],
  [[{ action: "deals.created", at: "2026-12-01T10:00:00Z", by: "", data: {} }], true],
])("«История» сделки видна, когда в ней есть события", async (list, shown) => {
  events = list;
  const { default: DealWindow } = await import("./sections/DealWindow");
  await show(createElement(DealWindow, { me, dealId: 4, onClose: () => undefined }));
  const heads = [...document.querySelectorAll("h3")].map((item) => item.textContent);
  expect(heads.length).toBeGreaterThan(0);
  expect(heads.includes(t.deals.history)).toBe(shown);
});

test.each([
  ["", true],
  ["Тимур", false],
])("поле «Менеджер» «%s»: нынешний менеджер подписан — %s", async (name, said) => {
  const { default: ClientForm } = await import("./sections/ClientForm");
  const client = { id: 3, name: "Проба", manager_name: name, owner_name: "Дана", contacts: [] };
  await show(
    createElement(ClientForm, {
      me: { actions: ["clients.manager"] } as unknown as Me,
      client: client as unknown as Client,
      onClose: () => undefined,
    }),
  );
  expect(seen(t.clients.card.manager)).toBe(true);
  expect(seen(t.clients.form.managerNow("Дана"))).toBe(said);
});

// На телефоне БИН набирают на цифровой клавиатуре, сайт — на клавиатуре с точкой и «/».
test("карточка клиента: клавиатура телефона под поле", async () => {
  const { default: ClientForm } = await import("./sections/ClientForm");
  await show(
    createElement(ClientForm, {
      me: { actions: ["clients.manager"] } as unknown as Me,
      client: null,
      onClose: () => undefined,
    }),
  );
  const mode = (label: string) =>
    [...document.querySelectorAll("label")]
      .find((row) => row.textContent!.startsWith(label))!
      .querySelector("input")!.inputMode;
  expect(mode(t.clients.card.bin)).toBe("numeric");
  expect(mode(t.clients.card.site)).toBe("url");
  expect(mode(t.clients.card.address)).toBe("");
});

test("«Добавить шаг»: окно прокручивается к новому шагу", async () => {
  const { default: Campaigns } = await import("./sections/Campaigns");
  await show(createElement(StartView, { value: "chains" }, createElement(Campaigns)));
  await press("Проба цепочки");
  scrolled.length = 0;
  await press(t.campaigns.chainAddStep);
  const steps = document.querySelectorAll(".chain-step");
  expect(steps).toHaveLength(2);
  expect(scrolled).toEqual([steps[1]]);
});
