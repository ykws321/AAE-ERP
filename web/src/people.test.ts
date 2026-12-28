// @vitest-environment jsdom
// У клиента несколько людей (T62, круг 87): окно отправки говорит, кому уйдёт файл.
import { act, createElement, useState } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ApiError } from "./api";
import type { Me } from "./api";
import { OpenClient } from "./nav";
import ClientForm from "./sections/ClientForm";
import OrderWindow from "./sections/OrderWindow";
import PriceSendWindow from "./sections/PriceSendWindow";
import RecipientField from "./sections/RecipientField";
import { t } from "./strings";
import type { Addressee, Client } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const boss = { id: 31, phone: "+77011110001", name: "Директор", is_primary: true };
const book = { id: 32, phone: "+77011110002", name: "Бухгалтер", is_primary: false };
const net = vi.hoisted(() => ({
  people: [] as unknown[],
  fail: false,
  asked: [] as unknown[],
  posts: [] as [string, Record<string, unknown>][],
  order: {} as object,
  refuse: "",
  found: [] as unknown[],
}));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string, query?: object) => {
    if (path.endsWith("/chat/recipients")) {
      net.asked.push(query);
      if (net.fail) return Promise.reject(new ApiError(500, "server"));
      return Promise.resolve(net.people);
    }
    if (path.endsWith("/clients")) {
      net.asked.push(query);
      if (path.includes("/v1/clients")) return Promise.resolve({ items: net.found });
    }
    if (path.endsWith("/orders/setup")) return Promise.resolve({ price_types: [], reasons: [] });
    if (path.endsWith("/orders/7")) return Promise.resolve(net.order);
    if (path.includes("/orders/clients/")) return Promise.resolve({ frequent: [], items: [] });
    if (path.endsWith("/prices/clients"))
      return Promise.resolve([{ id: 3, name: "Кафе", city: "", activity: "", industries: [] }]);
    return Promise.resolve([]);
  },
  postJson: async (path: string, body: Record<string, unknown>) => {
    net.posts.push([path, body]);
    if (net.refuse) throw new ApiError(409, net.refuse);
    return net.order;
  },
}));

let root: Root;
beforeEach(() => {
  Object.assign(net, { people: [boss, book], fail: false, asked: [], posts: [] });
  Object.assign(net, { refuse: "", found: [] });
  Element.prototype.scrollIntoView = () => undefined;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = () => undefined;
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.useRealTimers();
});
const text = () => document.body.textContent!.replaceAll("\u00a0", " ");
const press = (label: string) =>
  act(async () => {
    const all = [...document.querySelectorAll<HTMLElement>("button")];
    all.find((one) => one.textContent === label)!.click();
  });
const set = (field: HTMLInputElement | HTMLSelectElement, value: string) =>
  act(async () => {
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(field), "value")!.set!.call(field, value);
    const kind = field instanceof HTMLSelectElement ? "change" : "input";
    field.dispatchEvent(new Event(kind, { bubbles: true }));
  });
const who = () =>
  [...document.querySelectorAll<HTMLSelectElement>("select")].find((one) =>
    [...one.options].some((row) => row.value === "31"),
  );

function Field() {
  const [value, setValue] = useState<Addressee>({ contact_id: null });
  return createElement(RecipientField, { clientId: 3, value, onChange: setValue });
}

// С человеком ещё не писали, а номеров у сотрудника 2: сервер отвечал «Выберите номер», а выбрать
// его в окне отправки было негде.
const two = [
  { id: 71, title: "Отдел продаж" },
  { id: 72, title: "Склад" },
];
const from = () =>
  [...document.querySelectorAll<HTMLSelectElement>("select")].find((one) =>
    [...one.options].some((row) => row.value === "71"),
  );

test("1 человек: окно называет его, выбирать не из кого", async () => {
  net.people = [boss];
  await act(async () => root.render(createElement(Field)));
  expect(net.asked).toEqual([{ client_id: 3 }]);
  expect(text()).toBe("Получит: Директор · +7 701 111 00 01");
});

test("несколько людей: выбор, основной назван и стоит первым", async () => {
  await act(async () => root.render(createElement(Field)));
  const names = [...who()!.options].map((row) => row.textContent!.replaceAll("\u00a0", " "));
  expect(names).toEqual(["Основной: Директор · +7 701 111 00 01", "Бухгалтер · +7 701 111 00 02"]);
  expect(who()!.value).toBe("31");
  await set(who()!, "32");
  expect(who()!.value).toBe("32");
});

