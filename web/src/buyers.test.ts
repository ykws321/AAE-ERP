// Покупатели 1С без карточки (T72): связать с карточкой, создать её, отложить и вернуть.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Me } from "./api";
import { StartView } from "./nav";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const b = t.buyers;
const PLACE = "/clients/buyers";
let root: Root;
let posts: { path: string; body: unknown }[];
let reads: Record<string, unknown>;
let answers: Record<string, { status?: number; body: unknown }>;

const card = (id: number, name: string, more = {}) => ({
  ...{ id, name, city: "Алматы", activity: "", status: "active", status_text: "", bin: "" },
  ...{ contact_person: "", address: "", email: "", site: "", note: "", manager_name: "" },
  ...{ last_contact_on: null, next_contact_on: null, next_step: "", task_status: "" },
  ...{ contacts: [], lead: false, rhythm: null, owner_name: "", ...more },
});
const buyer = (id: number, more = {}) => ({
  ...{ id, name: `Покупатель ${id}`, bin: "", sum: "1500000.00", sales: 3 },
  ...{ last_on: "2026-12-20", cards: [], ...more },
});
const page = (...items: object[]) => ({ total: items.length, items });
const text = () => document.body.textContent ?? "";
const wait = (ms = 5) => act(async () => new Promise((done) => setTimeout(done, ms)));
const buttons = (name: string) =>
  [...document.querySelectorAll("button")].filter((item) => item.textContent?.trim() === name);
