// @vitest-environment jsdom
// Обмен с 1С стоит (T62, круг 81): остаток, цена и долг выглядели свежими, а акт и накладную CRM
// обещала «до 5 минут». Экран говорит, с какого времени CRM 1С не знает и что проверить.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { ReactElement } from "react";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import App from "./App";
import type { Me } from "./api";
import { formatMoment } from "./format";
import { MenuCodes, OnecSince } from "./nav";
import { awaitsWork } from "./orders";
import ActPart from "./sections/ActPart";
import { t } from "./strings";
import { OnecLate } from "./ui";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const AT = "2026-12-18T07:58:00Z";
const net = vi.hoisted(() => ({
  me: {} as Record<string, unknown>,
  answers: {} as Record<string, unknown>,
  asked: [] as string[],
}));

vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  fetchMe: () => Promise.resolve(net.me as unknown as Me),
  getJson: (url: string) => {
    net.asked.push(url);
    const found = Object.keys(net.answers).find((part) => url.includes(part));
    return found ? Promise.resolve(net.answers[found]) : new Promise(() => undefined);
  },
}));

let root: Root;
const LATE = "/exchange/late";
const line = () => document.querySelector(".alert-line.warn");
const settle = () => act(() => new Promise((done) => setTimeout(done, 40)));

beforeEach(() => {
  Element.prototype.scrollIntoView = () => undefined;
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  Object.assign(net, { answers: { [LATE]: { since: AT } }, asked: [] });
  root = createRoot(document.body.appendChild(document.createElement("div")));
});

afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

async function open(menu: string[], hash: string, actions: string[] = []) {
  net.me = { id: 1, email: "a@example.kz", role: "", menu, actions };
  window.history.pushState(null, "", `/#/${hash}`);
  await act(async () => root.render(createElement(App)));
  await settle();
}

const products = {
  ...{ total: 0, items: [], price_types: [], synced_at: null, stock_state: "ready" },
  ...{ two_bases: false, stock_at: AT },
};

test("«Товары»: строка называет время и что проверить; обмен пошёл — строки нет", async () => {
  net.answers["/products"] = products;
  await open(["products"], "products/list");
  expect(line()!.textContent!.trim()).toBe(
    `${t.onecLate.since(formatMoment(AT))} ${t.onecLate.now.products}`,
  );
  net.answers[LATE] = { since: null };
  await act(async () => void window.dispatchEvent(new Event("online")));
  await settle();
  expect(line()).toBeNull();
});

test("раздела с данными 1С нет — CRM об обмене не спрашивает", async () => {
  await open(["chat"], "chat/all");
  expect(net.asked.some((url) => url.includes(LATE))).toBe(false);
});

const today = { sales: true, money: null, exchange: null, risk: null };
const day = { items: [], open: 0, later: 0, late: 0, today: 0 };

test.each([
  [null, true],
  [{ state: "late", at: AT }, false],
])("«Мой день»: у кого есть плитка обмена, второй строки нет (%o)", async (exchange, shown) => {
  net.answers["/api/v1/today"] = { ...today, exchange };
  net.answers["/deals/day"] = day;
  await open(["my_day", "orders"], "my_day");
  expect(net.asked.some((url) => url.includes("/api/v1/today"))).toBe(true);
  expect(line() !== null).toBe(shown);
});

const late = (what: Parameters<typeof OnecLate>[0]["what"], since: string | null, menu: string[]) =>
  act(async () =>
    root.render(
      createElement(
        MenuCodes.Provider,
        { value: menu },
        createElement(
          OnecSince.Provider,
          { value: since },
          createElement(OnecLate, { what, otherwise: "до 5 минут" }),
        ),
      ),
    ),
  );

test("чинит обмен владелец платформы: ссылка в консоль — только у него", async () => {
  await late("stock", AT, ["orders"]);
  expect(document.querySelectorAll("button")).toHaveLength(0);
  await late("stock", AT, ["orders", "console"]);
  expect(document.querySelector("button")!.textContent).toBe(t.shell.openPlace(t.menu.console));
  // Обмен идёт: на месте строки стоит обещание срока.
  await late("stock", null, ["orders", "console"]);
  expect(document.body.textContent).toBe("до 5 минут");
});

test.each([AT, null])("акт сверки: срок обещан, только пока обмен идёт (%s)", async (since) => {
  net.answers["/act-state"] = { in_onec: true, items: [] };
  await act(async () =>
    root.render(
      createElement(
        OnecSince.Provider,
        { value: since },
        createElement(ActPart, { clientId: 7 } as Parameters<typeof ActPart>[0]),
      ),
    ),
  );
  expect(document.querySelector(".act-form")).not.toBeNull();
  expect(document.body.textContent!.includes(t.clients.acts.hint)).toBe(since === null);
  expect(document.body.textContent!.includes(t.onecLate.now.act)).toBe(since !== null);
});

