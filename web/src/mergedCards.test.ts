// @vitest-environment jsdom
// Круг 82 (T62): 2 карточки стали 1. Прежнее слияние отменяют после того, с которым оно пришло.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { actStatus } from "./acts";
import type { Me } from "./api";
import { OpenClient } from "./nav";
import { t } from "./strings";
import type { ClientAct } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const merge = (id: number, name: string, extra: object) => ({
  ...{ id, name, city: "", created_at: "2026-12-24T07:00:00Z", auto: false, by: "", reasons: [] },
  ...{ undone: false, ...extra },
});
const merges = [
  merge(3, "ИП Колос", { first: "" }),
  merge(2, "Колос цех", { first: "ИП Колос" }),
  merge(1, "Колос", { undone: true, first: "ИП Колос", back: 5 }),
  merge(4, "Колосок", { undone: true, first: "" }),
];
const figures = {
  ...{ terms: null, rhythm: null, debt: "0", overdue: "0", overdue_orders: 0 },
  ...{ free_limit: null, can_terms: false, can_order: true },
};
// Заметку пишут и из переписки: ссылка в ней открывается так же (T77).
const NOTE = "Сайт https://aae.kz, склад на Абая";
let root: Root;
let sent: string[];
let read: string[];
let opened: number[];

beforeEach(() => {
  [sent, read, opened] = [[], [], []];
  Element.prototype.scrollIntoView = () => undefined;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  vi.stubGlobal("fetch", async (path: string, options?: RequestInit) => {
    if (options?.method === "POST") sent.push(path);
    else read.push(path.replace("/api/v1", ""));
    // Ссылка помнит номер 9, а карточку слили с карточкой 7: сервер отдаёт общую.
    const url = path.replace("/api/v1", "").split("?")[0];
    const common = {
      ...{ id: 7, name: "Общая карточка", contacts: [], note: NOTE, bin: "1" },
      ...{ city: "Алматы", address: "Абая, 5", email: "zakup@aae.example", site: "aae.kz" },
    };
    const answers: Record<string, unknown> = {
      ...{ "/clients/7/merges": merges, "/clients/9": common, "/clients/7": common },
      "/orders/clients/7": { ...figures, orders: [], orders_total: 0, client_name: "Кафе" },
      "/orders/clients/7/sales": { years: [], count: 0, rows: [], more: false, linked: true },
      "/clients/7/act-state": { in_onec: true, items: [] },
      "/agent/clients/7/profile": { facts: [], state: "" },
    };
    return new Response(JSON.stringify(answers[url] ?? []), {
      headers: { "content-type": "application/json" },
    });
  });
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

async function open(actions: string[]) {
  const { default: ClientWindow } = await import("./sections/ClientWindow");
  const me = { id: 1, role: "sales_head", menu: ["clients", "orders"], actions } as unknown as Me;
  await act(async () =>
    root.render(
      createElement(
        OpenClient.Provider,
        { value: (id: number) => void opened.push(id) },
        createElement(ClientWindow, { me, clientId: 9, onClose: () => undefined }),
      ),
    ),
  );
  await act(async () => new Promise((done) => setTimeout(done, 20)));
}
const rows = () =>
  [...document.querySelectorAll(".merges li")]
    .filter((row) => merges.some((item) => row.querySelector("b")?.textContent === item.name))
    .map((row) => [
      row.querySelector("b")?.textContent,
      row.querySelector("button")?.textContent ?? row.querySelector("small.muted")?.textContent,
    ]);

test("кнопка отмены стоит у слияния, которое можно отменить, у остальных — что сделать раньше", async () => {
  await open(["clients.merge", "clients.act"]);
  expect(document.body.textContent).toContain("Общая карточка");
  const note = document.querySelector("p.note")!;
  expect([note.textContent, note.querySelector("a")?.href]).toEqual([NOTE, "https://aae.kz/"]);
  // Адрес, почту и сайт открывают нажатием, а БИН — не ссылка (T62, круг 84).
  const facts = [...document.querySelectorAll<HTMLAnchorElement>(".facts a")];
  expect(facts.map((link) => [link.textContent, decodeURIComponent(link.href)])).toEqual([
    ["Абая, 5", "https://www.google.com/maps/search/?api=1&query=Алматы, Абая, 5"],
    ["zakup@aae.example", "mailto:zakup@aae.example"],
    ["aae.kz", "https://aae.kz/"],
  ]);
  // Сайт — в новой вкладке, почта — в своей программе.
  expect(facts.map((link) => link.target)).toEqual(["_blank", "", "_blank"]);
  expect(rows()).toEqual([
    ["ИП Колос", t.clients.merges.undo],
    ["Колос цех", t.clients.merges.later("ИП Колос")],
    ["Колос", "Колос"], // отменено: имя открывает вернувшуюся карточку
    ["Колосок", undefined], // отменено, а карточку потом удалили
  ]);
  expect(document.querySelectorAll(".merges li small.muted")).toHaveLength(1);
  // Подсказка стоит под именем своей карточки: сбоку она сжимала имя на телефоне до 2 слов.
  expect(document.querySelector(".merges li small.muted")!.parentElement!.tagName).toBe("SPAN");
  const undo = document.querySelector<HTMLButtonElement>(".merges li button")!;
  read = [];
  await act(async () => undo.click());
  await act(async () => new Promise((done) => setTimeout(done, 20)));
  expect(sent).toEqual(["/api/v1/clients/merges/3/undo"]);
  // Экран говорит, что стало с карточкой, и перечитывает то, что к ней вернулось.
  expect(document.querySelector(".ok-line")!.textContent).toBe(t.clients.merges.back("ИП Колос"));
  const again = read.map((path) => path.split("?")[0]);
  for (const part of ["act-state", "merges"]) expect(again).toContain(`/clients/7/${part}`);
  expect(again).toContain("/agent/clients/7/profile");
  for (const part of ["", "/sales"]) expect(again).toContain(`/orders/clients/7${part}`);
});

test("имя вернувшейся карточки открывает её", async () => {
  await open([]);
  const link = document.querySelector<HTMLButtonElement>(".merges li button.client-name")!;
  await act(async () => link.click());
  expect(opened).toEqual([5]);
});

test("тот, кто слияния не отменяет, не видит ни кнопки, ни подсказки к ней", async () => {
  await open([]);
  expect(rows().map((row) => row[1])).toEqual([undefined, undefined, "Колос", undefined]);
});

test("акт закрытой карточки называет причину и следующий шаг", () => {
  const act = { status: "failed", error: "cards_merged", number: "" } as ClientAct;
  expect(actStatus(act)).toBe("не сформирован: карточки клиента слили, запросите акт заново");
});