const press = async (name: string, at = 0) => {
  expect(buttons(name)[at], name).toBeTruthy();
  act(() => buttons(name)[at].click());
  await wait();
};
const type = async (field: HTMLInputElement, value: string) => {
  const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
  act(() => {
    set?.call(field, value);
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await wait(450);
};

beforeEach(() => {
  [posts, reads, answers] = [[], {}, {}];
  HTMLDialogElement.prototype.showModal = function open() {
    this.setAttribute("open", "");
  };
  HTMLDialogElement.prototype.close = function close() {
    this.removeAttribute("open");
    this.dispatchEvent(new Event("close"));
  };
  Element.prototype.scrollIntoView = () => undefined;
  vi.stubGlobal("fetch", async (path: string, options?: RequestInit) => {
    const place = path.replace("/api/v1", "").split("?")[0];
    const headers = { "content-type": "application/json" };
    if (options?.method !== "POST")
      return new Response(JSON.stringify(reads[place] ?? { total: 0, items: [], cities: [] }), {
        headers,
      });
    posts.push({ path: place, body: JSON.parse(String(options.body ?? "{}")) });
    const { status = 200, body = { ok: true } } = answers[place] ?? {};
    return new Response(JSON.stringify(body), { headers, status });
  });
  document.body.innerHTML = '<div id="root"></div>';
  root = createRoot(document.getElementById("root") as HTMLElement);
});
afterEach(() => {
  act(() => root.unmount());
  vi.unstubAllGlobals();
});

async function open(onClose: (changed: boolean) => void = () => undefined) {
  const { default: Buyers } = await import("./sections/Buyers");
  const me = { actions: ["clients.manager"] } as unknown as Me;
  act(() => root.render(createElement(Buyers, { me, onClose })));
  await wait(20);
}

test("строка: сумма, БИН, продажи и похожая карточка с причиной", async () => {
  const cafe = card(7, "Кафе «Арай»", { bin: "123456789013", owner_name: "Айгерим" });
  reads[PLACE] = page(
    buyer(1, { bin: "990140000384", cards: [{ reason: "same_name", client: cafe }] }),
    buyer(2),
  );
  await open();
  const [first, second] = [...document.querySelectorAll(".pairs > li")].map(
    (row) => row.textContent ?? "",
  );
  expect(text()).toContain(b.left(2));
  expect(first).toContain("1 500 000 ₸".replaceAll(" ", "\u00a0"));
  for (const part of [b.bin("990140000384"), b.sales(3), b.last("20.12.2026")])
    expect(first).toContain(part);
  for (const part of [t.pairReasons.same_name, "Алматы", t.clients.noPhone, "Айгерим"])
    expect(first).toContain(part);
  expect(first).toContain(b.bin("123456789013"));
  expect(second).not.toContain("БИН");
  expect(buttons(b.same)).toHaveLength(1);
});

test("«Это он» связывает, «Вернуть» снимает связь, число меняется сразу", async () => {
  reads[PLACE] = page(
    buyer(1, { cards: [{ reason: "similar_name", client: card(7, "Кафе") }] }),
    buyer(2),
  );
  const closed: boolean[] = [];
  await open((changed) => closed.push(changed));
  await press(b.same);
  expect(posts).toEqual([{ path: `${PLACE}/1`, body: { client_id: 7 } }]);
  expect(text()).toContain(b.linked("Покупатель 1", "Кафе"));
  expect(text()).toContain(b.left(1));
  await press(t.undo.back);
  expect(posts[1].path).toBe(`${PLACE}/1/reopen`);
  expect(text()).toContain(b.left(2));
  expect(buttons(b.same)).toHaveLength(1);
  act(() => document.querySelector<HTMLButtonElement>(`button[aria-label="${t.close}"]`)?.click());
  expect(closed).toEqual([true]); // список клиентов читается заново
});

test("«Карточка не нужна» закрывает строку, отказ стоит у своей строки", async () => {
  reads[PLACE] = page(buyer(1), buyer(2));
  answers[`${PLACE}/2`] = { status: 409, body: { error: "buyer_closed" } };
  await open();
  await press(b.skip);
  expect(posts[0]).toEqual({ path: `${PLACE}/1`, body: { client_id: null } });
  expect(text()).toContain(b.skipped("Покупатель 1"));
  await press(b.skip); // у первой строки кнопок уже нет: это вторая
  const second = document.querySelectorAll(".pairs > li")[1];
  expect(second.textContent).toContain(t.errors.buyer_closed);
  expect(text()).toContain(b.left(1));
});

test("«Выбрать карточку»: поиск клиента и связь", async () => {
  reads[PLACE] = page(buyer(1));
  reads["/clients/pick"] = [{ id: 9, name: "Пекарня", city: "Астана" }];
  await open();
  await press(b.pick);
  expect(text()).toContain(b.pickTitle("Покупатель 1"));
  await type(document.querySelector("input[type=search]") as HTMLInputElement, "пек");
  act(() => document.querySelector<HTMLButtonElement>(".order-found button")?.click());
  await wait();
  expect(posts).toEqual([{ path: `${PLACE}/1`, body: { client_id: 9 } }]);
  expect(text()).toContain(b.linked("Покупатель 1", "Пекарня"));
  expect(document.querySelector(".order-found")).toBeNull(); // окно выбора закрылось
});

test("«Создать карточку»: название и БИН уже в форме, «Вернуть» нет", async () => {
  reads[PLACE] = page(buyer(1, { bin: "990140000384" }));
  answers["/clients"] = { body: card(11, "Покупатель 1", { bin: "990140000384" }) };
  await open();
  await press(b.create);
  const form = document.querySelector("form.card-form") as HTMLFormElement;
  const values = [...form.querySelectorAll("input")].map((field) => field.value);
  expect(values).toContain("Покупатель 1");
  expect(values).toContain("990140000384");
  act(() => form.requestSubmit());
  await wait(20);
  expect(posts.map((row) => row.path)).toEqual(["/clients", `${PLACE}/1`]);
  expect(posts[0].body).toMatchObject({ bin: "990140000384", status: "active" });
  expect(posts[1].body).toEqual({ client_id: 11 });
  expect(text()).toContain(b.linked("Покупатель 1", "Покупатель 1"));
  expect(buttons(t.undo.back)).toHaveLength(0);
});

test("пустой список говорит, что всё связано", async () => {
  reads[PLACE] = page();
  await open();
  expect(text()).toContain(b.empty);
});

test.each([
  [["clients.merge"], 12, true],
  [["clients.merge"], 0, false],
  [["clients.pairs"], 12, false],
])("кнопка в «Клиентах»: права %s, покупателей %s", async (actions, total, shown) => {
  reads[PLACE] = { total, items: [] };
  const { default: Clients } = await import("./sections/Clients");
  const me = { actions: ["clients.edit", ...actions], menu: ["clients"] } as unknown as Me;
  act(() => root.render(createElement(StartView, { value: "" }, createElement(Clients, { me }))));
  await wait(30);
  const menu = document.querySelector<HTMLButtonElement>(`button[aria-haspopup]`);
  if (menu) act(() => menu.click());
  await wait();
  expect(text().includes(b.button(12))).toBe(shown);
});

test.each([
  ["buyers", ["clients.merge"], b.title],
  ["buyers", ["clients.edit"], ""],
  ["pairs", ["clients.pairs"], t.pairs.title],
  ["pairs", ["clients.merge"], ""],
  ["", ["clients.merge", "clients.pairs"], ""],
])("плитка «Качества данных» открывает окно: %s, права %s", async (start, actions, title) => {
  reads[PLACE] = page(buyer(1));
  const { default: Clients } = await import("./sections/Clients");
  const me = { actions, menu: ["clients"] } as unknown as Me;
  const screen = createElement(StartView, { value: start }, createElement(Clients, { me }));
  act(() => root.render(screen));
  await wait(30);
  expect(document.querySelector("dialog h2")?.textContent ?? "").toBe(title);
});

test.each([
  ["no_price", ["catalog.substitutes"], "no_price"],
  ["list", ["catalog.substitutes"], ""],
  ["no_price", [], null],
])("«Товары» с отбором: начало %s, права %s", async (start, actions, value) => {
  const asked: string[] = [];
  const answer = fetch;
  vi.stubGlobal("fetch", (path: string, options?: RequestInit) => {
    // Число у вкладки «Пары товаров» экран спрашивает отдельно (T62, круг 79).
    if (path.includes("/products")) asked.push(path);
    return answer(path, options);
  });
  reads["/products"] = { total: 0, items: [], price_types: [], stock_state: "none" };
  const { default: Products } = await import("./sections/Products");
  const me = { actions, menu: ["products"] } as unknown as Me;
  const screen = createElement(StartView, { value: start }, createElement(Products, { me }));
  act(() => root.render(screen));
  await wait(20);
  const field = document.querySelector<HTMLSelectElement>("select");
  expect(field?.value ?? null).toBe(value);
  const lack = (path?: string) => new URL(path ?? "", "http://x").searchParams.get("lack") ?? "";
  expect(lack(asked.at(-1))).toBe(value ?? "");
  expect(text()).toContain(value ? t.products.nothingFound : t.products.empty);
  if (!field) return;
  act(() => {
    field.value = "no_pack";
    field.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await wait(20);
  expect(lack(asked.at(-1))).toBe("no_pack");
});
