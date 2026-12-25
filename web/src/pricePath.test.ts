// @vitest-environment jsdom
// Прайс клиенту (T62, круг 118). Собранный прайс пропадал, когда человек открывал «Шаблоны» или
// другой раздел; товар без цены молча не вставал в прайс; о ценах клиента по условиям не знали ни
// окно отправки, ни диалог; из диалога не уходил шаблон, тип цен которого убрали из 1С.
import { act, createElement } from "react";
import type { FunctionComponent } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ApiError } from "./api";
import type { Me } from "./api";
import { emptySpec, freshDraft, isTouched, previewFacts, typeLocked } from "./prices";
import PriceListWindow from "./sections/PriceListWindow";
import PriceSendWindow from "./sections/PriceSendWindow";
import PriceWindow from "./sections/PriceWindow";
import Prices from "./sections/Prices";
import { t } from "./strings";
import { forgetTyped, keepWork, keptWork, typedAnywhere } from "./typed";
import type { PricePreview, PriceSetup, PriceSpec, PriceTemplate } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const p = t.prices;
const kinds = ["Оптовая", "Розничная", "Особая", "Летняя"].map((name, at) => ({
  ...{ id: at + 1, name, currency: "KZT" },
}));
const setup = {
  price_types: kinds,
  industries: [{ id: 3, name: "Пекарни", count: 5, related: [] }],
  groups: [{ name: "Глазури", count: 1 }],
  ...{ names: {}, synced_at: null, can_edit: false, can_send: true, can_discount: false },
  can_history: true,
} as unknown as PriceSetup;
const template = (id: number, title: string, spec: Partial<PriceSpec> = {}): PriceTemplate => ({
  ...{ id, title, spec: { ...emptySpec(setup), ...spec }, gone_products: [], created_by: "Проба" },
  ...{ mine: true, updated_at: "2026-12-20T05:00:00Z" },
});
const preview = (more: Partial<PricePreview> = {}): PricePreview => ({
  ...{ items: [], total: 7, hidden: 3, price_date: "2026-12-20", price_types: [kinds[0]] },
  ...{ industries: [], discount: "0" },
  ...more,
});

type Sent = { path: string; body: Record<string, unknown> };
const net = vi.hoisted(() => ({ get: {} as Record<string, unknown>, posts: [] as unknown[] }));
let answer: (path: string, body: PriceSpec) => unknown;
const sent = () => net.posts as Sent[];
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) => {
    const found = Object.keys(net.get).find((key) => path.startsWith(key));
    const value = found && net.get[found];
    return value instanceof Error ? Promise.reject(value) : Promise.resolve(value ?? []);
  },
  postJson: (path: string, body: never) => {
    net.posts.push({ path, body });
    return Promise.resolve(answer(path, body));
  },
}));

let root: Root;
const start = () => {
  root = createRoot(document.body.appendChild(document.createElement("div")));
};
beforeEach(() => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval"] });
  forgetTyped();
  net.posts = [];
  net.get = {
    "/api/v1/prices/setup": setup,
    "/api/v1/prices/lists": [template(1, "Пекарни", { industries: [3] })],
  };
  answer = () => preview();
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
    this.dispatchEvent(new Event("close"));
  };
  Element.prototype.scrollIntoView = () => undefined;
  window.matchMedia ??= () => ({ matches: false, addEventListener() {} }) as never;
  start();
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.useRealTimers();
});

const settle = () => act(async () => vi.advanceTimersByTimeAsync(400));
async function show<P extends object>(part: FunctionComponent<P>, props: P) {
  await act(async () => root.render(createElement(part, props)));
  await settle();
}
const all = <T extends Element>(css: string) => [...document.querySelectorAll<T>(css)];
const button = (name: string) =>
  all<HTMLButtonElement>("button").find((one) => one.textContent?.startsWith(name))!;
async function press(name: string) {
  await act(async () => button(name).click());
  await settle();
}
async function type(field: Element, value: string) {
  const proto = Object.getPrototypeOf(field) as object;
  await act(async () => {
    Object.getOwnPropertyDescriptor(proto, "value")!.set!.call(field, value);
    field.dispatchEvent(
      new Event(field.tagName === "SELECT" ? "change" : "input", { bubbles: true }),
    );
  });
  await settle();
}
const text = () => document.body.textContent!;

const me = { id: 22 } as Me;
const heading = () => all<HTMLInputElement>(".price-setup > .field input")[0];
const pressed = () => all(".price-chip[aria-pressed=true]").map((one) => one.textContent);
const chosen = () => all<HTMLSelectElement>(".price-setup select")[0].value;
async function leave() {
  await act(async () => root.unmount());
  start();
}

