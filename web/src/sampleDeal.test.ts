// @vitest-environment jsdom
// Из заявки на образцы открывают её сделку (T62, круг 100). Заявка при этом закрывалась: «Назад»
// возвращал в список, а набранная заметка пропадала без вопроса.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Me } from "./api";
import { SampleWindow } from "./sections/Samples";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const net = vi.hoisted(() => ({ reads: 0 }));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: () => {
    net.reads += 1;
    return Promise.resolve({
      ...{ id: 6, deal_id: 81, status: "requested", client: { id: 5, name: "Кафе" }, note: "" },
      // Пока сделка была открыта, склад отметил: этого образца нет.
      lines: [{ product_id: 1, name: "Какао", quantity: "1", unit: "кг", missing: net.reads > 1 }],
      ...{ tech_note: "", result: "", answer: "", owner: "", created_at: "2026-12-24T04:33:00Z" },
    });
  },
}));
vi.mock("./sections/DealWindow", () => ({
  default: (props: { dealId: number; onClose: () => void }) =>
    createElement("button", { className: "fake-deal", onClick: props.onClose }, props.dealId),
}));

let root: Root;
const settle = (ms = 30) => act(() => new Promise((done) => setTimeout(done, ms)));
const note = () => document.querySelector<HTMLTextAreaElement>("dialog textarea")!;
const deal = () => document.querySelector<HTMLElement>(".fake-deal");
const link = () =>
  [...document.querySelectorAll<HTMLElement>("dialog .link")].find(
    (item) => item.textContent === t.samples.openDeal,
  );

beforeEach(() => {
  net.reads = 0;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  Element.prototype.scrollIntoView = () => undefined;
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});

async function show(openDeal: boolean) {
  const me = { id: 1, menu: ["clients"], actions: ["samples.tech"] } as unknown as Me;
  root = createRoot(document.body.appendChild(document.createElement("div")));
  const props = { me, sampleId: 6, openDeal, onClose: () => undefined };
  await act(async () => root.render(createElement(SampleWindow, props)));
  await settle();
}

test("сделка встаёт поверх заявки, заявка с набранным остаётся и читает себя заново", async () => {
  await show(true);
  await act(async () => {
    const set = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!;
    set.call(note(), "Партия от 12.12");
    note().dispatchEvent(new Event("input", { bubbles: true }));
  });
  const box = document.querySelector("dialog");
  await act(async () => link()!.click());
  expect(deal()!.textContent).toBe("81");
  expect(document.querySelector("dialog")).toBe(box);
  expect(document.querySelector(".sample-lines .late")).toBeNull();
  await act(async () => deal()!.click());
  await settle();
  expect(deal()).toBeNull();
  expect(document.querySelector("dialog")).toBe(box);
  expect(note().value).toBe("Партия от 12.12");
  expect([net.reads, document.querySelectorAll(".sample-lines .late").length]).toEqual([2, 1]);
});

test("в окне самой сделки ссылки на сделку нет", async () => {
  await show(false);
  expect(link()).toBeUndefined();
});
