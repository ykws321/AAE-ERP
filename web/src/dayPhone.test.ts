// @vitest-environment jsdom
// Экран дня на телефоне (T62, круг 104). План, сетка бонусов и сайт ждали директора в самом низу,
// под воронкой: дела этого человека — плитки, а плитки на телефоне стояли последними.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { stageName } from "./deals";
import MyDay from "./sections/MyDay";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const net = vi.hoisted(() => ({ today: {} as object, orders: [] as object[] }));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) => {
    if (path === "/api/v1/today") return Promise.resolve(net.today);
    if (path === "/api/v1/orders/attention") return Promise.resolve(net.orders);
    return new Promise(() => undefined);
  },
}));

let root: Root;
let phone = true;
beforeEach(() => {
  phone = true;
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: phone && query.includes("max-width"),
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  }));
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

const stages = [{ code: "new", total: 51, late: 31 }];
const funnel = { funnel: "new_client", stages, won: 1, lost: 6 };
const role = (more: object) => ({
  ...{ sales: false, dialogs: null, drafts: null, load: null, agent: null, plan_missing: null },
  ...{ money: [{ key: "shipped_sum", kind: "money", value: "1761250" }], exchange: null, risk: 13 },
  approvals: { campaigns: null, claims: { count: 0, late: 0 }, site: 1, plan: null, grids: 2 },
  ...more,
});
// В каком порядке подписи стоят на экране.
const order = async (today: object, labels: string[], orders: object[] = []) => {
  Object.assign(net, { today, orders });
  const menu = orders.length > 0 ? ["my_day", "orders"] : ["my_day"];
  const me = { menu, actions: [], permissions: [], role: "director" } as never;
  await act(async () => root.render(createElement(MyDay, { me })));
  const text = document.body.textContent!;
  for (const label of labels) expect(text.split(label)).toHaveLength(2); // и ничего дважды
  return labels.toSorted((a, b) => text.indexOf(a) - text.indexOf(b));
};
const { site, grids, claims, risk, moneyLabels } = t.roleDay;
const sum = moneyLabels.shipped_sum;
const stage = stageName("new_client", "new");

test("телефон директора: сначала то, что ждёт его, потом деньги, потом воронка", async () => {
  const seen = await order(role({ funnel }), [stage, claims, risk, sum, grids, site]);
  expect(seen).toEqual([site, grids, sum, claims, risk, stage]);
});

const waits = {
  ...{ id: 332, client_name: "Кафе «Айна»", stage: "check", deferral_days: 14, total: "46400" },
  ...{ owner: "Тимур", stage_at: "2026-12-24T08:28:00Z", docs: "with", reasons: [], missing: 0 },
};

test("телефон директора: заказ ждёт его решения — он выше денег и воронки", async () => {
  // Заказ стоял на 5-м экране: ниже денег, воронки, упущенного спроса и оплат.
  const labels = [stage, sum, t.day.orders, site, grids, t.day.payments];
  const seen = await order(role({ funnel, payments: 4 }), labels, [waits]);
  expect(seen).toEqual([site, grids, t.day.orders, sum, stage, t.day.payments]);
});

test("телефон других ролей: заказы стоят на прежнем месте, среди дел", async () => {
  const labels = [sum, t.day.orders, site, t.day.payments];
  const seen = await order(role({ payments: 4 }), labels, [waits]);
  expect(seen).toEqual([site, t.day.payments, t.day.orders, sum]);
});

test("компьютер директора: заказы стоят на прежнем месте, среди дел", async () => {
  phone = false;
  const labels = [stage, sum, t.day.orders, site, t.day.payments];
  const seen = await order(role({ funnel, payments: 4 }), labels, [waits]);
  expect(seen).toEqual([sum, site, stage, t.day.payments, t.day.orders]);
});

// «1 разделов изменилось» и «1 заказов не оплачено» (T62, круг 105): слово в родительном падеже
// первым словом подписи верно только для 5 и больше.
test("подпись под числом читается при любом числе", () => {
  const { siteNote, inTime, moneyNotes, riskNote, agentPausedNote, agentLessonsNote } = t.roleDay;
  const notes = [siteNote, inTime, riskNote, agentPausedNote, agentLessonsNote];
  const all = [...notes, ...Object.values(moneyNotes)];
  expect(all).toHaveLength(11);
  const many = /^(?:все|[а-яё]+(?:ов|ев|ей))(?![а-яё])/;
  expect(["разделов изменилось", "все в сроке"].every((note) => many.test(note))).toBe(true);
  expect(all.filter((note) => many.test(note.replaceAll("\u00a0", " ")))).toEqual([]);
});

test("компьютер: порядок плиток прежний, деньги первыми", async () => {
  phone = false;
  const seen = await order(role({ funnel }), [stage, claims, risk, sum, grids, site]);
  expect(seen).toEqual([sum, claims, site, grids, risk, stage]);
});

test("телефон других ролей: числа остаются после дел", async () => {
  const work = t.day.payments;
  const seen = await order(role({ payments: 4 }), [work, risk, sum, grids, site]);
  expect(seen).toEqual([site, grids, work, sum, risk]);
});
