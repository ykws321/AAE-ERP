// Обрыв связи (T62, круг 39): где чтение не удалось, там же стоит «Повторить». На телефоне
// у приложения нет кнопки «Обновить»: без неё человек закрывал окно и открывал его снова.
import { act, createElement } from "react";
import type { ComponentType } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ApiError } from "./api";
import sectionsCss from "./sections.css?raw";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const API = "/api/v1";
type Ask = { path: string; done: (answer: unknown) => void; fail: (problem: unknown) => void };
let asks: Ask[] = [];

vi.mock("./api", async (load) => {
  const ask = (path: string) =>
    new Promise((done, fail) => {
      asks.push({ path, done, fail });
    });
  return { ...(await load<typeof import("./api")>()), getJson: ask, postJson: ask };
});

let root: Root;
beforeEach(() => {
  Element.prototype.scrollIntoView = () => undefined;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  asks = [];
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.useRealTimers();
});

const none = () => undefined;
const me = { menu: ["samples", "claims", "orders"], actions: [] };
const text = () => document.body.textContent!;
const waits = (path: string) => asks.filter((ask) => ask.path === `${API}${path}`);
const last = (path: string) => waits(path).at(-1)!;
const drop = (path: string, code = "server_error") =>
  act(async () => last(path).fail(new ApiError(500, code)));
const answer = (path: string, data: unknown) => act(async () => last(path).done(data));
const again = () =>
  [...document.querySelectorAll<HTMLButtonElement>("p.error button")].find(
    (button) => button.textContent === t.retry,
  );
const show = async (file: string, name: string, props: object) => {
  const files = import.meta.glob<Record<string, unknown>>("./sections/*.tsx");
  const { [name]: Screen } = await files[`./sections/${file}.tsx`]();
  await act(async () => root.render(createElement(Screen as ComponentType<object>, props)));
};

const SCREENS: [string, string, object, string][] = [
  ["ActPart", "default", { clientId: 3 }, "/clients/3/acts"],
  ["AgentSkills", "default", {}, "/agent/skills"],
  ["Audit", "default", { me }, "/audit"],
  ["BonusGrids", "default", { today: "2026-12-23", onClose: none }, "/plans/grids"],
  ["CarePart", "default", { me, clientId: 3, turn: 0 }, "/samples"],
  ["Claims", "ClaimWindow", { me, claimId: 7, onClose: none }, "/claims/7"],
  ["DealWindow", "default", { me, dealId: 5, onClose: none }, "/deals/5"],
  ["Demand", "ArrivedBlock", { turn: 0, onChanged: none }, "/demand/waiting"],
  ["Demand", "AskBlock", { turn: 0, onChanged: none }, "/demand/asks"],
  ["ForecastAnalysis", "default", {}, "/reports/forecast/analysis"],
  ["Funnel", "default", { me, round: 0 }, "/deals/board"],
  ["FunnelSettings", "default", { onClose: none }, "/deals/settings"],
  ["OrderPay", "default", { orderId: 9 }, "/payments/order/9"],
  ["PlanWindow", "default", { month: "2026-12-01", onClose: none }, "/plans/2026-12-01"],
  ["Prospects", "default", { me }, "/prospects/setup"],
  ["Reports", "default", { me }, "/reports/setup"],
  ["SalesPart", "default", { clientId: 3 }, "/orders/clients/3/sales"],
  ["Samples", "SampleWindow", { me, sampleId: 4, onClose: none }, "/samples/4"],
  ["Samples", "DealSamples", { me, dealId: 5, open: true }, "/samples"],
];

test.each(SCREENS)("%s, %s: «Повторить» читает заново", async (file, name, props, path) => {
  await show(file, name, props);
  expect(waits(path)).toHaveLength(1);
  expect(again()).toBeUndefined();
  await drop(path);
  expect(text()).toContain(t.errors.server_error);
  await act(async () => again()!.click());
  expect(waits(path)).toHaveLength(2);
  expect(text()).not.toContain(t.errors.server_error);
});

test("окно претензии и заявки на образцы называет номер до ответа и при обрыве", async () => {
  await show("Claims", "ClaimWindow", { me, claimId: 7, onClose: none });
  expect(document.querySelector("h2")!.textContent).toBe(t.claims.title(7));
  await drop("/claims/7");
  expect(document.querySelector("h2")!.textContent).toBe(t.claims.title(7));
  await show("Samples", "SampleWindow", { me, sampleId: 4, onClose: none });
  expect(document.querySelector("h2")!.textContent).toBe(t.samples.title(4));
});

test("«Отчёты»: повтор читает упавший отчёт, а выбранный период не сбрасывает", async () => {
  await show("Reports", "default", { me });
  await answer("/reports/setup", {
    panels: ["sales"],
    docs_panels: [],
    undated_panels: [],
    today: "2026-12-23",
  });
  await drop("/reports/sales");
  await act(async () => again()!.click());
  expect(waits("/reports/sales")).toHaveLength(2);
  expect(waits("/reports/setup")).toHaveLength(1);
});

test("«Пришёл товар»: рядом с ошибкой не стоит «0», удачное чтение убирает ошибку", async () => {
  const block = (turn: number) => show("Demand", "ArrivedBlock", { turn, onChanged: none });
  await block(0);
  await drop("/demand/waiting");
  expect(document.querySelector("h2")!.textContent).toBe(t.demand.arrived);
  await block(1);
  await answer("/demand/waiting", []);
  expect(text()).toBe("");
});

