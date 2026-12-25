// @vitest-environment jsdom
// Вопрос перед шагом без пути назад — окно CRM, а не браузера (D-250, T62, круг 71). Окно браузера
// писало «ОК» и «Отмена», а после галочки «не показывать» кнопки CRM молча переставали работать.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { askFirst } from "./ask";
import type { Question } from "./ask";
import { t } from "./strings";
import { AskHost } from "./ui";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root;
let clock = 0;
const said = vi.fn();
const drop: Question = { title: "Удалить ключ?", text: "Служба остановится.", yes: "Удалить" };

beforeEach(async () => {
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
    this.dispatchEvent(new Event("close"));
  };
  said.mockClear();
  clock = 1000;
  vi.spyOn(performance, "now").mockImplementation(() => clock);
  root = createRoot(document.body.appendChild(document.createElement("div")));
  await act(async () => root.render(createElement(AskHost)));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.restoreAllMocks();
});

const ask = (question: Question) => act(async () => void askFirst(question).then(said));
const shown = () => [...document.querySelectorAll("dialog")];
const button = (name: string) =>
  [...document.querySelectorAll<HTMLElement>("dialog .actions button")].find(
    (item) => item.textContent === name,
  )!;
// Нажатие через ms после появления окна.
const press = (item: HTMLElement, ms = 1000) =>
  act(async () => {
    const event = new MouseEvent("click", { bubbles: true, cancelable: true });
    Object.defineProperty(event, "timeStamp", { value: clock + ms });
    item.dispatchEvent(event);
  });

test("окно называет вопрос, последствие и шаг", async () => {
  expect(shown()).toHaveLength(0);
  await ask(drop);
  expect(shown()).toHaveLength(1);
  expect(shown()[0].querySelector("h2")!.textContent).toBe(drop.title);
  expect(shown()[0].querySelector(".modal-body > p")!.textContent).toBe(drop.text);
  const names = [...shown()[0].querySelectorAll(".actions button")].map((b) => b.textContent);
  expect(names).toEqual([t.back, "Удалить"]);
  expect(said).not.toHaveBeenCalled();
});

test("ответ: шаг — «да», «Назад» и крестик — «нет», окно уходит", async () => {
  for (const [pick, answer] of [
    [() => button("Удалить"), true],
    [() => button(t.back), false],
    [() => document.querySelector<HTMLElement>(".modal-head button:last-of-type")!, false],
  ] as const) {
    said.mockClear();
    await ask(drop);
    await press(pick());
    expect(said.mock.calls).toEqual([[answer]]);
    expect(shown()).toHaveLength(0);
  }
});

test("второе нажатие двойного щелчка не отвечает «да»", async () => {
  await ask(drop);
  await press(button("Удалить"), 150);
  expect([said.mock.calls.length, shown().length]).toEqual([0, 1]);
  await press(button("Удалить"), 700);
  expect(said.mock.calls).toEqual([[true]]);
});

test("нажатие мимо окна вопрос не закрывает", async () => {
  await ask(drop);
  await press(shown()[0]);
  expect([said.mock.calls.length, shown().length]).toEqual([0, 1]);
});

test("опасный шаг красный, и Enter его не запускает: фокус на «Назад»", async () => {
  await ask(drop);
  expect(document.activeElement).toBe(button("Удалить"));
  expect(button("Удалить").classList.contains("danger")).toBe(false);
  await press(button(t.back));
  await ask({ ...drop, danger: true });
  expect(document.activeElement).toBe(button(t.back));
  expect(button("Удалить").classList.contains("danger")).toBe(true);
});

test("экран закрылся — вопрос отвечает «нет», а не ждёт вечно", async () => {
  await ask(drop);
  await act(async () => root.render(null));
  expect(said.mock.calls).toEqual([[false]]);
  await expect(askFirst(drop)).rejects.toThrow("AskHost");
});

const sources = import.meta.glob<string>(["./**/*.ts", "./**/*.tsx", "!./**/*.test.ts"], {
  ...{ query: "?raw", import: "default", eager: true },
});

