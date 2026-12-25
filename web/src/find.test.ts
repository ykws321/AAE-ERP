// @vitest-environment jsdom
// Общий поиск (T62, круг 100): из любого раздела к записи. До него человек сначала выбирал раздел,
// а номер из звонка мог быть и клиентом, и заказом, и претензией.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Me } from "./api";
import App from "./App";
import { clientFound, findable, orderFound } from "./find";
import { t } from "./strings";
import type { Client, OrderRow } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

type Asked = { url: string; q: unknown; limit: unknown };
const net = vi.hoisted(() => ({
  menu: [] as string[],
  actions: [] as string[],
  asked: [] as Asked[],
  answers: {} as Record<string, unknown>,
}));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  fetchMe: () =>
    Promise.resolve({
      ...{ id: 1, email: "a@example.kz", role: "manager", menu: net.menu },
      actions: net.actions,
    } as unknown as Me),
  getJson: (url: string, query: Record<string, unknown> = {}) => {
    if (query.q) net.asked.push({ url, q: query.q, limit: query.limit });
    const answer = net.answers[url];
    if (!answer) return new Promise(() => undefined);
    return answer instanceof Error ? Promise.reject(answer) : Promise.resolve(answer);
  },
}));
vi.mock("./sections/OrderWindow", () => ({
  default: (props: { orderId: number }) =>
    createElement("section", { className: "fake-order" }, String(props.orderId)),
}));
vi.mock("./sections/MyDay", () => ({ default: () => createElement("p", null, "день") }));

const CLIENT = {
  ...{ id: 5, name: "Кафе «Проба»", city: "Алматы", manager_name: "Айгерим" },
  contacts: [
    { name: "", phone: "+77000000001", is_primary: true },
    { name: "Айна, директор", phone: "+77000004455", is_primary: false },
  ],
};
const ORDER = {
  ...{ id: 327, client_name: "Кафе «Проба»", stage: "payment", total: "36250.00" },
  ...{ created_at: "2026-12-24T04:33:00Z", ship_to: "Алматы, ул. Абая 5", left_sum: null },
};
const page = (...items: object[]) => ({ items, total: items.length, counts: {} });

let root: Root;
const settle = (ms = 40) => act(() => new Promise((done) => setTimeout(done, ms)));
const all = (path: string) => [...document.querySelectorAll<HTMLElement>(path)];
const field = () => document.querySelector<HTMLInputElement>(".find input")!;
const plain = (item: Element) => item.textContent!.replace(/\u00a0/g, " ");

async function start(...menu: string[]) {
  net.menu = menu;
  window.history.pushState(null, "", "/#/my_day");
  root = createRoot(document.body.appendChild(document.createElement("div")));
  await act(async () => root.render(createElement(App)));
  await settle();
}
const press = (code: string, more: object = {}) =>
  act(async () => {
    const init = { ...{ key: code, code, bubbles: true, cancelable: true }, ...more };
    document.activeElement!.dispatchEvent(new KeyboardEvent("keydown", init));
  });
async function open() {
  await press("KeyK", { ctrlKey: true });
  await settle();
}
async function type(text: string, wait = 400) {
  await act(async () => {
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
    set.call(field(), text);
    field().dispatchEvent(new Event("input", { bubbles: true }));
  });
  await settle(wait);
}

