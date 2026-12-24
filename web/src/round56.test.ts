// @vitest-environment jsdom
// Пояснение, которое жило в подсказке мыши, и отказ в зелёной полосе (T62, круг 56).
import { act, createElement } from "react";
import type { ComponentType } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "./api";
import type { Me } from "./api";
import type { Client } from "./types";
import ClientCard from "./sections/ClientCard";
import Documents from "./sections/Documents";
import OrdersPart from "./sections/OrdersPart";
import { expectedText } from "./deals";
import { errorText, t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let orders: Record<string, unknown> = {};
let merges: object[] = [];
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) =>
    Promise.resolve(
      path.includes("/orders/clients/")
        ? orders
        : path.endsWith("/library")
          ? page
          : path.endsWith("/merges")
            ? merges
            : [],
    ),
  // Файл «плохой.*» сервер не принимает.
  upload: (_path: string, file: File) =>
    file.name.startsWith("плохой")
      ? Promise.reject(new ApiError(422, "photo_bad"))
      : Promise.resolve({}),
}));
const page = { total: 0, items: [] };

let root: Root;
beforeEach(() => {
  Element.prototype.scrollIntoView = () => {};
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});
async function show<P extends object>(what: ComponentType<P>, props: P) {
  await act(async () => root.render(createElement(what, props)));
  await act(async () => {});
}
const text = () => document.body.textContent;

describe("заказы в карточке клиента", () => {
  const rhythm = { status: "active", days: 40, threshold_days: 30, interval_days: 20 };
  const base = {
    ...{ client_id: 3, client_name: "Кафе", terms: null, debt: "0.00", overdue: "0.00" },
    ...{
      overdue_orders: 0,
      free_limit: null,
      orders: [],
      orders_total: 0,
      frequent: [],
      rhythm: null,
    },
    ...{ can_terms: false, can_order: false },
  };
  const card = async (change: object) => {
    orders = { ...base, ...change };
    await show(OrdersPart, { clientId: 3, turn: 0, onOpen: () => {} });
  };

  it("долг и лимит объяснены на экране: на телефоне мыши нет", async () => {
    await card({ debt: "5000.00", free_limit: "1000.00" });
    expect(text()).toContain(t.orders.debtHint);
    expect(text()).toContain(t.orders.freeLimitHint);
  });

  it("без лимита экран говорит только про долг, без долга и лимита молчит", async () => {
    await card({ debt: "5000.00" });
    expect(text()).toContain(t.orders.debtHint);
    expect(text()).not.toContain(t.orders.freeLimitHint);
    await act(async () => root.unmount());
    root = createRoot(document.body.appendChild(document.createElement("div")));
    await card({});
    expect(text()).not.toContain(t.orders.debtHint);
  });

  it("клиент под риском: сколько дней без заказа — рядом с меткой", async () => {
    await card({ rhythm: { ...rhythm, status: "risk", expected_on: "2026-12-01" } });
    expect(text()).toContain(t.rhythm.days(40, 30));
  });

  it("день заказа прошёл: «ждали», а не «ждём» (круг 72)", async () => {
    await card({ rhythm: { ...rhythm, status: "risk", expected_on: "2026-12-01" } });
    expect(text()).toContain("ждали заказ 01.12.2026");
    await act(async () => root.unmount());
    root = createRoot(document.body.appendChild(document.createElement("div")));
    await card({ rhythm: { ...rhythm, expected_on: "2099-12-01" } });
    expect(text()).toContain("ждём заказ 01.12.2099");
    // Сегодня — ещё не опоздание.
    expect(expectedText("2026-12-24", "2026-12-24")).toBe("ждём заказ 24.12.2026");
    expect(expectedText("2026-12-23", "2026-12-24")).toBe("ждали заказ 23.12.2026");
    expect(t.orders.rhythmLine(null, "ждём заказ 1")).toBe("Ждём заказ 1");
  });

  it("клиент в своём ритме: про порог экран молчит", async () => {
    await card({ rhythm: { ...rhythm, expected_on: "2026-12-01" } });
    expect(text()).not.toContain(t.rhythm.days(40, 30));
  });
});

describe("загрузка в «Документы»", () => {
  const me = { menu: [], actions: ["library.edit"], role: "catalog_keeper" } as unknown as Me;
  const send = async (...names: string[]) => {
    await show(Documents, { me });
    const input = document.querySelector<HTMLInputElement>("input[type=file]")!;
    const files = names.map((name) => new File(["x"], name));
    Object.defineProperty(input, "files", { value: files, configurable: true });
    await act(async () => input.dispatchEvent(new Event("change", { bubbles: true })));
    await act(async () => {});
  };
  const alerts = () => [...document.querySelectorAll("[role=alert]")].map((x) => x.textContent);

  it("отказ — ошибка с именем файла, а не успех «Загружено файлов: 0»", async () => {
    await send("плохой.jpg");
    expect(alerts()).toEqual([
      expect.stringContaining(t.library.failed("плохой.jpg", errorText("photo_bad"))),
    ]);
    expect(text()).not.toContain(t.library.uploaded(0));
  });

  it("часть файлов вошла: видно и успех, и каждый отказ", async () => {
    await send("прайс.pdf", "плохой.jpg", "плохой.png");
    expect(document.querySelector("[role=status].ok-line")?.textContent).toBe(
      t.library.uploaded(1),
    );
    expect(alerts()).toHaveLength(2);
  });
});

it("срок задачи уходит на сервер по часам компании", () => {
  const [code] = Object.values(
    import.meta.glob<string>("./sections/DealWindow.tsx", {
      query: "?raw",
      import: "default",
      eager: true,
    }),
  );
  expect(code).toContain("due_at: fromLocalInput(due)");
  expect(code).not.toMatch(/new Date\(due\)/);
});

describe("слитые карточки", () => {
  const merge = { id: 1, name: "Кафе 2", city: "", created_at: "2026-12-01T10:00:00Z", auto: true };
  const client = { id: 3, name: "Кафе", contacts: [], mailing_consent: false } as unknown as Client;
  const card = async (rows: object[], canUndo = true) => {
    merges = rows;
    await show(ClientCard, {
      ...{
        me: { menu: [], actions: [] } as unknown as Me,
        frame: "panel" as const,
        client: { ...client },
      },
      ...{ canEdit: false, canUndo, onChange: () => {}, onClose: () => {} },
    });
    expect(text()).toContain("Кафе 2");
  };
  it("что сделает отмена, написано под списком", async () => {
    await card([{ ...merge, undone: false }]);
    expect(text()).toContain(t.clients.merges.hint);
  });
  it("отменять нечего или нельзя — пояснения нет", async () => {
    await card([{ ...merge, undone: true }]);
    expect(text()).not.toContain(t.clients.merges.hint);
    await card([{ ...merge, undone: false }], false);
    expect(text()).not.toContain(t.clients.merges.hint);
  });
});
