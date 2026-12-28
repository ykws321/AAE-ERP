// @vitest-environment jsdom
// В рабочей CRM у 90 карточек из 114 не было ни города, ни деятельности (T62, круг 115): отчёт
// «Рынок» и кампании по сегменту стояли пустыми, а списка таких карточек CRM не давала.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ApiError } from "./api";
import type { Me } from "./api";
import { setAsker } from "./ask";
import { tilePlace } from "./dayViews";
import { CardTurn, OpenSection, StartView } from "./nav";
import ClientForm from "./sections/ClientForm";
import Clients from "./sections/Clients";
import Reports from "./sections/Reports";
import Unfilled from "./sections/Unfilled";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const u = t.unfilled;
const net = vi.hoisted(() => ({
  gets: [] as [string, Record<string, unknown>][],
  posts: [] as [string, unknown][],
  items: [] as Record<string, unknown>[],
  total: 0,
  answer: {} as object,
  fail: null as Error | null,
  share: "22.1" as string | null,
}));
const card = (id: number, more: object = {}) => ({
  ...{ id, name: `Клиент ${id}`, city: "", activity: "", status: "", status_text: "", bin: "" },
  ...{ contact_person: "", address: "", email: "", site: "", note: "", manager_name: "" },
  ...{ last_contact_on: null, next_contact_on: null, next_step: "", task_status: "" },
  ...{ contacts: [], lead: false, rhythm: null, owner_name: "", ...more },
});
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string, query: Record<string, unknown> = {}) => {
    net.gets.push([path, query]);
    if (path.endsWith("/clients/unfilled"))
      return Promise.resolve({
        ...{ total: net.total, items: net.items },
        ...{ cities: ["Алматы", "Астана"], activities: ["Пекарни и кофейни"] },
      });
    if (path.endsWith("/reports/setup"))
      return Promise.resolve({
        ...{ panels: ["market"], docs_panels: [], undated_panels: [], today: "2026-12-25" },
        export: false,
      });
    if (path.includes("/reports/"))
      return Promise.resolve({
        ...{ panel: "market", start: "", end: "", docs: "", bars: [], tables: [] },
        tiles: [{ key: "segmented_share", kind: "percent", value: net.share }],
      });
    return Promise.resolve({ total: 0, items: [], cities: [], managers: [] });
  },
  postJson: (path: string, body: object) => {
    net.posts.push([path, body]);
    if (net.fail) return Promise.reject(net.fail);
    // Сервер помнит прошлую запись: ответ — вся карточка.
    const found = net.items.find((row) => path.endsWith(`/${row.id}`))!;
    return Promise.resolve({ ...Object.assign(found, body), ...net.answer });
  },
}));

let root: Root;
beforeEach(() => {
  window.localStorage.clear();
  window.sessionStorage.clear();
  Object.assign(net, { gets: [], posts: [], answer: {}, fail: null, total: 3, share: "22.1" });
  window.matchMedia = (() => ({
    matches: false,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  })) as never;
  net.items = [
    card(1, {
      contact_person: "Асель",
      contacts: [{ id: 1, name: "", phone: "+77010000001" }],
      owner_name: "Дана",
    }),
    card(2, { city: "Астана", contact_person: "Клиент 2" }),
  ];
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
    this.dispatchEvent(new Event("close"));
  };
  Element.prototype.scrollIntoView = () => undefined;
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
  setAsker(null);
});

const text = () => document.body.textContent ?? "";
const open = (onClose: (changed: boolean) => void = () => undefined) =>
  act(async () => root.render(createElement(Unfilled, { onClose })));
const rows = () => [...document.querySelectorAll<HTMLElement>(".pairs > li")];
const fields = (at: number) => [...rows()[at].querySelectorAll("input")];
const type = (field: HTMLInputElement, value: string) =>
  act(async () => {
    field.focus();
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(field, value);
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });
const save = (at: number) =>
  act(async () => rows()[at].querySelector<HTMLButtonElement>("button[type=submit]")!.click());
