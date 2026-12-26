// @vitest-environment jsdom
// Окно «Сетки бонусов» (T62, круг 117). Менеджер читал сетку как 9 серых полей на правило и видел
// чужие личные ставки под номерами сотрудников; проверка на истории оставляла старые числа после
// правки ставки; отказ не называл ни правила, ни поля.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import {
  gridFault,
  gridPeriod,
  idleRule,
  monthSpans,
  newRule,
  ruleFault,
  ruleLines,
} from "./bonus";
import { setAsker } from "./ask";
import { cellText } from "./reports";
import BonusGrids from "./sections/BonusGrids";
import { t } from "./strings";
import type { BonusGrid, BonusRule } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const b = t.bonus;
const net = vi.hoisted(() => ({ data: {} as object, test: {} as object, posts: [] as string[] }));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: () => Promise.resolve(net.data),
  postJson: (path: string) => {
    net.posts.push(path);
    return Promise.resolve(net.test);
  },
}));

const rule = (kind: BonusRule["kind"], more: Partial<BonusRule> = {}): BonusRule => ({
  ...newRule(kind),
  ...more,
});
const grid = (rules: BonusRule[], more: Partial<BonusGrid> = {}): BonusGrid => ({
  ...{ id: 3, name: "Сетка 2027", status: "active", since: "2026-12-01", until: null, rules },
  ...{ updated_by: "", updated_at: null, activated_by: "", activated_at: null },
  ...more,
});

let root: Root;
beforeEach(() => {
  net.posts = [];
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
    this.dispatchEvent(new Event("close"));
  };
  Element.prototype.scrollIntoView = () => undefined;
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});

const button = (name: string) =>
  [...document.querySelectorAll("button")].find((one) => one.textContent === name)!;
const press = (name: string) => act(async () => button(name).click());
const text = () => document.querySelector("dialog")!.textContent!;
async function show(data: object) {
  net.data = { people: [], can_edit: false, can_activate: false, ...data };
  const props = { today: "2026-12-25", onClose: () => undefined };
  await act(async () => root.render(createElement(BonusGrids, props)));
}
async function open(data: object) {
  await show(data);
  await press(b.open);
}
const field = (label: string) =>
  [...document.querySelectorAll("label.field")]
    .find((one) => one.querySelector("span")!.textContent === label)!
    .querySelector("input")!;
const type = (input: HTMLInputElement, value: string) =>
  act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });

test("менеджер читает свои правила словами: ни полей, ни номеров сотрудников", async () => {
  const rules = [rule("percent", { name: "Отгрузки", rate: "1.00", rates: { "22": "1.50" } })];
  await show({ grids: [grid(rules)], own: true });
  expect(document.querySelectorAll("dialog :is(input, select)")).toHaveLength(0);
  // Сетка 1: она открыта сразу, и слов о черновиках РОП нет.
  expect(button(b.back)).toBeUndefined();
  expect(text()).toContain(b.readOwn);
  expect(text()).not.toContain(b.hint);
  expect(text()).toContain("1,5\u00a0% от\u00a0своих отгрузок");
  expect(text()).toContain(b.mineRate);
  expect(text()).not.toMatch(/22/);
});

test("сетки в работе нет: менеджеру сказано это, а не «РОП ещё не создал черновик»", async () => {
  await show({ grids: [], own: true });
  expect(text()).toContain(b.noneOwn);
  expect(text()).not.toContain(b.noneRead);
});

test("руководитель группы видит общую ставку и личные — по именам", async () => {
  const rules = [rule("percent", { rate: "1.00", rates: { "22": "1.50" } })];
  const people = [{ id: 22, name: "Тимур", active: false }];
  await open({ grids: [grid(rules)], people, own: false });
  expect(text()).toContain(b.readOnly);
  expect(text()).toContain(b.hint);
  expect(button(b.back)).toBeTruthy();
  expect(text()).toContain("1\u00a0% от\u00a0своих отгрузок");
  expect(text()).toContain(b.rateText(b.personOff("Тимур"), "1,5\u00a0%"));
  expect(text()).not.toContain(b.mineRate);
});

test("правило словами: ступени, сумма, пороги и предел", () => {
  // Пороги и предел 0 — их нет, и строк о них нет.
  const mine = rule("percent", { rate: "1", rates: { "22": "1.5" } });
  expect(ruleLines(mine, {})).toEqual(["1,5\u00a0% от\u00a0своих отгрузок", b.mineRate]);
  const steps = rule("steps", { base: "margin_1c", steps: ["25.00", "10.00"], gate: "80.00" });
  expect(ruleLines(steps, {})).toEqual([
    "За нового клиента: 1‑й\u00a0месяц\u00a0— 25\u00a0%, 2‑й\u00a0месяц\u00a0— 10\u00a0%",
    b.stepsBase(b.ofClient.margin_1c),
    b.gateText("80\u00a0%"),
  ]);
  const sums = rule("steps", { base: "paid", unit: "order", value: "amount", steps: ["5000.00"] });
  expect(ruleLines(sums, {})).toEqual([
    "За нового клиента: 1‑я\u00a0покупка\u00a0— 5\u00a0000\u00a0₸",
    b.settled,
  ]);
  const fixed = rule("fixed", { base: "paid", amount: "1000.00", cap: "200000.00" });
  expect(ruleLines(fixed, {})).toEqual([
    b.fixedText.new_client("1\u00a0000"),
    b.settled,
    b.capText("200\u00a0000"),
  ]);
  expect(ruleLines(rule("fixed", { event: "order", amount: "50" }), {})).toEqual([
    b.fixedText.order("50"),
  ]);
  const company = rule("percent", { scope: "company", base: "paid", rate: "0.2" });
  const named = { ...company, threshold: "25000000", who: "people" as const, people: [7, 8] };
  expect(ruleLines(named, { "7": "Дана" })).toEqual([
    `0,2\u00a0% от\u00a0${b.ofCompany.paid}`,
    b.thresholdText("25\u00a0000\u00a0000"),
    b.whoText("Дана"),
  ]);
});

