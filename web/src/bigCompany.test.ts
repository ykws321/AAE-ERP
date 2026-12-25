// @vitest-environment jsdom
// CRM через 3 года работы (T62, круг 66): 10 000 заказов, 3 500 клиентов, у клиента 600 заказов.
// Счётчик стоял слитно, «10137», подбор молчал, что показал первые строки, а карточка клиента —
// что заказов больше 5.
import { act, createElement } from "react";
import type { ReactNode } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { PICK } from "./hooks";
import css from "./App.css?raw";
import { t } from "./strings";
import texts from "./strings.ts?raw";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const net = vi.hoisted(() => ({ orders: 0, found: 0, asked: [] as unknown[] }));
const order = (id: number) => ({
  ...{ id, client_id: 7, client_name: "Проба", owner: "Проба", stage: "closed", total: "100.00" },
  ...{ deferral_days: 0, created_at: "2024-01-07T07:21:22Z", stage_at: "2024-01-07T07:21:22Z" },
});
const rows = (from: number, count: number) =>
  Array.from({ length: Math.max(Math.min(count, net.orders - from), 0) }, (_, at) =>
    order(net.orders - from - at),
  );
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: async (path: string, query: { offset?: number; client_id?: number } = {}) => {
    if (path.endsWith("/orders/list")) {
      net.asked.push(query);
      return { total: net.orders, counts: {}, items: rows(query.offset ?? 0, 50) };
    }
    if (path.endsWith("/demand/waiting")) return [];
    if (path.includes("/orders/clients/"))
      return {
        ...{ terms: null, rhythm: null, debt: "0", overdue: "0", overdue_orders: 0 },
        ...{ free_limit: null, can_terms: false, can_order: true, client_name: "Кафе" },
        ...{ orders: rows(0, 5), orders_total: net.orders },
      };
    if (path.endsWith("/prices/products"))
      return Array.from({ length: net.found }, (_, id) => ({ id, name: `Товар ${id}`, code: "1" }));
    return { price_types: [] };
  },
}));

let root: Root;
beforeEach(() => {
  net.asked = [];
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  vi.useRealTimers();
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});
const show = (screen: ReactNode) => act(async () => root.render(screen));
const lines = () => [...document.querySelectorAll(".merges li b")].map((row) => row.textContent);
const more = () => document.querySelector<HTMLButtonElement>("button.more");
const text = () => document.body.textContent ?? "";

async function card(orders: number) {
  net.orders = orders;
  const { default: OrdersPart } = await import("./sections/OrdersPart");
  await show(createElement(OrdersPart, { clientId: 7, turn: 0, onOpen: () => undefined }));
}

