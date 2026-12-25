// @vitest-environment jsdom
// «Мой день»: человек раскрыл список, открыл диалог или сделку и вернулся «Назад». Список снова
// показывал первые строки, и место терялось (D-252; T62, круг 101).
import { act, createElement } from "react";
import type { FunctionComponent } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import { forgetSeen, leavePlace } from "./place";
import { AskBlock } from "./sections/Demand";
import { FreeLeads } from "./sections/FreeLeads";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const AT = "2026-12-24T01:37:00Z";
const many = <T>(make: (id: number) => T) => Array.from({ length: 9 }, (_, at) => make(at + 1));
const asks = many((id) => ({
  ...{ id, dialog_id: id, client_id: id, client: `Клиент ${id}`, name: "", product: "Какао" },
  ...{ unit: "кг", text: "есть какао?", sent_at: AT },
}));
const free = many((id) => ({
  ...{ id, client: `Лид ${id}`, source: "whatsapp", funnel: "new_client", stage: "new" },
  stage_at: AT,
}));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) =>
    Promise.resolve(path.endsWith("/asks") ? asks : { people: [], funnels: {} }),
}));

const none = () => undefined;
const day = { free, totals: { free: 9 } };
const leads = { day, size: 50, onMore: none, onOpen: none, onChanged: none, blind: "" };
let stop = async () => {};
afterEach(async () => {
  await stop();
  forgetSeen();
});

async function show(Block: unknown, props: object) {
  const root = createRoot(document.body.appendChild(document.createElement("div")));
  await act(async () => root.render(createElement(Block as FunctionComponent, props)));
  stop = async () => {
    await act(async () => root.unmount());
    document.body.innerHTML = "";
  };
}

test.each([
  ["лиды без менеджера", FreeLeads, { ...leads, onBlind: none }, ".free-leads li", 5],
  ["вопросы о товаре", AskBlock, { turn: 0, onChanged: none }, "article", 3],
] as const)("%s: «Назад» возвращает раскрытый список", async (_name, Block, props, row, few) => {
  const rows = () => document.querySelectorAll(row).length;
  await show(Block, props);
  expect(rows()).toBe(few);
  const more = [...document.querySelectorAll("button")].find((item) =>
    [t.day.freeMore(9 - few), t.demand.askMore(9 - few)].includes(item.textContent ?? ""),
  );
  await act(async () => more!.click());
  expect(rows()).toBe(9);
  leavePlace(0);
  await stop();
  await show(Block, props);
  expect(rows()).toBe(9);
});
