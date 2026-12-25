// @vitest-environment jsdom
// Долг клиента по 1С (T71, D-316): карточка клиента и строка проверки заказа.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { checkText, decides } from "./orders";
import OrdersPart from "./sections/OrdersPart";
import { t } from "./strings";
import type { OrderCheck } from "./types";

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

const plain = (text: string) => text.replace(/\u00a0/g, " ");
const more = plain(t.orders.onecDebtMore);
const limit = plain(t.orders.onecDebtLimit);

async function card(own: object) {
  summary = {
    ...{ client_id: 3, client_name: "Проба", terms: null, debt: "500.00", overdue: "0.00" },
    ...{ overdue_orders: 0, free_limit: null, orders: [], orders_total: 0, frequent: [] },
    ...{ rhythm: null, can_terms: false, can_order: false, value: null, ...own },
  };
  await act(async () =>
    root.render(createElement(OrdersPart, { clientId: 3, onOpen: () => {} } as never)),
  );
  await act(async () => {});
  return plain(document.body.textContent);
}

test("долг больше долга CRM: сумма, на какой час верна и почему расходится", async () => {
  const text = await card({ onec_debt: "2500.40", onec_debt_at: "2025-12-24T05:10:00Z" });
  expect(text).toContain("Долг в 1С: 2 500,40 ₸на 24.12.2025 10:10");
  expect(text).toContain(more);
  expect(text).not.toContain(limit); // условий клиента нет — нет и лимита
  expect(text).not.toContain("второй базе");
});

test("есть лимит: карточка говорит, что долг 1С он не считает", async () => {
  expect(await card({ onec_debt: "2500", free_limit: "100" })).toContain(`${more} ${limit}`);
});

test.each([["500.00"], ["0.00"]])("долг %s не больше долга CRM: пояснения нет", async (sum) => {
  const text = await card({ onec_debt: sum, free_limit: "100" });
  expect(text).toContain(`Долг в 1С: ${sum === "0.00" ? "0" : "500"} ₸`);
  expect(text).not.toContain(more);
});

test("аванс клиента назван авансом, без минуса", async () => {
  const text = await card({ onec_debt: "-65750.00" });
  expect(text).toContain("Аванс клиента в 1С: 65 750 ₸");
  expect(text).not.toContain(more);
});

test("2 базы 1С стоят порознь, больше спрашивает любая", async () => {
  const text = await card({ onec_debt: "-10", onec_debt_second: "501" });
  expect(text).toContain("Аванс клиента в 1С: 10 ₸Долг во второй базе 1С: 501 ₸");
  expect(text).toContain(more);
});

test("клиент есть только во второй базе: официальная не показана", async () => {
  const text = await card({ onec_debt: null, onec_debt_second: "-3" });
  expect(text).toContain("Аванс клиента во второй базе 1С: 3 ₸");
  expect(text).not.toContain(" в 1С:");
});

// Прежний сервер полей не знает, 1С о долге молчит: «0 ₸» был бы неправдой.
test.each([[{}], [{ onec_debt: null, onec_debt_second: null, onec_debt_at: null }]])(
  "1С о долге молчит: строки нет, %o",
  async (own) => {
    const text = await card(own);
    expect(text).toContain("Долг по заказам CRM: 500 ₸");
    expect(text).not.toContain("1С");
    expect(document.querySelectorAll(".order-debt")).toHaveLength(1); // пустой строки тоже нет
  },
);

test("проверка заказа называет долг 1С и его час", () => {
  const fact: OrderCheck = { code: "onec_debt", level: "info", sum: "2500.00" };
  expect(plain(checkText(fact))).toBe("По 1С клиент должен 2 500 ₸, больше, чем по заказам CRM.");
  expect(plain(checkText({ ...fact, at: "2025-12-24T05:10:00Z" }))).toContain(
    "CRM. Данные 1С на 24.12.2025 10:10.",
  );
  expect(checkText({ ...fact, at: null })).toBe(checkText(fact));
});

test("окно решения РОП показывает поводы и долг 1С, другие факты — нет", () => {
  const codes = (["overdue", "onec_debt", "stock_unknown"] as const).filter((code) =>
    decides({ code, level: code === "overdue" ? "approval" : "info" }),
  );
  expect(codes).toEqual(["overdue", "onec_debt"]);
});
