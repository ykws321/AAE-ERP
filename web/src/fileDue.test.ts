// @vitest-environment jsdom
// Срок сертификата выходил молча (T62, круг 79): агент переставал его предлагать, менеджер слал
// клиенту просроченный, а тот, кто ведёт «Документы», узнавал об этом последним.
import { act, createElement } from "react";
import type { ComponentType } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import App from "./App";
import type { Me } from "./api";
import { setAsker } from "./ask";
import type { Question } from "./ask";
import { FILES_MS, useFilesDue } from "./hooks";
import { StartView, ViewsSlot, Waits } from "./nav";
import type { SectionViews } from "./nav";
import Documents from "./sections/Documents";
import LibraryWindow from "./sections/LibraryWindow";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

type File_ = Record<string, unknown>;
const net = vi.hoisted(() => ({
  gets: [] as [string, Record<string, unknown>][],
  posts: [] as [string, unknown][],
  items: [] as Record<string, unknown>[],
  due: 0,
  asked: 0,
  bare: 0,
  swap: null as Error | null,
  me: null as object | null,
}));
const file = (id: number, more: File_ = {}): File_ => ({
  ...{ id, title: `Сертификат ${id}`, kind: "quality", note: "", products: [], name: "a.pdf" },
  ...{ valid_until: null, expired: false, soon: false, size: 100, sent: 0, archived: false },
  ...{ mime: "", created_at: "2026-12-01T08:05:00Z", text_state: "ok", text_chars: 5 },
  ...more,
});
const late = file(1, { valid_until: "2026-12-18", expired: true });
const near = file(2, { valid_until: "2027-01-10", soon: true });
const far = file(3, { valid_until: "2027-07-10" });
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  fetchMe: () => Promise.resolve(net.me as Me),
  getJson: (path: string, query: Record<string, unknown> = {}) => {
    net.gets.push([path, query]);
    if (path.endsWith("/products/pick")) return Promise.resolve([]);
    if (path.endsWith("/library/due"))
      return Promise.resolve({ count: net.due, asked: net.asked, bare: net.bare });
    return Promise.resolve({ items: net.items, total: net.items.length });
  },
  postJson: (path: string, body: unknown) => {
    net.posts.push([path, body]);
    return Promise.resolve({});
  },
  upload: (path: string, sent: File) => {
    net.posts.push([path, sent.name]);
    return net.swap ? Promise.reject(net.swap) : Promise.resolve(file(9, { title: "Новый" }));
  },
}));

let root: Root;
let views: SectionViews | null = null;
const keepViews = (next: SectionViews | null) => void (views = next);
beforeEach(() => {
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
    this.dispatchEvent(new Event("close"));
  };
  Element.prototype.scrollIntoView = () => undefined;
  Object.assign(net, {
    gets: [],
    posts: [],
    items: [late, near, far],
    due: 0,
    asked: 0,
    bare: 0,
    swap: null,
  });
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  sessionStorage.clear();
  setAsker(null);
  vi.useRealTimers();
});

const show = (actions: string[], view: string | null = null) =>
  act(async () => {
    const me = { menu: ["documents"], actions };
    const page = createElement(Documents as ComponentType<{ me: object }>, { me });
    const start = createElement(StartView.Provider, { value: view }, page);
    const slot = createElement(ViewsSlot.Provider, { value: keepViews }, start);
    root.render(
      createElement(Waits.Provider, { value: { claims: 0, files: 2, papers: 0, bare: 5 } }, slot),
    );
  });
const texts = (css: string) => [...document.querySelectorAll(css)].map((one) => one.textContent);
const press = (label: string) =>
  act(async () => {
    const all = [...document.querySelectorAll<HTMLButtonElement>("button")];
    all.find((one) => one.textContent!.includes(label))!.click();
  });
const lists = () => net.gets.filter(([path]) => path === "/api/v1/library");
const choose = (name: string) =>
  act(async () => {
    const field = document.querySelector<HTMLInputElement>("dialog input[type=file]")!;
    Object.defineProperty(field, "files", { value: [new File(["x"], name)], configurable: true });
    field.dispatchEvent(new Event("change", { bubbles: true }));
  });

