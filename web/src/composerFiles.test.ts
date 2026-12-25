// @vitest-environment jsdom
// Файл в ответ из буфера и мышью, Enter на телефоне (T62, круг 58).
import { act, createElement, useState } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { guardDrop } from "./drop";
import Composer from "./sections/Composer";
import { errorText, t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const sent = vi.hoisted(() => ({ calls: [] as string[] }));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  postJson: (path: string) => {
    sent.calls.push(path);
    return Promise.resolve({});
  },
}));

let root: Root;
let box: HTMLElement;
let errors: string[];
let unguard: () => void;
let dialog = 900;

// Обёртка держит набранный текст, как Chat.
function Frame(props: { extra: object }) {
  const [text, setText] = useState("");
  return createElement(
    "section",
    { className: "chat-feed" },
    createElement("p", { className: "bubble" }, "лента"),
    createElement(Composer, {
      dialogId: dialog,
      text,
      setText,
      blocked: false,
      busy: false,
      act: (run: () => Promise<unknown>) => void run(),
      onError: (value: string) => errors.push(value),
      reply: null,
      onCancelReply: () => undefined,
      editing: null,
      onCancelEdit: () => undefined,
      canPrice: false,
      canPriceList: false,
      ...props.extra,
    }),
  );
}
const show = (extra: object = {}) => act(async () => root.render(createElement(Frame, { extra })));
const touch = (on: boolean) =>
  vi.stubGlobal("matchMedia", (rule: string) => ({
    matches: on && rule.includes("coarse"),
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  }));

beforeEach(() => {
  dialog += 1; // черновик файлов хранится по диалогу
  errors = [];
  sent.calls = [];
  touch(false);
  box = document.body.appendChild(document.createElement("div"));
  root = createRoot(box);
  unguard = guardDrop();
});
afterEach(async () => {
  unguard();
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

const png = () => new File(["x"], "image.png", { type: "image/png" });
const names = () => [...box.querySelectorAll(".composer-files span")].map((el) => el.textContent);
const field = () => box.querySelector("textarea")!;

async function fire(target: EventTarget, type: string, data: object) {
  const event = new Event(type, { bubbles: true, cancelable: true });
  Object.assign(event, data);
  await act(async () => void target.dispatchEvent(event));
  return event;
}
const drag = (target: EventTarget, type: string, files: File[] | null, more: object = {}) => {
  const dataTransfer = {
    types: files ? ["Files"] : ["text/plain"],
    files: files ?? [],
    dropEffect: "?",
  };
  return fire(target, type, { dataTransfer, ...more }).then((event) => ({
    stopped: event.defaultPrevented,
    effect: dataTransfer.dropEffect,
  }));
};
const paste = (files: File[], text = "") =>
  fire(field(), "paste", { clipboardData: { files, getData: () => text } });

test("снимок экрана из буфера встаёт к ответу", async () => {
  await show();
  expect((await paste([png()])).defaultPrevented).toBe(true);
  expect(names()).toEqual(["image.png"]);
});

test("ячейки Excel: в буфере текст и картинка — вставляется текст", async () => {
  await show();
  expect((await paste([png()], "Кокос\t3100")).defaultPrevented).toBe(false);
  expect((await paste([], "привет")).defaultPrevented).toBe(false);
  expect(names()).toEqual([]);
});

test("файл бросают в диалог: видно место, файл встаёт к ответу", async () => {
  await show();
  const bubble = box.querySelector(".bubble")!;
  expect(await drag(bubble, "dragover", [])).toEqual({ stopped: true, effect: "copy" });
  expect(box.querySelector(".chat-drop")?.textContent).toBe(t.chat.dropHere);
  await drag(bubble, "dragleave", [], { relatedTarget: field() });
  expect(box.querySelector(".chat-drop")).not.toBeNull(); // мышь ещё внутри диалога
  await drag(bubble, "dragleave", [], { relatedTarget: null });
  expect(box.querySelector(".chat-drop")).toBeNull();
  await drag(bubble, "dragover", []);
  await drag(bubble, "drop", [new File(["x"], "Счёт.PDF")]);
  expect(names()).toEqual(["Счёт.PDF"]);
  expect(box.querySelector(".chat-drop")).toBeNull();
});

test("чужой вид файла: причина видна, годный файл рядом с ним не пропадает", async () => {
  await show();
  await drag(field(), "drop", [new File(["x"], "архив.zip"), png()]);
  expect(names()).toEqual(["image.png"]);
  expect(errors.at(-1)).toBe(errorText("attachment_type"));
  await paste([new File(["y"], "второй.png")]);
  expect(errors.at(-1)).toBe("");
  // Фото iPhone — фото, просто не того вида: CRM говорит, что с ним сделать (круг 112).
  await drag(field(), "drop", [new File(["x"], "IMG_2041.HEIC"), png()]);
  expect(errors.at(-1)).toBe(errorText("photo_heic"));
});

test("файл мимо диалога, в правку и в Instagram: браузер его не открывает", async () => {
  await show();
  expect(await drag(document.body, "dragover", [])).toEqual({ stopped: true, effect: "none" });
  expect((await drag(document.body, "drop", [png()])).stopped).toBe(true);
  for (const extra of [{ textOnly: true }, { blocked: true }, { editing: { id: 1, line: "" } }]) {
    await show(extra);
    expect(await drag(field(), "dragover", [])).toEqual({ stopped: true, effect: "none" });
    await drag(field(), "drop", [png()]);
    expect(names()).toEqual([]);
  }
  await show({ textOnly: true });
  expect((await paste([png()])).defaultPrevented).toBe(false);
});

test("текст мышью и поле выбора файла работают как раньше", async () => {
  await show();
  expect((await drag(field(), "dragover", null)).stopped).toBe(false);
  const input = document.body.appendChild(document.createElement("input"));
  input.type = "file";
  expect((await drag(input, "drop", [png()])).stopped).toBe(false);
});

async function enter(more: object = {}) {
  const event = new KeyboardEvent("keydown", {
    key: "Enter",
    bubbles: true,
    cancelable: true,
    ...more,
  });
  await act(async () => void field().dispatchEvent(event));
  return event.defaultPrevented;
}
async function type(value: string) {
  const set = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!;
  await act(async () => {
    set.call(field(), value);
    field().dispatchEvent(new Event("input", { bubbles: true }));
  });
}

test("Enter: на компьютере отправляет, на телефоне — новая строка", async () => {
  await show();
  await type("Добрый день");
  expect(await enter({ shiftKey: true })).toBe(false);
  expect(sent.calls).toEqual([]);
  expect(await enter()).toBe(true);
  expect(sent.calls).toHaveLength(1);
  touch(true);
  dialog += 1;
  await act(async () => root.unmount());
  root = createRoot(box);
  await show();
  await type("Добрый день");
  expect(await enter()).toBe(false);
  expect(sent.calls).toHaveLength(1);
});
