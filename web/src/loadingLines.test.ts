// Медленная сеть (T62, круг 38): пока данные идут, раздел говорит «Загрузка…», а не молчит,
// и не меняет список под рукой человека.
import { act, createElement } from "react";
import type { ComponentType, ReactElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { StartView } from "./nav";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const API = "/api/v1";
const criteria = { id: 1, name: "Пекарни", version: 1, rules: {} };
const site = {
  version: null,
  unpublished: [],
  problems: [],
  draft: { contacts: {} },
  schema: { limits: {} },
  can_settings: false,
};
const campaign = (id: number, status: string, name: string) => ({
  id,
  status,
  name,
  segment: "all",
  channel: "Проба",
});
const lists: Record<string, object[]> = {
  draft: [campaign(1, "draft", "Черновик пробы")],
  approval: [campaign(2, "approval", "Кампания ждёт")],
};
let answers: Record<string, unknown> = {};
let waiting: Record<string, () => void> = {};
let failing: Record<string, () => void> = {};

// Ответа нет, пока тест его не отпустит: так ведёт себя медленная сеть.
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string, query?: { status?: string }) =>
    new Promise((done, wrong) => {
      const key = query?.status ? `${path}?${query.status}` : path;
      waiting[key] = () => done(answers[key]);
      failing[key] = () => wrong(new Error(key));
    }),
}));

let root: Root;
beforeEach(() => {
  Element.prototype.scrollIntoView = () => undefined;
  waiting = {};
  failing = {};
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});

const show = (screen: ReactElement) => act(async () => root.render(screen));
const release = (key: string) => act(async () => waiting[`${API}${key}`]());
const text = () => document.body.textContent!;
const open = async (load: () => Promise<{ default: unknown }>, view: string | null) => {
  const { default: Section } = await load();
  const screen = createElement(Section as ComponentType<{ me: object }>, { me: { actions: [] } });
  await show(createElement(StartView, { value: view }, screen));
};

test("«Отчёты» говорят «Загрузка…», пока список панелей в пути", async () => {
  await open(() => import("./sections/Reports"), null);
  expect(text()).toContain(t.loading);
});

test("«Отчёты» без панелей не пишут «Загрузка…» вечно", async () => {
  answers = {
    [`${API}/reports/setup`]: {
      panels: [],
      docs_panels: [],
      undated_panels: [],
      today: "2026-12-23",
    },
  };
  await open(() => import("./sections/Reports"), null);
  await release("/reports/setup");
  expect(text()).not.toContain(t.loading);
});

test("«Поиск компаний» говорит «Загрузка…», пока идёт список компаний", async () => {
  const setup = { criteria: [criteria], can_manage: false, can_touch: false };
  answers = {
    [`${API}/prospects/setup`]: setup,
    [`${API}/prospects/criteria/1/items`]: { items: [], total: 0 },
  };
  await open(() => import("./sections/Prospects"), null);
  await release("/prospects/setup");
  expect(text()).toContain(criteria.name);
  expect(text()).toContain(t.loading);
  await release("/prospects/criteria/1/items");
  expect(text()).not.toContain(t.loading);
});

test.each([
  ["agent", "/site/asks", t.site.agentEmpty],
  ["leads", "/site/leads", t.site.leadsEmpty],
])("«Сайт», %s: «Загрузка…» до ответа, пустой список — после", async (view, path, empty) => {
  answers = { [`${API}/site`]: site, [`${API}${path}`]: [] };
  await open(() => import("./sections/Site"), view);
  await release("/site");
  expect(text()).toContain(t.loading);
  expect(text()).not.toContain(empty);
  await release(path);
  expect(text()).not.toContain(t.loading);
  expect(text()).toContain(empty);
});

const campaigns = (can_approve: boolean, approval: number) => {
  const counts = { draft: 1, approval };
  answers = {
    [`${API}/campaigns/setup`]: {
      segments: [],
      channels: [],
      groups: [],
      can_work: true,
      can_approve,
    },
    [`${API}/campaigns?draft`]: { items: lists.draft, counts },
    [`${API}/campaigns?approval`]: { items: lists.approval, counts },
  };
};

test("«Кампании» РОП: черновики не мелькают перед тем, что ждёт решения", async () => {
  campaigns(true, 1);
  await open(() => import("./sections/Campaigns"), null);
  await release("/campaigns?draft");
  expect(text()).toContain(t.loading);
  expect(text()).not.toContain("Черновик пробы");
  await release("/campaigns/setup");
  expect(text()).not.toContain("Черновик пробы");
  await release("/campaigns?approval");
  expect(text()).toContain("Кампания ждёт");
});

test.each([
  ["не утверждает", false, 1],
  ["утверждает, но ничего не ждёт", true, 0],
])("«Кампании», человек %s: начало с черновиков", async (_who, can, approval) => {
  campaigns(can, approval);
  await open(() => import("./sections/Campaigns"), null);
  await release("/campaigns?draft");
  await release("/campaigns/setup");
  expect(text()).toContain("Черновик пробы");
  expect(text()).not.toContain(t.loading);
});

test("«Кампании»: представление из адреса открывается сразу, без ожидания прав", async () => {
  campaigns(true, 1);
  await open(() => import("./sections/Campaigns"), "draft");
  await release("/campaigns?draft");
  expect(text()).toContain("Черновик пробы");
  await release("/campaigns/setup");
  expect(text()).toContain("Черновик пробы");
});

// Часть карточки по её заголовку: что человек видит под «Сделки», «Заказы», «Продажи в 1С».
const part = (title: string) =>
  [...document.querySelectorAll("section")].find(
    (item) => item.querySelector("h3")?.textContent === title,
  )?.textContent ?? "";