test("метка срока: вышел — красная, выходит — жёлтая, нескоро — спокойная", async () => {
  await show([]);
  const look = [...document.querySelectorAll(".file-side .badge")].map((one) => one.className);
  expect(look.map((one) => one.trim())).toEqual(["badge bad", "badge check-question", "badge"]);
});

test("«Истекает срок» просит у сервера только такие документы и говорит, что делать", async () => {
  await show(["library.edit"], "due");
  expect(lists().at(-1)![1]).toMatchObject({ due: "true", archived: "false" });
  expect(document.body.textContent).toContain(t.library.dueHint);
  expect(document.body.textContent).not.toContain(t.library.upload);
  expect(views!.items.find((one) => one.key === "due")).toMatchObject({ count: 2, alarm: true });
});

test("истекающих документов нет: экран говорит об этом прямо, а не «Файлов нет»", async () => {
  net.items = [];
  await show(["library.edit"], "due");
  expect(document.body.textContent).toContain(t.library.dueEmpty);
  expect(document.body.textContent).not.toContain(t.library.emptyHint);
});

test("кто не ведёт базу, видит обычный список: заменить документ он не может", async () => {
  await show([], "due");
  expect(lists().at(-1)![1]).not.toHaveProperty("due");
  expect(views!.items.map((one) => one.key)).not.toContain("due");
  await press("Сертификат 1");
  expect(document.body.textContent).not.toContain(t.library.replace);
});

test("новый файл встаёт на место прежнего, и окно просит его срок", async () => {
  await show(["library.edit"]);
  const moved = vi.fn();
  window.addEventListener("aae-files", moved);
  await press("Сертификат 1");
  expect(texts(".due-note.late p")).toEqual([t.library.dueNote({ expired: true }, "18.12.2026")]);
  const before = lists().length;
  await choose("halal-2027.pdf");
  expect(net.posts).toEqual([["/api/v1/library/1/replace", "halal-2027.pdf"]]);
  expect(document.querySelector<HTMLInputElement>("dialog input[required]")!.value).toBe("Новый");
  expect(texts("dialog .ok-line")).toEqual([t.library.replaced]);
  expect(texts(".due-note")).toEqual([]);
  expect(moved).toHaveBeenCalledTimes(1);
  expect(lists().length).toBe(before + 1);
  window.removeEventListener("aae-files", moved);
});

