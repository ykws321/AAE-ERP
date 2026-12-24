// Круг 76 (T62): что связано с 1С, экран говорит до нажатия; ключ кодов ставят и с 1 телефона.
import { act, createElement } from "react";
import type { FunctionComponent, ReactNode } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Me } from "./api";
import { StartView } from "./nav";
import { cardFigures } from "./pricecards";
import { goodsPrice, linkNote } from "./site";
import type { SiteCatalogItem, SiteProduct } from "./site";
import { t } from "./strings";
import type { PriceCard } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root;
let reads: Record<string, unknown>;
let sent: [string, Record<string, unknown>][];
let copied: string[];
let phone: boolean;

const clean = (value: string) => value.replaceAll(/[\u00a0\u202f]/g, " ");
const page = () => clean(document.body.textContent ?? "");
const wait = (ms = 0) => act(async () => new Promise((done) => setTimeout(done, ms)));
const button = (name: string) =>
  [...document.querySelectorAll("button")].find(
    (item) => clean(item.textContent!.trim()) === clean(name),
  );
const press = async (item: HTMLElement | undefined) => {
  expect(item).toBeTruthy();
  await act(async () => item!.click());
  await wait();
};
const show = async (screen: ReactNode, view = "") => {
  await act(async () => root.render(createElement(StartView, { value: view }, screen)));
  await wait(20);
};

