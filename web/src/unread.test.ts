// @vitest-environment jsdom
// Новое сообщение видно из любого раздела (T66): число у «Сообщений» в меню и в имени вкладки.
// Раньше менеджер, который собирает заказ, узнавал о новом письме клиента, только открыв раздел.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import App from "./App";
import type { Me } from "./api";
import { UNREAD_MS } from "./hooks";
import { sectionName, t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const COUNT = "/api/v1/chat/unread";
const LIST = "/api/v1/chat/dialogs";
const server = vi.hoisted(() => ({
  menu: [] as string[],
  actions: [] as string[],
  dialogs: 0,
  listed: 0,
  fail: false,
  asked: [] as string[],
}));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  fetchMe: () =>
    Promise.resolve({
      ...{ email: "a@example.kz", role: "", menu: server.menu, actions: server.actions },
    } as unknown as Me),
  getJson: (url: string) => {
    server.asked.push(url);
    if (url === COUNT)
      return server.fail
        ? Promise.reject(new Error("нет связи"))
        : Promise.resolve({ dialogs: server.dialogs });
    if (url === LIST) return Promise.resolve({ items: [], total: 0, waiting: server.listed });
    return new Promise(() => undefined);
  },
}));

let root: Root;
const wait = (ms = 0) => act(() => vi.advanceTimersByTimeAsync(ms));
const asks = () => server.asked.filter((url) => url === COUNT).length;
const badges = (place: string) =>
  [...document.querySelectorAll(`${place} .nav-count`)].map((item) => item.textContent);
const item = (place: string, name: string) =>
  [...document.querySelectorAll<HTMLButtonElement>(`${place} button`)].find((button) =>
    button.textContent?.startsWith(name),
  )!;
const start = async (hash = "#/orders/list") => {
  window.history.replaceState(null, "", hash);
  await act(async () => root.render(createElement(App)));
  await wait();
};

beforeEach(() => {
  vi.useFakeTimers();
  Object.assign(server, { dialogs: 3, listed: 3, fail: false, asked: [] });
  server.menu = ["my_day", "chat", "clients", "orders", "payments", "reports"];
  server.actions = ["chat.work"];
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
  Element.prototype.scrollIntoView = () => undefined;
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

test("число стоит у «Сообщений» в колонке и в нижнем меню, и больше нигде", async () => {
  await start();
  const chat = sectionName("chat", "");
  expect(badges(".rail")).toEqual(["3"]);
  expect(badges(".tabbar")).toEqual(["3"]);
  expect(item(".rail", chat).querySelector(".nav-count")).not.toBeNull();
  const badge = item(".tabbar", chat).querySelector(".nav-count");
  expect(badge?.getAttribute("aria-label")).toBe(t.chat.unreadDialogs(3));
  expect(document.title.startsWith("(3) ")).toBe(true);
});

test("новое сообщение прибавляет число без открытия раздела, прочитанное — убирает", async () => {
  await start();
  server.dialogs = 4;
  await wait(UNREAD_MS);
  expect(badges(".rail")).toEqual(["4"]);
  server.dialogs = 0;
  await wait(UNREAD_MS);
  expect(badges("body")).toEqual([]);
  expect(document.title).not.toContain("(");
});

test("вкладка вернулась на экран — число свежее сразу", async () => {
  await start();
  server.dialogs = 7;
  await act(async () => document.dispatchEvent(new Event("visibilitychange")));
  await wait();
  expect(badges(".rail")).toEqual(["7"]);
});

test("«Сообщения» открыты: число меню и число раздела одно, второго запроса нет", async () => {
  await start("#/chat");
  const before = asks();
  server.listed = 5;
  await wait(UNREAD_MS);
  expect(document.querySelector(".switch-count")?.textContent).toBe("5");
  expect(badges(".rail")).toEqual(["5"]);
  expect(asks()).toBe(before);
  expect(before).toBe(0);
});

test("связь пропала — стоит последнее число", async () => {
  await start();
  server.fail = true;
  await wait(UNREAD_MS);
  expect(badges(".rail")).toEqual(["3"]);
  vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
  const before = asks();
  await wait(UNREAD_MS);
  expect(asks()).toBe(before);
});

test("без раздела или права на диалоги числа нет и сервер не спрашивают", async () => {
  server.menu = ["orders", "payments"];
  await start();
  expect([asks(), badges("body")]).toEqual([0, []]);
  await act(async () => root.unmount());
  root = createRoot(document.body.appendChild(document.createElement("div")));
  server.menu = ["orders", "chat"];
  server.actions = [];
  await start();
  expect([asks(), badges("body")]).toEqual([0, []]);
});

test("раздел стоит под «Ещё» — число у «Ещё»; больше 99 — «99+»", async () => {
  server.menu = ["my_day", "clients", "orders", "payments", "reports", "chat"];
  server.dialogs = 120;
  await start();
  expect(item(".tabbar", t.shell.more).querySelector(".nav-count")?.textContent).toBe("99+");
  expect(badges(".tabbar")).toEqual(["99+"]);
});
