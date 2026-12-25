// @vitest-environment jsdom
// Счёт на оплату создаёт 1С (T88): кнопка в заказе, что видно, пока файла нет, и главный шаг.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import type { Me } from "./api";
import { orderFound } from "./find";
import { OnecSince } from "./nav";
import { awaitsWork, billOnTheWay, hasPapers, mainAction, onecBillText } from "./orders";
import { t } from "./strings";
import type { Order, OrderRow } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const net = vi.hoisted(() => ({
  answers: {} as Record<string, unknown>,
  posts: [] as string[],
  after: {} as unknown,
}));

vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (url: string) => {
    const found = Object.keys(net.answers).find((part) => url.includes(part));
    return found ? Promise.resolve(net.answers[found]) : new Promise(() => undefined);
  },
  postJson: (url: string) => {
    net.posts.push(url);
    return Promise.resolve(net.after);
  },
}));

const b = t.orders.onecBill;
const NOW = new Date("2026-12-25T06:00:00Z");
const bill = {
  ...{ base: "main", status: "queued", number: "", posted: false, error: "", error_text: "" },
  ...{ created_at: "2026-12-25T05:58:00Z", done_at: null as string | null },
};
const made = { ...bill, status: "done", number: "15", done_at: "2026-12-25T05:59:00Z" };
const paper = {
  ...{ id: 5, name: "Счёт на оплату 15.pdf", kind: "invoice", added_by: "", sent_by: "" },
  ...{ added_at: "2026-12-25T06:00:00Z", sent_at: null, state: "", outdated: false },
};
const old = { ...paper, id: 4, outdated: true };
const order = {
  ...{ id: 7, client_id: 3, client_name: "Проба", stage: "reserve", docs: "with", note: "" },
  ...{ price_type_id: null, deferral_days: 0, files: [], history: [], total: "800.00" },
  ...{ checks: [], stock_at: null, lines_items: [], actions: [], paid_at: null },
  ...{ onec_sale: null, onec_sale_second: null, onec_bill: null as object | null },
  ...{ updated_at: "2026-12-25T05:00:00Z", created_at: "2026-12-25T05:00:00Z", ship_to: "" },
};
const row = (extra: object) => ({ ...order, ...extra }) as unknown as Order;

beforeEach(() => void vi.useFakeTimers({ now: NOW }));
afterEach(() => void vi.useRealTimers());

test.each([
  ["счёта не просили", { onec_bill: null }, "", false],
  ["ждёт обмена", { onec_bill: bill }, b.queued, true],
  ["1С создаёт", { onec_bill: { ...bill, status: "taken" } }, b.taken, true],
  ["создан, файла ещё нет", { onec_bill: made }, b.done("15"), true],
  ["файл в заказе", { onec_bill: made, files: [paper] }, "", false],
  // Новый счёт печатается, а рядом лежит прежний: его за новый не принимаем.
  ["рядом прежний счёт", { onec_bill: made, files: [old] }, b.done("15"), true],
  [
    "файл не пришёл за 15 минут",
    { onec_bill: { ...made, done_at: "2026-12-25T05:44:00Z" } },
    b.lost("15"),
    true,
  ],
  [
    "14 минут — ещё ждём",
    { onec_bill: { ...made, done_at: "2026-12-25T05:46:00Z" } },
    b.done("15"),
    true,
  ],
  ["состав сменили до печати", { onec_bill: { ...made, old: true } }, b.old("15"), false],
  // Файл сам говорит «На прежний состав заказа».
  ["прежний счёт с файлом", { onec_bill: { ...made, old: true }, files: [old] }, "", false],
  [
    "нет банка",
    { onec_bill: { ...bill, status: "failed", error: "no_bank_account" } },
    b.failed(b.reasons.no_bank_account),
    false,
  ],
  [
    "отказ, общий с накладной",
    { onec_bill: { ...bill, status: "failed", error: "no_contract" } },
    b.failed(t.orders.onecSale.reasons.no_contract),
    false,
  ],
  [
    "незнакомый отказ",
    { onec_bill: { ...bill, status: "failed", error: "new_code" } },
    b.failed(t.orders.onecSale.reasons.onec_refused),
    false,
  ],
  ["клиент заплатил", { onec_bill: made, paid_at: "2026-12-25T05:59:30Z" }, "", false],
  ["заказ отменён", { onec_bill: bill, stage: "cancelled" }, "", false],
  ["заказ в черновике", { onec_bill: bill, stage: "draft" }, "", false],
])("%s", (_, extra, text, waits) => {
  expect(onecBillText(row(extra))).toBe(text);
  expect(awaitsWork(row(extra))).toBe(waits);
});

