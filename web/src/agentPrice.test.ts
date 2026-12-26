// Круг 120 (T62, D-347): агент называет клиенту цену его типа. Владелец платформы выбирает тип
// для клиента без условий. Пусто — цену назовёт менеджер.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { StartView } from "./nav";
import { t } from "./strings";
import { forgetTyped } from "./typed";
import type { AgentPolicy } from "./types";
import Console from "./sections/Console";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const policy: AgentPolicy = {
  ...{ drafts_on: true, intro: "", model: "claude-sonnet-5-5", effort: "medium" },
  ...{ daily_limit: 200, key_set: true, calls_today: 0, work_from: "09:00", work_to: "18:00" },
  ...{ work_days: "12345", wait_minutes: 3, handoff_text: "Передаю менеджеру.", prices_on: false },
};
const kinds = [
  { id: 4, name: "Розничная" },
  { id: 7, name: "Оптовая" },
];
let served: AgentPolicy;
let posts: [string, Partial<AgentPolicy>][] = [];
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) => Promise.resolve(path.endsWith("/agent/policy") ? served : null),
  postJson: (path: string, body: Partial<AgentPolicy>) => {
    posts.push([path, body]);
    served = { ...served, ...body };
    return Promise.resolve(served);
  },
}));

let root: Root;
const label = (text: string) =>
  [...document.querySelectorAll("label")].find((item) => item.textContent!.startsWith(text));
const list = () => label(t.agent.priceType)?.querySelector("select") ?? null;
const open = async (data: Partial<AgentPolicy>) => {
  served = { ...policy, price_type_id: null, price_types: kinds, ...data };
  await act(async () =>
    root.render(createElement(StartView, { value: "agent" }, createElement(Console))),
  );
};
const choose = (value: string) =>
  act(async () => {
    list()!.value = value;
    list()!.dispatchEvent(new Event("change", { bubbles: true }));
  });
const save = () =>
  act(async () =>
    label(t.agent.prices)!
      .closest("form")!
      .dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })),
  );

beforeEach(() => {
  posts = [];
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  forgetTyped();
});

it("цены выключены — выбора нет; включили — тип не выбран, пока его не назвали", async () => {
  await open({});
  expect(list()).toBeNull();
  await act(async () => label(t.agent.prices)!.querySelector("input")!.click());
  expect([...list()!.options].map((item) => [item.value, item.text])).toEqual([
    ["", t.agent.priceTypeNone],
    ["4", "Розничная"],
    ["7", "Оптовая"],
  ]);
  expect(list()!.value).toBe("");
  await save();
  expect(posts[0][0]).toBe("/api/v1/agent/hours");
  expect([posts[0][1].prices_on, posts[0][1].price_type_id]).toEqual([true, null]);
});

it("выбранный тип уходит номером, а сохранённый стоит в списке", async () => {
  await open({ prices_on: true, price_type_id: 4 });
  expect(list()!.value).toBe("4");
  await choose("7");
  await save();
  await choose("");
  await save();
  expect(posts.map(([, body]) => body.price_type_id)).toEqual([7, null]);
});

it("выбранный тип убрали из 1С: список так и говорит, а не «не выбран»", async () => {
  await open({ prices_on: true, price_type_id: 9 });
  const shown = list()!.selectedOptions[0];
  expect([shown.text, shown.disabled]).toEqual([t.keptUnknown, true]);
});

it("прежний сервер списка не присылает: форма открывается", async () => {
  await open({ prices_on: true, price_type_id: undefined, price_types: undefined });
  expect([...list()!.options].map((item) => item.value)).toEqual([""]);
});

it("тип без НДС: в списке его нет, строка говорит, кто назовёт цену (D-354)", async () => {
  await open({ prices_on: true, bare_types: ["Плановая"] });
  expect(label(t.agent.priceType)!.textContent).toContain(t.bareTypes(["Плановая"]));
});

it("все типы с НДС — строки о НДС нет", async () => {
  await open({ prices_on: true, bare_types: [] });
  expect(label(t.agent.priceType)!.textContent).not.toContain("НДС");
});
