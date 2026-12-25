// Круг 121 (T62): «Агент» → «Обучение». Числа в отборе стояли прежними после решения, а своя
// старая правка закрывала то, что записал другой человек.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { StartView } from "./nav";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const AT = "2026-12-26T01:00:00Z";
const net = vi.hoisted(() => ({ lessons: [] as Record<string, unknown>[], refuse: false }));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) => {
    if (path.endsWith("/state")) return Promise.resolve({ stopped: false, can_review: true });
    if (path.endsWith("/lessons"))
      return Promise.resolve({ items: [...net.lessons], total: net.lessons.length });
    const studies = [{ channel_id: 1, title: "Номер", state: "", digest: "", files: [] }];
    const counts = { studies, examples: {}, lessons: { held: 2, on: 1 }, can_edit: true };
    return Promise.resolve(counts);
  },
  postJson: (path: string, body: { state?: string; text?: string }) => {
    if (net.refuse) return Promise.reject(new Error("нет связи"));
    const id = Number(path.split("/").pop());
    const was = net.lessons.find((one) => one.id === id);
    return Promise.resolve(was ? { ...was, ...body } : {});
  },
}));

let root: Root;
beforeEach(() => {
  net.refuse = false;
  net.lessons = ["held", "held", "on"].map((state, at) => ({
    ...{ id: at + 1, state, text: `урок ${at + 1}`, source: "review", skill: "", topic: "" },
    ...{ created_at: AT, switched_by: "", switched_at: null },
  }));
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  window.localStorage.clear();
});

const counts = () =>
  [...document.querySelectorAll(".learning select option")].slice(1).map((one) => one.textContent);
const said = (held: number, on: number, off: number) =>
  Object.entries(t.lessonStates).map(
    ([key, title]) => `${title} (${({ held, on, off } as Record<string, number>)[key] ?? 0})`,
  );
const cards = () => [...document.querySelectorAll<HTMLElement>(".agent-run")];
const press = (at: number, label: string) =>
  act(async () =>
    [...cards()[at].querySelectorAll("button")]
      .find((one) => one.textContent!.trim() === label)!
      .click(),
  );

test("решение по уроку меняет числа в отборе, свежий список главнее своей правки", async () => {
  const { default: Agent } = await import("./sections/Agent");
  const l = t.learning;
  const screen = createElement(Agent as never, { me: { actions: [], menu: ["agent"] } });
  await act(async () =>
    root.render(createElement(StartView, { value: "learning" }, screen as never)),
  );
  expect(counts()).toEqual(said(2, 1, 0));
  await press(0, l.accept);
  expect(counts()).toEqual(said(1, 2, 0));
  await press(0, l.turnOff);
  expect(counts()).toEqual(said(1, 1, 1));
  // Правка текста состояния не меняет: числа прежние.
  await press(1, l.edit);
  const area = cards()[1].querySelector("textarea")!;
  const set = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!;
  await act(async () => {
    set.call(area, "короче");
    area.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await press(1, l.save);
  expect(cards()[1].querySelector(".lesson-text")!.textContent).toBe("короче");
  expect(counts()).toEqual(said(1, 1, 1));
  // Отказ ничего не меняет.
  net.refuse = true;
  await press(1, l.accept);
  expect(counts()).toEqual(said(1, 1, 1));
  net.refuse = false;

  // Урок снова включил другой человек. Список перечитали: на карточке его решение.
  const badge = () => cards()[0].querySelector(".badge.lesson-on, .badge.lesson-off")!.textContent;
  expect(badge()).toBe(t.lessonStates.off);
  net.lessons[0] = { ...net.lessons[0], state: "on" };
  const study = [...document.querySelectorAll("button")].find((one) => one.textContent === l.study);
  await act(async () => study!.click());
  expect(badge()).toBe(t.lessonStates.on);
});
