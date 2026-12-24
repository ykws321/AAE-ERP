// @vitest-environment jsdom
// Адрес сайта в переписке — ссылка (T77). В рабочей базе ссылка стоит в каждом втором тексте
// компании, а на экране она была простым текстом: каталог и место на карте не открывались.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { splitLinks } from "./links";
import { GoView } from "./nav";
import Chat from "./sections/Chat";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const links = (text: string) => splitLinks(text).filter((part) => part.href);

test.each([
  ["Каталог: https://aae.kz/cocoa.", "https://aae.kz/cocoa", "https://aae.kz/cocoa"],
  ["(см. https://aae.kz/a)", "https://aae.kz/a", "https://aae.kz/a"],
  ["«https://aae.kz/a»", "https://aae.kz/a", "https://aae.kz/a"],
  ["https://aae.kz/a_(b)!", "https://aae.kz/a_(b)", "https://aae.kz/a_(b)"],
  ["*https://aae.kz/a*, да", "https://aae.kz/a", "https://aae.kz/a"],
  [
    "https://instagram.com/aae_kz_",
    "https://instagram.com/aae_kz_",
    "https://instagram.com/aae_kz_",
  ],
  ["www.aae.kz?", "www.aae.kz", "https://www.aae.kz/"],
  ["Сайт HTTP://AAE.KZ", "HTTP://AAE.KZ", "http://aae.kz/"],
  [
    "https://www.google.com/maps/search/?api=1&query=43.2,76.9",
    "https://www.google.com/maps/search/?api=1&query=43.2,76.9",
    "https://www.google.com/maps/search/?api=1&query=43.2,76.9",
  ],
])("в «%s» 1 ссылка", (text, shown, href) => {
  expect(links(text)).toEqual([{ text: shown, href }]);
});

test.each([
  "Какао 25 кг, 3 100 ₸",
  "https://",
  "http://localhost",
  "awww.kz",
  "javascript:alert(1)",
  "ftp://aae.kz",
  // Начало обещает 1 сайт, а ведёт адрес на другой.
  "https://kaspi.kz@example.com/pay",
  "https://kaspi.kz:1@example.com/pay",
  "",
])("«%s» остаётся текстом", (text) => {
  expect(links(text)).toEqual([]);
});

test("текст без ссылки и ссылка без текста — 1 часть", () => {
  expect(splitLinks("Адрес http://localhost, да")).toHaveLength(1);
  expect(splitLinks("https://aae.kz")).toEqual([
    { text: "https://aae.kz", href: "https://aae.kz/" },
  ]);
});

test("части вместе дают тот же текст", () => {
  const text = "1) https://aae.kz/a, 2) www.aae.kz/b;\nhttps:// и всё";
  const parts = splitLinks(text);
  expect(parts.map((part) => part.text).join("")).toBe(text);
  expect(parts.map((part) => part.href)).toEqual([
    "",
    "https://aae.kz/a",
    "",
    "https://www.aae.kz/b",
    "",
  ]);
});

const AT = "2026-12-01T08:05:00Z";
const net = vi.hoisted(() => ({
  kind: "whatsapp",
  items: [] as object[],
  mode: "send",
  can: true,
}));
const dialog = () => ({
  ...{ id: 1, title: "Проба", phone: "", client: "", channel: "Проба", channel_id: 1 },
  ...{ last_text: "", last_kind: "text", last_at: AT, unread: 0 },
  ...{ channel_kind: net.kind, client_id: null, is_personal: false },
});
const message = (id: number, text: string, kind = "text") => ({
  ...{ id, direction: "in", origin: "client", kind, subject: "", text },
  ...{ status: "received", author: "", sent_at: AT, media: null },
  ...{ media_error: false, transcript: "", transcript_error: "", transcribing: false, fail: "" },
  ...{ due_at: null, held: false, call_state: "", call_video: false, quote: null, reactions: {} },
  ...{ edited: false, original_text: "", deleted: "", pinned: false, starred: false },
  ...{ forwarded: false, contacts: [], library_id: null },
});
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) => {
    if (path.endsWith("/channels"))
      return Promise.resolve({ items: [{ id: 1, title: "Проба", mode: net.mode }], people: [] });
    if (path.endsWith("/dialogs"))
      return Promise.resolve({ items: [dialog()], total: 1, waiting: 0 });
    if (path.endsWith("/messages"))
      return Promise.resolve({
        ...{ dialog: dialog(), can_send: net.can, stopped: false },
        ...{ can_transcribe: false, compose: { blocked: "" }, items: net.items },
        ...{ pinned: [], starred: [] },
      });
    return new Promise(() => undefined);
  },
  postJson: () => Promise.resolve({}),
}));

