// @vitest-environment jsdom
// Невысокое окно (T62, круг 49): колонка разделов прокручивается. После ссылки, обновления страницы
// или полосы «Проверка оплат» открытый раздел стоял за её краем: не видно, где ты.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import App from "./App";
import type { Me } from "./api";
import { saveRailOpen } from "./shell";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const menu = vi.hoisted(() => ({ codes: [] as string[] }));
const MENU = ["my_day", "chat", "clients", "orders", "payments", "campaigns", "reports"];
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  fetchMe: () =>
    Promise.resolve({
      email: "a@example.kz",
      role: "",
      menu: menu.codes,
      actions: [],
    } as unknown as Me),
  getJson: () => new Promise(() => undefined),
}));

const ROW = 44;
let height = 200;
let grow: () => void = () => undefined;
let root: Root;
const revealed: Element[] = [];

beforeEach(() => {
  height = 200;
  menu.codes = MENU;
  revealed.length = 0;
  Element.prototype.scrollIntoView = function () {
    revealed.push(this);
  };
  vi.stubGlobal(
    "ResizeObserver",
    class {
      done: () => void;
      constructor(done: () => void) {
        this.done = done;
      }
      observe() {
        grow = this.done;
      }
      disconnect() {
        grow = () => undefined;
      }
    },
  );
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
    const nav = this.closest(".rail .nav");
    if (!nav || this === nav) return new DOMRect(0, 0, 88, height);
    const at = [...nav.querySelectorAll("button")].indexOf(this as HTMLButtonElement);
    return new DOMRect(0, at * ROW - nav.scrollTop, 88, ROW);
  });
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  window.location.hash = "";
  window.localStorage.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const open = async (place: string) => {
  window.location.hash = place;
  await act(async () => root.render(createElement(App)));
};
const nav = () => document.querySelector(".rail .nav")!;

test("открытый раздел стоит в видимой части колонки", async () => {
  await open("#/reports");
  expect(nav().querySelector('[aria-current="page"]')).toBe(
    [...nav().querySelectorAll("button")][6],
  );
  // 7 пунктов по 44 px — 308 px, место 200: последний у нижнего края с запасом 24 px.
  expect(nav().scrollTop).toBe(132);
});

test("раздел и так виден — колонка стоит на месте", async () => {
  await open("#/clients");
  expect(nav().scrollTop).toBe(0);
});

test("сверху встала полоса, колонка стала ниже — раздел остаётся на виду", async () => {
  await open("#/orders");
  expect(nav().scrollTop).toBe(0);
  height = 150;
  await act(async () => grow());
  expect(nav().scrollTop).toBe(50);
});

test("переход к разделу над краем прокручивает колонку вверх", async () => {
  await open("#/reports");
  const chat = nav().querySelectorAll("button")[1];
  await act(async () => chat.click());
  expect(chat.getAttribute("aria-current")).toBe("page");
  // «Сообщения» — 2-й пункт: верх 44 px минус запас 24.
  expect(nav().scrollTop).toBe(20);
});

test("развёрнутая колонка: раскрытая группа видна сразу", async () => {
  saveRailOpen(window.localStorage, true);
  menu.codes = [...MENU, "catalog_queue", "agent", "access", "audit"];
  await open("#/my_day");
  expect(revealed).toHaveLength(0);
  const head = nav().querySelector<HTMLButtonElement>(".rail-group-head")!;
  expect(head.textContent).toBe(t.shell.groups.admin);
  await act(async () => head.click());
  expect(revealed).toEqual([head.parentElement]);
});