test("собранный прайс ждёт человека: он открыл другой раздел и вернулся", async () => {
  await show(Prices, { me });
  expect(button(p.startOver)).toBeUndefined(); // менять ещё нечего
  await press("Пекарни");
  await type(heading(), "Прайс для пекарни");
  await leave();
  await show(Prices, { me });
  expect([heading().value, pressed()]).toEqual(["Прайс для пекарни", ["Пекарни5"]]);
  // Другой человек за этим компьютером начинает с пустого прайса.
  await leave();
  await show(Prices, { me: { id: 23 } as Me });
  expect([heading().value, pressed()]).toEqual([p.defaultTitle, []]);
  forgetTyped();
  expect(keptWork("prices.build:22")).toBeUndefined();
});

test("выбор шаблона не стирает сборку насовсем: её можно вернуть", async () => {
  await show(Prices, { me });
  await type(heading(), "Моя сборка");
  await type(all(".price-setup select")[0], "1");
  expect([chosen(), heading().value, pressed()]).toEqual(["1", "Пекарни", ["Пекарни5"]]);
  expect(text()).toContain(p.lastDraft("Моя сборка"));
  await press(t.undo.back);
  expect([chosen(), heading().value, pressed()]).toEqual(["", "Моя сборка", []]);
  expect(text()).not.toContain(p.lastDraft("Моя сборка"));
  await press(p.startOver);
  expect(heading().value).toBe(p.defaultTitle);
  expect(text()).toContain(p.lastDraft("Моя сборка"));
  // Новую сборку уже правят: «Вернуть» меняет их местами, а не теряет вторую.
  await type(heading(), "Вторая");
  await press(t.undo.back);
  expect([heading().value, text().includes(p.lastDraft("Вторая"))]).toEqual(["Моя сборка", true]);
});

test("новая версия CRM ждёт собранный прайс; прайс ушёл клиенту — ждать нечего", async () => {
  net.get["/api/v1/prices/clients"] = [{ ...cafe, price_type: null }];
  await show(Prices, { me });
  expect(typedAnywhere()).toBe(false);
  await type(heading(), "Моя сборка");
  await leave();
  expect(typedAnywhere()).toBe(true);
  await show(Prices, { me });
  await press(p.send);
  await act(async () => document.querySelector<HTMLButtonElement>(`[aria-label="${t.close}"]`)!.click()); // prettier-ignore
  await settle();
  expect([all("dialog").length, typedAnywhere()]).toEqual([0, true]); // закрыл, не отправив
  await press(p.send);
  await type(all("dialog input[type=search]")[0], "кафе");
  await press("Кафе");
  await act(async () => all<HTMLButtonElement>("dialog button[type=submit]")[0].click());
  await settle();
  expect(text()).toContain(p.sent("Кафе"));
  expect([heading().value, typedAnywhere()]).toEqual(["Моя сборка", false]);
  await leave();
  await show(Prices, { me });
  expect([heading().value, typedAnywhere()]).toEqual(["Моя сборка", false]);
  await type(heading(), "Моя сборка 2");
  expect(typedAnywhere()).toBe(true);
});

test("правка шаблона возвращается в тот же шаблон, и второй переход её не теряет", async () => {
  await show(Prices, { me });
  await type(all(".price-setup select")[0], "1");
  await type(heading(), "Пекарни юга");
  await type(all(".price-setup select")[0], "");
  await type(all(".price-setup select")[0], "1");
  expect([chosen(), heading().value]).toEqual(["1", "Пекарни"]);
  await type(all(".price-setup select")[0], "");
  await press(t.undo.back);
  expect([chosen(), heading().value]).toEqual(["1", "Пекарни юга"]);
  expect(document.querySelector(".undo-row")).toBeNull();
});

test("открытый шаблон без правок не считается сборкой, но место держит", async () => {
  await show(Prices, { me });
  await type(all(".price-setup select")[0], "1");
  await leave();
  await show(Prices, { me });
  expect([chosen(), heading().value]).toEqual(["1", "Пекарни"]);
  expect(button(p.startOver)).toBeUndefined();
  await type(all(".price-setup select")[0], "");
  expect(document.querySelector(".undo-row")).toBeNull();
});

test("пока человека не было, шаблон и тип цен убрали: сборка открывается без них", async () => {
  const draft = freshDraft(setup, template(9, "Старый", { price_types: [8, 2], industries: [3] }));
  const spec = { ...draft.spec, price_types: [8, 2] };
  keepWork("prices.build:22", { ...draft, title: "Правка", spec }, true);
  await show(Prices, { me });
  expect([chosen(), heading().value]).toEqual(["", "Правка"]);
  const asked = sent().at(-1)!;
  expect([asked.path, asked.body.price_types]).toEqual(["/api/v1/prices/preview", [2]]);
});

