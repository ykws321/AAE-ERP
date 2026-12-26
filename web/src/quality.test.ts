// @vitest-environment jsdom
// Документ о качестве (D-310, T62, круг 92): менеджер видит в заказе, что есть и чего нет, шлёт
// клиенту и просит недостающее, а тот, кто ведёт базу, отвечает файлом или причиной.
import { act, createElement } from "react";
import type { ComponentType } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ApiError } from "./api";
import type { Me } from "./api";
import { MAX_FILES } from "./compose";
import { nothingToday, tilePlace } from "./dayViews";
import { formatMoment } from "./format";
import { StartView, ViewsSlot, Waits } from "./nav";
import type { SectionViews } from "./nav";
import { t } from "./strings";
import type { Order, OrderPapers, QualityFile, RoleDay } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const q = t.orders.quality;
const l = t.library;
const AT = "2026-12-24T19:52:00Z";
const paper = (id: number, more: Partial<QualityFile> = {}): QualityFile => ({
  ...{ id, title: `Декларация ${id}`, valid_until: "2027-04-24", expired: false },
  ...{ products: ["Соль"], sent_at: null },
  ...more,
});
const none = (product_id: number, state = "", note = "") => ({
  ...{ product_id, name: `Товар ${product_id}`, state, note },
  asked_at: state ? AT : null,
});
const papers = (more: Partial<OrderPapers> = {}): OrderPapers => ({
  ...{ files: [], none: [], fresh: false },
  ...more,
});
const base = {
  ...{ id: 7, client_id: 3, client_name: "Проба", stage: "reserve", docs: "with", note: "" },
  ...{ deferral_days: 0, checks: [], files: [], history: [], total: "5.00", paid_at: null },
  ...{ packed_at: null, onec_sale: null, updated_at: AT, changed_at: AT, box: null },
  ...{ reserve_released: false, reserved_until: null, shipped: false, due_on: null },
  actions: ["send"],
  lines_items: [],
};

const net = vi.hoisted(() => ({
  gets: [] as [string, Record<string, unknown>][],
  posts: [] as [string, unknown][],
  answers: {} as Record<string, unknown>,
  refuse: null as Error | null,
}));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string, query: Record<string, unknown> = {}) => {
    net.gets.push([path, query]);
    const found = Object.keys(net.answers).find((end) => path.endsWith(end));
    return Promise.resolve(found ? net.answers[found] : { items: [], total: 0, price_types: [] });
  },
  postJson: (path: string, body?: unknown) => {
    net.posts.push([path, body]);
    if (net.refuse) return Promise.reject(net.refuse);
    return Promise.resolve(net.answers["/orders/7"] ?? {});
  },
  upload: (path: string, sent: File) => {
    net.posts.push([path, sent.name]);
    if (net.refuse) return Promise.reject(net.refuse);
    return Promise.resolve(library(9, { title: "Протокол" }));
  },
}));
const library = (id: number, more: object = {}) => ({
  ...{ id, title: `Файл ${id}`, kind: "quality", note: "", products: [], name: "a.pdf", mime: "" },
  ...{ valid_until: null, expired: false, soon: false, size: 100, sent: 0, archived: false },
  ...{ created_at: AT, text_state: "ok", text_chars: 5 },
  ...more,
});

let root: Root;
let views: SectionViews | null = null;
const keepViews = (next: SectionViews | null) => void (views = next);
beforeEach(() => {
  Element.prototype.scrollIntoView = () => undefined;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
    this.dispatchEvent(new Event("close"));
  };
  Object.assign(net, { gets: [], posts: [], answers: {}, refuse: null });
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  localStorage.clear();
  sessionStorage.clear();
});