test("предоплата начинает со счёта, отсрочка — с накладной", () => {
  const both = ["onec_sale", "onec_bill", "cancel"];
  expect(mainAction("reserve", both)).toBe("onec_bill");
  expect(mainAction("reserve", both, true)).toBe("onec_sale");
  expect(mainAction("reserve", ["onec_bill"], true)).toBe("onec_bill");
  expect(mainAction("reserve", ["upload", ...both])).toBe("upload");
  // Дальше главный — шаг этапа: счёт на этапе оплаты стоит в меню.
  expect(mainAction("payment", ["pay", ...both])).toBe("pay");
  expect(mainAction("documents", both)).toBe(null);
});

test.each([
  ["queued", true, false],
  ["taken", true, true],
  ["done", false, true],
  ["failed", false, false],
])("счёт «%s»: в пути — %s, правка состава его обесценит — %s", (status, way, papers) => {
  expect(billOnTheWay(row({ onec_bill: { ...bill, status } }))).toBe(way);
  expect(hasPapers(row({ onec_bill: { ...bill, status } }))).toBe(papers);
});

test("«Найти» называет счёт, по номеру которого нашёл заказ", () => {
  const found = orderFound({ ...order, bill: "00000000015" } as unknown as OrderRow, "15");
  expect(found.note).toContain(t.payments.bill("00000000015"));
  expect(orderFound(order as unknown as OrderRow, "7").note).not.toContain("Счёт");
});

describe("окно заказа", () => {
  let root: Root;
  const later = (ms: number) => act(async () => vi.advanceTimersByTimeAsync(ms));
  const buttons = () => [...document.querySelectorAll<HTMLButtonElement>("button")];
  const button = (label: string) => buttons().find((item) => item.textContent === label);
  const main = () => document.querySelector(".order-actions button.primary")?.textContent;
  const says = (text: string) => document.body.textContent!.includes(text);

  beforeEach(() => {
    vi.stubGlobal(
      "ResizeObserver",
      class {
        observe() {}
        disconnect() {}
      },
    );
    Element.prototype.scrollIntoView = () => undefined;
    HTMLDialogElement.prototype.showModal = function () {
      this.open = true;
    };
    HTMLDialogElement.prototype.close = function () {
      this.open = false;
    };
    Object.assign(net, { answers: {}, posts: [], after: {} });
    root = createRoot(document.body.appendChild(document.createElement("div")));
  });
  afterEach(async () => {
    await act(async () => root.unmount());
    document.body.innerHTML = "";
    vi.unstubAllGlobals();
  });

  async function open(extra: object, since: string | null = null) {
    net.answers["/orders/7"] = { ...order, ...extra };
    net.answers["/orders/setup"] = { price_types: [], reasons: [] };
    const { default: OrderWindow } = await import("./sections/OrderWindow");
    const me = { menu: ["orders"], actions: [], role: "manager" } as unknown as Me;
    const view = createElement(OrderWindow, { me, orderId: 7, onClose: () => undefined });
    await act(async () => root.render(createElement(OnecSince.Provider, { value: since }, view)));
    await later(50);
  }

  test("1 нажатие просит счёт, готовый файл приходит сам", async () => {
    await open({ actions: ["onec_bill", "onec_sale"] });
    expect(main()).toBe(t.orders.actions.onec_bill);
    const waits = { ...order, onec_bill: bill, actions: ["onec_sale"] };
    net.after = waits;
    net.answers["/orders/7"] = waits;
    await act(async () => button(t.orders.actions.onec_bill)!.click());
    await later(50);
    expect(net.posts.map((url) => url.split("/v1")[1])).toEqual(["/orders/7/onec-bill"]);
    expect(says(b.queued)).toBe(true);
    // Пока счёт в пути, накладная не становится главной кнопкой: клиент ещё не заплатил.
    expect(main()).not.toBe(t.orders.actions.onec_sale);
    net.answers["/orders/7"] = { ...waits, stage: "documents", onec_bill: made, files: [paper] };
    await later(16_000);
    expect(document.querySelector('a[href*="/orders/7/files/5"]')).not.toBeNull();
    expect(says(b.queued) || says(b.done("15"))).toBe(false);
  });

  test("у отсрочки накладная остаётся главной, пока счёт в пути", async () => {
    await open({ deferral_days: 14, onec_bill: bill, actions: ["onec_sale"] });
    expect(main()).toBe(t.orders.actions.onec_sale);
  });

  test("обмен стоит — «до 5 минут» не обещаем", async () => {
    await open({ onec_bill: bill }, "2026-12-25T01:00:00Z");
    expect(says(t.onecLate.now.bill)).toBe(true);
    expect(says(b.queued)).toBe(false);
  });

  test("отказ виден вместе со словами 1С", async () => {
    const refused = {
      ...bill,
      status: "failed",
      error: "no_bank_account",
      error_text: "Нет счёта",
    };
    await open({ onec_bill: refused, actions: ["onec_bill"] });
    expect(says(b.failed(b.reasons.no_bank_account))).toBe(true);
    expect(says("Нет счёта")).toBe(true);
    expect(button(t.orders.actions.onec_bill)).toBeDefined();
  });
});
