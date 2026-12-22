// Поле суммы (T62, круг 22): в плане месяца стояло «5000000» — разряды не посчитать глазами.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { expect, test } from "vitest";
import { formatMoney } from "./format";
import { t } from "./strings";
import { MoneyInput } from "./ui";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

test("сумма разделена на разряды, при вводе человек правит чистое число", () => {
  const place = document.createElement("div");
  document.body.append(place);
  const root = createRoot(place);
  const sent: string[] = [];
  act(() =>
    root.render(
      createElement(MoneyInput, { value: "5000000", onChange: (value) => sent.push(value) }),
    ),
  );
  const input = place.querySelector("input");
  if (!input) throw new Error("поля нет");
  expect(input.value).toBe(formatMoney("5000000"));
  act(() => input.focus());
  expect(input.value).toBe("5000000");
  act(() => {
    // Значение меняет сам браузер: React слушает событие input.
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set?.call(input, "7000");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  expect(sent).toEqual(["7000"]);
  act(() => input.blur());
  expect(input.value).toBe(formatMoney("5000000"));
  act(() => root.unmount());
});

test("сигнал о падении суммы показывает деньги, а не 240000.00", () => {
  const text = t.rhythmSignals.drop({ usual: "240000.00", now: "173133.33" });
  expect(text).toContain(`${formatMoney("240000")}\u00a0₸`);
  expect(text).toContain(`${formatMoney("173133")}\u00a0₸`);
  expect(text).not.toMatch(/[.,]\d/);
});