const text = (css = "body") => document.querySelector(css)?.textContent ?? "";
const buttons = () => [...document.querySelectorAll<HTMLButtonElement>("button")];
const button = (label: string) => buttons().find((one) => one.textContent!.trim() === label);
const press = (label: string) => act(async () => button(label)!.click());
const type = (css: string, value: string) =>
  act(async () => {
    const field = document.querySelector<HTMLTextAreaElement>(css)!;
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(
      field,
      value,
    );
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });
const AINA = { id: 1, name: "Айна", phone: "+77000007373", is_primary: true };
// С Айной ещё не писали: окно спрашивает, с какого номера.
const NUMBERS = [
  { id: 71, title: "Отдел продаж" },
  { id: 72, title: "Склад" },
];
const pickNumber = (value: string) =>
  act(async () => {
    const all = [...document.querySelectorAll<HTMLSelectElement>("select")];
    const field = all.find((one) => [...one.options].some((row) => row.value === value))!;
    field.value = value;
    field.dispatchEvent(new Event("change", { bubbles: true }));
  });
const choose = (name: string) =>
  act(async () => {
    const field = document.querySelector<HTMLInputElement>("input[type=file]")!;
    Object.defineProperty(field, "files", { value: [new File(["x"], name)], configurable: true });
    field.dispatchEvent(new Event("change", { bubbles: true }));
  });

async function openOrder(quality: OrderPapers | null, more: object = {}) {
  net.answers = {
    "/orders/7": { ...base, quality, ...more } as unknown as Order,
    "/chat/recipients": [{ ...AINA, numbers: NUMBERS }],
  };
  const { default: OrderWindow } = await import("./sections/OrderWindow");
  const me = { id: 5, actions: ["orders.work"], menu: ["orders"] } as unknown as Me;
  await act(async () =>
    root.render(createElement(OrderWindow, { me, orderId: 7, onClose: () => undefined })),
  );
}
const sent = (end: string) => net.posts.filter(([path]) => path.endsWith(end));

test("в заказе видно, какой документ есть, до какого дня и когда он ушёл клиенту", async () => {
  const old = paper(2, { valid_until: "2026-12-22", expired: true });
  await openOrder(papers({ files: [paper(1, { sent_at: AT }), old] }));
  const rows = [...document.querySelectorAll(".order-quality li")].map((one) => one.textContent);
  expect(rows[0]).toContain(q.sent(formatMoment(AT)));
  expect(rows[0]).toContain("Соль");
  const late = [...document.querySelectorAll(".order-quality .late-line")];
  expect(late.map((one) => one.textContent)).toEqual([l.expired("22.12.2026")]);
  const links = [...document.querySelectorAll<HTMLAnchorElement>(".order-quality a")];
  expect(links.map((one) => one.getAttribute("href"))).toEqual([
    "/api/v1/orders/7/quality-file/1?view=1",
    "/api/v1/orders/7/quality-file/2?view=1",
  ]);
  expect(links.map((one) => [one.target, one.textContent])).toEqual([
    ["_blank", t.open],
    ["_blank", t.open],
  ]);
  expect(sent("/seen")).toEqual([]);
});

// РОП печатает накладные. Файл только скачивался: бумагу искали в загрузках (T87, D-322).
test("бумагу заказа открывает вкладка: там её смотрят и печатают; таблицу скачивают", async () => {
  const file = (id: number, name: string) => ({ id, name, kind: "waybill", added_at: AT });
  const files = [file(1, "Накладная 1.pdf"), file(2, "скан.JPG"), file(3, "Счёт.xlsx")];
  await openOrder(null, { files, actions: ["picking"] });
  const links = [...document.querySelectorAll<HTMLAnchorElement>("dialog .merges a")];
  const look = (one: HTMLAnchorElement) => [
    one.textContent,
    one.getAttribute("href"),
    one.target,
    one.hasAttribute("download"),
  ];
  const url = "/api/v1/orders/7/";
  expect(links.map(look)).toEqual([
    [t.open, `${url}files/1?view=1`, "_blank", false],
    [t.open, `${url}files/2?view=1`, "_blank", false],
    [t.orders.download, `${url}files/3`, "", true],
  ]);
  const sheet = document.querySelector<HTMLAnchorElement>('a[href*="picking"]')!;
  expect(look(sheet)).toEqual([t.orders.actions.picking, `${url}picking?view=1`, "_blank", false]);
});

