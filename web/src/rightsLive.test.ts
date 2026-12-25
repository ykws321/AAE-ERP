// @vitest-environment jsdom
// Права сменили, пока CRM у сотрудника открыта (T62, круг 106). Раньше меню узнавало о них только
// после обновления страницы: открытый раздел не появлялся, а закрытый отвечал «нет доступа».
import { act, createElement, useEffect } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Me } from "./api";
import App from "./App";
import { CHECK_EVERY } from "./activity";
import { rightsNews } from "./rights";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const server = { menu: [""], actions: [""], viewed: false };
const given = vi.hoisted(() => ({ me: null as unknown }));
vi.mock("./sections/Clients", () => ({
  default: function Fake(props: { me: unknown }) {
    useEffect(() => void (given.me = props.me));
    return null;
  },
}));
const answer = (status: number, body: unknown) =>
  Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(body) });
const person = () => ({
  ...{ id: 1, email: "a@example.kz", first_name: "Проба", last_name: "", role: "manager" },
  ...server,
});

let root: Root;
const wait = (ms = 0) => act(() => vi.advanceTimersByTimeAsync(ms));
const text = (place: string) =>
  (document.querySelector(place)?.textContent ?? "").replaceAll("\u00a0", " ");
const minute = async (change: Partial<typeof server>) => {
  Object.assign(server, change);
  await wait(CHECK_EVERY);
};
const press = async (name: string, place = "button") => {
  const all = [...document.querySelectorAll<HTMLButtonElement>(place)];
  const button = all.find((item) => (item.textContent || item.ariaLabel || item.title) === name)!;
  await act(async () => button.click());
  await wait();
};

beforeEach(async () => {
  vi.useFakeTimers();
  Object.assign(server, {
    ...{ menu: ["my_day", "orders", "clients"], actions: ["orders.work"], viewed: false },
  });
  window.localStorage.clear();
  window.history.replaceState(null, "", "/#/orders");
  document.cookie = "csrftoken=проба";
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  // Как сервер: раздел закрыт — отказ, открыт — ответ ещё идёт.
  vi.stubGlobal("fetch", (url: string) => {
    if (url === "/api/v1/me") return answer(200, person());
    const closed = url.startsWith("/api/v1/orders") && !server.menu.includes("orders");
    return closed ? answer(403, { error: "forbidden" }) : new Promise(() => undefined);
  });
  root = createRoot(document.body.appendChild(document.createElement("div")));
  await act(async () => root.render(createElement(App)));
  await wait();
  expect(window.location.hash).toBe("#/orders");
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

test("открыли раздел: он встаёт в меню сам, место под рукой не трогают", async () => {
  await minute({});
  expect(document.querySelector(".top-band")).toBeNull(); // права те же
  const place = document.querySelector("main");
  await minute({ menu: ["my_day", "orders", "clients", "reports"] });
  expect(text(".rail")).toContain(t.menuShort.reports);
  expect(text(".top-band")).toBe(`${t.shell.rights}Открыто: «${t.menu.reports}»`);
  expect(window.location.hash).toBe("#/orders");
  expect(document.querySelector("main")).toBe(place); // окна и набранное целы
  await press(t.shell.rightsHide);
  expect(document.querySelector(".top-band")).toBeNull();
  await minute({});
  expect(document.querySelector(".top-band")).toBeNull();
});

test("права те же: раз в минуту экран не читает себя заново", async () => {
  await press(t.menuShort.clients, ".rail .nav button");
  const before = given.me;
  expect(before).toMatchObject({ email: "a@example.kz" });
  await minute({});
  expect(given.me).toBe(before);
  await minute({ actions: ["orders.work", "clients.edit"] });
  expect(given.me).toMatchObject({ actions: ["orders.work", "clients.edit"] });
});

test("закрыли раздел под рукой: человек на главном экране и знает почему", async () => {
  await minute({ menu: ["my_day", "clients"], actions: [] });
  expect(text(".rail")).not.toContain(t.menuShort.orders);
  expect(text(".top-band")).toContain(`Закрыто: «${t.menu.orders}»`);
  expect(text(".top-band")).not.toContain(t.shell.rightsTyped);
  expect(window.location.hash).toMatch(/^#\/my_day/);
});

test("нажали на закрытый раздел: отказ сверяет права сразу, минуту не ждут", async () => {
  await press(t.menuShort.my_day, ".rail .nav button");
  Object.assign(server, { menu: ["my_day", "clients"], actions: [] });
  await press(t.menuShort.orders, ".rail .nav button");
  await wait(10);
  expect(text(".rail")).not.toContain(t.menuShort.orders);
  expect(window.location.hash).toMatch(/^#\/my_day/);
  expect(text(".top-band")).toContain(t.shell.rights);
});

test("убрали только действие: место читается заново, раздел тот же", async () => {
  const place = document.querySelector("main");
  await minute({ actions: [] });
  expect(window.location.hash).toBe("#/orders");
  expect(document.querySelector("main")).not.toBe(place);
  expect(text(".top-band")).toContain(t.shell.rightsButtons.replaceAll("\u00a0", " "));
});

test("набранное в окне пропало вместе с окном: полоса говорит об этом", async () => {
  await press(t.find.title);
  const box = document.createElement("dialog");
  const field = document.body.appendChild(box).appendChild(document.createElement("input"));
  box.open = true;
  const { noteField } = await import("./typed");
  noteField(box, field);
  field.value = "заметка";
  await minute({ menu: ["my_day", "orders"] });
  expect(text(".top-band")).toContain(t.shell.rightsTyped);
});

test("чужой экран «Смотреть как»: полоса о правах не для смотрящего", async () => {
  await minute({ viewed: true, menu: ["my_day", "orders"] });
  expect(text("body")).not.toContain(t.shell.rights);
});

const me = (menu: string[], actions: string[] = [], role = "manager") =>
  ({ menu, actions, role }) as Pick<Me, "menu" | "actions" | "role">;
test.each([
  ["те же", me(["a"], ["x"]), me(["a"], ["x"]), null],
  ["открыли", me(["a"]), me(["a", "b"]), { closed: [], opened: ["b"], less: false }],
  ["закрыли", me(["a", "b"]), me(["b"]), { closed: ["a"], opened: [], less: true }],
  ["дали действие", me(["a"]), me(["a"], ["x"]), { closed: [], opened: [], less: false }],
  ["сняли действие", me(["a"], ["x"]), me(["a"]), { closed: [], opened: [], less: true }],
  ["сменили роль", me(["a"]), me(["a"], [], "x"), { closed: [], opened: [], less: false }],
])("что изменилось в правах: %s", (_, was, now, news) => {
  expect(rightsNews(was, now)).toEqual(news);
});