test("второй вопрос поверх первого: первый отвечает «нет»", async () => {
  await ask(drop);
  await ask({ ...drop, title: "Отключить номер?" });
  expect(said.mock.calls).toEqual([[false]]);
  expect(shown()[0].querySelector("h2")!.textContent).toBe("Отключить номер?");
  await press(button("Удалить"));
  expect(said.mock.calls).toEqual([[false], [true]]);
});

test("каркас ставит место для вопросов", () => {
  expect(sources["./App.tsx"].match(/<AskHost \/>/g)).toHaveLength(1);
});

test("окон браузера в коде нет", () => {
  const files = Object.entries(sources);
  expect(files.length).toBeGreaterThan(100);
  const system = /(?:window|globalThis)\.(?:confirm|alert|prompt)\(/;
  expect(system.test('if (!window.confirm("Точно?")) return;')).toBe(true);
  expect(files.filter(([, code]) => system.test(code)).map(([name]) => name)).toEqual([]);
});

// Каждый вопрос из strings.ts: заголовок спрашивает, текст — нет, кнопка называет шаг.
function questions(from: unknown, path = "t"): [string, Question][] {
  if (typeof from === "function") {
    if (!/Ask$/.test(path)) return [];
    return questions((from as (value: unknown) => unknown)("Проба"), path);
  }
  if (!from || typeof from !== "object") return [];
  if ("yes" in from && "title" in from) return [[path, from as Question]];
  return Object.entries(from).flatMap(([key, value]) => questions(value, `${path}.${key}`));
}

test("вопросы написаны одинаково", () => {
  const all = questions(t);
  expect(all.length).toBeGreaterThan(30);
  for (const [path, { title, text, yes }] of all) {
    expect(title, path).toMatch(/^[^?]+\?$/);
    if (text !== undefined) expect(text, path).toMatch(/^[^?]+\.$/);
    expect(yes, path).toMatch(/^[А-ЯЁ][^.?]*$/);
    expect(yes, path).not.toMatch(/^(ОК|Продолжить|Отмена|Назад)$/);
  }
});

// Вопрос из текстов без askFirst — шаг, который перестал спрашивать. Эти передаёт переменная,
// их нажимает askSteps.test.ts и undo.test.ts.
const PASSED =
  /\.(turnOffAsk|activateAsk|criticalAsk|criticalProbeAsk|mailLogoutAsk|instagramLogoutAsk|asks\.\w+)$/;

test("каждый вопрос из текстов задан", () => {
  const calls = Object.entries(sources).flatMap(([, code]) =>
    [...code.matchAll(/askFirst\(((?:[^()]|\((?:[^()]|\([^()]*\))*\))*)\)/g)].map((m) => m[1]),
  );
  const counts = new Map<string, number>();
  for (const [path] of questions(t).filter(([name]) => !PASSED.test(name))) {
    const key = path.split(".").at(-1)!;
    counts.set(key, (counts.get(key) ?? 0) + 1);
  }
  expect(counts.size).toBeGreaterThan(18);
  for (const [key, count] of counts) {
    const used = calls.filter((call) => new RegExp(`\\.${key}\\b`).test(call));
    expect(used.length, key).toBe(count);
  }
});

// Браузерный тест «Назад» падал 1 раз из 4: Esc закрывает окно сразу, а событие «close» приходит
// через 5 мс, уже к следующему вопросу (T62, круг 72).
test("новый вопрос сразу после Esc: запоздавшее «закрыто» за него не отвечает", async () => {
  const [first, second] = [vi.fn(), vi.fn()];
  await act(async () => void askFirst(drop).then(first));
  const old = shown()[0];
  old.open = false;
  await act(
    async () =>
      void askFirst({ title: "Закрыть окно?", yes: "Закрыть", danger: true }).then(second),
  );
  await act(async () => void old.dispatchEvent(new Event("close")));
  expect(first.mock.calls).toEqual([[false]]);
  expect(second).not.toHaveBeenCalled();
  expect(shown().map((item) => [item.open, item.querySelector("h2")!.textContent])).toEqual([
    [true, "Закрыть окно?"],
  ]);
  await press(button("Закрыть"));
  expect(second.mock.calls).toEqual([[true]]);
  expect(shown()).toHaveLength(0);
});