test("нет документов у 2 товаров: 1 нажатие просит оба, отправлять пока нечего", async () => {
  await openOrder(papers({ none: [none(11), none(12), none(13, "new")] }));
  expect(text(".order-quality")).toContain(q.missing("Товар 11; Товар 12"));
  expect(text(".order-quality")).toContain(q.waiting("Товар 13", formatMoment(AT)));
  expect(button(q.send)).toBeUndefined();
  await press(q.ask);
  expect(sent("/quality/ask")).toEqual([
    ["/api/v1/orders/7/quality/ask", { product_ids: [11, 12] }],
  ]);
  await press(q.drop);
  expect(sent("/quality/drop")).toHaveLength(1);
});

// Ошибка вставала в нижнюю полосу, полоса росла и закрывала кнопку (T62, круг 110).
test("просьба не ушла: ошибка стоит у этой кнопки, а не в полосе действий", async () => {
  await openOrder(papers({ none: [none(11)] }));
  net.refuse = new ApiError(500, "server");
  await press(q.ask);
  expect(document.querySelectorAll("[role=alert]")).toHaveLength(1);
  const line = document.querySelector(".order-quality [role=alert]")!;
  expect(line.nextElementSibling!.contains(button(q.ask)!)).toBe(true);
  // Следующее нажатие начинается с чистого листа.
  net.refuse = null;
  await press(q.ask);
  expect(document.querySelector("[role=alert]")).toBeNull();
});

test("«Товар есть» и «Продлить резерв»: ошибка стоит у нажатой кнопки", async () => {
  const line = (id: number) => ({
    ...{ id, product_id: id, name: `Товар ${id}`, unit: "кг", quantity: "5.000", packs: null },
    ...{ price: "1.00", amount: "5.00", free: null, missing: true, manual: false },
  });
  await openOrder(null, {
    actions: ["missing", "extend"],
    reserve_released: true,
    lines_items: [line(1), line(2)],
  });
  net.refuse = new ApiError(500, "server");
  const rows = () => [...document.querySelectorAll(".order-lines > li")];
  const found = rows()[1].querySelectorAll("button");
  await act(async () => found[found.length - 1].click());
  expect(sent("/missing")[0][1]).toEqual({ line_id: 2, missing: false });
  expect(document.querySelectorAll("[role=alert]")).toHaveLength(1);
  expect(rows()[1].querySelector("[role=alert]")).not.toBeNull();
  await press(t.orders.actions.extend);
  expect(document.querySelectorAll("[role=alert]")).toHaveLength(1);
  const hold = document.querySelector(".order-note [role=alert]")!;
  expect(hold.nextElementSibling!.textContent).toBe(t.orders.actions.extend);
});

test("ответ «не будет» стоит с причиной, новая просьба — только об этом товаре", async () => {
  await openOrder(papers({ none: [none(11), none(12, "refused", "Нет у поставщика")] }));
  expect(text(".order-quality")).toContain(q.refused("Товар 12", "Нет у поставщика"));
  await press(q.again);
  expect(sent("/quality/ask")[0][1]).toEqual({ product_ids: [12] });
});

test("новый ответ отмечается увиденным 1 раз", async () => {
  await openOrder(papers({ none: [none(12, "refused", "Нет")], fresh: true }));
  expect(sent("/quality/seen")).toHaveLength(1);
});

test("чужой заказ: документы видны, шагов нет", async () => {
  const all = [none(11), none(12, "new"), none(13, "refused", "Нет")];
  await openOrder(papers({ files: [paper(1)], none: all }), { actions: [] });
  expect(document.querySelectorAll(".order-quality a")).toHaveLength(1);
  expect(document.querySelectorAll(".order-quality button")).toHaveLength(0);
});

test("у заказа без таких документов блока нет", async () => {
  await openOrder(null);
  expect(document.querySelector(".order-quality")).toBeNull();
});

test("окно отправки: отмечено то, чего клиент не получал, просроченного нет", async () => {
  const files = [paper(1, { sent_at: AT }), paper(2), paper(3, { expired: true })];
  await openOrder(papers({ files }));
  await press(q.send);
  const boxes = [...document.querySelectorAll<HTMLInputElement>("fieldset input[type=checkbox]")];
  expect(boxes.map((one) => one.checked)).toEqual([false, true]);
  await type("dialog:last-of-type textarea", "Декларация на соль");
  await pickNumber("72");
  const last = buttons().filter((one) => one.textContent!.trim() === q.send);
  await act(async () => last.at(-1)!.click());
  expect(sent("/quality/send")[0][1]).toEqual({
    ...{ file_ids: [2], caption: "Декларация на соль", contact_id: null, channel_id: 72 },
  });
});

