// Поле суммы (T62). Круг 22: в плане месяца стояло «5000000» — разряды не посчитать глазами.
// Круг 111: Tab в поле и набор «7000000» давали 50 000 007 000 000.
import { act, createElement, useState } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { formatMoney } from "./format";
import { t } from "./strings";
import { MoneyInput } from "./ui";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let place: HTMLElement;
let root: Root;
const sent = vi.fn<(value: string) => void>();

beforeEach(() => {
  sent.mockClear();
  place = document.body.appendChild(document.createElement("div"));
  root = createRoot(place);
});
afterEach(() => {
  act(() => root.unmount());
  place.remove();
});

function Sum({ first }: { first: string }) {
  const [value, setValue] = useState(first);
  const onChange = (next: string) => {
    sent(next);
    setValue(next);
  };
  return createElement(MoneyInput, { value, onChange });
}

const input = () => place.querySelector("input")!;
function type(text: string) {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input(), text);
  act(() => void input().dispatchEvent(new Event("input", { bubbles: true })));
}
const five = formatMoney("5000000"); // «5 000 000» с неразрывными пробелами

test("вход в поле не меняет текст: выделение остаётся, и новое число встаёт вместо старого", () => {
  act(() => root.render(createElement(Sum, { first: "5000000" })));
  expect(input().value).toBe(five);
  act(() => {
    input().focus();
    input().select();
  });
  expect([input().value, input().selectionStart, input().selectionEnd]).toEqual([five, 0, 9]);
  act(() => input().setSelectionRange(2, 5));
  act(() => void input().dispatchEvent(new MouseEvent("dblclick", { bubbles: true })));
  expect([input().selectionStart, input().selectionEnd]).toEqual([0, 9]);
});

test("печатает человек — стоит набранное, ушёл — разряды расставлены", () => {
  act(() => root.render(createElement(Sum, { first: "5000000" })));
  act(() => input().focus());
  const typed = five.replace("000", "7000"); // «5 7000 000»: цифру вставили посередине
  type(typed);
  expect(input().value).toBe(typed);
  expect(sent.mock.calls).toEqual([["57000000"]]); // наверх идёт число без пробелов
  act(() => input().blur());
  expect(input().value).toBe(formatMoney("57000000"));
  type("");
  expect(input().value).toBe("");
});

test("экран держит своё число — видно его, а не набранное", () => {
  const show = (value: string) =>
    act(() => root.render(createElement(MoneyInput, { value, onChange: sent })));
  show("5000000");
  act(() => input().focus());
  type("7000"); // экран не принял
  expect([sent.mock.lastCall, input().value]).toEqual([["7000"], five]);
  show("6000"); // экран сохранил и поставил другое
  expect(input().value).toBe(formatMoney("6000"));
});

test("сигнал о падении суммы показывает деньги, а не 240000.00", () => {
  const text = t.rhythmSignals.drop({ usual: "240000.00", now: "173133.33" });
  expect(text).toContain(`${formatMoney("240000")}\u00a0₸`);
  expect(text).toContain(`${formatMoney("173133")}\u00a0₸`);
  expect(text).not.toMatch(/[.,]\d/);
});
