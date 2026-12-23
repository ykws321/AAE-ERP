// @vitest-environment jsdom
// Невысокое окно (T62, круг 49): колонка разделов прокручивается. После ссылки, обновления страницы
// или полосы «Проверка оплат» открытый раздел стоял за её краем: не видно, где ты.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import App from "./App";
import source from "./App.tsx?raw";
import styles from "./App.css?raw";
import type { Me } from "./api";
import { useCurrentInView } from "./hooks";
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
// Смена размера: каждая колонка следит за собой, поэтому зовём всех.
const watchers = new Set<() => void>();
const grow = () => watchers.forEach((done) => done());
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
        watchers.add(this.done);
      }
      disconnect() {
        watchers.delete(this.done);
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

// У «Отчётов» 16 представлений: после обновления страницы открытое стояло за нижним краем колонки
// (T62, круг 50). Отметка представления — aria-pressed, у раздела — aria-current.
test("открытое представление стоит в видимой части своей колонки", async () => {
  const Column = ({ at }: { at: number }) =>
    createElement(
      "aside",
      { className: "rail", ref: useCurrentInView<HTMLElement>(at) },
      createElement(
        "div",
        { className: "nav" },
        [0, 1, 2, 3, 4, 5, 6, 7].map((n) =>
          createElement("button", { key: n, type: "button", "aria-pressed": n === at }),
        ),
      ),
    );
  await act(async () => root.render(createElement(Column, { at: 7 })));
  // 8 пунктов по 44 px — 352 px, место 200, запас 24.
  expect(document.querySelector("aside")!.scrollTop).toBe(176);
  expect(source).toMatch(/className="views"[^>]*ref=\{viewsColumn\}/);
  expect(source).toMatch(
    /viewsColumn = useCurrentInView<HTMLElement>\(`\$\{section\} \$\{current\}`\)/,
  );
});

// Ниже 610 px имена прячутся, только если разделы с ними не вошли (T62, круг 50): у кладовщика
// 3 раздела стояли значками без имён, а под ними было пустое место.
test("имена разделов стоят, пока все разделы входят по высоте", async () => {
  // Без имён пункт ниже: мерить в этом виде нельзя, «вошло» получится почти всегда.
  vi.spyOn(Element.prototype, "scrollHeight", "get").mockImplementation(function (this: Element) {
    return this.querySelectorAll("button").length * (this.hasAttribute("data-tight") ? 20 : 46);
  });
  vi.spyOn(Element.prototype, "clientHeight", "get").mockImplementation(() => height);
  await open("#/orders");
  expect(nav().hasAttribute("data-tight")).toBe(true);
  height = 321;
  await act(async () => grow());
  expect(nav().hasAttribute("data-tight")).toBe(true);
  height = 322;
  await act(async () => grow());
  expect(nav().hasAttribute("data-tight")).toBe(false);
});

test("в низком окне имя прячет только признак «не вошли»", () => {
  const low = styles.split("@media (max-height: 609px) {")[1].split("\n}")[0];
  const rules = low.match(/^ {2}\S.*(?=\{)/gm) ?? [];
  expect(rules).toHaveLength(3);
  for (const rule of rules) expect(rule).toContain(".nav[data-tight] button");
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