const at = (what: ReactElement, since: string | null = AT) =>
  act(async () => root.render(createElement(OnecSince.Provider, { value: since }, what)));
const shown = (what: keyof typeof t.onecLate.now) =>
  document.body.textContent!.includes(t.onecLate.now[what]);

const order = {
  ...{ id: 7, client_id: 3, client_name: "Проба", stage: "reserve", docs: "with", note: "" },
  ...{ price_type_id: null, deferral_days: 0, files: [], history: [], total: "800.00" },
  ...{ checks: [], stock_at: AT, lines_items: [], actions: [], onec_sale: null as object | null },
};
async function openOrder(row: object) {
  net.answers["/orders/7"] = { ...order, ...row };
  net.answers["/orders/setup"] = { price_types: [], reasons: [] };
  const { default: OrderWindow } = await import("./sections/OrderWindow");
  const me = { menu: ["orders"], actions: [], role: "manager" } as unknown as Me;
  await at(createElement(OrderWindow, { me, orderId: 7, onClose: () => undefined }));
}

test.each([
  [{ stage: "reserve" }, true],
  [{ stage: "check" }, true],
  [{ stage: "payment" }, false], // товар уже у клиента
  [{ total: null }, false], // склад видит товар сам
])("заказ %o: предупреждение об остатке — %s", async (row, expected) => {
  await openOrder(row);
  expect(document.querySelector(".order-lines")).not.toBeNull();
  expect(shown("stock")).toBe(expected);
});

test.each([
  ["queued", true],
  ["taken", true],
  ["failed", false],
])("накладная %s: «до 5 минут» не обещаем — %s", async (status, expected) => {
  const sale = { status, base: "main", number: "", posted: false, error: "", error_text: "" };
  await openOrder({ stage: "payment", onec_sale: sale });
  expect(shown("waybill")).toBe(expected);
  expect(document.body.textContent!.includes(t.orders.onecSale.label.main)).toBe(!expected);
});

test("накладная создана, а вторая база ждёт: строка называет вторую базу", async () => {
  const sale = { status: "done", base: "main", number: "00000004772", posted: false, error: "" };
  const second = { ...sale, status: "queued", base: "second", number: "" };
  await openOrder({ stage: "documents", onec_sale: sale, onec_sale_second: second });
  // «Накладную 1С создаст» рядом с «Накладная № 4772 создана» спорило бы само с собой.
  expect([shown("waybill"), shown("waybill_second")]).toEqual([false, true]);
  expect(document.body.textContent).toContain(
    t.orders.onecSale.done("Накладная в\u00a01С", "4772"),
  );
});

// Нажали «Создать накладную в 1С» и ждут её с открытым заказом (T62, круг 102).
describe("открытый заказ показывает готовую накладную сам", () => {
  const sale = { status: "queued", base: "main", number: "", posted: false, error: "" };
  const made = { ...sale, status: "done", number: "4771" };
  const paper = { id: 5, name: "Накладная 4771.pdf", kind: "waybill", added_by: "", added_at: AT };
  const link = () => document.querySelector('a[href*="/orders/7/files/5"]');
  const later = (ms: number) => act(async () => vi.advanceTimersByTimeAsync(ms));
  beforeEach(() => {
    vi.useFakeTimers();
    HTMLDialogElement.prototype.close = function () {
      this.open = false;
      setTimeout(() => this.dispatchEvent(new Event("close")));
    };
  });
  afterEach(() => void vi.useRealTimers());

  test("форма ложится в файлы без повторного открытия", async () => {
    await openOrder({ stage: "documents", onec_sale: sale });
    net.answers["/orders/7"] = { ...order, stage: "documents", onec_sale: made, files: [paper] };
    expect(link()).toBeNull();
    await later(16_000);
    expect(link()).not.toBeNull();
    // Дождались — заказ больше не спрашивает.
    net.answers["/orders/7"] = { ...order, stage: "documents", onec_sale: made, files: [] };
    await later(60_000);
    expect(link()).not.toBeNull();
  });

  test("начал действие — заказ под рукой не меняется", async () => {
    await openOrder({ onec_sale: sale, actions: ["upload"] });
    net.answers["/orders/7"] = { ...order, onec_sale: made, files: [paper] };
    const press = (label: string) =>
      act(async () =>
        [...document.querySelectorAll("button")]
          .filter((item) => (item.getAttribute("aria-label") ?? item.textContent) === label)
          .at(-1)!
          .click(),
      );
    await press(t.orders.actions.upload);
    expect(document.querySelectorAll("dialog")).toHaveLength(2);
    await later(60_000);
    expect(link()).toBeNull();
    await press(t.close);
    await later(16_000);
    expect(link()).not.toBeNull();
  });

  test("вкладка в фоне не спрашивает", async () => {
    await openOrder({ stage: "documents", onec_sale: sale });
    net.answers["/orders/7"] = { ...order, stage: "documents", onec_sale: made, files: [paper] };
    const hidden = vi.spyOn(document, "hidden", "get").mockReturnValue(true);
    await later(60_000);
    expect(link()).toBeNull();
    hidden.mockRestore();
    await later(16_000);
    expect(link()).not.toBeNull();
  });
});

