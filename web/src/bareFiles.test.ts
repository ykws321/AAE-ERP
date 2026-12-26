// @vitest-environment jsdom
// Первое наполнение «Документов» (T62, круг 114): 40 сертификатов и фото загрузили пачкой. CRM молчала,
// что без товара заказ их не видит, фото «IMG_1007» открывали в другой вкладке, а после каждой записи
// искали в списке следующий файл.
import { act, createElement } from "react";
import type { ComponentType } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { needsProduct, productWords } from "./library";
import { StartView, ViewsSlot, Waits } from "./nav";
import type { SectionViews } from "./nav";
import Documents from "./sections/Documents";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const net = vi.hoisted(() => ({
  gets: [] as [string, Record<string, unknown>][],
  posts: [] as [string, unknown][],
  items: [] as Record<string, unknown>[],
  refuse: false,
}));
const file = (id: number, title: string, more: object = {}) => ({
  ...{ id, title, kind: "quality", note: "", products: [], name: `${id}.pdf`, mime: "" },
  ...{ valid_until: null, expired: false, soon: false, size: 100, sent: 0, archived: false },
  ...{ created_at: "2026-12-01T08:05:00Z", text_state: "ok", text_chars: 5 },
  ...more,
});
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string, query: Record<string, unknown> = {}) => {
    net.gets.push([path, query]);
    if (path.endsWith("/products/pick")) return Promise.resolve([{ id: 5, name: "Глазурь белая" }]);
    return Promise.resolve({ items: net.items, total: net.items.length });
  },
  postJson: (path: string, body: unknown) => {
    net.posts.push([path, body]);
    return Promise.resolve({});
  },
  upload: (path: string, sent: File) => {
    net.posts.push([path, sent.name]);
    if (net.refuse) return Promise.reject(new Error("нет"));
    return Promise.resolve(file(9, sent.name));
  },
}));

let root: Root;
let views: SectionViews | null = null;
const keep = (next: SectionViews | null) => {
  views = next;
};