beforeEach(() => {
  net.asked = [];
  net.actions = [];
  net.answers = {
    "/api/v1/clients": page(CLIENT),
    "/api/v1/orders/list": page(ORDER),
  };
  Element.prototype.scrollIntoView = () => undefined;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
    setTimeout(() => this.dispatchEvent(new Event("close")));
  };
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

test("спрашивает только разделы из меню человека", async () => {
  await start("my_day", "orders", "reports");
  await open();
  expect(all(".find-hints li").map(plain)).toEqual([
    "Заказ — по номеру, клиенту, номеру накладной 1С.",
  ]);
  // Склад сумм не видит: поиск по сумме обещан тому, у кого она работает.
  expect(document.querySelector(".find-hints")!.textContent).not.toContain("сумме");
  await type("проба");
  expect(net.asked).toEqual([{ url: "/api/v1/orders/list", q: "проба", limit: 5 }]);
});

test("искать нечего — кнопки и сочетания нет", async () => {
  await start("my_day", "reports");
  expect(findable(net.menu)).toEqual([]);
  expect(all(".rail-find, .topbar-find")).toEqual([]);
  await open();
  expect(field()).toBeNull();
});

test("Ctrl+K открывает поиск, Enter — первую запись поверх раздела", async () => {
  await start("my_day", "clients", "orders");
  await open();
  await type("327");
  // Курсор уже в поле, и на телефоне: здесь только набирают.
  expect(document.activeElement).toBe(field());
  // Короткое число — номер заказа: он выше клиента, в чьём телефоне есть эти цифры.
  expect(all(".find h3").map(plain)).toEqual(["Заказы", "Клиенты"]);
  expect(all(".find li").map(plain)[0]).toMatch(/^Заказ № 327 · Кафе «Проба».*36 250 ₸/);
  field().focus();
  await press("Enter");
  await settle();
  expect(all(".fake-order").map(plain)).toEqual(["327"]);
  expect(field()).toBeNull();
  expect(window.location.hash).toMatch(/^#\/my_day/);
});

test("имя: первым стоит клиент с телефоном и менеджером", async () => {
  await start("my_day", "clients", "orders");
  await open();
  await type("проба");
  expect(all(".find h3").map(plain)).toEqual(["Клиенты", "Заказы"]);
  expect(plain(all(".find li")[0])).toBe("Кафе «Проба»+7 700 000 00 01 · Алматы · Айгерим");
});

test("Enter раньше ответа: фокус встаёт на первую строку, когда она пришла", async () => {
  await start("my_day", "clients", "orders");
  await open();
  await type("проба", 20);
  field().focus();
  await press("Enter");
  expect(all(".fake-order")).toEqual([]);
  await settle(400);
  expect(document.activeElement).toBe(all(".find li button")[0]);
});

test("стрелки ведут по строкам и возвращают в поле", async () => {
  await start("my_day", "clients", "orders");
  await open();
  await type("проба");
  const rows = all(".find li button");
  field().focus();
  await press("ArrowDown");
  expect(document.activeElement).toBe(rows[0]);
  await press("ArrowDown");
  await press("ArrowDown");
  expect(document.activeElement).toBe(rows[1]);
  await press("ArrowUp");
  await press("ArrowUp");
  expect(document.activeElement).toBe(field());
});

test("1 раздел не ответил: найденное видно, о нём сказано", async () => {
  net.answers["/api/v1/orders/list"] = new Error("нет ответа");
  await start("my_day", "clients", "orders");
  await open();
  await type("проба");
  expect(all(".find h3").map(plain)).toEqual(["Клиенты"]);
  expect(plain(document.querySelector(".find")!)).toContain(t.find.silent(["Заказы"]));
});

test("не ответил ни один раздел — это ошибка, а не «ничего не нашлось»", async () => {
  net.answers = {
    "/api/v1/clients": new Error("нет ответа"),
    "/api/v1/orders/list": new Error("нет ответа"),
  };
  await start("my_day", "clients", "orders");
  await open();
  await type("проба");
  expect(all(".find [role=alert]")).toHaveLength(1);
  expect(all(".find section")).toEqual([]);
  expect(plain(document.querySelector(".find")!)).not.toContain(t.find.silent([]).slice(0, 12));
  expect(plain(document.querySelector(".find")!)).not.toContain(t.find.none);
});

test("«Показать все» открывает список раздела с тем же текстом, даже если он уже на экране", async () => {
  net.answers["/api/v1/clients"] = { ...page(CLIENT), total: 40 };
  await start("my_day", "clients");
  await open();
  await type("проба");
  const link = () => all(".find .link")[0];
  expect(plain(link())).toBe("Показать все: 40");
  await act(async () => link().click());
  await settle(400);
  expect(window.location.hash).toMatch(/^#\/clients\/list/);
  const list = () => document.querySelector<HTMLInputElement>("main input[type=search]")!;
  expect(list().value).toBe("проба");
  // Второй поиск из этого же раздела: прошлый текст выделен, список меняется.
  await open();
  expect(field().value).toBe("проба");
  expect([field().selectionStart, field().selectionEnd]).toEqual([0, 5]);
  await type("кафе");
  await act(async () => link().click());
  await settle(400);
  expect(list().value).toBe("кафе");
  // Раздел открыли из меню: прошлый поиск в него не переходит.
  const menu = (name: string) => all(".rail .nav button").find((item) => plain(item) === name)!;
  await act(async () => menu(t.menuShort.my_day).click());
  await settle();
  await act(async () => menu(t.menuShort.clients).click());
  await settle();
  expect(list().value).toBe("");
});

test("поиск по сумме обещан тому, кто видит суммы", async () => {
  net.actions = ["orders.all"];
  await start("my_day", "clients", "orders");
  await open();
  expect(all(".find-hints li").map(plain)).toEqual([
    "Клиент — по имени, телефону, почте, БИН, городу.",
    "Заказ — по номеру, клиенту, сумме, номеру счёта или накладной 1С.",
  ]);
});

const note = (found: { note: string }) => found.note.replace(/\u00a0/g, " ");
test("строка клиента называет того, кого искали", () => {
  const row = CLIENT as unknown as Client;
  const other = "Айна, директор · +7 700 000 44 55 · Алматы · Айгерим";
  expect(note(clientFound(row, "директор айна"))).toBe(other);
  expect(note(clientFound(row, "8 700 000 44"))).toBe(other);
  expect(note(clientFound(row, "+7 700 000 44"))).toBe(other);
  // «Әсем» нашли по «асем»: сервер казахские буквы не различает, и строка называет её же.
  const kazakh = {
    ...row,
    contacts: [...row.contacts.slice(0, 1), { ...row.contacts[1], name: "Әсем" }],
  };
  expect(note(clientFound(kazakh, "асем"))).toBe(other.replace("Айна, директор", "Әсем"));
  // Человек назван одним словом из двух; 4 цифры; чужой номер, похожий после замены «8» на «7».
  for (const text of ["проба", "проба айна", "445", "10000044", ""])
    expect(note(clientFound(row, text)), text).toBe("+7 700 000 00 01 · Алматы · Айгерим");
  // Клиента без имени зовут номером: он не стоит дважды.
  const nameless = { ...row, name: "+77000000001" };
  expect(note(clientFound(nameless, "0001"))).toBe("Алматы · Айгерим");
});

test("строка заказа называет накладную, остаток долга и адрес, по которым его нашли", () => {
  const row = ORDER as unknown as OrderRow;
  expect(note(orderFound(row, "327"))).toMatch(/^Оплата · 36 250 ₸ · 24\.12/);
  expect(note(orderFound(row, "абая 5"))).toContain("₸ · Алматы, ул. Абая 5 · ");
  const paid = { ...row, waybill: "00000004770", left_sum: "1250.00" };
  expect(note(orderFound(paid, "4770"))).toMatch(
    /^Накладная 1С № 4770 · Оплата · 36 250 ₸ · остаток 1 250 ₸ · 24\.12/,
  );
});

test("группа без своего списка говорит, что показаны первые строки", async () => {
  const claim = { id: 7, status: "accepted", client: { name: "Кафе" }, product: null };
  net.answers["/api/v1/claims"] = { ...page(claim), total: 9 };
  net.answers["/api/v1/clients"] = { ...page(CLIENT), total: 40 };
  await start("my_day", "clients", "orders", "claims");
  await open();
  await type("кафе");
  const [clients, orders, claims] = all(".find section");
  expect(plain(clients)).toContain("Показать все: 40");
  expect(orders.querySelector(".link, .search-cut")).toBeNull(); // показан весь ответ
  expect(claims.querySelector(".link")).toBeNull();
  expect(claims.textContent).toContain(t.lookup.cut);
});

test("«Претензия № 1» с экрана: первой стоит претензия, а не заказ № 1", async () => {
  const claim = { id: 1, status: "accepted", client: { name: "Кафе" }, product: null };
  net.answers["/api/v1/claims"] = page(claim);
  await start("my_day", "clients", "orders", "claims");
  await open();
  const heads = async (text: string) => {
    await type(text);
    return all(".find h3").map(plain);
  };
  expect((await heads("Претензия №\u00a01"))[0]).toBe("Претензии");
  expect((await heads("Претензионный отдел"))[0]).toBe("Клиенты");
  expect((await heads("№ 1"))[0]).toBe("Заказы");
});

test("Ctrl+Shift+K и Ctrl+Alt+K — чужие сочетания", async () => {
  await start("my_day", "clients");
  for (const more of [{ shiftKey: true }, { altKey: true }, { ctrlKey: false }]) {
    await press("KeyK", { ctrlKey: true, ...more });
    await settle();
    expect(field()).toBeNull();
  }
});

test("открыто другое окно — Ctrl+K его не перебивает", async () => {
  await start("my_day", "clients");
  document.body.append(Object.assign(document.createElement("dialog"), { open: true }));
  await open();
  expect(field()).toBeNull();
});
