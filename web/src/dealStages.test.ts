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