const close = () =>
  act(async () => document.querySelector<HTMLButtonElement>(`[aria-label="${t.close}"]`)!.click());

test("строка: имя, телефон, менеджер, 2 поля с подсказками; кнопки без правок нет", async () => {
  await open();
  expect(text()).toContain(u.left(3));
  expect(rows()[0].querySelector('a[href="tel:+77010000001"]')).toBeTruthy();
  expect(rows()[0].textContent).toContain("Дана");
  expect(rows()[0].querySelector("small")!.textContent).toMatch(/^Асель/);
  expect(rows()[1].querySelector("small")!.textContent).toBe("");
  expect(fields(1).map((field) => field.value)).toEqual(["Астана", ""]);
  const hints = fields(0).map((field) =>
    [...document.getElementById(field.getAttribute("list")!)!.querySelectorAll("option")].map(
      (option) => option.value,
    ),
  );
  expect(hints).toEqual([["Алматы", "Астана"], ["Пекарни и кофейни"]]);
  expect(document.querySelector(".pairs button[type=submit]")).toBeNull();
});

test("запись шлёт только изменённое, число падает, когда заполнено всё", async () => {
  await open();
  await type(fields(0)[0], " Алматы ");
  await save(0);
  expect(net.posts).toEqual([["/api/v1/clients/1", { city: "Алматы" }]]);
  expect(text()).toContain(u.left(3)); // деятельности ещё нет
  expect(rows()[0].textContent).toContain(u.saved);
  await type(fields(0)[1], "Пекарня");
  expect(rows()[0].textContent).not.toContain(u.saved);
  await save(0);
  expect(net.posts[1]).toEqual(["/api/v1/clients/1", { activity: "Пекарня" }]);
  expect(text()).toContain(u.left(2));
  // Опечатку правят тут же: строка стоит на месте.
  await type(fields(0)[1], "");
  await save(0);
  expect(text()).toContain(u.left(3));
  // Есть деятельность, но нет города: карточка всё ещё не заполнена.
  await type(fields(0)[0], "");
  await type(fields(0)[1], "Кафе");
  await save(0);
  expect(text()).toContain(u.left(3));
});

test("CRM пишет город по-своему: поле показывает записанное", async () => {
  net.answer = { city: "Алматы" };
  await open();
  await type(fields(0)[0], "г. алматы");
  await save(0);
  expect(fields(0)[0].value).toBe("Алматы");
  expect(document.querySelector(".pairs button[type=submit]")).toBeNull();
});

test("отказ сервера стоит в своей строке, набранное цело", async () => {
  net.fail = new ApiError(422, "too_long");
  await open();
  await type(fields(1)[1], "Кафе");
  await save(1);
  expect(rows()[1].textContent).toContain(t.errors.too_long);
  expect(rows()[0].textContent).not.toContain(t.errors.too_long);
  expect(fields(1)[1].value).toBe("Кафе");
  expect(text()).toContain(u.left(3));
});

test("закрыли после записи — список клиентов читается заново, вопроса о правках нет", async () => {
  const asked = vi.fn();
  setAsker(asked);
  const closed: boolean[] = [];
  await open((changed) => closed.push(changed));
  await type(fields(0)[0], "Алматы");
  await save(0);
  await close();
  expect([closed, asked.mock.calls]).toEqual([[true], []]);
});

test("карточку дополнили из строки — строка берёт новое, набранное цело", async () => {
  const show = (turn: number) =>
    act(async () =>
      root.render(
        createElement(
          CardTurn.Provider,
          { value: turn },
          createElement(Unfilled, { onClose: () => undefined }),
        ),
      ),
    );
  await show(0);
  await type(fields(0)[1], "Кафе");
  net.items = [card(1, { city: "Шымкент" }), card(2, { city: "Астана" })];
  await show(1);
  expect(fields(0).map((field) => field.value)).toEqual(["Шымкент", "Кафе"]);
  await save(0);
  expect(net.posts).toEqual([["/api/v1/clients/1", { activity: "Кафе" }]]);
  expect(text()).toContain(u.left(2));
});

