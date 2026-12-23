// @vitest-environment jsdom
// «Назад», и сразу «Вперёд» (T62, круг 51): каркас ещё помнил прошлое представление, решал, что
// оно на экране, и шаг терялся: адрес одно, экран другое. Проба в браузере падала 1 раз из 20.
import { createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import App from "./App";
import type { Me } from "./api";
import { t } from "./strings";

vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  fetchMe: () =>
    Promise.resolve({
      email: "a@example.kz",
      role: "",
      menu: ["my_day", "clients"],
      actions: ["deals.work"],
    } as unknown as Me),
  getJson: () => new Promise(() => undefined),
}));

let root: Root;
const current = () =>
  document.querySelector('.view-list button[aria-pressed="true"]')?.textContent ?? "";
const button = (name: string) =>
  [...document.querySelectorAll<HTMLButtonElement>(".view-list button")].find(
    (item) => item.textContent === name,
  )!;
// Шаг истории: браузер меняет адрес и сразу шлёт popstate.
const step = (at: number, hash: string) => {
  window.history.replaceState({ at }, "", hash);
  window.dispatchEvent(new PopStateEvent("popstate", { state: { at } }));
};

beforeEach(() => {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
  Element.prototype.scrollIntoView = () => undefined;
  window.history.replaceState(null, "", "#/clients/list");
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(() => {
  root.unmount();
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

// Раздел меняет экран первым, колонка представлений — вторым: шаг может прийти между ними.
test.each(["раздел", "колонка"])("«Вперёд» сразу после «Назад» не теряется: %s", async (moment) => {
  const { list, board } = t.clients.views;
  root.render(createElement(App));
  await vi.waitFor(() => expect(current()).toBe(list));
  button(board).click();
  await vi.waitFor(() => expect(window.location.hash).toBe("#/clients/board"));
  const at = (window.history.state as { at: number }).at;

  // Наблюдатель срабатывает сразу после смены экрана: раньше отложенных дел React.
  let forth = false;
  const watcher = new MutationObserver(() => {
    if (forth || (moment === "колонка" && current() !== list)) return;
    forth = true;
    step(at, "#/clients/board");
  });
  watcher.observe(document.body, { subtree: true, childList: true, attributes: true });
  step(at - 1, "#/clients/list");
  await vi.waitFor(() => expect(forth).toBe(true));
  watcher.disconnect();
  await vi.waitFor(() => expect(current()).toBe(board));
  expect(window.location.hash).toBe("#/clients/board");
});

// Прошлый раздел уходит с экрана позже, чем новый поставил свои представления: чужое он не убирает.
test("у нового раздела сразу его представления", async () => {
  root.render(createElement(App));
  await vi.waitFor(() => expect(current()).toBe(t.clients.views.list));
  const rail = [...document.querySelectorAll<HTMLButtonElement>(".rail .nav button")];
  rail[0].click();
  await vi.waitFor(() => expect(window.location.hash).toMatch(/^#\/my_day\//));
  await new Promise((done) => setTimeout(done, 50));
  expect(current()).toBe(t.day.views.all);
  rail[1].click();
  await vi.waitFor(() => expect(window.location.hash).toMatch(/^#\/clients\//));
  await new Promise((done) => setTimeout(done, 50));
  expect(current()).toBe(t.clients.views.list);
});
