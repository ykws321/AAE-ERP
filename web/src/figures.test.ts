// Таблица чисел агента (T62, круг 44): текст стоит слева, число — справа. День в «Расходе» был
// прижат к правому краю, как число, и висел между скиллом и запросами.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import type { Me } from "./api";
import { StartView } from "./nav";
import css from "./sections.css?raw";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const cost = { day: "2026-12-22", skill: "button", calls: 1200, tokens_in: 5, tokens_out: 7 };
const state = {
  ...{ stopped: false, stopped_at: null, stopped_by: "", learn: 0, draft: 0, auto: 0, paused: 0 },
  ...{ can_stop: false, can_resume: false, can_review: true, can_edit: true },
};
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) => Promise.resolve(path.endsWith("/costs") ? [cost] : state),
}));

let root: Root;
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});

test("«Расход»: скилл и день слева, запросы и токены справа — в шапке и в строках", async () => {
  const { default: Agent } = await import("./sections/Agent");
  const me = { menu: ["agent"], actions: [], role: "platform_owner" } as unknown as Me;
  root = createRoot(document.body.appendChild(document.createElement("div")));
  const screen = createElement(Agent, { me });
  await act(async () => root.render(createElement(StartView.Provider, { value: "costs" }, screen)));
  const table = document.querySelector(".rows.figures")!;
  const names = (row: Element) => [...row.children].map((cell) => cell.className);
  const [head, line, total] = table.querySelectorAll("[role=row]");
  expect([...head.children].map((cell) => cell.textContent)).toEqual(t.agentPage.costsHead);
  expect(names(head)).toEqual(["", "word", "", "", ""]);
  expect(names(line)).toEqual(["", "word", "num", "num", "num"]);
  expect(names(total)).toEqual(["", "blank", "num", "num", "num"]);
  expect(css.replace(/\s+/g, " ")).toContain(
    ".rows.figures .num, .rows.figures .rows-head span:not(:first-child, .word) { text-align: right; }",
  );
});
