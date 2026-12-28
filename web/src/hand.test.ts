// @vitest-environment jsdom
// Кто меняет менеджера клиента (T63, D-373): РОП — в карточке любого, менеджер отдаёт своего.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Me } from "./api";
import { t } from "./strings";
import type { Client } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const net = vi.hoisted(() => ({ posts: [] as [string, unknown][], closed: 0 }));
const cafe = {
  ...{ id: 7, name: "Кафе", manager_name: "Дана", owner_name: "", contacts: [], mine: true },
  ...{ mailing_consent: false },
} as unknown as Client;
const people = [
  { id: 2, name: "Тимур", role: "manager", away: false },
  { id: 3, name: "Асем", role: "manager", away: true },
];
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) => {
    if (path.endsWith("/deals/meta")) return Promise.resolve({ people, funnels: [], sources: [] });
    if (path.endsWith("/clients/7")) return Promise.resolve({ ...cafe, manager_name: "Тимур" });
    return Promise.resolve([]);
  },
  postJson: (path: string, body: unknown) => {
    net.posts.push([path, body]);
    return Promise.resolve({ to: "Тимур", deals: 2, orders: 1, closed: net.closed });
  },
}));

let root: Root;
beforeEach(() => {
  net.posts.length = 0;
  net.closed = 0;
  vi.stubGlobal("matchMedia", () => ({
    matches: false,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  }));
  HTMLDialogElement.prototype.showModal = function (this: HTMLDialogElement) {
    this.open = true;
  };
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

const button = (name: string) =>
  [...document.querySelectorAll("button")].find((one) => one.textContent?.trim() === name);

test("окно называет, что уйдёт, не даёт выбрать отпуск и говорит о закрытой переписке", async () => {
  const { HandWindow } = await import("./sections/HandWindow");
  net.closed = 1;
  const onClose = () => undefined;
  await act(async () => root.render(createElement(HandWindow, { client: cafe, onClose })));
  const options = [...document.querySelectorAll("option")];
  expect(options.map((one) => [one.textContent, one.disabled])).toEqual([
    [t.clients.hand.pick, false],
    ["Тимур", false],
    [t.clients.hand.away("Асем"), true],
  ]);
  expect(document.body.textContent).toContain(t.clients.hand.what);
  expect(button(t.clients.hand.send)!.disabled).toBe(true);
  const select = document.querySelector("select")!;
  await act(async () => {
    select.value = "2";
    select.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await act(async () => button(t.clients.hand.send)!.click());
  expect(net.posts).toEqual([["/api/v1/deals/clients/7/hand", { owner_id: 2 }]]);
  const text = document.body.textContent!;
  expect(text).toContain(t.clients.hand.done("Тимур"));
  expect(text).toContain(t.clients.hand.moved(2, 1));
  expect(text).toContain(t.clients.hand.blind);
});

test("поле «Менеджер» в форме правит РОП, остальные видят, кто ведёт клиента", async () => {
  const { default: ClientForm } = await import("./sections/ClientForm");
  const field = () =>
    [...document.querySelectorAll("label")]
      .find((one) => one.textContent?.startsWith(t.clients.card.manager))!
      .querySelector("input")!;
  const onClose = () => undefined;
  const show = (key: string, actions: string[], client: Client | null) => {
    const me = { first_name: "Дана", last_name: "", email: "d@b.kz", actions } as unknown as Me;
    const form = createElement(ClientForm, { key, me, client, onClose });
    return act(async () => root.render(form));
  };
  await show("чужой", [], { ...cafe, manager_name: "", owner_name: "Тимур" } as Client);
  expect([field().disabled, field().value]).toEqual([true, "Тимур"]);
  await show("новый", [], null);
  expect([field().disabled, field().value]).toEqual([true, "Дана"]);
  await show("РОП", ["clients.manager"], cafe);
  expect([field().disabled, field().value]).toEqual([false, "Дана"]);
});

test("кнопка стоит у своего клиента, а у чужого — только у РОП", async () => {
  const { default: ClientCard } = await import("./sections/ClientCard");
  const show = (actions: string[], mine: boolean) => {
    const me = { id: 1, email: "a@b.kz", role: "manager", menu: ["clients"], actions };
    const noop = () => undefined;
    const card = createElement(ClientCard, {
      ...{ me: me as unknown as Me, client: { ...cafe, mine }, canUndo: false },
      ...{ canEdit: actions.includes("deals.work"), onChange: noop, onClose: noop },
    });
    return act(async () => root.render(card));
  };
  const seen: boolean[] = [];
  for (const [actions, mine] of [
    [["deals.work"], true],
    [["deals.work"], false],
    [["deals.work", "clients.manager"], false],
    [[], true],
  ] as [string[], boolean][]) {
    await show(actions, mine);
    seen.push(button(t.clients.hand.open) !== undefined);
  }
  expect(seen).toEqual([true, false, true, false]);
});
