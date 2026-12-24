// @vitest-environment jsdom
// «Пары товаров» (T62, круг 79). Вопросы CRM задаёт раз в сутки, а узнать о них можно было, только
// открыв вкладку. 2 названия в строке не говорили, какой товар вместо какого.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Me } from "./api";
import { StartView, ViewsSlot } from "./nav";
import type { ViewItem } from "./nav";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const net = vi.hoisted(() => ({ asked: [] as string[], total: 2 }));
const pair = (id: number, kind: string) => ({
  ...{ id, kind, clients: 3, product: { id: 1, name: "Какао" } },
  other: { id: 2, name: "Кокос" },
});
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) => {
    net.asked.push(path);
    if (!path.includes("/demand/pairs")) return new Promise(() => undefined);
    const items = [pair(8, "swap"), pair(9, "together")].slice(0, net.total);
    return Promise.resolve({ total: net.total, items });
  },
  postJson: () => Promise.resolve({ total: 1, items: [pair(9, "together")] }),
}));

let root: Root;
let views: ViewItem[] = [];
beforeEach(() => {
  Element.prototype.scrollIntoView = () => undefined;
  Object.assign(net, { asked: [], total: 2 });
  views = [];
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});

const show = async (actions: string[], view = "") => {
  const { default: Products } = await import("./sections/Products");
  const slot = (next: { items: ViewItem[] } | null) => {
    views = next?.items ?? [];
  };
  await act(async () => {
    const body = createElement(Products, { me: { role: "sales_head", actions } as unknown as Me });
    root.render(
      createElement(
        ViewsSlot.Provider,
        { value: slot as never },
        createElement(StartView.Provider, { value: view }, body),
      ),
    );
  });
};
const tab = () => views.find((one) => one.key === "pairs");

test("число вопросов стоит у вкладки «Пары товаров», ещё до её открытия", async () => {
  await show(["catalog.substitutes"]);
  expect(tab()).toMatchObject({ count: 2, alarm: true });
});

test("вопросов нет — цвета нет; без права вкладки и запроса нет", async () => {
  net.total = 0;
  await show(["catalog.substitutes"]);
  expect(tab()).toMatchObject({ count: 0, alarm: false });
  net.asked = [];
  await act(async () => root.render(null));
  await show([]);
  expect(tab()).toBeUndefined();
  expect(net.asked.some((path) => path.includes("/demand/pairs"))).toBe(false);
});

test("ответ на пару уменьшает число; строка говорит, какой товар вместо какого", async () => {
  await show(["catalog.substitutes"], "pairs");
  const rows = [...document.querySelectorAll(".pair-text")].map((row) => row.textContent);
  expect(rows[0]).toContain(`Какао${t.demand.pairOther.swap} Кокос`);
  expect(rows[1]).toContain(`Какао${t.demand.pairOther.together} Кокос`);
  const yes = [...document.querySelectorAll("button")].find(
    (one) => one.textContent === t.demand.pairAccept.swap,
  )!;
  await act(async () => yes.click());
  expect(tab()).toMatchObject({ count: 1 });
});