test("что считать правкой: сервер пишет скидку 0.00 и обрезает примечание", () => {
  const fresh = freshDraft(setup, template(1, "Пекарни", { discount: "0.00", note: "Доставка" }));
  expect(fresh.discount).toBe("");
  const same = { ...fresh, title: "Пекарни ", spec: { ...fresh.spec, note: "Доставка " } };
  expect(isTouched({ ...same, discount: "0" }, fresh)).toBe(false);
  expect(isTouched({ ...same, discount: "5" }, fresh)).toBe(true);
  expect(isTouched({ ...same, title: "Кафе" }, fresh)).toBe(true);
  expect(isTouched({ ...same, spec: { ...same.spec, removed: [4] } }, fresh)).toBe(true);
  const seven = freshDraft(setup, template(1, "Пекарни", { discount: "7.50" }));
  expect(seven.discount).toBe("7.50");
  expect(isTouched({ ...seven, discount: "7,5" }, seven)).toBe(false);
});

test("четвёртый тип цен не нажимается, единственный не снимается", async () => {
  expect([typeLocked([1], 1), typeLocked([1], 2)]).toEqual([true, false]);
  expect([typeLocked([1, 2], 1), typeLocked([1, 2, 3], 1), typeLocked([1, 2, 3], 4)]).toEqual([
    ...[false, false, true],
  ]);
  await show(Prices, { me });
  const boxes = () =>
    all("fieldset.price-part")
      .find((one) => one.querySelector("legend")?.textContent === p.priceTypes)!
      .querySelectorAll("input");
  for (const at of [1, 2]) await act(async () => boxes()[at].click());
  expect([...boxes()].map((box) => [box.checked, box.disabled])).toEqual([
    ...[[true, false], [true, false], [true, false], [false, true]], // prettier-ignore
  ]);
});

test("товар добавлен: экран говорит об этом под поиском", async () => {
  net.get["/api/v1/prices/products"] = [
    { id: 4, code: "4", name: "Масло льняное", group: "Масла", measure: "кг" },
  ];
  await show(Prices, { me });
  await type(all(".price-picker input")[0], "масло");
  await press("Масло льняное");
  expect(text()).toContain(p.addedNote("Масло льняное"));
  expect(sent().at(-1)!.body.added).toEqual([4]);
});

const cafe = { id: 5, name: "Кафе", city: "Алматы", activity: "", industries: [] };
async function sendWindow(own: object | null, chosenTypes: number[], doc = preview()) {
  net.get["/api/v1/prices/clients"] = [{ ...cafe, price_type: own }];
  const took: number[] = [];
  const props = {
    ...{ setup, title: "Прайс", spec: { ...emptySpec(setup), price_types: chosenTypes } },
    ...{ listId: null, doc, onIndustries: () => undefined, onClose: () => undefined },
    onType: (id: number) => void took.push(id),
  };
  await show(PriceSendWindow, props);
  await type(all("dialog input[type=search]")[0], "кафе");
  await press("Кафе");
  return { took, props };
}

test("окно отправки сверяет типы прайса с условиями клиента", async () => {
  const { took } = await sendWindow({ id: 2, name: "Розничная" }, [1, 3]);
  expect(text()).toContain(p.otherType("Розничная", ["Оптовая", "Особая"]));
  await press(p.takeType);
  expect(took).toEqual([2]);
});

test("тип клиента уже в прайсе или условий нет: лишней строки нет", async () => {
  await sendWindow({ id: 2, name: "Розничная" }, [1, 2]);
  expect(button(p.takeType)).toBeUndefined();
  await leave();
  await sendWindow(null, [1]);
  expect(button(p.takeType)).toBeUndefined();
});

test("дата в тексте письма — дата цен прайса, пока текст не правили", async () => {
  const { props } = await sendWindow(null, [1]);
  const letter = () => all<HTMLTextAreaElement>("dialog textarea")[0].value;
  expect(letter()).toContain("20.12.2026");
  const newer = preview({ price_date: "2026-12-25", total: 2, hidden: 0 });
  await show(PriceSendWindow, { ...props, doc: newer });
  expect(letter()).toContain("25.12.2026");
  expect(text()).toContain(previewFacts(newer).join("\u00a0· "));
  expect(previewFacts(newer)).toEqual([p.summary(2, 0), p.priceDate("25.12.2026")]);
  expect(previewFacts({ ...newer, price_date: null })).toEqual([p.summary(2, 0)]);
  expect(button(p.sendNow).disabled).toBe(false);
  await type(all("dialog textarea")[0], "Свой текст");
  await show(PriceSendWindow, { ...props, doc: preview({ total: 0 }) });
  expect([letter(), button(p.sendNow).disabled]).toEqual(["Свой текст", true]);
});

