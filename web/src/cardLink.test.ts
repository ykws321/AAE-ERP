// @vitest-environment jsdom
// Ссылка на заказ, клиента, сделку и претензию (T73, D-315): коллега открывает её и видит ту же
// запись. Права проверяет сервер, чужую запись окно не показывает и говорит почему.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ApiError } from "./api";
import type { Me } from "./api";
import App from "./App";
import { sectionName, t } from "./strings";
import { Modal } from "./ui";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const net = vi.hoisted(() => ({
  gets: [] as string[],
  menu: ["my_day", "orders", "clients", "claims"],
  refuse: [404, "not_found"] as [number, string],
}));
const RECORD = /\/(orders|clients|deals|claims)\/\d+$/;
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  fetchMe: () =>
    Promise.resolve({
      ...{ id: 1, email: "a@example.kz", role: "manager", menu: net.menu, actions: [] },
    } as unknown as Me),
  getJson: (url: string) => {
    net.gets.push(url);
    if (RECORD.test(url)) return Promise.reject(new ApiError(...net.refuse));
    return new Promise(() => undefined);
  },
}));

let root: Root;
const settle = (ms = 60) => act(() => new Promise((done) => setTimeout(done, ms)));
const windows = () => [...document.querySelectorAll<HTMLElement>("dialog[open]")];
const records = () => net.gets.filter((url) => RECORD.test(url));
async function open(hash?: string) {
  if (hash) window.history.pushState(null, "", `/${hash}`);
  root = createRoot(document.body.appendChild(document.createElement("div")));
  await act(async () => root.render(createElement(App)));
  await settle();
}
const button = (name: string) =>
  windows().at(-1)!.querySelector<HTMLButtonElement>(`[aria-label="${name}"]`)!;
const click = (item: HTMLElement) => act(async () => item.click());