test("клиент сменился: люди прежнего клиента не стоят в выборе", async () => {
  const show = (clientId: number) =>
    root.render(
      createElement(RecipientField, {
        ...{ clientId, value: { contact_id: null }, onChange: () => undefined },
      }),
    );
  await act(async () => show(3));
  expect(who()).toBeDefined();
  let release: (rows: unknown[]) => void = () => undefined;
  net.people = new Promise((done) => (release = done)) as never;
  await act(async () => show(4));
  expect(who()).toBeUndefined();
  await act(async () => release([book]));
  expect(text()).toContain("Получит: Бухгалтер");
});

test("мобильного нет: сказано до отправки, рядом путь в карточку", async () => {
  net.people = [];
  const open = vi.fn();
  await act(async () =>
    root.render(createElement(OpenClient.Provider, { value: open }, createElement(Field))),
  );
  expect(text()).toContain(t.errors.no_mobile_phone);
  await press(t.recipient.openCard);
  expect(open).toHaveBeenCalledWith(3);
});

test("список людей не пришёл: видна ошибка и повтор", async () => {
  net.fail = true;
  await act(async () => root.render(createElement(Field)));
  expect(who()).toBeUndefined();
  net.fail = false;
  await press(t.retry);
  expect(who()!.value).toBe("31");
});

test("прайс уходит выбранному человеку; у другого клиента выбор начинается заново", async () => {
  vi.useFakeTimers();
  net.people = [boss, { ...book, numbers: two }];
  const setup = { industries: [], price_types: [], groups: [] };
  const doc = { total: 7, hidden: 0, price_date: null };
  const props = { setup, title: "Прайс", spec: { industries: [] }, listId: null, doc };
  const more = { onIndustries: () => undefined, onClose: () => undefined };
  await act(async () =>
    root.render(createElement(PriceSendWindow, { ...props, ...more } as never)),
  );
  const choose = async () => {
    await set(document.querySelector<HTMLInputElement>("input[type=search]")!, "Кафе");
    await act(async () => void (await vi.advanceTimersByTimeAsync(700)));
    await act(async () => document.querySelector<HTMLElement>(".price-found button")!.click());
  };
  await choose();
  await set(who()!, "32");
  await press(t.prices.otherClient);
  await choose();
  expect(who()!.value).toBe("31");
  await set(who()!, "32");
  await set(from()!, "71");
  await press(t.prices.sendNow);
  expect(net.posts).toHaveLength(1);
  expect(net.posts[0][1]).toMatchObject({ client_id: 3, contact_id: 32, channel_id: 71 });
});

test("номер выбирает человек: CRM его не подставляет, со сменой получателя выбор снят", async () => {
  net.people = [boss, { ...book, numbers: two }, { ...book, id: 33, numbers: two }];
  await act(async () => root.render(createElement(Field)));
  expect(from()).toBeUndefined(); // с директором уже пишут: номер известен
  await set(who()!, "32");
  expect(text()).toContain(
    `${t.recipient.number}${t.recipient.pickNumber}`.replaceAll("\u00a0", " "),
  );
  expect([from()!.value, from()!.required, who()!.value]).toEqual(["", true, "32"]);
  await set(from()!, "72");
  expect([from()!.value, who()!.value]).toEqual(["72", "32"]);
  await set(who()!, "33");
  expect([from()!.value, who()!.value]).toEqual(["", "33"]);
});

test("1 человек: номер выбирают и для него", async () => {
  net.people = [{ ...boss, numbers: two }];
  await act(async () => root.render(createElement(Field)));
  expect(text()).toContain("Получит: Директор");
  await set(from()!, "71");
  expect(from()!.value).toBe("71");
});

test("копия заказа уходит выбранному человеку с выбранного номера", async () => {
  net.people = [boss, { ...book, numbers: two }];
  net.order = {
    ...{ id: 7, client_id: 3, client_name: "Кафе", stage: "reserve", docs: "with", note: "" },
    ...{ price_type_id: 1, deferral_days: 0, files: [], history: [], total: "100.00", checks: [] },
    ...{ lines_items: [], actions: ["send"], updated_at: "2026-12-01" },
  };
  const me = { menu: ["orders"], actions: ["chat.work"], role: "manager" } as unknown as Me;
  await act(async () =>
    root.render(createElement(OrderWindow, { me, orderId: 7, onClose: () => undefined })),
  );
  await press(t.orders.actions.send);
  await set(who()!, "32");
  await set(from()!, "72");
  const last = [...document.querySelectorAll<HTMLElement>("button")].filter(
    (one) => one.textContent === t.orders.actions.send,
  );
  await act(async () => last.at(-1)!.click());
  expect(net.posts.at(-1)).toEqual([
    "/api/v1/orders/7/send",
    { file_id: null, caption: "", contact_id: 32, channel_id: 72 },
  ]);
});

