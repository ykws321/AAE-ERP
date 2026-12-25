// @vitest-environment jsdom
// Адрес сайта в переписке — ссылка (T77). В рабочей базе ссылка стоит в каждом втором тексте
// компании, а на экране она была простым текстом: каталог и место на карте не открывались.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { instagramHref, mailHref, placeHref, siteHref, splitLinks } from "./links";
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

test.each([
  ["Звоните 8 (701) 555-66-77!", "8 (701) 555-66-77", "tel:+77015556677"],
  ["+7 701 555 66 77 20 кг", "+7 701 555 66 77", "tel:+77015556677"],
  ["77015556677", "77015556677", "tel:+77015556677"],
  ["Склад 8-727-255-66-77, доб. 5", "8-727-255-66-77", "tel:+77272556677"],
  ["8 916 555 66 77", "8 916 555 66 77", "tel:+79165556677"],
  ["+8 701 555 66 77", "8 701 555 66 77", "tel:+77015556677"],
  ["т.8 701 555 66 77", "8 701 555 66 77", "tel:+77015556677"],
  ["+996 555 123 456 20 кг", "+996 555 123 456", "tel:+996555123456"],
  ["+8613800138000", "+8613800138000", "tel:+8613800138000"],
  ["Пишите a.b-c@mail.example.kz.", "a.b-c@mail.example.kz", "mailto:a.b-c@mail.example.kz"],
])("в «%s» номер или почта", (text, shown, href) => {
  expect(links(text)).toEqual([{ text: shown, href }]);
});

test("2 номера подряд — 2 ссылки", () => {
  expect(links("+7 701 555 66 77 8 702 555 66 77").map((part) => part.href)).toEqual([
    "tel:+77015556677",
    "tel:+77025556677",
  ]);
});

test.each([
  "БИН 770140001234",
  "ИИК KZ77015556677",
  "Счёт 1877015556677",
  "8 700 000 000 ₸",
  "7 900 000 ₸",
  "Заказ 77015556",
  "+7 701 555 66",
  "+7 701 555 66 7",
  "+77015556677890",
  "+99655512345",
  "+49 8901 234 56 78",
  "+49 (8901) 234 56 78",
  "2+77015556677",
  "@aae_kz",
  "2@",
])("«%s» — не номер телефона и не почта", (text) => {
  expect(links(text)).toEqual([]);
});

test("адрес на карте: с городом, а ссылка клиента точнее слов", () => {
  const map = (city: string, address: string) => decodeURIComponent(placeHref(city, address));
  const query = "https://www.google.com/maps/search/?api=1&query=";
  expect(map("Алматы", "Абая, 5")).toBe(`${query}Алматы, Абая, 5`);
  expect(map("Алматы", "г. АЛМАТЫ, Абая, 5")).toBe(`${query}г. АЛМАТЫ, Абая, 5`);
  // Город не назван: пустого места и запятой перед адресом нет.
  expect(map("", "Абая, 5")).toBe(`${query}Абая, 5`);
  expect(placeHref("Алматы", "Абая & 5")).toContain("%26");
  expect(placeHref("Алматы", "Склад, 8 701 555 66 77 https://go.example.com/x1")).toBe(
    "https://go.example.com/x1",
  );
  expect(placeHref("Алматы", "")).toBe("");
});

test.each([
  [" zakup@aae.example ", "mailto:zakup@aae.example"],
  ["нет", ""],
  ["a@b", ""],
  ["a@b.kz?bcc=c@d.kz", ""],
  ["", ""],
])("почта «%s» в карточке", (email, href) => {
  expect(mailHref(email)).toBe(href);
});

test.each([
  ["aae.kz", "https://aae.kz/"],
  [" https://aae.kz/a ", "https://aae.kz/a"],
  ["нет сайта", ""],
  ["aae.kz и aae-food.kz", ""],
  ["aae.kz/a b", ""],
  ["нет", ""],
  ["", ""],
  ["javascript:alert(1)", ""],
  ["a@aae.kz", ""],
])("сайт «%s» в карточке", (site, href) => {
  expect(siteHref(site)).toBe(href);
});

test("Instagram открывается по имени, а не по чужому адресу", () => {
  expect(instagramHref("aae.kz_1")).toBe("https://www.instagram.com/aae.kz_1/");
  expect(instagramHref("a/../b")).toBe("");
});

// Чужое сообщение на 60 000 знаков не вешает переписку: разбор идёт не дольше секунды.
test.each([
  ["слово", "a".repeat(60_000)],
  ["скобки", `https://aae.kz/${")".repeat(60_000)}`],
  ["цифры", "7 7".repeat(20_000)],
])("длинное сообщение: %s", (_, text) => {
  const start = performance.now();
  const parts = splitLinks(text);
  expect(performance.now() - start).toBeLessThan(1000);
  expect(parts.map((part) => part.text).join("")).toBe(text);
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
  const box = document.querySelector("#msg-5 input")!;
  // Имя флажка называет сообщение: 40 одинаковых «Выбрать» на слух не различить.
  expect(box.getAttribute("aria-label")).toMatch(/^Выбрать сообщение, .*\d{2}:\d{2}$/);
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

// Чек об оплате клиент шлёт PDF: файл только скачивался, и его искали в загрузках (круг 102).
test("PDF от клиента открывает вкладка, другой файл браузер скачивает", async () => {
  const file = (id: number, name: string, mime: string) => ({
    ...message(id, "", "file"),
    media: { url: `/api/v1/chat/media/${id}`, name, mime, size: 2048 },
  });
  await feed([
    file(8, "Чек.pdf", "application/pdf"),
    file(9, "Реквизиты.docx", "application/msword"),
  ]);
  const link = (id: number) => document.querySelector<HTMLAnchorElement>(`#msg-${id} .msg-file`)!;
  expect(link(8).getAttribute("href")).toBe("/api/v1/chat/media/8?view=1");
  expect([link(8).target, link(8).hasAttribute("download")]).toEqual(["_blank", false]);
  expect(link(9).getAttribute("href")).toBe("/api/v1/chat/media/9");
  expect([link(9).target, link(9).download]).toEqual(["", "Реквизиты.docx"]);
});