test("акты: ошибка чтения по таймеру уходит со следующим ответом", async () => {
  vi.useFakeTimers();
  await show("ActPart", "default", { clientId: 3 });
  await answer("/clients/3/acts", []);
  await act(async () => vi.advanceTimersByTime(60_000));
  await drop("/clients/3/acts");
  expect(text()).toContain(t.errors.server_error);
  await act(async () => vi.advanceTimersByTime(60_000));
  await answer("/clients/3/acts", []);
  expect(text()).not.toContain(t.errors.server_error);
});

const prices = {
  price_types: [{ id: 1, name: "Опт", currency: "KZT" }],
  industries: [],
  groups: [],
  can_edit: true,
};

test("«Собрать прайс»: «Повторить» собирает просмотр заново", async () => {
  vi.useFakeTimers();
  await show("Prices", "default", { me });
  await answer("/prices/setup", prices);
  await answer("/prices/lists", []);
  await act(async () => vi.advanceTimersByTime(300));
  await drop("/prices/preview");
  const before = waits("/prices/preview").length;
  await act(async () => again()!.click());
  expect(waits("/prices/preview")).toHaveLength(before + 1);
  expect(waits("/prices/setup")).toHaveLength(1);
});

test("подсказки индустрий: ошибка чтения по таймеру уходит со следующим ответом", async () => {
  vi.useFakeTimers();
  await show("PriceIndustries", "default", { setup: prices, onChanged: none, onReload: none });
  await drop("/prices/hints");
  expect(text()).toContain(t.errors.server_error);
  await act(async () => vi.advanceTimersByTime(5_000));
  await answer("/prices/hints", { running: false, finished_at: null, error: "", items: [] });
  expect(text()).not.toContain(t.errors.server_error);
});

test("подсказки индустрий: «Загрузка…» до ответа, «Повторить» читает сразу", async () => {
  await show("PriceIndustries", "default", { setup: prices, onChanged: none, onReload: none });
  expect(text()).toContain(t.loading);
  await drop("/prices/hints");
  await act(async () => again()!.click());
  expect(waits("/prices/hints")).toHaveLength(2);
  await answer("/prices/hints", { running: false, finished_at: null, error: "", items: [] });
  expect(text()).not.toContain(t.loading);
});

test("окно заказа: чужой заказ повтор не предлагает, обрыв связи предлагает", async () => {
  await show("OrderWindow", "default", { me, orderId: 9, onClose: none });
  await drop("/orders/9", "not_found");
  expect(text()).toContain(t.orders.notYours);
  expect(again()).toBeUndefined();
  await show("OrderWindow", "default", { me, orderId: 10, onClose: none });
  await drop("/orders/10");
  await act(async () => again()!.click());
  expect(waits("/orders/10")).toHaveLength(2);
});

// Чтение при открытии, которое пишет ошибку на экран, даёт и повтор. По таймеру экран читает сам.
test("каждый экран с ошибкой чтения даёт «Повторить»", () => {
  const files = import.meta.glob<string>("./sections/*.tsx", {
    query: "?raw",
    import: "default",
    eager: true,
  });
  const reading = Object.entries(files).flatMap(([file, code]) =>
    code
      .split(/^(?=(?:export )?(?:default )?function [A-Z])/m)
      .filter((part) =>
        [...part.matchAll(/^  useEffect\([\s\S]*?^  \}, \[.*\]\);/gm)].some(([effect]) =>
          /\.catch\([\s\S]*set\w+\(problemText/.test(effect),
        ),
      )
      .map((part) => ({ name: `${file} ${/function (\w+)/.exec(part)?.[1]}`, part })),
  );
  expect(reading.length).toBeGreaterThan(40);
  const silent = reading.filter(
    ({ part }) => !part.includes("onRetry") && !part.includes("setInterval"),
  );
  expect(silent.map(({ name }) => name)).toEqual([]);
});

// Консоль, «Агент и голос»: под строкой с «Повторить» стояла ещё 1 такая же без кнопки.
test("ошибка чтения стоит на экране 1 раз", () => {
  const files = import.meta.glob<string>("./sections/*.tsx", {
    query: "?raw",
    import: "default",
    eager: true,
  });
  const parts = Object.entries(files).flatMap(([file, code]) =>
    code
      .split(/^(?=(?:export )?(?:default )?function [A-Z])/m)
      .flatMap((part) =>
        [...part.matchAll(/<Reading\s+error=\{(\w+)\}/g)].map(([, name]) => ({ file, part, name })),
      ),
  );
  expect(parts.length).toBeGreaterThan(20);
  const twice = parts.filter(({ part, name }) =>
    new RegExp(`\\{![\\w.]+ && ${name} && <ErrorLine`).test(part),
  );
  expect(twice.map(({ file, name }) => `${file} ${name}`)).toEqual([]);
});

// Стиль ждал класс, которого у строки ошибки нет: текст прижимался к краю экрана.
test("ошибка в диалоге стоит с отступом", () => {
  expect(sectionsCss).toMatch(/\.chat-feed > p\.error \{\s*margin: 12px;/);
});
