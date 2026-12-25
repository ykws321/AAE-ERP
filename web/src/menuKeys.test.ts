// @vitest-environment jsdom
// Меню без мыши (T62, круг 107): открытое меню не остаётся за спиной и не забирает Esc у окна.
import { act, createElement, createRef, useState } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test } from "vitest";
import { useMenuKeys } from "./menuKeys";
import { t } from "./strings";
import { ActionMenu, Modal } from "./ui";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root;
const focus = HTMLElement.prototype.focus;
beforeEach(() => {
  // jsdom ставит фокус и на скрытое, браузер — нет: меню открывалось, а клавиатура в него не шла.
  HTMLElement.prototype.focus = function (options) {
    if (!this.closest('[style*="visibility: hidden"]')) focus.call(this, options);
  };
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
    this.dispatchEvent(new Event("close"));
  };
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  HTMLElement.prototype.focus = focus;
});

const items = [
  { label: "Первый", onPick: () => undefined },
  { label: "Второй", onPick: () => undefined },
  { label: "Выключен", onPick: () => undefined, disabled: true },
];
const menu = () => document.querySelector<HTMLElement>(".flyout");
const opener = () => document.querySelector<HTMLElement>("[aria-haspopup]")!;
const at = () => document.activeElement as HTMLElement;
const press = async (key: string, shiftKey = false) => {
  const event = new KeyboardEvent("keydown", { key, shiftKey, bubbles: true, cancelable: true });
  await act(async () => void at().dispatchEvent(event));
  return event.defaultPrevented;
};
const open = () => act(async () => opener().click());

test("Tab с последнего пункта закрывает меню и идёт дальше от его кнопки", async () => {
  await act(async () => root.render(createElement(ActionMenu, { items })));
  await open();
  expect(at().textContent).toBe("Первый");
  expect(await press("Tab")).toBe(false); // внутри меню Tab ходит сам
  expect(menu()).not.toBeNull();
  menu()!.querySelectorAll("button")[1].focus(); // за ним только выключенный пункт
  expect(await press("Tab")).toBe(false); // браузер сам ведёт к месту после кнопки
  expect([menu(), at()]).toEqual([null, opener()]);
});

test("Shift+Tab с первого пункта и Esc возвращают на кнопку меню", async () => {
  await act(async () => root.render(createElement(ActionMenu, { items })));
  for (const [key, shift] of [
    ["Tab", true],
    ["Escape", false],
  ] as const) {
    await open();
    expect(await press(key, shift)).toBe(true);
    expect([menu(), at()]).toEqual([null, opener()]);
  }
  await open();
  menu()!.querySelectorAll("button")[1].focus();
  expect(await press("Tab", true)).toBe(false);
  expect(menu()).not.toBeNull();
});

test("Esc закрывает меню, а не окно под ним; следующий Esc закрывает окно", async () => {
  let closed = 0;
  await act(async () =>
    root.render(
      createElement(
        Modal,
        { title: "Окно", onClose: () => (closed += 1) } as unknown as Parameters<typeof Modal>[0],
        createElement(ActionMenu, { items }),
      ),
    ),
  );
  await open();
  await press("Escape");
  expect([menu(), closed]).toEqual([null, 0]);
  await press("Escape");
  expect(closed).toBe(1);
});

const box = createRef<HTMLDivElement>();
const button = createRef<HTMLButtonElement>();
function Smiles() {
  const [on, setOn] = useState(false);
  useMenuKeys(
    box,
    () => button.current,
    () => setOn(false),
    on,
  );
  return createElement(
    "div",
    null,
    on &&
      createElement("div", { ref: box, className: "flyout" }, createElement("button", null, "🙂")),
    createElement(
      "button",
      { ref: button, "aria-haspopup": true, onClick: () => setOn(true) },
      t.chat.emoji,
    ),
    createElement("textarea"),
  );
}

test("смайлы открыты, человек печатает: Esc закрывает их, курсор остаётся в поле", async () => {
  await act(async () => root.render(createElement(Smiles)));
  expect(at()).toBe(document.body); // закрытое меню фокус не берёт
  expect(await press("Escape")).toBe(false); // и чужой Esc не забирает
  await open();
  expect(at().textContent).toBe("🙂");
  document.querySelector("textarea")!.focus();
  await press("Escape");
  expect([menu(), at().tagName]).toEqual([null, "TEXTAREA"]);
});
