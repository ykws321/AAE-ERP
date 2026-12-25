// @vitest-environment jsdom
// Строка журнала (T62, круг 103): подробности словами, «Было» раньше «Стало», а из записи
// о документе 1С открывается заказ. Номер задания коннектору на экране не стоит.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { OpenOrder } from "./nav";
import Audit from "./sections/Audit";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const row = (id: number, action: string, rest: object) => ({
  ...{ id, action, created_at: "2026-12-25T06:43:00Z", actor_email: "m@example.test" },
  ...{ actor_name: "Менеджер", object_type: "", object_id: "", object_name: "", names: {} },
  ...{ data: {}, ip: null, ...rest },
});
const rows = [
  row(2, "onec.sale_queued", {
    ...{ object_type: "onec.writetask", object_id: "11" },
    data: { base: "second", lines: 2, order: 343 },
  }),
  row(3, "campaigns.launched", { data: { size: 1 } }),
  row(1, "orders.line_reduced", { data: { now: "40.000", was: "50.000" } }),
];
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: async (path: string) => (path.endsWith("/audit") ? rows : []),
}));

let root: Root;
beforeEach(() => {
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});

const said = () => document.body.textContent!.replaceAll("\u00a0", " ");

test("запись о накладной ведёт к заказу и не показывает номер задания", async () => {
  const open = vi.fn();
  const me = { role: "director", menu: ["audit", "orders"], actions: [] };
  await act(async () =>
    root.render(
      createElement(
        OpenOrder.Provider,
        { value: open },
        createElement(Audit, { me, view: "all" } as never),
      ),
    ),
  );
  expect(said()).toContain("Документ в 1С · Заказ № 343");
  expect(said()).not.toMatch(/№ 11\b/);
  const heads = [...document.querySelectorAll<HTMLButtonElement>("button.row")];
  for (const head of heads) await act(async () => head.click());
  expect(said()).toContain("Вторая");
  const link = [...document.querySelectorAll<HTMLButtonElement>("button.link")].find((item) =>
    item.textContent!.startsWith("Открыть"),
  )!;
  expect(link.textContent!.replaceAll("\u00a0", " ")).toBe("Открыть: Заказ № 343");
  await act(async () => link.click());
  expect(open).toHaveBeenCalledWith(343);
  // Кампания на 1 получателя, а не на 1 байт.
  expect(said()).toContain("Получателей1");
  const names = [...document.querySelectorAll("dl")].at(-1)!.querySelectorAll("dt, dd");
  expect([...names].map((item) => item.textContent)).toEqual(["Было", "50", "Стало", "40"]);
});
