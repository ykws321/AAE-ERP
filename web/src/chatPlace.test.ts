// @vitest-environment jsdom
// «Номера» стоят в адресе страницы, как все представления (T62, круг 58, D-201). Раньше обновление
// страницы и «Назад» с этого экрана вели в «Диалоги».
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import App from "./App";
import type { Me } from "./api";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  fetchMe: () =>
    Promise.resolve({ id: 1, email: "", role: "", menu: ["chat"], actions: [] } as unknown as Me),
  getJson: () => new Promise(() => undefined),
}));

let root: Root;
const settle = () => act(() => new Promise((done) => setTimeout(done, 30)));
const button = (name: string) =>
  [...document.querySelectorAll<HTMLButtonElement>(".inbox-head button")].find((item) =>
    item.textContent?.startsWith(name),
  )!;
const chosen = () => document.querySelector(".inbox-head [aria-pressed=true]")?.textContent;
const press = async (name: string) => {
  await act(async () => button(name).click());
  await settle();
};
const open = async (hash: string) => {
  window.history.replaceState(null, "", `/${hash}`);
  root = createRoot(document.body.appendChild(document.createElement("div")));
  await act(async () => root.render(createElement(App)));
  await settle();
};

beforeEach(() => {
  Element.prototype.scrollIntoView = () => undefined;
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});

test("обновили страницу на «Номерах» — открываются «Номера»", async () => {
  await open("#/chat/numbers");
  expect(chosen()).toBe(t.chat.numbers);
});

test("«Номера» попадают в адрес, «Назад» возвращает «Диалоги»", async () => {
  await open("");
  expect(chosen()).toBe(t.chat.dialogs);
  await press(t.chat.numbers);
  expect(window.location.hash).toBe("#/chat/numbers");
  expect(chosen()).toBe(t.chat.numbers);
  await act(async () => window.history.back());
  await settle();
  expect(chosen()).toBe(t.chat.dialogs);
  expect(document.querySelector(".views-bar")).toBeNull(); // второго переключателя каркас не рисует
});