test("правки карточки уходят раньше нового файла и не пропадают", async () => {
  await show(["library.edit"]);
  await press("Сертификат 1");
  await act(async () => {
    const field = document.querySelector<HTMLInputElement>("dialog input[required]")!;
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
    set.call(field, "Халал");
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await choose("halal-2027.pdf");
  expect(net.posts).toEqual([
    ["/api/v1/library/1", { title: "Халал" }],
    ["/api/v1/library/1/replace", "halal-2027.pdf"],
  ]);
});

test("файл в архиве замены не просит", async () => {
  net.items = [{ ...late, archived: true }];
  await show(["library.edit"], "archive");
  await press("Сертификат 1");
  expect(texts(".due-note")).toEqual([]);
  expect(texts("dialog button")).not.toContain(t.library.replace);
});

test("сервер отказал: окно остаётся, причина видна", async () => {
  const { ApiError } = await import("./api");
  net.swap = new ApiError(409, "file_exists");
  await show(["library.edit"]);
  await press("Сертификат 2");
  expect(texts(".due-note:not(.late) p")).toEqual([
    t.library.dueNote({ expired: false }, "10.01.2027"),
  ]);
  await choose("same.pdf");
  expect(document.querySelector("dialog")!.textContent).toContain(t.errors.file_exists);
  expect(texts("dialog .ok-line")).toEqual([]);
});

test("документ действует долго: замена стоит среди действий, полосы о сроке нет", async () => {
  await show(["library.edit"]);
  await press("Сертификат 3");
  expect(texts(".due-note")).toEqual([]);
  expect(texts("dialog button").filter((one) => one === t.library.replace)).toHaveLength(1);
});

test("просроченный документ уходит клиенту только после вопроса", async () => {
  const onSend = vi.fn();
  const asked: Question[] = [];
  let answer = false;
  setAsker(async (question) => {
    asked.push(question);
    return answer;
  });
  const window_ = createElement(LibraryWindow, { onSend, onClose: () => undefined });
  await act(async () => root.render(window_));
  expect(texts(".price-list .late-line")).toEqual([t.library.expired("18.12.2026")]);
  const boxes = document.querySelectorAll<HTMLInputElement>(".price-list input");
  await act(async () => boxes[1].click());
  await press(t.chat.librarySend(1));
  expect(asked).toEqual([]);
  expect(onSend).toHaveBeenCalledTimes(1);
  await act(async () =>
    document.querySelectorAll<HTMLInputElement>(".price-list input")[1].click(),
  );
  await press(t.chat.librarySend(2));
  expect(asked).toEqual([t.chat.expiredAsk("«Сертификат 1»")]);
  expect(onSend).toHaveBeenCalledTimes(1);
  answer = true;
  await press(t.chat.librarySend(2));
  expect(onSend).toHaveBeenCalledTimes(2);
});

test("число в меню растёт само и меняется сразу после замены", async () => {
  vi.useFakeTimers();
  let seen = -1;
  const Probe = ({ on }: { on: boolean }) => {
    seen = useFilesDue(on).count;
    return null;
  };
  net.due = 3;
  await act(async () => root.render(createElement(Probe, { on: true })));
  expect(seen).toBe(3);
  net.due = 2;
  await act(async () => void window.dispatchEvent(new Event("aae-files")));
  expect(seen).toBe(2);
  net.due = 4;
  await act(async () => void (await vi.advanceTimersByTimeAsync(FILES_MS)));
  expect(seen).toBe(4);
  net.gets = [];
  await act(async () => root.render(createElement(Probe, { on: false, key: "off" })));
  expect(net.gets).toEqual([]);
});

const menu = (more: object = {}) => ({
  ...{ email: "a@example.kz", role: "catalog_keeper", first_name: "", last_name: "" },
  ...{ menu: ["products", "documents"], actions: ["library.edit"], viewed: null, ...more },
});
const openApp = async (me: object) => {
  net.me = me;
  net.gets = [];
  window.history.replaceState(null, "", "#/documents/active");
  await act(async () => root.render(createElement(App, { key: JSON.stringify(me) })));
};
const asked = () => net.gets.some(([path]) => path.endsWith("/library/due"));

test("число стоит в меню у «Документов» и нигде больше", async () => {
  net.due = 2;
  await openApp(menu());
  const marks = [...document.querySelectorAll(".tabbar .nav-count")];
  expect(marks.map((one) => one.getAttribute("aria-label"))).toEqual([t.library.dueCount(2)]);
  expect(marks[0].textContent).toBe("2");
});

test("файлы без товара видны в разделе, а в меню их числа нет", async () => {
  Object.assign(net, { due: 2, bare: 7 });
  await openApp(menu());
  expect(document.querySelector(".tabbar .nav-count")!.textContent).toBe("2");
  const chip = [...document.querySelectorAll("button")].find((one) =>
    one.textContent!.includes(t.library.bare.view),
  );
  expect(chip!.textContent).toContain("7");
});

test("просьбы менеджеров о документах входят в число и названы отдельно", async () => {
  Object.assign(net, { due: 2, asked: 3 });
  await openApp(menu());
  const mark = document.querySelector(".tabbar .nav-count")!;
  expect(mark.textContent).toBe("5");
  expect(mark.getAttribute("aria-label")).toContain(t.library.dueCount(2));
  expect(mark.getAttribute("aria-label")).toContain(t.library.asks.count(3));
});

test("кто базу не ведёт и кто смотрит чужой экран, числа не спрашивает", async () => {
  net.due = 2;
  await openApp(menu());
  expect(asked()).toBe(true);
  await openApp(menu({ actions: [] }));
  expect(asked()).toBe(false);
  await openApp(menu({ viewed: { id: 2, name: "Дана" } }));
  expect(asked()).toBe(false);
});