test("отказ называет правило и поле, на сервер неверная сетка не уходит", async () => {
  const good = rule("percent", { rate: "0,125" });
  const cases: [Partial<BonusRule>, string][] = [
    [{ rate: "101" }, b.faults.rate],
    [{ rate: "0,00001" }, b.faults.rate],
    [{ rates: { "7": "я" } }, b.faults.rate],
    [{ gate: "1001" }, b.faults.gate],
    [{ cap: "-1" }, b.faults.sum(b.cap)],
    [{ threshold: "много" }, b.faults.sum(b.threshold)],
    [{ who: "people", people: [] }, b.faults.people],
  ];
  expect(ruleFault(good)).toBe("");
  expect(ruleFault({ ...good, threshold: "25 000 000 000" })).toBe("");
  for (const [bad, said] of cases) expect(ruleFault({ ...good, ...bad })).toBe(said);
  expect(ruleFault(rule("steps", { steps: [""] }))).toBe(b.faults.steps);
  expect(ruleFault(rule("steps", { steps: Array(13).fill("1") }))).toBe(b.faults.steps);
  expect(ruleFault(rule("steps", { steps: ["25", "101"] }))).toBe(b.faults.step);
  expect(ruleFault(rule("steps", { value: "amount", steps: ["5.000", "101"] }))).toBe("");
  expect(ruleFault(rule("fixed", { amount: "10 000 000 000" }))).toBe(b.faults.sum(b.amount));
  expect(gridFault([good, good])).toBe("");

  const draft = { status: "draft" as const, since: null };
  const saved = { ...good, rate: "0.125" };
  await open({ grids: [grid([saved, { ...saved, rate: "101" }], draft)], can_edit: true });
  await press(b.save);
  expect(text()).toContain(`${b.rule(2)}: ${b.faults.rate}`);
  await press(b.run);
  expect(net.posts).toEqual([]);
});

test("неверную сетку директор в работу не введёт: вопроса нет, правило названо", async () => {
  const asked = vi.fn(async () => true);
  setAsker(asked);
  const draft = grid([rule("percent", { rate: "101" })], { status: "draft", since: null });
  await open({ grids: [draft], can_edit: true, can_activate: true });
  await press(b.activate);
  expect(text()).toContain(`${b.rule(1)}: ${b.faults.rate}`);
  expect([asked.mock.calls.length, net.posts.length]).toEqual([0, 0]);
});

test("проверка на истории: после правки ставки старых чисел нет", async () => {
  net.test = {
    ...{ months: ["2026-12-01"], no_plan: ["2026-11-01", "2026-12-01"], rows: [] },
    people: [{ owner_id: 1, owner: "Дана", bonus: "77.00", current: "0.00" }],
    total: { bonus: "77.00", current: "0.00" },
  };
  const draft = { status: "draft" as const, since: null };
  await open({ grids: [grid([rule("percent", { rate: "1" })], draft)], can_edit: true });
  expect(text()).not.toContain(b.stale);
  await press(b.run);
  expect(document.querySelector(".bonus-test")!.textContent).toContain("77");
  expect(text()).not.toContain(b.stale);
  expect(text()).toContain(b.noPlan("11.2026–12.2026"));
  await type(field(b.rate), "2");
  expect(document.querySelector(".bonus-test")).toBeNull();
  expect(text()).toContain(b.stale);
  // Вернули прежнюю ставку — прежний расчёт снова верен.
  await type(field(b.rate), "1");
  expect(document.querySelector(".bonus-test")).not.toBeNull();
});

test("пустое правило говорит, что ничего не платит", async () => {
  const draft = { status: "draft" as const, since: null };
  const paid = rule("fixed", { base: "paid", amount: "100" });
  const sent = { ...paid, base: "shipped" as const };
  await open({ grids: [grid([rule("percent"), paid, sent], draft)], can_edit: true });
  const cards = [...document.querySelectorAll(".bonus-rule")].map((x) => x.textContent!);
  const [first, second, third] = cards;
  expect(third).not.toContain(b.settled);
  expect([first.includes(b.idle), first.includes(b.settled)]).toEqual([true, false]);
  expect([second.includes(b.idle), second.includes(b.settled)]).toEqual([false, true]);
  expect(idleRule(rule("percent", { rates: { "7": "1" } }))).toBe(false);
  expect(idleRule(rule("steps", { steps: ["0", "0"] }))).toBe(true);
});

test("месяцы подряд стоят отрезком", () => {
  const days = ["2025-11-01", "2025-12-01", "2026-01-01", "2026-03-01"];
  expect(monthSpans(days)).toBe("11.2025–01.2026, 03.2026");
  expect(monthSpans([])).toBe("");
});

test("сетку сменили в её первом месяце: срок не идёт назад", () => {
  const old = { status: "archive" as const, since: "2026-12-01", until: "2026-11-01" };
  expect(gridPeriod(grid([], old))).toBe(b.unusedText("12.2026"));
  expect(gridPeriod(grid([], { ...old, until: "2026-12-01" }))).toContain("12.2026–12.2026");
});

test("ставка в расчёте бонуса — точная", () => {
  expect(cellText("rate", "percent", "0.25")).toBe("0,25 %");
  expect(cellText("rate", "percent", "1.00")).toBe("1 %");
  expect(cellText("rate", "percent", null)).toBe("—");
});