test("карточка клиента называет число заказов и раскрывает все", async () => {
  await card(1062);
  expect(text()).toContain(t.orders.count(1062));
  expect(lines()).toHaveLength(5);
  // Кнопки заказа стоят над списком: раскрытый список не уводит их вниз.
  const ends = document.querySelector(".deal-ends")!;
  const place = ends.compareDocumentPosition(document.querySelector(".merges")!);
  expect(place & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  await act(async () => more()!.click());
  expect(net.asked).toEqual([{ client_id: 7, offset: 0 }]);
  expect(lines()).toHaveLength(50);
  await act(async () => more()!.click());
  expect(net.asked.at(-1)).toEqual({ client_id: 7, offset: 50 });
  expect(new Set(lines()).size).toBe(100);
  // Отказ «Нового заказа» стоит у кнопки: под 100 заказами его и кнопку разом не видно (круг 71).
  vi.stubGlobal("fetch", async () => new Response("{}", { status: 500 }));
  await act(async () => ends.querySelector("button")!.click());
  vi.unstubAllGlobals();
  expect(ends.nextElementSibling!.matches("[role=alert]")).toBe(true);
  expect(document.querySelectorAll("[role=alert]")).toHaveLength(1);
});

test("5 заказов и меньше: лишнего числа и кнопки нет", async () => {
  await card(5);
  expect(lines()).toHaveLength(5);
  expect(more()).toBeNull();
  expect(text()).not.toContain(t.orders.count(5));
});

test("раскрытый до конца список кнопку прячет", async () => {
  await card(6);
  expect(lines()).toHaveLength(5);
  await act(async () => more()!.click());
  expect(lines()).toHaveLength(6);
  expect(more()).toBeNull();
});

async function look(found: number) {
  vi.useFakeTimers();
  net.found = found;
  const { default: Picker } = await import("./sections/PriceProductPicker");
  await show(createElement(Picker, { label: "Товар", onPick: () => undefined }));
  const field = document.querySelector("input")!;
  const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
  await act(async () => {
    set.call(field, "какао");
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => vi.advanceTimersByTimeAsync(1000));
  expect(document.querySelectorAll(".price-found li")).toHaveLength(found);
}

test("подбор показал все строки, какие отдаёт сервер, — и говорит об этом", async () => {
  await look(PICK.products);
  expect(document.querySelector(".search-cut")?.textContent).toBe(t.lookup.cut);
});

test("нашлось меньше предела: примечания нет", async () => {
  await look(PICK.products - 1);
  expect(document.querySelector(".search-cut")).toBeNull();
});

const SCREENS = import.meta.glob<string>(["./App.tsx", "./ui.tsx", "./sections/*.tsx"], {
  query: "?raw",
  import: "default",
  eager: true,
});
test("примечание есть у каждого подбора", () => {
  const using = Object.entries(SCREENS).filter(([, code]) => /= useSearch[<(]/.test(code));
  expect(using.length).toBeGreaterThanOrEqual(10);
  const silent = using
    .filter(([, code]) => !code.includes("<SearchCut search={search} limit"))
    // Общий поиск говорит это у каждой группы: «Показать все: 40».
    .filter(([, code]) => !code.includes("group.total > group.items.length"))
    .map(([name]) => name);
  expect(silent).toEqual([]);
});

// Номер, срок, доля и предел — не счёт: «Заказ № 10137» и «90 дн.» пишутся слитно.
const NOT_COUNTS = [
  ..."id number order version value days minutes seconds hours window percent".split(" "),
  ..."index n year keep threshold interval position top".split(" "),
];
test("счётчик в тексте экрана делится на разряды", () => {
  expect(t.orders.count(10137)).toBe("Заказов:\u00a010\u00a0137");
  expect(t.orders.title(10137)).toBe("Заказ №\u00a010137");
  const source = texts;
  const heads = [...source.matchAll(/(\w+): \(([^()]*)\)(?:: [^=]+?)? =>/g)];
  const raw: string[] = [];
  let seen = 0;
  heads.forEach((head, at) => {
    const body = source.slice(head.index + head[0].length, heads[at + 1]?.index);
    for (const [, name] of head[2].matchAll(/(\w+): number\b/g)) {
      if (NOT_COUNTS.includes(name)) continue;
      seen += 1;
      if (body.includes(`\${${name}}`)) raw.push(`${head[1]}: ${name}`);
    }
  });
  expect(seen).toBeGreaterThan(100);
  expect(raw).toEqual([]);
});

test("счётчик в разметке экрана делится на разряды", () => {
  // «{column.total}» между тегами. Подписи столбцов (o.columns.total, p.total) — слова.
  const bare =
    />\s*\{(?!\w+\.columns\.|[opb]\.)[\w.?]*\b(?:count|total|totals\.\w+|totals\[\w+\])\}\s*</g;
  const found = Object.entries(SCREENS).flatMap(([name, code]) =>
    [...code.matchAll(bare)].map((hit) => `${name}: ${hit[0].trim()}`),
  );
  expect(Object.keys(SCREENS).length).toBeGreaterThan(60);
  expect("<b>\n  {column.total}\n</b>").toMatch(bare);
  expect(found).toEqual([]);
});

// jsdom не считает ширину: правило сверяется по тексту стилей, вид — снимками на 7 ширинах.
test("на телефоне 2-е число напоминания об оплатах переносится, а не режется", () => {
  const phone =
    /@media \(max-width: 480px\) \{\s*\.top-band p \{[^}]*\}\s*\.top-band small \{([^}]*)\}/;
  expect(phone.exec(css)?.[1]).toContain("white-space: normal");
});