test("всё уже уходило: отмечены все; больше предела за 1 раз не уходит", async () => {
  const files = Array.from({ length: MAX_FILES + 1 }, (_, at) => paper(at + 1, { sent_at: AT }));
  await openOrder(papers({ files }));
  await press(q.send);
  const boxes = [...document.querySelectorAll<HTMLInputElement>("fieldset input[type=checkbox]")];
  expect(boxes.filter((one) => one.checked)).toHaveLength(MAX_FILES);
  expect(boxes.at(-1)!.disabled).toBe(true);
  expect(document.body.textContent).toContain(q.limit(MAX_FILES));
});

const asks = [
  {
    ...{ product: { id: 11, name: "Соль" }, code: "A1" },
    asks: [{ order_id: 7, asked_by: "Дана Ким", asked_at: AT }],
  },
  { product: { id: 12, name: "Мак" }, code: "A2", asks: [] },
];
async function openAsks(actions: string[]) {
  net.answers = { "/library/wanted": asks };
  const { default: Documents } = await import("./sections/Documents");
  const me = { menu: ["documents"], actions };
  const page = createElement(Documents as ComponentType<{ me: object }>, { me });
  const start = createElement(StartView.Provider, { value: "wanted" }, page);
  const slot = createElement(ViewsSlot.Provider, { value: keepViews }, start);
  await act(async () =>
    root.render(
      createElement(Waits.Provider, { value: { claims: 0, files: 1, papers: 2, bare: 0 } }, slot),
    ),
  );
}

test("«Ждут клиенты»: товар, заказ и кто просит; число стоит у вида", async () => {
  await openAsks(["library.edit"]);
  const row = text(".quality-asks li");
  for (const part of ["Соль", "A1", t.orders.title(7), "Дана Ким", formatMoment(AT)]) {
    expect(row).toContain(part);
  }
  const view = views!.items.find((one) => one.key === "wanted");
  expect(view).toMatchObject({ count: 2, alarm: true });
  // Список файлов и его поиск здесь ни к чему.
  expect(document.querySelector("input[type=search]")).toBeNull();
});

test("кто базу не ведёт, просьб не видит и не спрашивает", async () => {
  await openAsks([]);
  expect(document.querySelector(".quality-asks")).toBeNull();
  expect(views!.items.map((one) => one.key)).not.toContain("wanted");
  expect(net.gets.some(([path]) => path.endsWith("/library/wanted"))).toBe(false);
});

test("«Документа не будет» уходит только с причиной", async () => {
  await openAsks(["library.edit"]);
  const moved = vi.fn();
  window.addEventListener("aae-files", moved);
  await press(l.asks.refuse);
  expect(text("dialog")).toContain("Соль");
  expect(button(l.asks.tell)!.disabled).toBe(true);
  await type("dialog textarea", "  ");
  expect(button(l.asks.tell)!.disabled).toBe(true);
  await type("dialog textarea", "Нет у поставщика");
  await press(l.asks.tell);
  expect(net.posts).toEqual([["/api/v1/library/wanted/11/refuse", { note: "Нет у поставщика" }]]);
  expect(document.querySelector("dialog")).toBeNull();
  expect(moved).toHaveBeenCalledTimes(1);
  window.removeEventListener("aae-files", moved);
});

test("загруженный документ открывается: осталось внести срок", async () => {
  await openAsks(["library.edit"]);
  await act(async () =>
    buttons()
      .filter((one) => one.textContent!.trim() === l.asks.give)[1]
      .click(),
  );
  await choose("protokol.pdf");
  expect(net.posts).toEqual([["/api/v1/library/wanted/12/file", "protokol.pdf"]]);
  expect(text("dialog")).toContain(l.asks.given);
  expect(document.querySelector<HTMLInputElement>("dialog input[required]")!.value).toBe(
    "Протокол",
  );
});

