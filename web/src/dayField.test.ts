// Дата, которую вводит человек (T62, круг 111).
import { act, createElement, useState } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { DAY_FIRST, DAY_LAST, wholeDay } from "./format";
import { DayField } from "./ui";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const sources = import.meta.glob<string>("./**/*.tsx", {
  query: "?raw",
  import: "default",
  eager: true,
});

let box: HTMLElement;
let root: Root;
const asked = vi.fn<(day: string) => void>();

beforeEach(() => {
  asked.mockClear();
  box = document.body.appendChild(document.createElement("div"));
  root = createRoot(box);
});
afterEach(() => {
  act(() => root.unmount());
  box.remove();
});

// Список перечитывается на каждое asked: столько запросов уходит на сервер.
function Period({ first }: { first: string }) {
  const [day, setDay] = useState(first);
  const onChange = (next: string) => {
    asked(next);
    setDay(next);
  };
  return createElement(DayField, { label: "С", value: day, onChange });
}

const field = () => box.querySelector("input")!;
function put(value: string, badInput = false) {
  Object.defineProperty(field(), "validity", { configurable: true, value: { badInput } });
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(field(), value);
  act(() => void field().dispatchEvent(new Event("input", { bubbles: true })));
}
const leave = () => act(() => void field().dispatchEvent(new Event("focusout", { bubbles: true })));

test("целая дата — 10 знаков и наш век", () => {
  expect([DAY_FIRST, DAY_LAST]).toEqual(["2000-01-01", "2099-12-31"]);
  expect(["2000-01-01", "2026-12-25", "2099-12-31"].filter(wholeDay)).toHaveLength(3);
  const bad = ["", "0002-01-12", "0202-01-12", "1999-12-31", "2100-01-01", "20261-01-05"];
  expect(bad.filter(wholeDay)).toEqual([]);
});

test("год набирают по цифре — список спрашивают 1 раз", () => {
  act(() => root.render(createElement(Period, { first: "2026-12-01" })));
  for (const day of ["0002-01-12", "0020-01-12", "0202-01-12", "2026-01-12"]) {
    put(day);
    expect(field().value).toBe(day);
  }
  expect(asked.mock.calls).toEqual([["2026-01-12"]]);
});

test("недописанная дата остаётся в поле и список не трогает", () => {
  act(() => root.render(createElement(Period, { first: "2026-12-01" })));
  // «0» в месяце: даты ещё нет, поле отдаёт пустоту. Прежнее значение сбивало набор.
  put("", true);
  expect(field().value).toBe("");
  expect(asked).not.toHaveBeenCalled();
  leave();
  expect(field().value).toBe("2026-12-01");
  put("0202-01-12");
  leave();
  act(() => root.render(createElement(Period, { first: "2026-12-01" }))); // список обновился
  expect(field().value).toBe("2026-12-01");
  expect(asked).not.toHaveBeenCalled();
});

test("стёртая дата снимает границу периода", () => {
  act(() => root.render(createElement(Period, { first: "2026-12-01" })));
  put("");
  expect(asked.mock.calls).toEqual([[""]]);
  leave();
  expect(field().value).toBe("");
});

test("у каждой даты на экране есть обе границы", () => {
  const found: string[] = [];
  const bare: string[] = [];
  for (const [file, text] of Object.entries(sources)) {
    for (const [tag] of text.matchAll(/<(?:input|TextField)\b(?:[^>]|=>)*?\/>/g)) {
      if (!/type="(?:date|month|datetime-local)"/.test(tag)) continue;
      found.push(file);
      if (!/\bmin=\{/.test(tag) || !/\bmax=\{/.test(tag)) bare.push(`${file}: ${tag}`);
    }
  }
  expect(found).toHaveLength(13);
  expect(bare).toEqual([]);
});
