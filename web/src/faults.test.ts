// @vitest-environment jsdom
// Сбой CRM виден владельцу платформы (T92, T100, D-365): 1 строка на сбой, место словами экрана.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { troublePlace, troubleText } from "./backups";
import { faultPlace, forgetFaults, tellFault, watchFaults, windowPlace } from "./faults";
import { formatMoment, formatStamp } from "./format";
import main from "./main.tsx?raw";
import Console from "./sections/Console";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const AT = "2026-12-26T07:05:00Z";
const MINE = "/assets/index-a1.css /assets/index-b2.js";
let root: Root | null = null;
let posts: [string, Record<string, string>][] = [];
let answers: Record<string, unknown> = {};

beforeEach(() => {
  forgetFaults();
  posts = [];
  answers = {};
  document.cookie = "csrftoken=проба";
  document.head.innerHTML =
    '<link href="/assets/index-a1.css"><meta content="/assets/index-b2.js">';
  vi.stubGlobal("fetch", (url: string, init?: RequestInit) => {
    if (init?.method === "POST") {
      posts.push([url, JSON.parse(String(init.body))]);
      return Promise.reject(new TypeError("нет связи"));
    }
    const body = answers[url];
    if (!body) return new Promise(() => undefined);
    return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(body) });
  });
});
afterEach(async () => {
  await act(async () => root?.unmount());
  root = null;
  document.body.innerHTML = "";
  document.head.innerHTML = "";
  vi.unstubAllGlobals();
});

test("1 сбой вкладка сообщает 1 раз: с местом, причиной и версией", async () => {
  tellFault("clients/list", new TypeError("x is not a function"));
  tellFault("clients/list", new TypeError("x is not a function"));
  tellFault("clients/leads", new TypeError("x is not a function"));
  tellFault("clients/list", "строка");
  tellFault("page", "я".repeat(3000));
  await act(async () => {});
  expect(posts.map(([url]) => url)).toEqual(Array(4).fill("/api/v1/account/faults"));
  expect(posts[0][1]).toEqual({ place: "clients/list", cause: "x is not a function", build: MINE });
  expect(posts.map(([, body]) => body.place)).toEqual([
    "clients/list",
    "clients/leads",
    "clients/list",
    "page",
  ]);
  expect(posts[2][1].cause).toBe("строка");
  // Больше 2000 знаков сервер не примет: сбой пропал бы.
  expect(posts[3][1].cause).toHaveLength(2000);
});

test("окно называет свою запись, окно без записи — раздел под ним", () => {
  expect(windowPlace("order")).toBe("order");
  window.history.replaceState(null, "", "/#/catalog_queue/doubles");
  expect(windowPlace()).toBe("catalog_queue/window");
  window.history.replaceState(null, "", "/");
  expect(windowPlace()).toBe("page/window");
});

test("ошибка в кнопке доходит до сервера, чужая — нет", async () => {
  window.history.replaceState(null, "", "/#/orders/all/order-7");
  const mine = (text: string, name = "TypeError") => {
    const stack = `${text}\n at https://crm.example.kz/assets/index-b2.js:1:20`;
    return Object.assign(new Error(text), { name, stack });
  };
  const lost = (reason: unknown) =>
    window.dispatchEvent(Object.assign(new Event("unhandledrejection"), { reason }));
  const thrown = (error: unknown) => window.dispatchEvent(new ErrorEvent("error", { error }));
  const stop = watchFaults();
  thrown(mine("x is not a function"));
  lost(mine("y is undefined"));
  // Не наше: расширение браузера, шум без ошибки, отменённое чтение, отказ не ошибкой.
  thrown(Object.assign(new Error("чужая"), { stack: "at chrome-extension://abc/content.js:1" }));
  thrown(null);
  lost(mine("aborted", "AbortError"));
  lost("строка /assets/index-b2.js");
  await act(async () => {});
  expect(posts.map(([, body]) => `${body.place}: ${body.cause}`)).toEqual([
    "orders/action: x is not a function",
    "orders/action: y is undefined",
  ]);
  // Свой слушатель: без него ошибку без хозяина ловит сам vitest.
  const quiet = () => undefined;
  window.addEventListener("error", quiet);
  stop();
  thrown(mine("после остановки"));
  lost(mine("после остановки 2"));
  await act(async () => {});
  window.removeEventListener("error", quiet);
  expect(posts).toHaveLength(2);
  window.history.replaceState(null, "", "/");
  // Слушает CRM с первой строки, до рисования.
  expect(main.indexOf("watchFaults();")).toBeGreaterThan(0);
  expect(main.indexOf("watchFaults();")).toBeLessThan(main.indexOf("createRoot(document"));
});