beforeEach(() => {
  [reads, sent, copied, phone] = [{}, [], [], false];
  Element.prototype.scrollIntoView = () => undefined;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  vi.stubGlobal("matchMedia", (query: string) => ({
    ...{ matches: phone, media: query },
    ...{ addEventListener: () => undefined, removeEventListener: () => undefined },
  }));
  vi.stubGlobal("navigator", {
    ...{ onLine: true, language: "ru", userAgent: "" },
    clipboard: { writeText: async (text: string) => void copied.push(text) },
  });
  vi.stubGlobal("fetch", async (path: string, options?: RequestInit) => {
    const url = path.replace("/api/v1", "").split("?")[0];
    if (options?.method === "POST") sent.push([url, JSON.parse(String(options.body ?? "{}"))]);
    return new Response(JSON.stringify(reads[url] ?? {}), {
      headers: { "content-type": "application/json" },
    });
  });
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

describe("карточка клиента и 1С", () => {
  const card = async (in_onec: boolean, items: object[] = []) => {
    const { default: ActPart } = await import("./sections/ActPart");
    reads["/clients/3/act-state"] = { in_onec, items };
    await show(createElement(ActPart, { clientId: 3 }));
  };

  it("покупателя 1С нет — форма акта не показана, причина названа сразу", async () => {
    await card(false);
    expect(document.querySelector("form")).toBeNull();
    expect(page()).toContain(clean(t.clients.acts.notInOnec));
    expect(page()).not.toContain(clean(t.clients.acts.hint));
    expect(page()).not.toContain(t.clients.acts.empty);
  });

  it("покупатель есть — форма работает, прежние акты видны", async () => {
    await card(true);
    expect(page()).toContain(t.clients.acts.empty);
    expect(page()).toContain(clean(t.clients.acts.hint));
    expect(page()).not.toContain(clean(t.clients.acts.notInOnec));
    reads["/clients/3/acts"] = { id: 1, status: "queued", start: "2026-01-01", end: "2026-02-01" };
    await press(button(t.clients.acts.ask));
    expect(sent[0][0]).toBe("/clients/3/acts");
    expect(document.querySelectorAll(".act-list li")).toHaveLength(1);
  });

  it("связь пропала — готовые акты остаются", async () => {
    await card(false, [
      { id: 1, status: "done", number: "7", start: "2026-01-01", end: "2026-02-01" },
    ]);
    expect(document.querySelectorAll(".act-list a")).toHaveLength(1);
  });

  it("«продаж нет» и «карточка не связана» — разные слова", async () => {
    const { default: SalesPart } = await import("./sections/SalesPart");
    const none = { years: [], count: 0, rows: [], more: false };
    reads["/orders/clients/3/sales"] = { ...none, linked: false };
    await show(createElement(SalesPart, { key: "a", clientId: 3 }));
    expect(page()).toContain(clean(t.orders.sales1c.notLinked));
    expect(page()).not.toContain(clean(t.orders.sales1c.empty));
    reads["/orders/clients/3/sales"] = { ...none, linked: true };
    await show(createElement(SalesPart, { key: "b", clientId: 3 }));
    expect(page()).toContain(clean(t.orders.sales1c.empty));
    expect(page()).not.toContain(clean(t.orders.sales1c.notLinked));
  });

  it("внесли БИН — оба блока 1С читаются заново", async () => {
    const { default: ClientCard } = await import("./sections/ClientCard");
    const none = { years: [], count: 0, rows: [], more: false };
    const me = { menu: ["orders"], actions: ["clients.act"] } as unknown as Me;
    const open = (bin: string) =>
      show(
        createElement(ClientCard, {
          ...{ me, canEdit: false, canUndo: false },
          client: { id: 3, name: "Проба", bin, contacts: [], mailing_consent: false } as never,
          ...{ onChange: () => undefined, onClose: () => undefined },
        }),
      );
    reads["/orders/clients/3"] = { orders: [], debt: "0", free_limit: null, overdue_orders: 0 };
    reads["/orders/clients/3/sales"] = { ...none, linked: false };
    reads["/clients/3/act-state"] = { in_onec: false, items: [] };
    await open("");
    expect(page()).toContain(clean(t.orders.sales1c.notLinked));
    reads["/orders/clients/3/sales"] = { ...none, linked: true };
    reads["/clients/3/act-state"] = { in_onec: true, items: [] };
    await open("123456789012");
    expect(page()).toContain(clean(t.orders.sales1c.empty));
    expect(button(t.clients.acts.ask)).toBeTruthy();
  });
});

describe("код входа", () => {
  const f = t.secondFactor;
  const started = { secret: "JBSWY3DPEHPK3PXP", uri: "otpauth://totp/проба", qr: "data:," };
  const setup = async (onPhone: boolean) => {
    phone = onPhone;
    const { CodeSetup } = await import("./sections/SecondFactor");
    reads["/account/totp/start"] = started;
    await show(createElement(CodeSetup, { onDone: () => undefined }));
  };

  it("на телефоне ключ открывают в приложении, а не сканируют со своего же экрана", async () => {
    await setup(true);
    expect(page()).toContain(clean(f.phoneSteps[1]));
    expect(page()).not.toContain("QR");
    await press(button(f.showKey));
    expect(document.querySelector("img")).toBeNull();
    const link = document.querySelector<HTMLAnchorElement>("a.code-open")!;
    expect([link.getAttribute("href"), clean(link.textContent!)]).toEqual([
      started.uri,
      clean(f.openApp),
    ]);
    expect(page()).toContain(clean(f.secretPhone));
  });

  it("на компьютере остаётся QR-код", async () => {
    await setup(false);
    expect(page()).toContain(clean(f.steps[1]));
    await press(button(f.showQr));
    expect(document.querySelector("img")!.getAttribute("src")).toBe(started.qr);
    expect(document.querySelector("a.code-open")).toBeNull();
    expect(page()).toContain(clean(f.secretLabel));
  });

  it("ключ копируют целиком, без пробелов групп", async () => {
    await setup(true);
    await press(button(f.showKey));
    await press(button(f.copy));
    expect(copied).toEqual([started.secret]);
    expect(button(f.copied)).toBeTruthy();
  });
});

describe("экономика клиента", () => {
  const card = {
    ...{ id: 7, name: "Торт", industry_id: 2, industry: "Пекарни", clients: 2, lines: [] },
    ...{ sale_price: "2250.00", units_per_day: "80.00", price_type: "Опт", missing: 0 },
    ...{ other_share: "35.00", unit_other: "787.50", extra_cost: "120.00", unit_cost: "1205.00" },
    ...{ unit_margin: "257.50", margin_share: "11.4", segment_month: "500000.00" },
  } as unknown as PriceCard;
  const keys = (over: object) => cardFigures({ ...card, ...over }).map((row) => row.key);
  const cards = async (over: object = {}) => {
    const { default: PriceCards } = await import("./sections/PriceCards");
    reads["/prices/cards"] = { can_edit: false, items: [{ ...card, ...over }] };
    await show(createElement(PriceCards, { setup: { industries: [] } as never }));
  };

  it("ёмкость сегмента есть, только когда в нём есть клиенты", () => {
    expect(keys({})).toContain("segment_month");
    expect(keys({ clients: 0 })).not.toContain("segment_month");
    expect(keys({ industry_id: null })).not.toContain("segment_month");
  });

  it("цена минус себестоимость не равна марже: карточка называет вычеты", async () => {
    await cards();
    expect(page()).toContain("прочие расходы: 787,50 ₸, это 35 % цены.");
    expect(page()).toContain("сырьё не от нас: 120 ₸.");
  });

  it("вычетов нет — строки тоже нет", async () => {
    await cards({ other_share: "0.00", unit_other: "0.00", extra_cost: "0.00" });
    expect(page()).toContain("Торт");
    expect(page()).not.toContain("прочие расходы");
    expect(page()).not.toContain("сырьё не от нас");
  });
});

describe("товар сайта и 1С", () => {
  const s = t.site;
  const goods = (
    id: number,
    price: string | null,
    over: Partial<SiteCatalogItem> = {},
  ): SiteCatalogItem => ({
    ...{
      id,
      name: `Начинка ${id}`,
      unit: "кг",
      pack_size: null,
      pack_unit: "",
      price,
      own: price,
      ...over,
    },
  });
  const product = (id: string, crm: number | null, price: number | null) =>
    ({
      ...{ id, name: `Товар ${id}`, short: "", note: "", pack: "", kg: null, price, crm },
      ...{ cat: "c", mat: "paste", hex: "#000000", photo: "", hidden: false },
    }) as unknown as SiteProduct;
  const texts = { name: 120, short: 40, note: 200, pack: 40 };
  const open = async (
    products: SiteProduct[],
    crm: Record<string, SiteCatalogItem>,
    price_type_id: number | null = 1,
  ) => {
    reads["/site"] = {
      ...{ url: "", key_set: true, price_type_id, price_types: [], problems: [], crm },
      ...{ unpublished: [], draft_at: null, draft_by: "", version: null, versions: [] },
      ...{ pushed_at: null, push_error: "", leads_at: null, leads_error: "", photos: [] },
      draft: {
        ...{ layout: "palette", contacts: {}, company: {}, texts: {}, tasks: [], hits: [] },
        ...{ cats: [{ id: "c", name: "Начинки", band: "", flow: "" }], products },
      },
      schema: {
        ...{ layouts: [], contacts: [], company: [], texts: [], materials: ["paste"], flows: [] },
        ...{ scenes: [], limits: { products: 50, cats: 9 }, product_text: texts, cat_text: {} },
      },
    };
    const { default: Site } = await import("./sections/Site");
    const me = { actions: [], menu: ["site"] } as unknown as Me;
    await show(createElement(Site as FunctionComponent<{ me: Me }>, { me }), "products");
  };
  const row = (at: number) => document.querySelectorAll<HTMLElement>("button.site-product")[at];
  const priceField = () =>
    [...document.querySelectorAll("label")].some((item) =>
      item.textContent!.startsWith(s.fields.price),
    );

  it("связанный товар назван именем, цена — из 1С, и в форме её не правят", async () => {
    await open([product("a", 5, null)], { 5: goods(5, "1390.00") });
    expect(clean(row(0).textContent!)).toContain("1 390 ₸");
    await press(row(0));
    expect(document.querySelector(".site-crm-linked")!.textContent).toContain("Начинка 5");
    expect(page()).not.toContain("№ 5");
    expect(priceField()).toBe(false);
    expect(page()).toContain(clean(s.crmPrice));
  });

  it("у связанного товара нет цены в 1С — на сайт идёт цена формы, её правят", async () => {
    await open([product("a", 5, 900)], { 5: goods(5, null) });
    expect(clean(row(0).textContent!)).toContain("900 ₸");
    await press(row(0));
    expect(priceField()).toBe(true);
    expect(page()).toContain(clean(s.crmNoPrice));
  });

  it("тип цен сайта не выбран — цены 1С не обещаны, причина названа", async () => {
    await open([product("a", 5, 900)], { 5: goods(5, null) }, null);
    reads["/site/catalog"] = [goods(8, null)];
    await press(row(0));
    expect(page()).toContain(clean(s.crmNoType));
    expect(page()).not.toContain(clean(s.crmNoPrice));
    await press(button(s.crmUnlink));
    await press(button(s.crmSearch));
    expect(document.querySelector(".site-crm-found")!.textContent).toBe("Начинка 8");
  });

  it("цена 1С за «шт»: форма называет её и вес тары, без веса — цену формы правят", async () => {
    const piece = { unit: "шт", own: "23000.00" };
    await open([product("a", 5, 900), product("b", 6, 900)], {
      5: goods(5, "2300.00", { ...piece, pack_size: "0.900", pack_unit: "кг" }),
      6: goods(6, null, piece),
    });
    expect(clean(row(0).textContent!)).toContain("2 300 ₸");
    expect(clean(row(1).textContent!)).toContain("900 ₸");
    await press(row(0));
    expect(page()).toContain("Из 1С: 23 000 ₸ за шт, в таре 0,9 кг.");
    expect(priceField()).toBe(false);
    await press(row(1));
    expect(page()).toContain("В 1С цена 23 000 ₸ за шт. Сколько в ней кг, по названию не видно");
    expect(priceField()).toBe(true);
  });

  it("пояснение цены: за кг, за тонну без тары, за «шт» с тарой, без цены", () => {
    const note = (item: SiteCatalogItem) => clean(linkNote(item));
    expect(note(goods(1, "1390.00", { pack_size: "10.000", pack_unit: "кг" }))).toBe(
      clean(s.crmPrice),
    );
    expect(note(goods(1, "23.00", { unit: "т", own: "23000.00" }))).toBe("Из 1С: 23 000 ₸ за т.");
    expect(note(goods(1, null))).toBe(clean(s.crmNoPrice));
  });

  it("цена в поиске — с единицей", () => {
    const text = (item: SiteCatalogItem) => clean(goodsPrice(item));
    expect(text(goods(1, "1390.00"))).toBe("1 390 ₸ за кг");
    // Цена 1С за «шт», на сайт идёт пересчёт: в поиске стоит то, что увидит покупатель.
    expect(text(goods(1, "1500.00", { unit: "шт", own: "1350.00" }))).toBe("1 500 ₸ за кг");
    expect(text(goods(1, null, { unit: "шт", own: "23000.00" }))).toBe("23 000 ₸ за шт");
    expect(text(goods(1, null, { unit: "", own: "50.00" }))).toBe("50 ₸ за единицу");
    expect(text(goods(1, null))).toBe("нет цены в 1С");
  });

  it("товара больше нет в 1С — экран говорит об этом", async () => {
    await open([product("a", 5, 900)], {});
    await press(row(0));
    expect(page()).toContain(clean(s.crmGone(5)));
  });

  it("выбрали товар 1С — имя и цена видны сразу, до сохранения; связь убрали — цена формы", async () => {
    await open([product("a", null, 900)], {});
    reads["/site/catalog"] = [goods(8, "2500.00")];
    await press(row(0));
    expect(page()).not.toContain(clean(s.crmNoPrice));
    expect(page()).toContain(clean(s.crmHint));
    await press(button(s.crmSearch));
    expect(clean(document.querySelector(".site-crm-found")!.textContent!)).toContain("2 500 ₸");
    await press(document.querySelector<HTMLElement>(".site-crm-found button")!);
    expect(document.querySelector(".site-crm-linked")!.textContent).toContain("Начинка 8");
    expect(clean(row(0).textContent!)).toContain("2 500 ₸");
    await press(button(s.crmUnlink));
    expect(clean(row(0).textContent!)).toContain("900 ₸");
    expect(priceField()).toBe(true);
  });
});