beforeEach(() => {
  net.gets.length = 0;
  net.menu = ["my_day", "orders", "clients", "claims"];
  net.refuse = [404, "not_found"];
  Element.prototype.scrollIntoView = () => undefined;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    if (!this.open) return;
    this.open = false;
    setTimeout(() => this.dispatchEvent(new Event("close")));
  };
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

test.each([
  ["#/orders/order-325", "/api/v1/orders/325", t.orders.notYours],
  ["#/clients/deal-5", "/api/v1/deals/5", t.deals.notYours],
  ["#/claims/claim-3", "/api/v1/claims/3", t.claims.notYours],
  ["#/clients/client-7", "/api/v1/clients/7", t.errors.not_found],
])("ссылка %s открывает свою запись, чужая говорит почему", async (hash, url, words) => {
  await open(hash);
  expect(records()).toEqual([url]);
  expect(windows()).toHaveLength(1);
  expect(windows()[0].textContent).toContain(words);
  expect(window.location.hash).toContain(hash.split("/")[2]);
  // Повтор ответа не изменит: кнопки «Повторить» нет. CRM молчит — кнопка есть.
  expect(windows()[0].textContent).not.toContain(t.retry);
  net.refuse = [500, "server_error"];
  await act(async () => void (window.location.hash = `${hash}0`));
  await settle(150);
  expect(windows()[0].textContent).toContain(t.retry);
});

test("карточку слили с другой: окно говорит об этом и не зовёт повторить", async () => {
  net.refuse = [409, "client_merged"];
  await open("#/clients/client-7");
  expect(windows()[0].textContent).toContain(t.errors.client_merged);
  expect(windows()[0].textContent).not.toContain(t.retry);
});

test("раздела у сотрудника нет: окно говорит «нет доступа», под ним его первый раздел", async () => {
  net.menu = ["my_day"];
  net.refuse = [403, "forbidden"];
  await open("#/orders/order-325");
  expect(windows()[0].textContent).toContain(t.cardLink.noAccess);
  expect(windows()[0].textContent).not.toContain(t.retry);
  expect(window.location.hash).toMatch(/^#\/my_day(\/\w+)?\/order-325$/);
  await click(button(t.close));
  await settle();
  expect(windows()).toHaveLength(0);
  expect(window.location.hash).toMatch(/^#\/my_day(\/\w+)?$/);
});

test("«Назад» закрывает запись, «Вперёд» открывает её снова", async () => {
  await open("#/orders/list/order-325");
  await act(async () => window.history.back());
  await settle(120);
  expect([windows().length, window.location.hash]).toEqual([0, "#/orders/list"]);
  await act(async () => window.history.forward());
  await settle(120);
  expect([windows().length, window.location.hash]).toEqual([1, "#/orders/list/order-325"]);
  expect(records()).toHaveLength(2);
});

test("ссылку вставили в открытую CRM: видна новая запись, прошлой нет", async () => {
  await open("#/orders/list/order-325");
  await act(async () => void (window.location.hash = "#/clients/deal-5"));
  await settle(150);
  expect(windows()).toHaveLength(1);
  expect(windows()[0].textContent).toContain(t.deals.notYours);
  expect(records()).toEqual(["/api/v1/orders/325", "/api/v1/deals/5"]);
  // Та же ссылка ещё раз из другого раздела.
  await act(async () => void (window.location.hash = "#/orders/deal-5"));
  await settle(150);
  expect(windows()).toHaveLength(1);
  expect(records()).toHaveLength(3);
});

test("страницу обновили на карточке поверх заказа, карточку закрыли: «Назад» ведёт к заказу", async () => {
  // Записи истории, которые остались от прошлой жизни страницы.
  window.history.pushState({ at: 4, layer: false, home: 4 }, "", "/#/orders/list");
  window.history.pushState({ at: 5, layer: true, home: 4 }, "", "/#/orders/list/order-41");
  window.history.pushState({ at: 6, layer: true, home: 4 }, "", "/#/orders/list/client-42");
  await open();
  expect(records()).toEqual(["/api/v1/clients/42"]);
  await click(button(t.close));
  await settle();
  expect([windows().length, window.location.hash]).toEqual([0, "#/orders/list"]);
  await act(async () => window.history.back());
  await settle(150);
  expect([windows().length, window.location.hash]).toEqual([1, "#/orders/list/order-41"]);
  await act(async () => window.history.back());
  await settle(150);
  expect([windows().length, window.location.hash]).toEqual([0, "#/orders/list"]);
});

test("переход в другой раздел закрывает запись", async () => {
  await open("#/orders/list/order-325");
  const claims = [...document.querySelectorAll<HTMLElement>(".rail .nav button")].find((item) =>
    item.textContent!.includes(sectionName("claims", "manager")),
  )!;
  await click(claims);
  await settle();
  expect(windows()).toHaveLength(0);
  expect(window.location.hash).toMatch(/^#\/claims/);
  expect(window.location.hash).not.toContain("order");
});

// Менеджер читал заказ, ушёл в «Претензии» и нажал «Назад»: возвращал список, и заказ искали
// заново (T62, круг 101).
test("из записи ушли в другой раздел: «Назад» возвращает к ней, «Вперёд» — в раздел", async () => {
  await open("#/orders/list/order-325");
  const claims = [...document.querySelectorAll<HTMLElement>(".rail .nav button")].find((item) =>
    item.textContent!.includes(sectionName("claims", "manager")),
  )!;
  await click(claims);
  await settle();
  for (let times = 0; times < 2; times += 1) {
    await act(async () => window.history.back());
    await settle(150);
    expect([windows().length, window.location.hash]).toEqual([1, "#/orders/list/order-325"]);
    await act(async () => window.history.forward());
    await settle(150);
    expect(windows()).toHaveLength(0);
    expect(window.location.hash).toMatch(/^#\/claims/);
  }
  await act(async () => window.history.back());
  await settle(150);
  await act(async () => window.history.back());
  await settle(150);
  expect([windows().length, window.location.hash]).toEqual([0, "#/orders/list"]);
});

// Окно отдельно от каркаса: имитацию адреса слушает только оно.
async function show(card?: { kind: "order"; id: number }) {
  window.history.pushState(null, "", "/#/orders/list");
  root = createRoot(document.body.appendChild(document.createElement("div")));
  const props = { title: "Заказ", card, onClose: () => undefined, children: "текст" };
  await act(async () => root.render(createElement(Modal, props)));
}
const clipboard = (value: unknown) =>
  Object.defineProperty(navigator, "clipboard", { configurable: true, value });
const said = () => document.querySelector(".card-link-said")!.textContent;

test("«Ссылка для коллеги» копирует адрес записи и говорит об этом 4 секунды", async () => {
  const copied: string[] = [];
  clipboard({ writeText: async (text: string) => void copied.push(text) });
  await show({ kind: "order", id: 325 });
  expect(said()).toBe("");
  vi.useFakeTimers();
  await click(button(t.cardLink.copy));
  expect(copied).toEqual([`${window.location.origin}/#/orders/order-325`]);
  expect(said()).toBe(t.cardLink.done);
  await act(async () => vi.advanceTimersByTime(3900));
  expect(said()).toBe(t.cardLink.done);
  await act(async () => vi.advanceTimersByTime(200));
  expect(said()).toBe("");
});

test("браузер не дал скопировать: ссылка стоит на экране и сама не уходит", async () => {
  clipboard(undefined);
  document.execCommand = () => false;
  await show({ kind: "order", id: 325 });
  vi.useFakeTimers();
  await click(button(t.cardLink.copy));
  await act(async () => vi.advanceTimersByTime(60_000));
  expect(said()).toBe(t.cardLink.failed(`${window.location.origin}/#/orders/order-325`));
});

test("у окна без записи кнопки со ссылкой нет", async () => {
  await show();
  expect(document.querySelector(`[aria-label="${t.cardLink.copy}"]`)).toBeNull();
  expect(window.location.hash).toBe("#/orders/list");
});
