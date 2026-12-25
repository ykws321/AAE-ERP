// @vitest-environment jsdom
// Набранное не пропадает молча (D-210, T62, круг 52). Форма закрывалась крестиком, Esc, «Назад» и
// кликом мимо окна без вопроса. Недописанный ответ клиенту стирал переход в другой диалог.
import { act, createElement, useState } from "react";
import type { ReactNode } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { setAsker } from "./ask";
import type { Question } from "./ask";
import { watchBack } from "./place";
import { t } from "./strings";
import { draftFiles, draftText, forgetTyped, keepDraft, watchLeaving, windowSaved } from "./typed";
import { Modal } from "./ui";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root;
const closed = vi.fn();
const ask = vi.fn<(question: Question) => boolean>(() => false);

function Field(props: { type?: string; start?: string }) {
  const [value, setValue] = useState(props.start ?? "");
  return createElement(props.type === "area" ? "textarea" : "input", {
    type: props.type === "area" ? undefined : (props.type ?? "text"),
    value,
    onChange: (event: { target: { value: string } }) => setValue(event.target.value),
  });
}

const show = (body: ReactNode) =>
  act(async () =>
    root.render(createElement(Modal, { title: "Проба", onClose: closed } as never, body)),
  );
const field = () => document.querySelector<HTMLInputElement>("input, textarea")!;
const put = (box: HTMLInputElement | HTMLTextAreaElement, value: string) =>
  act(async () => {
    box.focus();
    const kind = box instanceof HTMLTextAreaElement ? HTMLTextAreaElement : HTMLInputElement;
    Object.getOwnPropertyDescriptor(kind.prototype, "value")!.set!.call(box, value);
    box.dispatchEvent(new Event("input", { bubbles: true }));
  });
const cross = () =>
  act(async () => document.querySelector<HTMLElement>(".modal-head button:last-of-type")!.click());
const escape = async () => {
  const event = new Event("cancel", { cancelable: true });
  await act(async () => void document.querySelector("dialog")!.dispatchEvent(event));
  return event.defaultPrevented;
};

beforeEach(() => {
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
    this.dispatchEvent(new Event("close"));
  };
  setAsker(async (question) => ask(question));
  closed.mockClear();
  ask.mockReset().mockReturnValue(false);
  forgetTyped();
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});

test.each(["text", "area", "number", "tel"])(
  "крестик при набранном тексте спрашивает: %s",
  async (type) => {
    await show(createElement(Field, { type }));
    await put(field(), "123");
    await cross();
    expect(ask).toHaveBeenCalledWith(t.leaveTyped);
    expect(closed).not.toHaveBeenCalled();
    // Курсор ушёл из поля и вернулся: правка прежняя.
    await act(async () => (field().blur(), field().focus()));
    await cross();
    expect(ask).toHaveBeenCalledTimes(2);
    ask.mockReturnValue(true);
    await cross();
    expect(closed).toHaveBeenCalledTimes(1);
  },
);

test("пустая форма и текст, возвращённый к прежнему, закрываются без вопроса", async () => {
  await show(createElement(Field, { start: "Алматы" }));
  await put(field(), "Астана");
  await put(field(), "Алматы");
  await cross();
  expect(ask).not.toHaveBeenCalled();
  expect(closed).toHaveBeenCalledTimes(1);
});

test.each(["search", "password"])("поле %s не держит окно", async (type) => {
  await show(createElement(Field, { type }));
  await put(field(), "123");
  await cross();
  expect(ask).not.toHaveBeenCalled();
  expect(closed).toHaveBeenCalledTimes(1);
});

test("клик мимо окна и Esc спрашивают так же, как крестик", async () => {
  await show(createElement(Field));
  await put(field(), "слово");
  await act(async () => document.querySelector("dialog")!.click());
  expect(await escape()).toBe(true);
  expect(ask).toHaveBeenCalledTimes(2);
  expect(closed).not.toHaveBeenCalled();
});