let root: Root;
beforeEach(() => {
  Element.prototype.scrollIntoView = () => undefined;
  Object.assign(net, { mode: "send", can: true });
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});

const went = vi.fn();
async function feed(items: object[], kind = "whatsapp", actions = ["chat.work"]) {
  Object.assign(net, { items, kind });
  const me = { menu: ["chat"], actions } as never;
  const start = { id: 1, text: "", kind: "" as const };
  const chat = createElement(Chat, { me, start });
  await act(async () => root.render(createElement(GoView.Provider, { value: went }, chat)));
}
const press = (label: string) =>
  act(async () =>
    [...document.querySelectorAll<HTMLButtonElement>("button")]
      .find((button) => (button.getAttribute("aria-label") ?? button.textContent) === label)!
      .click(),
  );

test("ссылка в сообщении открывается в новой вкладке, а при выборе сообщений — нет", async () => {
  await feed([message(5, "Место на карте\nhttps://aae.kz/map")]);
  const link = document.querySelector<HTMLAnchorElement>("#msg-5 p a")!;
  expect([link.getAttribute("href"), link.target, link.rel]).toEqual([
    "https://aae.kz/map",
    "_blank",
    "noopener noreferrer",
  ]);
  expect(document.querySelector("#msg-5 p")!.textContent).toBe(
    "Место на карте\nhttps://aae.kz/map",
  );
  await press(t.chat.actions);
  await press(t.chat.select);
  // Нажатие отмечает сообщение: чужая вкладка поверх выбора мешала бы.
  expect(document.querySelector("#msg-5 input")).not.toBeNull();
  expect(document.querySelector("#msg-5 p a")).toBeNull();
});

test.each([
  ["whatsapp", "Сообщение этого вида откройте в телефоне."],
  ["instagram", "Сообщение этого вида откройте в Instagram."],
  ["email", "Письмо без текста."],
])("сообщение без текста в %s говорит, где его увидеть", async (kind, words) => {
  await feed([message(6, "", "other")], kind);
  expect(document.querySelector("#msg-6 .msg-note")!.textContent).toBe(words);
});

// «Попросите РОП подключить его» читал и сам РОП (T77).
test("номер не подключён: РОП идёт в «Номера», менеджер знает, кто подключает", async () => {
  net.can = false;
  const closed = () => document.querySelector(".chat-closed")!;
  await feed([message(7, "Цена?")], "whatsapp", ["chat.work", "chat.numbers"]);
  expect(closed().textContent).toBe(`${t.chat.offline} ${t.chat.toNumbers}`);
  await act(async () => closed().querySelector("button")!.click());
  expect(went).toHaveBeenLastCalledWith("numbers");
});

test("менеджеру кнопки «Номеров» не дают, а читающий номер отвечает с телефона", async () => {
  net.can = false;
  const closed = () => document.querySelector(".chat-closed")!;
  await feed([message(7, "Цена?")]);
  expect(closed().textContent).toBe(t.errors.channel_offline);
  expect(closed().querySelector("button")).toBeNull();
});

test.each([["chat.work"], ["chat.work", "chat.numbers"]])(
  "номер только читает: отвечают с телефона",
  async (...actions) => {
    Object.assign(net, { can: false, mode: "mirror" });
    await feed([message(7, "Цена?")], "whatsapp", actions);
    expect(document.querySelector(".chat-closed")!.textContent).toBe(t.errors.mirror_mode);
  },
);
