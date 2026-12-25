// Вес и цена товара сайта (T62, круг 110): число собиралось на каждой букве. «0,» — это 0, запятая
// пропадала, и вес «0,5» кг записывался как 5. Тест целой строки этого не видел: печатаем по букве.
import { act, createElement, useState } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test } from "vitest";
import { NumberLine } from "./sections/Site";
import siteTsx from "./sections/Site.tsx?raw";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: ReturnType<typeof createRoot> | undefined;
let saved: number | string | null = null;

function Field({ money }: { money: boolean }) {
  const [value, setValue] = useState<number | string | null>(null);
  const onChange = (next: number | string | null) => {
    saved = next;
    setValue(next);
  };
  return createElement(NumberLine, { label: "Число", value, onChange, money });
}

function type(text: string, money = false): HTMLInputElement {
  const box = document.createElement("div");
  document.body.append(box);
  root = createRoot(box);
  act(() => root!.render(createElement(Field, { money })));
  const input = box.querySelector("input")!;
  const put = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
  act(() => input.focus());
  for (const letter of text) {
    act(() => {
      put.call(input, input.value + letter);
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
  }
  return input;
}

afterEach(() => {
  act(() => root?.unmount());
  document.body.innerHTML = "";
});

test.each([
  ["0,5", 0.5, "0,5"],
  ["0.25", 0.25, "0,25"],
  ["12,5", 12.5, "12,5"],
  ["1 250", 1250, "1\u00a0250"],
  ["1,125", 1.125, "1,125"],
  ["мешок", "мешок", "мешок"],
])("вес «%s» по букве", (text, wanted, shown) => {
  const input = type(text);
  expect(input.value).toBe(text);
  expect(saved).toBe(wanted);
  act(() => input.blur());
  expect(input.value).toBe(shown);
});

test.each([
  ["12500,50", 12500.5, "12\u00a0500,5"],
  ["500.000", 500000, "500\u00a0000"],
  ["12 500 тг", 12500, "12\u00a0500"],
])("цена «%s» по букве", (text, wanted, shown) => {
  const input = type(text, true);
  expect(input.value).toBe(text);
  expect(saved).toBe(wanted);
  act(() => input.blur());
  expect(input.value).toBe(shown);
});

test("цена товара читается как сумма, вес — как дробь", () => {
  const fields = [...siteTsx.matchAll(/<NumberLine\s+label=\{s\.fields\.(\w+)\}([^>]*?)onChange/g)];
  expect(fields.map(([, name, rest]) => [name, /\smoney\s/.test(rest)])).toEqual([
    ["kg", false],
    ["price", true],
  ]);
});