test("заполнять нечего — окно говорит об этом", async () => {
  Object.assign(net, { items: [], total: 0 });
  await open();
  expect(text()).toContain(u.empty);
});

const section = async (actions: string[], view = "list") => {
  const me = { id: 1, menu: ["clients"], actions, role: "sales_head" } as unknown as Me;
  const page = createElement(Clients, { me, key: actions.join() + view });
  await act(async () => root.render(createElement(StartView.Provider, { value: view }, page)));
};
const asked = () => net.gets.filter(([path]) => path.endsWith("/clients/unfilled"));

test("«Клиенты»: кнопка с числом открывает окно, без права на правку её нет", async () => {
  await section(["clients.edit", "deals.work"]);
  const menu = document.querySelector<HTMLButtonElement>(`[aria-label="${t.shell.actions}"]`)!;
  await act(async () => menu.click());
  const item = [...document.querySelectorAll("button")].find((one) =>
    one.textContent!.includes(u.button(3)),
  )!;
  await act(async () => item.click());
  expect(text()).toContain(u.hint);
  net.gets = [];
  await section(["deals.work"], "unfilled");
  expect(asked()).toEqual([]);
  expect(text()).not.toContain(u.hint);
  await section(["clients.edit"], "unfilled");
  expect(text()).toContain(u.hint);
});

test("плитка «Клиентов с сегментом» ведёт к окну того, кто правит карточки", () => {
  const menu = ["clients", "reports"];
  expect(tilePlace("segmented_share", menu, ["clients.edit"])).toEqual(["clients", "unfilled"]);
  expect(tilePlace("segmented_share", menu, ["campaigns.work"])).toBeNull();
  expect(tilePlace("segmented_share", ["reports"], ["clients.edit"])).toBeNull();
});

test("«Рынок» говорит, почему клиент без сегмента, и ведёт к карточкам", async () => {
  const went = vi.fn();
  const r = t.reports;
  const report = async (menu: string[], actions: string[], share: string | null = "22.1") => {
    net.share = share;
    const me = { id: 1, role: "sales_head", menu, actions } as unknown as Me;
    const page = createElement(Reports, { me, key: `${menu}${actions}${share}` });
    await act(async () => root.render(createElement(OpenSection.Provider, { value: went }, page)));
  };
  const links = () =>
    [...document.querySelectorAll("button")].filter((b) => b.textContent === r.noSegmentOpen);
  await report(["reports", "clients"], ["clients.edit"]);
  expect(text()).toContain(r.noSegmentWhy);
  await act(async () => links()[0].click());
  expect(went).toHaveBeenCalledWith("clients", "unfilled");
  // Кто карточки не правит, тот видит причину без кнопки.
  await report(["reports"], []);
  expect(text()).toContain(r.noSegmentWhy);
  expect(links()).toEqual([]);
  // Сегмент есть у каждого или клиентов нет — говорить не о чем.
  for (const share of ["100.0", null]) {
    await report(["reports", "clients"], ["clients.edit"], share);
    expect(text()).not.toContain(r.noSegmentWhy);
  }
});

test("форма клиента подсказывает город и деятельность теми же словами", async () => {
  await act(async () => {
    const me = { actions: ["clients.manager"] } as unknown as Me;
    root.render(createElement(ClientForm, { me, client: null, onClose: () => undefined }));
  });
  const words = (label: string) => {
    const field = [...document.querySelectorAll("label")]
      .find((one) => one.textContent!.startsWith(label))!
      .querySelector("input")!;
    return [...document.getElementById(field.getAttribute("list")!)!.children].map(
      (option) => (option as HTMLOptionElement).value,
    );
  };
  expect(words(t.clients.columns.city)).toEqual(["Алматы", "Астана"]);
  expect(words(t.clients.card.activity)).toEqual(["Пекарни и кофейни"]);
});
