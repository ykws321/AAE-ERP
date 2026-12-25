// @vitest-environment jsdom
// Экран блокировки (T62, круг 103). После 4 часов без действий окно с набранным закрывалось молча:
// человек входил и не понимал, записан ли лид. Данные под замком не держим (D-195), говорим о них.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import App from "./App";
import { SESSION_END } from "./api";
import type { Me } from "./api";
import { t } from "./strings";
import { forgetTyped, noteField } from "./typed";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  fetchMe: () =>
    Promise.resolve({
      id: 1,
      email: "a@example.kz",
      actions: [],
      menu: ["orders"],
    } as unknown as Me),
  fetchLock: () => Promise.resolve({ name: "Проба", email: "a@example.kz", factor: "password" }),
  getJson: () => new Promise(() => undefined),
}));

let root: Root;
const end = (detail: string) =>
  act(async () => window.dispatchEvent(new CustomEvent(SESSION_END, { detail })));
const page = () => document.body.textContent!;

// Окно с полем, как его видит typed.ts: человек вошёл в поле и напечатал.
const type = (text: string) => {
  const box = document.createElement("dialog");
  const field = document.createElement("input");
  box.append(field);
  document.body.append(box);
  noteField(box, field);
  field.value = text;
  return box;
};

beforeEach(async () => {
  document.body.innerHTML = "<div id='root'></div>";
  window.history.replaceState(null, "", "#/orders");
  forgetTyped();
  root = createRoot(document.getElementById("root")!);
  await act(async () => root.render(createElement(App)));
});
afterEach(async () => {
  await act(async () => root.unmount());
  vi.restoreAllMocks();
});

test("набранное в окне пропало под замком: экран блокировки говорит об этом", async () => {
  const box = type("Кафе у парка");
  await end("locked");
  expect(page()).toContain(t.lock.title);
  expect(page()).toContain(t.lock.typed);
  // Окна уже нет, а сервер напомнил о замке ещё раз: строка остаётся.
  box.remove();
  await end("locked");
  expect(page()).toContain(t.lock.typed);
});

test("набирать было нечего: лишней строки нет", async () => {
  type("");
  await end("locked");
  expect(page()).toContain(t.lock.title);
  expect(page()).not.toContain(t.lock.typed);
});

test("вход закончился под замком: на его месте вход", async () => {
  await end("locked");
  await end("anonymous");
  expect(page()).not.toContain(t.lock.title);
  expect(document.querySelector("input[type=email]")).not.toBeNull();
});
