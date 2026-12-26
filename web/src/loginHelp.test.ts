// @vitest-environment jsdom
// Человек не может войти (T62, круг 138, D-362). 5-й неверный код отвечал «Время ввода кода вышло»,
// 5 неверных ответов под замком молча уводили на экран входа, а кто поможет, не говорил ни один.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import App from "./App";
import { errorText, t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const calls = vi.hoisted(() => ({
  me: "anonymous" as string,
  factor: "code" as string,
  code: "" as string,
  unlock: "" as string,
  login: "" as string,
}));

vi.mock("./api", async (load) => {
  const real = await load<typeof import("./api")>();
  const no = (code: string) => Promise.reject(new real.ApiError(401, code));
  return {
    ...real,
    fetchMe: () => Promise.resolve(calls.me),
    fetchSetup: () => Promise.resolve({ needed: false, code: false }),
    fetchLock: () =>
      Promise.resolve({ name: "Проба", email: "a@example.kz", factor: calls.factor }),
    login: () => (calls.login ? no(calls.login) : Promise.resolve({ second_factor: true })),
    loginCode: () => no(calls.code),
    unlock: () => no(calls.unlock),
    logout: () => Promise.resolve(),
  };
});

let root: Root;
const page = () => document.body.textContent!;
const send = () =>
  act(async () => {
    document
      .querySelector("form")!
      .dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
  });

const alarm = () => document.querySelector("[role=alert]")!.textContent;
// Печать в поле пароля: React слышит только событие input с новым значением.
const secret = (text: string) =>
  act(async () => {
    const field = document.querySelector<HTMLInputElement>("[autocomplete=current-password]")!;
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(field, text);
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });

async function open(me: string) {
  calls.me = me;
  document.body.innerHTML = "<div id='root'></div>";
  root = createRoot(document.getElementById("root")!);
  await act(async () => root.render(createElement(App)));
}

beforeEach(() => {
  Object.assign(calls, { me: "anonymous", factor: "code", code: "", unlock: "", login: "" });
});
afterEach(async () => {
  await act(async () => root.unmount());
});

test("экран входа и шаг кода называют того, кто поможет", async () => {
  await open("anonymous");
  expect(page()).toContain(t.login.help);
  await send();
  expect(page()).toContain(t.login.codeTitle);
  expect(page()).toContain(t.login.codeHelp);
  expect(page()).not.toContain(t.login.help);
});

test.each(["too_many_attempts", "email_locked", "code_expired"])(
  "код больше ничего не даёт (%s): экран вернулся к паролю и говорит почему",
  async (code) => {
    calls.code = code;
    await open("anonymous");
    await send();
    await send();
    expect(page()).toContain(t.login.title);
    expect(page()).not.toContain(t.login.codeTitle);
    expect(alarm()).toBe(errorText(code));
  },
);

test("код просто неверный: человек остаётся на шаге кода", async () => {
  calls.code = "bad_code";
  await open("anonymous");
  await send();
  await send();
  expect(page()).toContain(t.login.codeTitle);
  expect(page()).toContain(errorText("bad_code"));
});

test.each([
  ["code", "codeHelp"],
  ["password", "help"],
] as const)("под замком помощь по способу входа: %s", async (factor, help) => {
  calls.factor = factor;
  await open("locked");
  expect(page()).toContain(t.lock.title);
  expect(page()).toContain(t.login[help]);
});

test("5 неверных ответов под замком: экран входа говорит, что случилось", async () => {
  calls.unlock = "unlock_ended";
  await open("locked");
  await send();
  expect(page()).toContain(t.login.title);
  expect(alarm()).toBe(errorText("unlock_ended"));
});

test("срок входа вышел: экран входа без чужой ошибки", async () => {
  calls.unlock = "unauthorized";
  await open("locked");
  await send();
  expect(page()).toContain(t.login.title);
  expect(document.querySelector("[role=alert]")).toBeNull();
});

test.each([
  ["Ghbdtn-2027", ""],
  ["Привет-2027", ` ${t.login.layout}`],
  ["ҚӘҢ-2027", ` ${t.login.layout}`],
])("пароль русскими буквами: экран подсказывает раскладку (%s)", async (typed, hint) => {
  calls.login = "invalid_credentials";
  await open("anonymous");
  await secret(typed);
  await send();
  expect(alarm()).toBe(errorText("invalid_credentials") + hint);
  await act(async () => root.unmount());
  // Под замком — та же подсказка.
  Object.assign(calls, { factor: "password", unlock: "wrong_password" });
  await open("locked");
  await secret(typed);
  await send();
  expect(alarm()).toBe(t.lock.wrong + hint);
});

test("другой отказ раскладку не винит", async () => {
  calls.login = "too_many_attempts";
  await open("anonymous");
  await secret("Привет-2027");
  await send();
  expect(alarm()).toBe(errorText("too_many_attempts"));
});
