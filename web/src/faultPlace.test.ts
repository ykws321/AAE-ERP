// Ошибка действия в окне стоит у своей кнопки (T62, круг 42). Раньше она вставала вверху окна:
// «Выберите отзыв клиента» — а сам отзыв и кнопка оставались ниже экрана.
import { act, createElement } from "react";
import type { ReactElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, test, vi } from "vitest";
import type { Me } from "./api";
import css from "./sections.css?raw";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const files = import.meta.glob<string>(["./sections/*.tsx", "./App.tsx", "./ui.tsx"], {
  query: "?raw",
  import: "default",
  eager: true,
});

// Начало окна берётся просмотром вперёд: иначе соседнее окно попадало в прошлое и не проверялось.
const windows = (text: string) => [
  ...text.matchAll(/<Modal\b(?:[^>]|=>)*?>\n(?=([\s\S]{0,900}))/g),
];

// Окна, где первой строкой стоит ошибка без «Повторить»: это ошибка действия, а не чтения.
function onTop(text: string): string[] {
  return windows(text)
    .map((match) => match[1].split("</Modal>")[0].split("\n").slice(0, 4))
    .flatMap((lines) => lines.filter((line) => /<ErrorLine(?![^>]*onRetry)/.test(line)));
}

// Действия, у которых нет своей строки ошибки: отказ сервера человек не увидит.
function silent(text: string): string[] {
  const asked = [...text.matchAll(/\b(?:send|step|run|onSend)\(\s*"([^"]*)"/g)].map((m) => m[1]);
  const direct = [...text.matchAll(/setFault\(\{ at: "([^"]*)"/g)].map((m) => m[1]);
  return [...new Set([...asked, ...direct])].filter((at) => !text.includes(`at="${at}"`));
}

describe("сторож места ошибки", () => {
  it("плохой вход пойман", () => {
    const bad =
      "<Modal title={x} wide>\n  {item && error && <ErrorLine text={error} />}\n  <p />\n";
    expect(onTop(bad)).toHaveLength(1);
    expect(onTop(`<Modal title={y}>\n  <p />\n</Modal>\n${bad}`)).toHaveLength(1);
    expect(onTop(bad.replace("error} />", "error} onRetry={retry} />"))).toEqual([]);
    expect(silent('void send("/owner", {});')).toEqual(["/owner"]);
    expect(silent('void send("/owner", {}); <FaultLine fault={fault} at="/owner" />')).toEqual([]);
  });

  it("ни в одном окне ошибка действия не стоит вверху", () => {
    const all = Object.entries(files);
    expect(all.reduce((sum, [, text]) => sum + windows(text).length, 0)).toBeGreaterThan(40);
    expect(all.flatMap(([file, text]) => onTop(text).map((line) => file + line))).toEqual([]);
  });

  it("у каждого действия окон с FaultLine есть своя строка ошибки", () => {
    const users = Object.entries(files).filter(([, text]) => /useState<Fault>/.test(text));
    expect(users.map(([file]) => file).sort()).toEqual([
      "./sections/AgentSkills.tsx",
      "./sections/Claims.tsx",
      "./sections/DealWindow.tsx",
      "./sections/Samples.tsx",
    ]);
    expect(users.flatMap(([file, text]) => silent(text).map((at) => file + at))).toEqual([]);
  });
});

const deal = {
  ...{ id: 4, funnel: "new_client", stage: "lead", result: "open", source: "", title: "" },
  ...{ client_id: 3, client: "Проба", city: "", owner_id: null, owner: "", facts: {} },
  ...{ tasks: [], events: [], due_at: null, overdue: false },
};
const sample = {
  ...{ id: 6, client: { id: 3, name: "Проба" }, status: "issued", owner: "Дана", note: "" },
  ...{ lines: [], tech_note: "", result: "", result_note: "" },
  ...{ created_at: "2026-12-01T10:00:00Z", issued_at: null, done_at: null },
};
const line = {
  ...{ id: 1, product_id: 2, name: "Проба товар", code: "001", unit: "кг", quantity: "20" },
  ...{ packs: "2", pack_label: "10 кг", price: null, amount: "0", manual: false, missing: false },
  ...{ stock: null, free: null },
};
const order = {
  ...{ id: 7, client_id: 3, client_name: "Проба", stage: "reserve", docs: "with", note: "" },
  ...{ price_type_id: null, deferral_days: 0, total: null, checks: [], files: [], history: [] },
  ...{ actions: ["missing"], lines_items: [line] },
};
let posts: string[] = [];
vi.mock("./api", async (load) => {
  const real = await load<typeof import("./api")>();
  return {
    ...real,
    postJson: (path: string) => {
      posts.push(path);
      return Promise.reject(new Error("нет связи"));
    },
    getJson: (path: string) => {
      if (path.endsWith("/deals/4")) return Promise.resolve(deal);
      if (path.endsWith("/deals/meta"))
        return Promise.resolve({
          funnels: [
            {
              code: "new_client",
              stages: [
                { code: "lead", hours: 1 },
                { code: "quality", hours: 1 },
              ],
            },
          ],
          ...{ facts: [], system_funnels: [], managers: [], people: [], reasons: ["price"] },
        });
      if (path.endsWith("/orders/setup")) return Promise.resolve({ price_types: [], reasons: [] });
      if (path.endsWith("/orders/7")) return Promise.resolve(order);
      return Promise.resolve([]);
    },
  };
});

const me = { menu: [], actions: ["samples.result"], role: "manager" } as unknown as Me;
let root: Root;
beforeEach(() => {
  posts = [];
  Element.prototype.scrollIntoView = () => undefined;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});
const show = (screen: ReactElement) => act(async () => root.render(screen));
const button = (label: string) =>
  [...document.querySelectorAll("button")].find((item) => item.textContent === label)!;
const errors = () => [...document.querySelectorAll(".error")];

test("«Записать отзыв» без выбора: строка стоит в форме отзыва, над кнопкой", async () => {
  const { SampleWindow } = await import("./sections/Samples");
  const props = { me, sampleId: 6, sample, onClose: () => undefined };
  await show(createElement(SampleWindow, props as never));
  await act(async () => button(t.samples.saveResult).click());
  expect(posts).toEqual([]);
  expect(errors().map((item) => item.textContent!.trim())).toEqual([t.errors.bad_result]);
  expect(errors()[0].nextElementSibling!.contains(button(t.samples.saveResult))).toBe(true);
});

test("окно сделки: отказ этапа стоит у этапов, отказ задачи — у задач", async () => {
  const { default: DealWindow } = await import("./sections/DealWindow");
  await show(createElement(DealWindow, { me, dealId: 4, onClose: () => undefined }));
  const part = () =>
    errors().map((item) => item.closest("section")!.querySelector("h3")!.innerHTML);
  await act(async () => document.querySelectorAll<HTMLElement>(".stage-step")[1].click());
  expect(posts.at(-1)).toContain("/stage");
  expect(part()).toEqual([t.deals.stage]);
  await act(async () =>
    document.querySelector(".task-add")!.dispatchEvent(new Event("submit", { bubbles: true })),
  );
  expect(posts.at(-1)).toContain("/tasks");
  expect(part()).toEqual([t.deals.tasks]);
});

test("строка заказа у склада: количество справа, отметка «Товара нет» последняя", async () => {
  const { default: OrderWindow } = await import("./sections/OrderWindow");
  await show(createElement(OrderWindow, { me, orderId: 7, onClose: () => undefined }));
  const row = document.querySelector(".order-lines.read .order-line")!;
  expect([...row.children].map((item) => item.className.split(" ").at(-1))).toEqual([
    "order-line-name",
    "order-line-qty",
    "link",
  ]);
  expect(row.lastElementChild!.textContent).toBe(t.orders.actions.markMissing);
  // На телефоне без цен количество встаёт в 1-й ряд, в правую колонку.
  expect(css.replace(/\s+/g, " ")).toContain(
    ".order-lines.read .order-line:not(:has(.order-line-price)) .order-line-qty { grid-row: 1; grid-column: 3; }",
  );
});
