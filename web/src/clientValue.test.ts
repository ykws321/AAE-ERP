// @vitest-environment jsdom
// Ценность клиента в карточке: класс, отгрузки за год, первая покупка (T62, круг 69, D-248).
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import OrdersPart from "./sections/OrdersPart";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let summary: object = {};
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: () => Promise.resolve(summary),
}));

let root: Root;
beforeEach(() => {
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});

async function card(value: object | null, orders: object[] = []) {
  summary = {
    ...{ client_id: 3, client_name: "Проба", terms: null, debt: "0.00", overdue: "0.00" },
    ...{ overdue_orders: 0, free_limit: null, orders, orders_total: orders.length, frequent: [] },
    ...{ rhythm: null, can_terms: false, can_order: false, value },
  };
  await act(async () =>
    root.render(createElement(OrdersPart, { clientId: 3, onOpen: () => {} } as never)),
  );
  await act(async () => {});
  const text = document.body.textContent.replace(/\u00a0/g, " ");
  expect(text).toContain(t.orders.debt);
  return text;
}

test("класс назван словом, рядом сумма за год и первая покупка", async () => {
  const text = await card({ grade: "A", sum: "1250000.00", since: "2019-05-03" });
  expect(text).toContain("Отгрузки за год: 1 250 000 ₸Класс A: крупныйпокупает с 03.05.2019");
});

test("за год не покупал: класса нет, день первой покупки есть", async () => {
  const text = await card({ grade: null, sum: "0", since: "2019-05-03" });
  expect(text).toContain("Отгрузки за год: 0 ₸покупает с 03.05.2019");
  expect(text).not.toContain("Класс");
  expect(document.querySelector(".badge")).toBeNull(); // пустого значка тоже нет
});

test("не покупал ни разу: строки нет", async () => {
  expect(await card(null)).not.toContain(t.orders.yearSum);
});

test.each([
  ["20000.00", "62 000 ₸ · остаток 20 000 ₸ · Дана"],
  [null, "62 000 ₸ · Дана"],
])("заказ с частью оплаты называет остаток (T78): %s", async (left_sum, line) => {
  const order = {
    ...{ id: 5, stage: "payment", deferral_days: 5, total: "62000.00", owner: "Дана" },
    ...{ created_at: "2026-12-01T05:00:00Z", left_sum },
  };
  expect(await card(null, [order])).toContain(line);
});

test("у каждого класса отчёта есть слово", () => {
  expect(Object.keys(t.orders.grades)).toEqual(["A", "B", "C"]);
});
