// @vitest-environment jsdom
// Шаг внутри окна (T62, круг 104). «Назад» телефона закрывал всё окно: открытую сетку бонусов и
// проверку загрузки из Excel, хотя кнопка на экране вела к прошлому шагу.
import { act, createElement } from "react";
import type { ComponentType } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { setAsker } from "./ask";
import { watchBack, writePlace } from "./place";
import BonusGrids from "./sections/BonusGrids";
import ImportWizard from "./sections/ImportWizard";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const net = vi.hoisted(() => ({
  reads: {} as Record<string, unknown>,
  hold: null as Promise<unknown> | null,
}));
vi.mock("./api", async (load) => {
  const read = (path: string) => Promise.resolve(net.reads[path.replace("/api/v1", "")]);
  return {
    ...(await load<typeof import("./api")>()),
    getJson: read,
    upload: read,
    postJson: (path: string) => net.hold ?? read(path),
  };
});

const settle = () => act(() => new Promise((done) => setTimeout(done, 80)));
const back = async () => {
  await act(async () => window.history.back());
  await settle();
};
const button = (label: string) =>
  [...document.querySelectorAll("button")].find((item) => item.textContent?.trim() === label);
const press = (label: string) => act(async () => button(label)!.click());
const closed = vi.fn();
const asked = vi.fn();
let answer = true;
let root: Root;
let stop: () => void;

beforeEach(() => {
  Element.prototype.scrollIntoView = () => undefined;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
    this.dispatchEvent(new Event("close"));
  };
  closed.mockClear();
  asked.mockClear();
  answer = true;
  net.hold = null;
  setAsker(async (item) => {
    asked(item.title);
    return answer;
  });
  stop = watchBack(() => false);
  writePlace({ section: "reports", view: "plan" }, false);
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  await settle();
  stop();
  document.body.innerHTML = "";
});

const show = (screen: unknown, props: object) => {
  const parts: object = { ...props, onClose: closed };
  return act(async () => root.render(createElement(screen as ComponentType<object>, parts)));
};
const type = async (field: HTMLInputElement, value: string) => {
  const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
  await act(async () => {
    set.call(field, value);
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });
};

const grid = {
  ...{ id: 3, name: "Сетка", status: "draft", since: null, until: null, activated_by: "" },
  ...{ rules: [], updated_at: "v1" },
};
async function openGrid() {
  net.reads["/plans/grids"] = { grids: [grid], people: [], can_edit: true, can_activate: true };
  await show(BonusGrids, { today: "2026-12-25" });
  await press(t.bonus.open);
  expect(button(t.bonus.back)).toBeTruthy();
}
const name = () => document.querySelector<HTMLInputElement>("dialog input")!;

test("сетка бонусов: «Назад» ведёт к списку сеток, следующий закрывает окно", async () => {
  await openGrid();
  await back();
  expect(button(t.bonus.open)).toBeTruthy();
  expect(closed).not.toHaveBeenCalled();
  expect(asked).not.toHaveBeenCalled(); // ничего не набрано — вопроса нет
  await back();
  expect(closed).toHaveBeenCalledTimes(1);
});

test("набранное в сетке не пропадает: и «Назад», и «К списку» спрашивают", async () => {
  await openGrid();
  await type(name(), "Моя сетка");
  answer = false;
  await back();
  await press(t.bonus.back);
  expect(asked.mock.calls).toEqual([[t.bonus.leave.title], [t.bonus.leave.title]]);
  expect(name().value).toBe("Моя сетка");
  // Человек остался: следующий «Назад» снова приходит к шагу, а не закрывает окно.
  await back();
  expect(asked).toHaveBeenCalledTimes(3);
  expect(closed).not.toHaveBeenCalled();
  answer = true;
  await press(t.bonus.back);
  expect(button(t.bonus.open)).toBeTruthy();
});

const data = {
  ...{ id: 5, file_name: "a.xlsx", status: "preview", sheets: [{ name: "Лист1" }], options: {} },
  ...{ fields: ["name"], columns: [], mapping: { name: 0 }, rows: [] },
  stats: {
    ...{ rows: 1, new: 1, merge_existing: 0, merge_file: 0, skip: 0, phones: 0 },
    problems: {},
  },
};
async function checkFile() {
  Object.assign(net.reads, { "/clients/imports": data, "/clients/imports/5/mapping": data });
  await show(ImportWizard, { canCompare: false });
  const file = document.querySelector<HTMLInputElement>('input[type="file"]')!;
  Object.defineProperty(file, "files", { value: [new File(["x"], "a.xlsx")] });
  await act(async () => file.dispatchEvent(new Event("change", { bubbles: true })));
  await settle();
  await press(t.imports.check);
  await settle();
  expect(button(t.imports.commit(1))).toBeTruthy();
}

test("загрузка из Excel: с проверки «Назад» ведёт к колонкам", async () => {
  await checkFile();
  await back();
  expect(button(t.imports.check)).toBeTruthy();
  expect(closed).not.toHaveBeenCalled();
});

test("загрузка идёт — «Назад» её не бросает, а потом работает снова", async () => {
  await checkFile();
  let finish: (value: unknown) => void = () => undefined;
  net.hold = new Promise((done, fail) => {
    finish = fail;
    void done;
  });
  await press(t.imports.commit(1));
  await back();
  expect(button(t.imports.committing)).toBeTruthy(); // шаг тот же, а не «Проверяем…» колонок
  expect(closed).not.toHaveBeenCalled();
  await act(async () => finish(new Error("нет связи")));
  await back();
  expect(button(t.imports.check)).toBeTruthy();
});