test("файл не принят: причина стоит у своего товара", async () => {
  await openAsks(["library.edit"]);
  net.refuse = new ApiError(400, "file_expired");
  await act(async () =>
    buttons()
      .filter((one) => one.textContent!.trim() === l.asks.give)[1]
      .click(),
  );
  await choose("old.pdf");
  const rows = [...document.querySelectorAll(".quality-asks li")].map((one) => one.textContent);
  expect(rows[0]).not.toContain(t.errors.file_expired);
  expect(rows[1]).toContain(t.errors.file_expired);
  expect(document.querySelector("dialog")).toBeNull();
});

test("в «Товарах» виден документ; отбор «Без документа о качестве» — тем, кто ведёт базу", async () => {
  const item = {
    ...{ id: 1, code: "A1", name: "Соль", article: "", unit: "кг", group_name: "", pack_unit: "" },
    ...{ pack_size: null, other_codes: [], prices: [], substitutes: [] },
    ...{ free_without: null, free_with: null },
  };
  const quality = { id: 4, valid_until: "2026-12-22", expired: true };
  const items = [
    { ...item, quality },
    { ...item, id: 2, code: "A2", quality: null },
  ];
  net.answers = { "/api/v1/products": { items, total: 2, price_types: [], synced_at: AT } };
  const { default: Products } = await import("./sections/Products");
  const open = (actions: string[]) =>
    act(async () => {
      const me = { menu: ["products", "documents"], actions } as unknown as Me;
      root.render(createElement(Products, { me, key: actions.join() } as never));
    });
  await open(["library.edit"]);
  const links = [...document.querySelectorAll<HTMLAnchorElement>('a[href*="/library/"]')];
  expect(links.map((one) => one.getAttribute("href"))).toEqual(["/api/v1/library/4/file?view=1"]);
  expect(links[0].parentElement!.className).toContain("late-line");
  const lacks = () => [...document.querySelectorAll("option")].map((one) => one.value);
  expect(lacks()).toContain("no_quality");
  await open([]);
  expect(lacks()).not.toContain("no_quality");
});

test("окно «Из базы файлов» называет товары файла и даёт посмотреть его до отправки", async () => {
  const products = [{ id: 1, name: "Соль" }];
  net.answers = { "/chat/library": { items: [library(4, { products })], total: 1 } };
  const { default: LibraryWindow } = await import("./sections/LibraryWindow");
  const nothing = () => undefined;
  await act(async () =>
    root.render(createElement(LibraryWindow, { onSend: nothing, onClose: nothing })),
  );
  expect(text(".price-list label")).toContain("Соль");
  const link = document.querySelector<HTMLAnchorElement>(".price-list a")!;
  expect(link.getAttribute("href")).toBe("/api/v1/chat/library/4/file");
  expect(link.target).toBe("_blank");
});

test("ответ технолога — это дело дня, а плитка ведёт к товарам без документа", () => {
  const row = { order_id: 7, client: "Проба", ready: 1, refused: 0 };
  expect(nothingToday({} as RoleDay, 0)).toBe(true);
  expect(nothingToday({ papers: [row] } as unknown as RoleDay, 0)).toBe(false);
  expect(tilePlace("no_quality", ["products"])).toEqual(["products", "no_quality"]);
});

test("«Мой день» называет заказ с ответом технолога и открывает его", async () => {
  const row = { order_id: 7, client: "Кафе Айна", ready: 1, refused: 2 };
  net.answers = {
    "/api/v1/today": { papers: [row] },
    "/orders/attention": [],
    "/chat/alerts": { items: [] },
    "/orders/7": { ...base, quality: null } as unknown as Order,
  };
  const { default: MyDay } = await import("./sections/MyDay");
  const me = { id: 1, role: "manager", menu: ["my_day", "orders"], actions: ["orders.work"] };
  await act(async () => root.render(createElement(MyDay, { me } as never)));
  const block = [...document.querySelectorAll(".day-block")].find((one) =>
    one.querySelector("h2")?.textContent!.startsWith(t.roleDay.papers),
  )!;
  expect(block.textContent).toContain("Кафе Айна");
  expect(block.textContent).toContain(t.roleDay.papersLine(1, 2));
  await act(async () => block.querySelector("button")!.click());
  expect(text("dialog")).toContain(t.orders.title(7));
});
