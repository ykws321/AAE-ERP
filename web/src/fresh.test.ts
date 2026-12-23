// @vitest-environment jsdom
// Вкладка не остаётся на старой версии CRM (T62, круг 57, D-218). Раньше после обновления открытая
// вкладка и приложение на телефоне днями работали на старом экране: исправление до человека не доходило.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import App from "./App";
import { SESSION_END } from "./api";
import type { Me } from "./api";
import { buildOf, FRESH_MS } from "./fresh";
import { t } from "./strings";
import { forgetTyped, keepDraft } from "./typed";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const page = (hash: string) =>
  `<script type="module" src="/assets/index-${hash}.js"></script>` +
  `<link rel="stylesheet" href="/assets/index-${hash}.css">`;
const server = vi.hoisted(() => ({ page: "", ok: true, asked: 0, viewed: false }));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  fetchMe: () =>
    Promise.resolve({
      ...{ email: "a@example.kz", role: "", viewed: server.viewed, actions: ["payments.check"] },
      menu: ["my_day", "orders", "payments", "clients"],
    } as unknown as Me),
  getJson: (url: string) =>
    url.endsWith("/payments/attention")
      ? Promise.resolve({ new: 2, due: 1 })
      : new Promise(() => undefined),
}));

let root: Root;
// Обновление страницы: метка версии пишется прямо перед ним.
const taken = () => window.sessionStorage.getItem("aae-build-tried");
const wait = (ms = 0) => act(() => vi.advanceTimersByTimeAsync(ms));
const bands = () => [...document.querySelectorAll(".top-band b")].map((item) => item.textContent);
const go = (name: string) =>
  act(async () =>
    [...document.querySelectorAll<HTMLButtonElement>(".tabbar button")]
      .find((button) => button.textContent?.startsWith(name))!
      .click(),
  );
const start = async () => {
  await act(async () => root.render(createElement(App)));
  await wait();
};