beforeEach(() => {
  vi.useFakeTimers();
  window.localStorage.clear();
  window.sessionStorage.clear();
  net.gets = [];
  net.posts = [];
  net.refuse = false;
  net.items = [
    file(1, "Сертификат халал глазурь белая"),
    file(2, "IMG_1007", { kind: "photo", name: "IMG_1007.jpg", mime: "image/jpeg" }),
    file(3, "Декларация пектин"),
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
  vi.useRealTimers();
});

const show = (view: string, actions = ["library.edit"]) =>
  act(async () => {
    const me = { menu: ["documents"], actions };
    const page = createElement(Documents as ComponentType<{ me: object }>, { me });
    const start = createElement(StartView.Provider, { value: view }, page);
    const slot = createElement(ViewsSlot.Provider, { value: keep }, start);
    const waits = { claims: 0, files: 0, papers: 0, bare: 3 };
    root.render(createElement(Waits.Provider, { value: waits }, slot));
  });
const press = (label: string) =>
  act(async () => {
    const all = [...document.querySelectorAll<HTMLButtonElement>("button")];
    all.find((one) => one.textContent!.includes(label))!.click();
  });
const wait = () => act(async () => void (await vi.advanceTimersByTimeAsync(600)));
const type = async (text: string, css = "dialog input[type=search]") => {
  const field = document.querySelector<HTMLInputElement>(css)!;
  const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
  await act(async () => {
    set.call(field, text);
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await wait();
};
const titleField = () => document.querySelector<HTMLInputElement>("dialog input[required]")?.value;
const lists = () => net.gets.filter(([path]) => path === "/api/v1/library");

test("вид «Без товара» просит только такие файлы и говорит, зачем указать товар", async () => {
  await show("bare");
  expect(lists().at(-1)![1]).toMatchObject({ bare: "true", archived: "false" });
  expect(document.body.textContent).toContain(t.library.bare.hint);
  expect(document.body.textContent).not.toContain(t.library.upload);
  expect(views!.items.find((one) => one.key === "bare")).toMatchObject({ count: 3 });
});

test("переход из общего списка просит файлы заново", async () => {
  await show("active");
  expect(lists().at(-1)![1]).not.toHaveProperty("bare");
  await act(async () => views!.pick("bare"));
  expect(lists().at(-1)![1]).toMatchObject({ bare: "true" });
});

test("вид видит только тот, кто ведёт базу", async () => {
  await show("bare", []);
  expect(views!.items.map((one) => one.key)).toEqual(["active", "archive"]);
  expect(lists().at(-1)![1]).not.toHaveProperty("bare");
});

test("все файлы с товаром: экран говорит об этом, а не «Файлов нет»", async () => {
  net.items = [];
  await show("bare");
  expect(document.body.textContent).toContain(t.library.bare.empty);
  expect(document.body.textContent).not.toContain(t.library.emptyHint);
});

test("в списке видно, у какого файла нет товара", async () => {
  net.items = [
    file(1, "Без"),
    file(2, "С товаром", { products: [{ id: 5, name: "Мак" }], valid_until: "2027-07-10" }),
    file(3, "Прайс", { kind: "price" }),
  ];
  await show("active");
  const lines = [...document.querySelectorAll(".file-main small")].map((one) => one.textContent);
  expect(lines.map((line) => line!.includes(t.library.bare.none))).toEqual([true, false, false]);
  expect(lines.map((line) => line!.includes(t.library.noTerm))).toEqual([true, false, false]);
});

test("сохранил — открылся следующий, после последнего — предыдущий", async () => {
  await show("bare");
  await press("Сертификат халал");
  await press(t.library.saveNext);
  expect(titleField()).toBe("IMG_1007");
  await press(t.library.saveNext);
  expect(titleField()).toBe("Декларация пектин");
  await press(t.library.saveNext);
  expect(titleField()).toBe("IMG_1007");
});

test("закрыли карточку без записи — следующий файл не открывается", async () => {
  await show("bare");
  await press("Сертификат халал");
  await act(async () => {
    document.querySelector<HTMLButtonElement>(`dialog button[aria-label="${t.close}"]`)!.click();
  });
  expect(titleField()).toBeUndefined();
  expect(net.posts).toEqual([]);
});

test("последний файл и обычный список: кнопка «Сохранить» закрывает карточку", async () => {
  await show("active");
  await press("Сертификат халал");
  expect(document.body.textContent).not.toContain(t.library.saveNext);
  await press(t.library.save);
  expect(titleField()).toBeUndefined();
  await act(async () => root.unmount());
  root = createRoot(document.body.appendChild(document.createElement("div")));
  net.items = [file(1, "Сертификат один")];
  await show("bare");
  await press("Сертификат один");
  expect(document.body.textContent).not.toContain(t.library.saveNext);
});

test("подбор товара начинается со слов из названия файла", async () => {
  await show("bare");
  await press("Сертификат халал");
  await wait();
  const asked = net.gets.filter(([path]) => path.endsWith("/products/pick"));
  expect(asked.map(([, query]) => query.q)).toEqual(["глазурь белая"]);
  await press("Глазурь белая");
  await press(t.library.saveNext);
  expect(net.posts).toEqual([["/api/v1/library/1", { product_ids: [5], products_was: [] }]]);
});

test("у прайса и у файла с товаром подбор пуст, а название не меняется", async () => {
  net.items = [
    file(1, "Прайс глазурь", { kind: "price" }),
    file(2, "IMG_1007", { kind: "photo", products: [{ id: 7, name: "Мак" }] }),
  ];
  await show("active");
  await press("Прайс глазурь");
  await wait();
  expect(net.gets.some(([path]) => path.endsWith("/products/pick"))).toBe(false);
  await press(t.library.save);
  await press("IMG_1007");
  await type("глазурь");
  await press("Глазурь белая");
  expect(titleField()).toBe("IMG_1007");
});

test("фото с именем от камеры получает имя товара, своё название остаётся", async () => {
  const pick = async (name: string) => {
    await press(name);
    await type("глазурь");
    await press("Глазурь белая");
    return titleField();
  };
  await show("active");
  expect(await pick("IMG_1007")).toBe("Глазурь белая");
  await press(t.library.save);
  expect(net.posts).toEqual([
    ["/api/v1/library/2", { title: "Глазурь белая", product_ids: [5], products_was: [] }],
  ]);
  expect(await pick("Декларация пектин")).toBe("Декларация пектин");
});

test("название, которое человек набрал сам, остаётся", async () => {
  await show("active");
  await press("IMG_1007");
  await type("Фото 12", "dialog input[required]");
  await type("глазурь");
  await press("Глазурь белая");
  expect(titleField()).toBe("Фото 12");
});

test("фото видно в карточке, строки о тексте у него нет", async () => {
  await show("bare");
  await press("IMG_1007");
  const photo = document.querySelector<HTMLImageElement>("dialog img")!;
  expect(photo.getAttribute("src")).toBe("/api/v1/library/2/file?view=1");
  expect(document.querySelector("dialog")!.textContent).not.toContain(t.library.text("ok", 5));
  await act(async () => void photo.dispatchEvent(new Event("error")));
  expect(document.querySelector("dialog img")).toBeNull();
});

test("после загрузки сертификатов CRM ведёт к файлам без товара, после прайсов — нет", async () => {
  const load = async (kind: string) => {
    await press(t.library.upload);
    // Строка списка тоже кнопка и тоже называет вид файла: нажимаем пункт меню.
    const items = [...document.querySelectorAll<HTMLButtonElement>(".flyout button")];
    await act(async () => items.find((one) => one.textContent === t.libraryKinds[kind])!.click());
    const field = document.querySelector<HTMLInputElement>("input[type=file]")!;
    const files = [new File(["x"], "a.pdf")];
    Object.defineProperty(field, "files", { value: files, configurable: true });
    await act(async () => void field.dispatchEvent(new Event("change", { bubbles: true })));
    await wait();
  };
  await show("active");
  net.refuse = true;
  await load("quality");
  expect(document.body.textContent).not.toContain(t.library.bare.after);
  net.refuse = false;
  await load("price");
  expect(document.body.textContent).not.toContain(t.library.bare.after);
  await load("quality");
  expect(document.body.textContent).toContain(t.library.bare.after);
  await press(t.library.bare.open);
  expect(views!.current).toBe("bare");
  expect(document.body.textContent).not.toContain(t.library.bare.after);
});

test.each([
  ["Сертификат халал глазурь белая", "глазурь белая"],
  ["Декларация какао-порошок алкализованный 2026", "какао порошок"],
  ["ДС_Агар-агар 900", "Агар агар"],
  ["удостоверение качества ванилин партия 14", "ванилин"],
  ["ДС на мак для выпечки", "мак выпечки"],
  ["IMG_20261225_1007", ""],
  ["WhatsApp Image 2026-12-25 at 12.00.01", ""],
  ["DSC01234", ""],
  ["scan0001", ""],
  ["PXL_20261225_100712345", ""],
  ["ABCD0123", ""],
  ["ЕАЭС KZ 7500552 сахарная пудра", "сахарная пудра"],
])("слова товара в «%s»", (title, words) => {
  expect(productWords(title)).toBe(words);
});

test("товар нужен сертификату и фото, а прайсу и скану — нет", () => {
  const needs = (kind: string, products: { id: number; name: string }[] = []) =>
    needsProduct({ kind, products });
  expect(["quality", "photo", "price", "scan", "other"].map((kind) => needs(kind))).toEqual([
    ...[true, true, false, false, false],
  ]);
  expect(needs("quality", [{ id: 5, name: "Мак" }])).toBe(false);
});