const head = { actions: ["clients.manager"] } as unknown as Me;

test("основной телефон меняют 1 нажатием, а не набором заново", async () => {
  const contacts = [boss, book].map((row) => ({ ...row, kind: "mobile" }));
  const client = { id: 3, name: "Кафе", contacts } as unknown as Client;
  await act(async () =>
    root.render(createElement(ClientForm, { me: head, client, onClose: () => undefined })),
  );
  expect(text()).toContain(t.clients.form.mainHint.replaceAll("\u00a0", " "));
  await press(t.clients.form.makeMain);
  const save = document.querySelector<HTMLFormElement>("form")!;
  await act(
    async () => void save.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })),
  );
  expect(net.posts.at(-1)![1]).toEqual({
    contacts: [
      { phone: book.phone, name: "Бухгалтер" },
      { phone: boss.phone, name: "Директор" },
    ],
    // Что форма видела: телефон, который за это время добавил коллега, запись не сотрёт (D-351).
    contacts_was: [
      { phone: boss.phone, name: "Директор" },
      { phone: book.phone, name: "Бухгалтер" },
    ],
  });
});

// Форма сверяет правку с карточкой, которую открыл человек, а не с той, что пришла позже (D-351).
test("карточка обновилась за открытой формой: уходит только то, что изменил человек", async () => {
  const contacts = [{ ...boss, kind: "mobile" }];
  const client = { id: 3, name: "Кафе", city: "Алматы", note: "", contacts } as unknown as Client;
  const show = (card: Client) =>
    act(async () =>
      root.render(createElement(ClientForm, { me: head, client: card, onClose: () => undefined })),
    );
  await show(client);
  await show({ ...client, city: "Астана", contacts: [...contacts, book] } as unknown as Client);
  await set(document.querySelector<HTMLInputElement>("input[type=tel]")!, "8 701 111 00 09");
  const save = document.querySelector<HTMLFormElement>("form")!;
  await act(
    async () => void save.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })),
  );
  expect(net.posts.at(-1)![1]).toEqual({
    contacts: [{ phone: "8 701 111 00 09", name: "Директор" }],
    contacts_was: [{ phone: boss.phone, name: "Директор" }],
  });
});

test("занятый телефон и БИН: форма называет клиента, набранное остаётся", async () => {
  const contacts = [{ ...boss, kind: "mobile" }];
  const own = { id: 3, name: "Кафе", bin: "", contacts } as unknown as Client;
  const other = { id: 9, name: "Пекарня", bin: "123456789012", contacts: [book] };
  await act(async () =>
    root.render(createElement(ClientForm, { me: head, client: own, onClose: () => undefined })),
  );
  const send = () =>
    act(
      async () =>
        void document
          .querySelector("form")!
          .dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })),
    );
  const phone = document.querySelector<HTMLInputElement>("input[type=tel]")!;
  await set(phone, "8 701 111 00 02");
  net.refuse = "phone_taken";
  net.found = [own, other];
  await send();
  const phoneOf = t.clients.form.phoneOf("Пекарня").replaceAll("\u00a0", " ");
  expect(text()).toContain(phoneOf);
  expect(phone.value).toBe("8 701 111 00 02");
  expect(net.asked).toEqual([{ q: "8 701 111 00 02" }]);
  // Свой телефон стоит первым: поиск находит и свою карточку, виновата не она.
  await press(t.clients.form.addPhone);
  const tel = () => [...document.querySelectorAll<HTMLInputElement>("input[type=tel]")];
  await set(tel()[0], boss.phone);
  await set(tel()[1], book.phone);
  await send();
  expect(text()).toContain(phoneOf);
  // Нашлась только своя карточка: общий текст, а не «стоит у клиента „Кафе“».
  net.found = [own];
  await send();
  expect(text()).not.toContain(phoneOf);
  expect(text()).toContain(t.errors.phone_taken.replaceAll("\u00a0", " "));
  net.refuse = "bin_taken";
  net.found = [own, other];
  const bin = [...document.querySelectorAll("label")].find((one) =>
    one.textContent!.startsWith(t.clients.card.bin),
  )!;
  await set(bin.querySelector("input")!, "123456789012");
  await send();
  expect(text()).toContain(t.clients.form.binOf("Пекарня").replaceAll("\u00a0", " "));
});
