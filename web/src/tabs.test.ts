// @vitest-environment jsdom
// 2 вкладки 1 браузера (T62, круг 57, D-219). Сессия у них общая. Раньше после выхода и входа другого
// человека в одной вкладке вторая показывала данные первого, а действия в ней шли от второго.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import App from "./App";
import { login, loginCode, logout, unlock } from "./api";
import { CHECK_EVERY } from "./activity";
import { t } from "./strings";
import { draftText, forgetTyped, keepDraft } from "./typed";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const KEY = "aae-session-changed";
const server = { who: 0, locked: false, down: false, code: false };
const answer = (status: number, body: unknown) =>
  Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(body) });
const person = () => ({
  ...{ id: server.who, email: `p${server.who}@example.kz`, first_name: `Проба ${server.who}` },
  ...{
    last_name: "",
    role: "",
    viewed: false,
    menu: server.who === 2 ? ["stock", "claims"] : ["orders", "clients"],
    actions: [],
  },
});
const assign = vi.fn();

let root: Root;
const wait = (ms = 0) => act(() => vi.advanceTimersByTimeAsync(ms));
const told = () => window.localStorage.getItem(KEY);
const screen = () => {
  if (document.querySelector(".rail")) return "работа";
  if (document.querySelector("input[type=email]")) return "вход";
  return document.querySelector(".login") ? "блокировка" : "пусто";
};
// Событие хранилища приходит только в другие вкладки: эта вкладка — вторая.
const other = async (change: Partial<typeof server>, key = KEY) => {
  Object.assign(server, change);
  await act(async () => void window.dispatchEvent(new StorageEvent("storage", { key })));
  await wait();
};

beforeEach(async () => {
  vi.useFakeTimers();
  Object.assign(server, { who: 1, locked: false, down: false, code: false });
  assign.mockClear();
  forgetTyped();
  window.localStorage.clear();
  window.history.replaceState(null, "", "/");
  document.cookie = "csrftoken=проба";
  vi.stubGlobal("location", { ...window.location, hash: "", assign });
  vi.stubGlobal("fetch", (url: string) => {
    if (server.down) return Promise.reject(new Error("нет связи"));
    if (url === "/api/v1/me")
      return server.locked
        ? answer(423, { error: "locked" })
        : server.who
          ? answer(200, person())
          : answer(401, { error: "unauthorized" });
    if (url === "/api/auth/login" && server.code) return answer(200, { second_factor: true });
    if (/auth\/(login|unlock)/.test(url)) return answer(200, person());
    if (url === "/api/auth/logout") return answer(200, {});
    if (url === "/api/auth/setup-state") return answer(200, { needed: false, code: false });
    if (url === "/api/auth/lock") return answer(200, { name: "", email: "", factor: "password" });
    return new Promise(() => undefined);
  });
  root = createRoot(document.body.appendChild(document.createElement("div")));
  await act(async () => root.render(createElement(App)));
  await wait();
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

test("в другой вкладке вышли: эта сразу показывает вход", async () => {
  expect(screen()).toBe("работа");
  await other({ who: 0 });
  expect(screen()).toBe("вход");
  expect(assign).not.toHaveBeenCalled();
});

test("вышли и вошли под другим именем: вкладка открывает экран нового человека", async () => {
  await other({ who: 0 });
  await other({ who: 2 });
  expect(screen()).toBe("работа");
  const menu = document.querySelector(".rail")!.textContent;
  expect(menu).toContain(t.menuShort.stock);
  expect(menu).not.toContain(t.menuShort.clients);
  expect(assign).not.toHaveBeenCalled(); // первого человека на экране уже не было
});

test("чужой вход при открытом экране: вкладка грузится заново, набранное не держит", async () => {
  keepDraft(5, { text: "чужой ответ" });
  await other({ who: 2 });
  expect(assign).toHaveBeenCalledExactlyOnceWith("/");
  expect(draftText(5)).toBe("");
});

test("тот же человек: экран и недописанный ответ на месте", async () => {
  keepDraft(5, { text: "мой ответ" });
  await other({});
  await other({ who: 2 }, "aae-rail"); // чужой ключ хранилища
  expect(screen()).toBe("работа");
  expect(assign).not.toHaveBeenCalled();
  expect(draftText(5)).toBe("мой ответ");
});

test("блокировка: другая вкладка открыла экран — эта открывается с тем же ответом", async () => {
  keepDraft(5, { text: "мой ответ" });
  await other({ locked: true });
  expect(screen()).toBe("блокировка");
  await other({ locked: false });
  expect(screen()).toBe("работа");
  expect(draftText(5)).toBe("мой ответ");
  await other({ locked: true });
  await other({ locked: false, who: 2 }); // экран открыл другой человек
  expect(assign).toHaveBeenCalledTimes(1);
});

test("событие потерялось: вкладку сверяет проверка раз в минуту", async () => {
  server.who = 2;
  await wait(CHECK_EVERY - 1);
  expect(assign).not.toHaveBeenCalled();
  await wait(1);
  expect(assign).toHaveBeenCalledTimes(1);
});

test("нет связи: экран стоит", async () => {
  await other({ who: 2, down: true });
  await wait(5000);
  expect(screen()).toBe("работа");
  expect(assign).not.toHaveBeenCalled();
});

test("вход, код, разблокировка и выход говорят другим вкладкам", async () => {
  const says = async (step: () => Promise<unknown>) => {
    window.localStorage.clear();
    await step();
    return told() !== null;
  };
  expect(await says(() => login("a@example.kz", "x"))).toBe(true);
  expect(await says(() => loginCode("1"))).toBe(true);
  expect(await says(() => unlock("1"))).toBe(true);
  expect(await says(() => logout())).toBe(true);
  server.code = true; // пароль верен, но вход ждёт код: сессии ещё нет
  expect(await says(() => login("a@example.kz", "x"))).toBe(false);
});