const PARTS = [
  [t.deals.inCard, "/deals/client/3"],
  [t.orders.inCard, "/orders/clients/3"],
  [t.orders.sales1c.title, "/orders/clients/3/sales"],
  [t.clients.acts.title, "/clients/3/act-state"],
];

async function openCard(menu = ["orders", "samples"]) {
  const { default: ClientCard } = await import("./sections/ClientCard");
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  const me = { menu, actions: ["deals.work", "clients.act"] };
  const client = { id: 3, name: "Проба", contacts: [], mailing_consent: false };
  await show(
    createElement(ClientCard, {
      me: me as never,
      client: client as never,
      canEdit: false,
      canUndo: false,
      onChange: () => undefined,
      onClose: () => undefined,
    }),
  );
}

test.each(PARTS)("карточка клиента: «%s» говорит «Загрузка…» и об ошибке", async (title, path) => {
  await openCard();
  expect(part(title)).toContain(t.loading);
  await act(async () => failing[`${API}${path}`]());
  expect(part(title)).not.toContain(t.loading);
  expect(part(title)).toContain(t.errors.server_error);
});

test("карточка клиента: сделок нет — сказано после ответа, а не до него", async () => {
  answers = { [`${API}/deals/client/3`]: [] };
  await openCard();
  expect(part(t.deals.inCard)).not.toContain(t.deals.noneOwn);
  await release("/deals/client/3");
  expect(part(t.deals.inCard)).toContain(t.deals.noneOwn);
  expect(part(t.deals.inCard)).not.toContain(t.loading);
});

// 2 окна подряд мигали и на миг стояли друг на друге: ответ меняет текст того же окна (круг 39).
test("окно карточки клиента: ответ приходит в то же окно, обрыв даёт «Повторить»", async () => {
  answers = { [`${API}/clients/3`]: { id: 3, name: "Проба", contacts: [] } };
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  const { default: ClientWindow } = await import("./sections/ClientWindow");
  const me = { menu: [], actions: [] };
  await show(
    createElement(ClientWindow, { me: me as never, clientId: 3, onClose: () => undefined }),
  );
  const first = document.querySelector("dialog")!;
  expect(first.textContent).toContain(t.loading);
  await act(async () => failing[`${API}/clients/3`]());
  expect(first.textContent).toContain(t.errors.server_error);
  const again = [...first.querySelectorAll("button")].find((item) => item.textContent === t.retry);
  await act(async () => again!.click());
  expect(first.textContent).not.toContain(t.errors.server_error);
  await release("/clients/3");
  expect(document.querySelectorAll("dialog")).toHaveLength(1);
  expect(document.querySelector("dialog")).toBe(first);
  expect(first.querySelector("h2")!.textContent).toBe("Проба");
});

test("диалог: имя стоит в шапке до ответа и при обрыве", async () => {
  const row = { id: 7, title: "Проба диалога", phone: "", channel: "Номер" };
  answers = { [`${API}/chat/dialogs`]: { items: [row], waiting: 0 } };
  const { default: Chat } = await import("./sections/Chat");
  const me = { menu: ["chat"], actions: [] };
  await show(createElement(Chat, { me: me as never, start: { id: 7, text: "", kind: "" } }));
  await release("/chat/dialogs");
  const head = () => document.querySelector(".chat-top")!.textContent;
  expect(head()).toBe("Проба диалога");
  await act(async () => failing[`${API}/chat/dialogs/7/messages`]());
  expect(head()).toBe("Проба диалога");
  expect(text()).toContain(t.errors.server_error);
});

test.each([
  [["samples", "claims"], `${t.samples.inDeal}, ${t.claims.inCard}`],
  [["claims"], t.claims.inCard],
])("карточка клиента: образцы и претензии в пути названы по имени: %s", async (menu, title) => {
  await openCard(["orders", ...menu]);
  expect(part(title)).toContain(t.loading);
  await act(async () => failing[`${API}/claims`]());
  expect(part(title)).not.toContain(t.loading);
  expect(text()).toContain(t.errors.server_error);
});

test("«Закуп: товара нет»: до ответа нет ни «0», ни «задач нет»", async () => {
  answers = { [`${API}/orders/purchases`]: [] };
  const { PurchaseBlock } = await import("./sections/Demand");
  const block = (turn: number) =>
    createElement(PurchaseBlock, {
      turn,
      showEmpty: true,
      onChanged: () => undefined,
      onOpen: () => undefined,
    });
  await show(block(0));
  expect(text()).toBe(t.demand.purchases + t.loading);
  await act(async () => failing[`${API}/orders/purchases`]());
  expect(text()).toContain(t.errors.server_error);
  // Следующий ответ пришёл: прежняя ошибка ушла.
  await show(block(1));
  await release("/orders/purchases");
  expect(text()).toBe(`${t.demand.purchases}0${t.demand.purchasesNone}`);
});

test.each([
  ["health", t.console.backup, "/console/backup"],
  ["health", t.console.logins, "/console/logins"],
  ["health", t.console.screens, "/console/faults"],
  ["health", t.console.jobs, "/console/jobs"],
  ["agent", t.console.voice, "/console/voice"],
])("консоль, %s: блок «%s» говорит «Загрузка…» и об ошибке", async (view, title, path) => {
  await open(() => import("./sections/Console"), view);
  const block = () =>
    [...document.querySelectorAll("section")].find(
      (item) => item.querySelector("h2")?.textContent === title,
    )?.textContent ?? "";
  expect(block()).toContain(t.loading);
  await act(async () => failing[`${API}${path}`]());
  expect(block()).not.toContain(t.loading);
  expect(block()).toContain(t.errors.server_error);
});
