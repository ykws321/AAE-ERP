// @vitest-environment jsdom
// Колесо мыши не меняет число в поле (T62, круг 54). Само число меняет браузер, поэтому здесь
// проверяем, что поле отпустило фокус: без него Chrome прокручивает окно.
import { afterEach, beforeEach, expect, test } from "vitest";
import app from "./App.tsx?raw";
import { watchWheel } from "./wheel";

let stop: () => void;
beforeEach(() => {
  document.body.innerHTML = '<input id="n" type="number"><input id="t"><p id="p">текст</p>';
  stop = watchWheel();
});
afterEach(() => stop());
const field = (id: string) => document.getElementById(id) as HTMLInputElement;
const spin = (id: string) => field(id).dispatchEvent(new WheelEvent("wheel", { bubbles: true }));

test("колесо над полем с числом: поле отпускает фокус", () => {
  field("n").focus();
  spin("n");
  expect(document.activeElement).toBe(document.body);
});

test("поле с текстом и прокрутка рядом с полем фокус не трогают", () => {
  field("t").focus();
  spin("t");
  expect(document.activeElement).toBe(field("t"));
  field("n").focus();
  spin("p");
  expect(document.activeElement).toBe(field("n"));
});

test("правило снимается и стоит в приложении", () => {
  stop();
  field("n").focus();
  spin("n");
  expect(document.activeElement).toBe(field("n"));
  expect(app).toContain("useEffect(watchWheel, []);");
});