// Chrome со 2-го Esc подряд закрывает окно, не слушая отказа: клавишу берёт само окно.
test("клавиша Esc: спрашивает каждый раз, меню и поиск с текстом закрывает раньше окна", async () => {
  const press = () => {
    const event = new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true });
    return act(async () => void document.activeElement!.dispatchEvent(event)).then(
      () => undefined,
      () => undefined,
    );
  };
  await show(createElement(Field));
  await put(field(), "слово");
  for (const times of [1, 2, 3]) {
    await press();
    expect(ask).toHaveBeenCalledTimes(times);
  }
  expect(closed).not.toHaveBeenCalled();

  const menu = (event: Event) => event.preventDefault();
  document.addEventListener("keydown", menu);
  await press();
  document.removeEventListener("keydown", menu);
  expect(ask).toHaveBeenCalledTimes(3);

  await show(createElement(Field, { type: "search", key: "search" }));
  await put(field(), "слово");
  await press();
  expect(closed).not.toHaveBeenCalled();
  await put(field(), "");
  await press();
  expect(closed).toHaveBeenCalledTimes(1);
});

test("шаг формы сменился: поле ушло с экрана и окно не держит", async () => {
  await show(createElement(Field, { key: 1 }));
  await put(field(), "слово");
  await show(createElement(Field, { key: 2 }));
  await cross();
  expect(ask).not.toHaveBeenCalled();
});

test("окно записало форму и осталось: вопрос вернётся только с новой правкой", async () => {
  await show(createElement(Field));
  await put(field(), "слово");
  windowSaved();
  await act(async () => new Promise((done) => setTimeout(done, 5)));
  await cross();
  expect(ask).not.toHaveBeenCalled();

  await act(async () => root.render(null));
  await show(createElement(Field));
  await put(field(), "слово");
  windowSaved();
  await act(async () => new Promise((done) => setTimeout(done, 5)));
  await put(field(), "слово и ещё");
  await cross();
  expect(ask).toHaveBeenCalledTimes(1);
});

// Список собирают нажатиями: полей с текстом в окне нет, а потерять можно 10 товаров (D-351).
test("собранный список держит окно и вкладку, записанный — нет", async () => {
  const stop = watchLeaving();
  const leaves = () => window.dispatchEvent(new Event("beforeunload", { cancelable: true }));
  const list = (unsaved: boolean) =>
    act(async () =>
      root.render(createElement(Modal, { title: "Проба", onClose: closed, unsaved } as never)),
    );
  await list(false);
  expect(leaves()).toBe(true);
  await list(true);
  expect(leaves()).toBe(false);
  await cross();
  expect(ask).toHaveBeenCalledWith(t.leaveTyped);
  expect(closed).not.toHaveBeenCalled();
  // Список вернули к прежнему: терять нечего.
  await list(false);
  expect(leaves()).toBe(true);
  await list(true);
  await act(async () => root.render(null));
  expect(leaves()).toBe(true); // окна нет
  await list(true);
  forgetTyped();
  expect(leaves()).toBe(true); // вышел: следующий человек чужого не держит
  await list(false);
  await cross();
  expect(ask).toHaveBeenCalledTimes(1);
  expect(closed).toHaveBeenCalledTimes(1);
  stop();
});

test("«Назад»: человек остался в окне, и следующий «Назад» снова приходит к окну", async () => {
  const go = vi.fn(() => true);
  const stop = watchBack(go);
  const back = () =>
    act(async () => {
      window.history.back();
      await new Promise((done) => setTimeout(done, 40));
    });
  await show(createElement(Field));
  await put(field(), "слово");
  await back();
  await back();
  expect(ask).toHaveBeenCalledTimes(2);
  expect(go).not.toHaveBeenCalled();
  expect(document.querySelector("dialog")!.open).toBe(true);
  stop();
});

test("вкладку закрывают: браузер спрашивает, только если есть что терять", async () => {
  const stop = watchLeaving();
  const leaves = () => window.dispatchEvent(new Event("beforeunload", { cancelable: true }));
  expect(leaves()).toBe(true);
  keepDraft(5, { text: "Здравствуйте" });
  expect(leaves()).toBe(false);
  keepDraft(5, { text: "  " });
  expect(leaves()).toBe(true);
  await show(createElement(Field));
  await put(field(), "слово");
  expect(leaves()).toBe(false);
  forgetTyped();
  expect(leaves()).toBe(true);
  stop();
});

test("недописанный ответ живёт в своём диалоге, выход его стирает", () => {
  const file = new File(["1"], "1.txt");
  keepDraft(5, { text: "Здравствуйте" });
  keepDraft(5, { files: [file] });
  expect([draftText(5), draftFiles(5), draftText(6)]).toEqual(["Здравствуйте", [file], ""]);
  forgetTyped();
  expect([draftText(5), draftFiles(5)]).toEqual(["", []]);
});