test("прайс из диалога: шаблон без убранного типа цен, число товаров, цены клиента", async () => {
  net.get["/api/v1/prices/lists"] = [template(1, "Пекарни", { price_types: [8], industries: [3] })];
  net.get["/api/v1/prices/dialogs/40/type"] = { price_type: { id: 2, name: "Розничная" } };
  answer = (_, body) => preview({ total: body.price_types?.[0] === 2 ? 4 : 7 });
  const done: boolean[] = [];
  await show(PriceListWindow, { dialogId: 40, onClose: (ok: boolean) => void done.push(ok) });
  expect(text()).toContain(t.priceDropped(0, 1, 0, 0));
  expect(text()).toContain(p.summary(7, 3));
  expect(text()).toContain(p.otherType("Розничная", ["Оптовая"]));
  await press(p.takeType);
  expect(text()).toContain(p.summary(4, 3));
  expect(button(p.takeType)).toBeUndefined();
  await act(async () => button(p.sendNow).click());
  const last = sent().at(-1)!;
  expect(last.path).toBe("/api/v1/prices/send");
  expect(last.body).toMatchObject({ dialog_id: 40, list_id: 1, spec: { price_types: [2], industries: [3] } }); // prettier-ignore
  expect(done).toEqual([true]);
});

test("прайс из диалога пуст: отправить нечего", async () => {
  net.get["/api/v1/prices/dialogs/40/type"] = { price_type: null };
  answer = () => preview({ total: 0 });
  await show(PriceListWindow, { dialogId: 40, onClose: () => undefined });
  expect(button(p.sendNow).disabled).toBe(true);
});

const goods = {
  ...{ total: 1, price_types: ["Оптовая", "Розничная"] },
  items: [
    {
      ...{ id: 4, code: "4", name: "Масло", pack_size: null, pack_unit: "" },
      prices: [
        { type: "Оптовая", value: "900.00", currency: "KZT" },
        { type: "Розничная", value: "1000.00", currency: "KZT" },
      ],
    },
  ],
};
const shownType = () => all<HTMLSelectElement>("dialog select")[0].value;

test("цены в диалоге открываются на типе клиента, другой тип отмечен", async () => {
  net.get["/api/v1/products"] = goods;
  net.get["/api/v1/prices/dialogs/40/type"] = { price_type: { id: 2, name: "Розничная" } };
  const texts: string[] = [];
  const props = { dialogId: 40, onClose: () => undefined };
  await show(PriceWindow, { ...props, onInsert: (block: string) => void texts.push(block) });
  expect(shownType()).toBe("Розничная");
  const line = () =>
    all("dialog p").find((one) => one.textContent === t.chat.ownType("Розничная"))!;
  expect(line().className).toBe("muted");
  await act(async () => all<HTMLInputElement>("dialog input[type=checkbox]")[0].click());
  await press(t.chat.priceInsert(1));
  expect(texts[0]).toContain("1\u00a0000");
  await type(all("dialog select")[0], "Оптовая");
  expect([shownType(), line().className]).toEqual(["Оптовая", "notice-warn"]);
});

test("раздел «Прайс» закрыт: цены открываются на первом типе, ошибки нет", async () => {
  net.get["/api/v1/products"] = goods;
  net.get["/api/v1/prices/dialogs/40/type"] = new ApiError(403, "forbidden");
  await show(PriceWindow, { dialogId: 40, onInsert: () => undefined, onClose: () => undefined });
  expect([shownType(), text().includes("Масло")]).toEqual(["Оптовая", true]);
  expect(text()).not.toContain(t.chat.ownTypeLost);
});

// Связь пропала (круг 123): окно молча вставало на первый тип 1С, и клиент получал чужую цену.
test("условия клиента не прочитались: окно говорит это и читает их снова", async () => {
  net.get["/api/v1/products"] = goods;
  net.get["/api/v1/prices/dialogs/40/type"] = new Error("нет связи");
  await show(PriceWindow, { dialogId: 40, onInsert: () => undefined, onClose: () => undefined });
  expect([shownType(), text().includes("Масло")]).toEqual(["Оптовая", true]);
  expect(text()).toContain(t.chat.ownTypeLost);
  net.get["/api/v1/prices/dialogs/40/type"] = { price_type: { id: 2, name: "Розничная" } };
  await press(t.retry);
  expect(shownType()).toBe("Розничная");
  expect(text()).not.toContain(t.chat.ownTypeLost);
});
