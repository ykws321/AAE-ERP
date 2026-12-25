// Окно сделки берёт этапы из справочника воронок: он приходит отдельным ответом, позже сделки,
// а при обрыве не приходит вовсе (T62, круг 39).
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import DealWindow from "./sections/DealWindow";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const DEAL = "/api/v1/deals/5";
const META = "/api/v1/deals/meta";
type Ask = { path: string; done: (answer: unknown) => void; fail: (problem: unknown) => void };
const asks: Ask[] = [];

vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) =>
    new Promise((done, fail) => {
      asks.push({ path, done, fail });
    }),
}));

const deal = {
  id: 5,
  client: "Проба",
  client_id: 3,
  funnel: "sale",
  stage: "third",
  next_stages: ["first", "second"],
  needs_terms: "",
  closed_chat: null,
  missing: [],
  result: "open",
  due_at: "2026-12-23T11:36:00Z",
  facts: {},
  tasks: [],
  events: [],
};
const meta = {
  funnels: [
    { code: "sale", stages: ["first", "second", "third"].map((code) => ({ code, minutes: 60 })) },
  ],
  system_funnels: [],
  facts: [],
  reasons: [],
  sources: [],
  people: [],
};

let root: Root;
beforeEach(() => {
  vi.useFakeTimers();
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  // Окно 324 px, нынешний этап шириной 100 px стоит за правым краем.
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
    const now = this.getAttribute("aria-current") === "step";
    return { left: now ? 400 : 0, width: now ? 100 : 324 } as DOMRect;
  });
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.restoreAllMocks();
  vi.useRealTimers();
});

const waits = (path: string) => asks.filter((ask) => ask.path === path);
const steps = () => document.querySelectorAll(".stage-step");

test("обрыв справочника: окно читает его снова само и ставит ряд к нынешнему этапу", async () => {
  const me = { id: 1, menu: [], actions: [] };
  await act(async () =>
    root.render(
      createElement(DealWindow, { me: me as never, dealId: 5, onClose: () => undefined }),
    ),
  );
  await act(async () => waits(DEAL)[0].done(deal));
  await act(async () => waits(META)[0].fail(new Error("обрыв")));
  expect(steps()).toHaveLength(0);
  await act(async () => vi.advanceTimersByTime(2_900));
  expect(waits(META)).toHaveLength(1);
  await act(async () => vi.advanceTimersByTime(200));
  expect(waits(META)).toHaveLength(2);

  await act(async () => waits(META)[1].done(meta));
  expect(steps()).toHaveLength(3);
  expect(document.querySelector(".stage-steps")!.scrollLeft).toBe(288);
  // Срок открывает строку под этапами: с большой буквы, как «Срок этапа прошёл».
  expect(document.querySelector(".stage-steps + .muted")!.textContent).toMatch(/^Срок 23\.12/);
});

// Круг 121: список сотрудников читался 1 раз за открытие CRM. На телефоне она открыта днями.
test("список сотрудников: 1 чтение в минуту, прежний стоит, пока идёт новое", async () => {
  vi.resetModules();
  const { useDealsMeta } = await import("./deals");
  const Probe = ({ round }: { round: number }) =>
    createElement(
      "i",
      null,
      useDealsMeta(round)
        ?.people.map((one) => one.name)
        .join() ?? "нет",
    );
  const show = (round: number) =>
    act(async () => root.render(createElement(Probe, { round, key: round > 9 ? "new" : "one" })));
  const said = () => document.querySelector("i")!.textContent;
  const people = (...names: string[]) => ({
    ...meta,
    people: names.map((name, id) => ({ id, name, role: "manager" })),
  });
  const before = waits(META).length;
  const asked = () => waits(META).length - before;
  await show(1);
  expect([said(), asked()]).toEqual(["нет", 1]);
  await act(async () => waits(META).at(-1)!.done(people("Алия")));
  await act(async () => vi.advanceTimersByTime(59_000));
  await show(2);
  expect([said(), asked()]).toEqual(["Алия", 1]);
  await act(async () => vi.advanceTimersByTime(1_000));
  await show(3);
  expect([said(), asked()]).toEqual(["Алия", 2]);
  await act(async () => waits(META).at(-1)!.done(people("Алия", "Ержан")));
  expect(said()).toBe("Алия,Ержан");
  // Другое окно открывается сразу со списком.
  await act(async () => vi.advanceTimersByTime(60_000));
  await show(10);
  expect([said(), asked()]).toEqual(["Алия,Ержан", 3]);
  await act(async () => root.render(null));
});

test.each([
  ["до закрытия окна", true],
  ["после закрытия окна", false],
])("обрыв %s: закрытое окно справочник не ждёт", async (_, early) => {
  vi.resetModules();
  const { useDealsMeta } = await import("./deals");
  const Probe = () => {
    useDealsMeta();
    return null;
  };
  await act(async () => root.render(createElement(Probe)));
  const drop = () => act(async () => waits(META).at(-1)!.fail(new Error("обрыв")));
  if (early) await drop();
  expect(vi.getTimerCount()).toBe(early ? 1 : 0);
  await act(async () => root.render(null));
  if (!early) await drop();
  expect(vi.getTimerCount()).toBe(0);
});