test.each([
  ["reserve", { status: "queued" }, [], true],
  ["reserve", { status: "taken" }, [], true],
  ["documents", { status: "done" }, [], true], // создана, а форма ещё печатается
  ["documents", { status: "done" }, [{ kind: "waybill" }], false],
  ["documents", { status: "done" }, [{ kind: "invoice" }], true],
  ["documents", { status: "done" }, [{ kind: "waybill", outdated: true }], true], // исправляют
  ["documents", { status: "done", gone: true }, [], false],
  ["documents", { status: "failed" }, [], false],
  ["documents", null, [], false],
  ["draft", { status: "queued" }, [], false],
  ["cancelled", { status: "queued" }, [], false],
  ["closed", { status: "done" }, [], false],
  // Файл клиенту: «в очереди» и «отправляется» сменятся, остальное — итог.
  ["closed", null, [{ kind: "other", state: "queued" }], true],
  ["payment", null, [{ kind: "other", state: "pending" }], true],
  ["payment", null, [{ kind: "other", state: "sent" }], false],
  ["payment", null, [{ kind: "other", state: "failed" }], false],
])("заказ «%s», накладная %o, файлы %o: окно ждёт — %s", (stage, sale, files, expected) => {
  const row = { stage, files, onec_sale: null, onec_sale_second: null };
  expect(awaitsWork({ ...row, onec_sale: sale } as never)).toBe(expected);
  expect(awaitsWork({ ...row, onec_sale_second: sale } as never)).toBe(expected);
});

test.each([
  ["new", true],
  ["paid", false],
])("оплата заказа «%s»: предупреждение — %s", async (state, expected) => {
  const check = { state, method: "", by: "", at: AT, wait_until: null, amount: "10" };
  net.answers["/payments/order/7"] = { check, payments: [] };
  const { default: OrderPay } = await import("./sections/OrderPay");
  await at(createElement(OrderPay, { orderId: 7 }));
  expect(document.querySelector(".pay-state")).not.toBeNull();
  expect(shown("payments")).toBe(expected);
});

test.each([
  ["build", true],
  ["lists", true],
  ["industries", false],
])("«Прайс», %s: предупреждение о ценах — %s", async (view, expected) => {
  net.answers["/pricelists/setup"] = {
    ...{ industries: [], groups: [], price_types: [], names: {}, synced_at: null },
    ...{ can_edit: true, can_send: true, can_discount: true, can_history: true },
  };
  await open(["prices"], `prices/${view}`);
  expect(document.querySelector(".view-list, .views, nav")).not.toBeNull();
  expect(shown("prices")).toBe(expected);
});

// Экран, где решают по данным 1С, без этой строки снова молчал бы.
const SCREENS: [string, string][] = [
  ["Products", "products"],
  ["Prices", "prices"],
  ["PriceSendWindow", "prices"],
  ["Payments", "payments"],
  ["OrderPay", "payments"],
  ["OrderWindow", "stock"],
  ["OrderWindow", "waybill"],
  ["OrderWindow", "waybill_second"],
  ["OrderWindow", "bill"],
  ["Reports", "reports"],
  ["Campaigns", "auto"],
  ["ActPart", "act"],
  ["MyDay", "day"],
];
const sources = import.meta.glob("./sections/*.tsx", {
  query: "?raw",
  eager: true,
  import: "default",
}) as Record<string, string>;

test("каждый текст строки стоит на своём экране", () => {
  for (const [file, what] of SCREENS)
    expect(sources[`./sections/${file}.tsx`], `${file}: ${what}`).toMatch(
      new RegExp(`<Onec(Late|Line|SaleLine)\\s[^>]*what="${what}"`),
    );
  expect(new Set(SCREENS.map(([, what]) => what))).toEqual(new Set(Object.keys(t.onecLate.now)));
});
