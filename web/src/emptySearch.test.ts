// @vitest-environment jsdom
// Поиск и отбор без ответа (T62, круг 52). «Склад» писал «Собирать нечего», а заказы были: экран
// говорил о пустом разделе, хотя пустой была только выдача. Отбор пуст — экран так и пишет.
import { act, createElement } from "react";
import type { ComponentType } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { StartView } from "./nav";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

type Query = Record<string, string | number | undefined>;
const net = vi.hoisted(() => ({ slow: false, waiting: [] as (() => void)[] }));
const none = { items: [], total: 0 };
const setup = { stopped: false, can_stop: false, can_review: true, can_edit: false, launches: [] };
const row = {
  ...{ id: 1, client_name: "Проба", stage: "reserved", total: "1", lines: [], reasons: [] },
  ...{ owner: "", created_at: "2026-12-01T08:05:00Z", due_at: null, document_mode: "with" },
};
const routes: Record<string, (query: Query) => unknown> = {
  "/stock/orders": (query) => ({
    items: query.q ? [] : [row],
    counts: { pick: query.q ? 0 : 1, packed: 0, ship: 0, done: 0 },
  }),
  "/documents/library": () => none,
  "/agent": () => setup,
  "/agent/state": () => setup,
  "/agent/runs": () => none,
  "/agent/learning": () => ({ studies: [], examples: {}, lessons: {}, can_edit: false }),
  "/agent/lessons": () => none,
  "/prices/setup": () => ({ industries: [], groups: [], price_types: [{ id: 1 }], names: {} }),
  "/prices/lists": () => [],
  "/prices/history": () => none,
};
const asked = new Set<string>();
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string, query: Query = {}) => {
    const place = path.replace("/api/v1", "");
    asked.add(place);
    if (!routes[place]) return new Promise(() => undefined);
    const answer = routes[place](query);
    if (!net.slow) return Promise.resolve(answer);
    return new Promise((done) => net.waiting.push(() => done(answer)));
  },
}));

let root: Root;
beforeEach(() => {
  vi.useFakeTimers();
  net.slow = false;
  net.waiting = [];
  asked.clear();
  Element.prototype.scrollIntoView = () => undefined;
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.useRealTimers();
});

const empty = () => document.querySelector(".empty b")?.textContent ?? "";
const open = async (load: () => Promise<{ default: unknown }>, view: string, role = "") => {
  const { default: Section } = await load();
  const me = { actions: [], menu: [], role };
  const screen = createElement(Section as ComponentType<{ me: object }>, { me });
  await act(async () => root.render(createElement(StartView, { value: view }, screen)));
};
const put = async (field: Element, value: string) => {
  const proto = field instanceof HTMLSelectElement ? HTMLSelectElement : HTMLInputElement;
  Object.getOwnPropertyDescriptor(proto.prototype, "value")!.set!.call(field, value);
  await act(async () => {
    field.dispatchEvent(
      new Event(proto === HTMLSelectElement ? "change" : "input", { bubbles: true }),
    );
  });
  await act(async () => vi.advanceTimersByTime(400));
};
const search = () => document.querySelector("input[type=search]")!;

test("«Склад»: по запросу пусто — экран говорит о запросе, а не «Собирать нечего»", async () => {
  await open(() => import("./sections/Stock"), "pick");
  expect(empty()).toBe("");
  await put(search(), "щщщ");
  expect(empty()).toBe(t.orders.nothingFound);

  // Поиск стёрли, ответ ещё в пути: экран не говорит, что собирать нечего.
  net.slow = true;
  await put(search(), "");
  expect(net.waiting.length).toBeGreaterThan(0);
  expect(empty()).toBe(t.orders.nothingFound);
  await act(async () => net.waiting.forEach((done) => done()));
  expect(empty()).toBe("");
});

test("«Журнал» агента: отбор пуст — это не «Ответов нет»", async () => {
  await open(() => import("./sections/Agent"), "journal");
  expect(empty()).toBe(t.agentPage.noRuns);
  for (const field of [search(), ...document.querySelectorAll(".toolbar select")]) {
    const value = field instanceof HTMLSelectElement ? field.options[1].value : "щщщ";
    await put(field, value);
    expect(empty()).toBe(t.agentPage.nothingFound);
    await put(field, "");
    expect(empty()).toBe(t.agentPage.noRuns);
  }
});

test("«Обучение» агента: отбор уроков пуст — это не «Уроков нет»", async () => {
  await open(() => import("./sections/Agent"), "learning");
  expect(empty()).toBe(t.learning.noLessons);
  const field = document.querySelector<HTMLSelectElement>(".learning select")!;
  await put(field, field.options[1].value);
  expect(empty()).toBe(t.learning.nothingFound);
});

test("«История» прайсов: «Только мои» пусто — экран говорит о вас, а не о компании", async () => {
  await open(() => import("./sections/Prices"), "history", "manager");
  expect(empty()).toBe(t.prices.historyMineEmpty);
  await act(async () => document.querySelector<HTMLInputElement>("input[type=checkbox]")!.click());
  expect(empty()).toBe(t.prices.historyEmpty);
});

// Заголовок пустого экрана — предложение с точкой. Скан берёт все Empty раздела с его словарём.
test("слова пустого экрана кончаются точкой", () => {
  const files = import.meta.glob<string>("./sections/*.tsx", {
    eager: true,
    query: "?raw",
    import: "default",
  });
  const wrong: string[] = [];
  let seen = 0;
  for (const [file, code] of Object.entries(files)) {
    const names = new Map([["t", ""]]);
    for (const [, name, path] of code.matchAll(/const (\w+) = t\.([\w.]+);/g))
      names.set(name, path);
    for (const [, title] of code.matchAll(/<Empty\s+title=\{([^}]*(?:\[[^\]]*\])?[^}]*)\}/g))
      for (const [, name, path] of title.matchAll(/\b(\w+)\.([a-z]\w*(?:\.\w+)*)/g)) {
        if (!names.has(name)) continue;
        const full = [names.get(name), path].filter(Boolean).join(".").split(".");
        const word = full.reduce<unknown>((at, key) => (at as Record<string, unknown>)[key], t);
        for (const line of typeof word === "string" ? [word] : Object.values(word as object)) {
          if (typeof line !== "string") continue;
          seen += 1;
          if (!/[.?…]$/.test(line)) wrong.push(`${file}: ${line}`);
        }
      }
  }
  expect(seen).toBeGreaterThan(35);
  expect(wrong).toEqual([]);
});