test("место стоит словами экрана", () => {
  expect(faultPlace("order")).toBe(t.fell.places.order);
  expect(faultPlace("clients/list")).toBe(t.menu.clients);
  expect(faultPlace("orders/window")).toBe(t.menu.orders);
  for (const place of ["", "page", "page/window", "nowhere/x"])
    expect(faultPlace(place), place).toBe(t.fell.places.page);
});

test("консоль: место, счёт, кто и причина; сбой этой версии отличается от прежней", async () => {
  const row = { cause: "x is not a function", times: 1200, last_at: AT };
  answers["/api/v1/console/faults"] = {
    items: [
      { ...row, place: "clients/list", build: MINE, last_by: "Проба Менеджер" },
      { ...row, place: "", build: "/assets/index-old.js", times: 1, last_by: "" },
      { ...row, place: "server", build: "", cause: "GET orders · ValueError", last_by: "" },
    ],
  };
  root = createRoot(document.body.appendChild(document.createElement("div")));
  await act(async () => root!.render(createElement(Console)));
  await act(async () => {});
  const blocks = [...document.querySelectorAll(".console-block")];
  const block = blocks.find((one) => one.querySelector("h2")!.textContent === t.console.screens)!;
  const rows = [...block.querySelectorAll("li")].map((one) => ({
    place: one.querySelector("b")!.textContent,
    lines: [...one.querySelectorAll("small")].map((line) => line.textContent),
    badge: one.querySelector(".badge")!,
  }));
  expect(rows[0].place).toBe(t.menu.clients);
  expect(rows[0].lines).toEqual([
    t.console.screenTimes(1200, formatStamp(AT), "Проба Менеджер"),
    t.fell.cause("clients/list\u00a0· x is not a function"),
  ]);
  expect(rows[0].badge.textContent).toBe(t.console.screenNow);
  expect(rows[0].badge.className).toBe("badge bad");
  expect(rows[1].lines[0]).toBe(t.console.screenTimes(1, formatStamp(AT), ""));
  expect(rows[1].lines[0]).not.toMatch(/·\s*$/);
  expect(rows[1].lines[1]).toBe(t.fell.cause("x is not a function"));
  expect(rows[1].badge.textContent).toBe(t.console.screenOld);
  expect(rows[1].badge.className).toBe("badge");
  // Сбой сервера: версии экрана нет, и метка «Прежняя версия» была бы неправдой.
  expect(rows[2].place).toBe(t.fell.places.server);
  expect(rows[2].badge).toBeNull();
  expect(block.textContent).not.toContain(t.console.screensNone);
});

test("сбоев нет — консоль так и говорит", async () => {
  answers["/api/v1/console/faults"] = { items: [] };
  root = createRoot(document.body.appendChild(document.createElement("div")));
  await act(async () => root!.render(createElement(Console)));
  await act(async () => {});
  expect(document.body.textContent).toContain(t.console.screensNone);
});

test("строка «Моего дня» называет время и ведёт в консоль", () => {
  const trouble = { kind: "screens", free: null, at: AT };
  expect(troubleText(trouble)).toBe(t.roleDay.screensFell(formatMoment(AT)));
  expect(troublePlace("screens")).toEqual(["console", "health", t.menu.console]);
});
