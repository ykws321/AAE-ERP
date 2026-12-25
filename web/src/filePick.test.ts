// Тот же файл после правки в Excel (T62, круг 112): браузер не считает его новым и о выборе молчит.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { expect, test, vi } from "vitest";
import { FilePick } from "./ui";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

test("выбор открыли заново — прежний файл снят, и тот же файл снова доходит", () => {
  const place = document.body.appendChild(document.createElement("div"));
  const root = createRoot(place);
  const onPick = vi.fn<(file: File | null) => void>();
  act(() => root.render(createElement(FilePick, { accept: ".csv", required: true, onPick })));
  const field = place.querySelector("input")!;
  expect([field.accept, field.required]).toEqual([".csv", true]);
  const cleared = vi.spyOn(field, "value", "set");
  const file = new File(["x"], "компании.csv");
  const choose = () => {
    act(() => field.click());
    Object.defineProperty(field, "files", { value: [file], configurable: true });
    act(() => void field.dispatchEvent(new Event("change", { bubbles: true })));
  };
  choose();
  choose();
  expect(cleared.mock.calls).toEqual([[""], [""]]);
  expect(onPick.mock.calls).toEqual([[null], [file], [null], [file]]);
  act(() => root.unmount());
  place.remove();
});

// Поле, которое отправляет файл сразу, очищает себя само. Иначе второй выбор того же файла пропал.
const screens = import.meta.glob<string>("./sections/*.tsx", {
  ...{ query: "?raw", import: "default", eager: true },
});

test("каждое поле файла очищается после выбора", () => {
  const found: string[] = [];
  const kept: string[] = [];
  for (const [path, code] of Object.entries(screens)) {
    const fields = code.split('type="file"').length - 1;
    if (fields === 0) continue;
    found.push(...Array<string>(fields).fill(path));
    const resets = code.match(/(?:event\.target|\w+\.current)\.value = "";/g) ?? [];
    if (resets.length < fields) kept.push(path);
  }
  expect(found).toHaveLength(8);
  expect(kept).toEqual([]);
});