beforeEach(() => {
  vi.useFakeTimers();
  vi.spyOn(console, "error").mockImplementation(() => undefined);
  Object.assign(server, { page: page("old"), ok: true, asked: 0, viewed: false });
  vi.stubGlobal("fetch", (url: string) => {
    if (url !== "/") return new Promise(() => undefined);
    server.asked += 1;
    return Promise.resolve({ ok: server.ok, text: () => Promise.resolve(server.page) });
  });
  document.head.innerHTML = page("old");
  document.body.innerHTML = "<div id='root'></div>";
  window.history.replaceState(null, "", "#/orders");
  window.sessionStorage.clear();
  window.localStorage.clear();
  forgetTyped();
  root = createRoot(document.getElementById("root")!);
});
afterEach(async () => {
  await act(async () => root.unmount());
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

test("версия — имена файлов сборки, без порядка, повторов и чужих файлов", () => {
  expect(buildOf(page("a1-_B"))).toBe("/assets/index-a1-_B.css /assets/index-a1-_B.js");
  expect(buildOf(page("a") + page("a"))).toBe(buildOf(page("a")));
  expect(buildOf("<h1>502</h1><script src='/theme.js'></script>")).toBe("");
});

test("та же версия: полосы нет, смена раздела страницу не трогает", async () => {
  await start();
  await wait(FRESH_MS);
  expect(server.asked).toBe(1);
  expect(bands()).toEqual([t.payments.remindTitle]);
  await go(t.menuShort.clients);
  await wait();
  expect(taken()).toBeNull();
});

test("вышла новая: полоса вместо «Проверки оплат», раздел из меню открывается уже новым", async () => {
  await start();
  server.page = page("new");
  await wait(FRESH_MS - 1000);
  expect(bands()).toEqual([t.payments.remindTitle]);
  await wait(1000);
  expect(bands()).toEqual([t.shell.newVersion]);
  expect(taken()).toBeNull(); // человек работает: сама страница не прыгает
  await go(t.menuShort.orders); // тот же раздел: экран не меняется
  await wait();
  expect(taken()).toBeNull();
  await go(t.menuShort.clients);
  await wait();
  expect(taken()).toBe(buildOf(page("new")));
  expect(window.location.hash).toBe("#/clients/list");
});

test("кнопка полосы обновляет сразу", async () => {
  await start();
  server.page = page("new");
  await wait(FRESH_MS);
  await act(async () => document.querySelector<HTMLButtonElement>(".top-band button")!.click());
  expect(taken()).toBe(buildOf(page("new")));
});

test("недописанный ответ клиенту держит вкладку", async () => {
  await start();
  server.page = page("new");
  await wait(FRESH_MS);
  keepDraft(7, { text: "Здравствуйте" });
  await go(t.menuShort.clients);
  await wait();
  expect(taken()).toBeNull();
  expect(bands()).toEqual([t.shell.newVersion]);
});

test("пока сервер отвечал, человек начал печатать: страница не обновляется", async () => {
  await start();
  server.page = page("new");
  await wait(FRESH_MS);
  let answer = () => {};
  vi.stubGlobal("fetch", () => {
    const text = () => Promise.resolve(server.page);
    return new Promise((done) => (answer = () => done({ ok: true, text })));
  });
  await go(t.menuShort.clients);
  const field = document.body.appendChild(document.createElement("input"));
  field.value = "Сыр";
  field.focus();
  await act(async () => answer());
  await wait();
  expect(taken()).toBeNull();
  // Пустое поле, куда курсор встал сам, не держит.
  await go(t.menuShort.orders);
  field.value = "";
  field.focus();
  await act(async () => answer());
  await wait();
  expect(taken()).toBe(buildOf(page("new")));
});

test("CRM не отвечает или отдаёт чужую страницу: вкладка остаётся", async () => {
  await start();
  Object.assign(server, { page: page("new"), ok: false });
  await wait(FRESH_MS);
  expect(bands()).toEqual([t.payments.remindTitle]);
  Object.assign(server, { page: "<h1>Вход в Wi-Fi</h1>", ok: true });
  await wait(FRESH_MS);
  expect(bands()).toEqual([t.payments.remindTitle]);
  // Полоса уже стоит, а CRM как раз перезапускается: переход работает на старом экране.
  server.page = page("new");
  await wait(FRESH_MS);
  server.ok = false;
  await go(t.menuShort.clients);
  await wait();
  expect(taken()).toBeNull();
  await wait(FRESH_MS); // и полоса не пропадает оттого, что CRM молчит
  expect(bands()).toEqual([t.shell.newVersion]);
});

test("вкладка уже ходила за этой версией: по кругу не ходит", async () => {
  await start();
  server.page = page("new");
  window.sessionStorage.setItem("aae-build-tried", buildOf(page("new")));
  await wait(FRESH_MS);
  expect(bands()).toEqual([t.payments.remindTitle]);
  server.page = page("next");
  await wait(FRESH_MS);
  expect(bands()).toEqual([t.shell.newVersion]);
});

test("блокировка экрана обновляет вкладку сама", async () => {
  await start();
  server.page = page("new");
  await wait(FRESH_MS);
  await act(async () => window.dispatchEvent(new CustomEvent(SESSION_END, { detail: "locked" })));
  await wait();
  expect(taken()).toBe(buildOf(page("new")));
});

test("«Смотреть как»: полоса просмотра одна", async () => {
  server.viewed = true;
  await start();
  server.page = page("new");
  await wait(FRESH_MS);
  expect(document.querySelectorAll(".top-band")).toHaveLength(1);
  expect(bands()).not.toContain(t.shell.newVersion);
});

test("возврат во вкладку спрашивает сразу, но не чаще раза в минуту", async () => {
  await start();
  const back = () => act(async () => void document.dispatchEvent(new Event("visibilitychange")));
  await wait(59_000);
  await back();
  expect(server.asked).toBe(0);
  await wait(1000);
  server.page = page("new");
  await back();
  await wait();
  expect(server.asked).toBe(1);
  expect(bands()).toEqual([t.shell.newVersion]);
});
