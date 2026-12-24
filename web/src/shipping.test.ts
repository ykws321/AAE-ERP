// @vitest-environment jsdom
// Когда и куда везти заказ (T75): строка в заказе, форма, метки в списке склада.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import type { Me } from "./api";
import { formatDate, today } from "./format";
import { detailLabel, detailText } from "./audit";
import { shipDay, shipLate, shipPlace } from "./orders";
import OrderWindow from "./sections/OrderWindow";
import { OrderCard } from "./sections/Orders";
import { t } from "./strings";
import type { OrderRow } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const net = vi.hoisted(() => ({
  order: {} as Record<string, unknown>,
  posts: [] as [string, unknown][],
  refuse: "",
}));
vi.mock("./api", async (load) => {
  const real = await load<typeof import("./api")>();
  return {
    ...real,
    getJson: async (path: string) => {
      if (path.endsWith("/setup")) return { price_types: [], reasons: [] };
      return path.includes("/orders/clients/") ? { frequent: [] } : net.order;
    },
    postJson: async (path: string, body: object) => {
      net.posts.push([path, body]);
      if (net.refuse) throw new real.ApiError(422, net.refuse);
      return (net.order = { ...net.order, ...(path.endsWith("/shipping") ? {} : body) });
    },
  };
});

const s = t.orders.shipping;
const [PAST, FUTURE] = ["2020-02-03", "2199-12-31"];
const AT = "2026-12-01T08:05:00Z";
const row = (more: object = {}) =>
  ({
    ...{
      id: 7,
      client_id: 3,
      client_name: "Проба",
      stage: "reserve",
      client_city: "Астана",
      stage_at: AT,
      owner: "Дана",
    },
    ...{ total: "0", reasons: [], missing: 0, supply: "", packed: false, shipped: false },
    ...{ due_on: null, deferral_days: 0, reserve_released: false, returned: false },
    ...{ ship_on: null, ship_way: "", ship_to: "", ...more },
  }) as unknown as OrderRow;
const order = (more: object = {}) => ({
  ...row(),
  ...{ docs: "with", note: "", price_type_id: null, checks: [], files: [], history: [] },
  ...{ actions: ["shipping"], places: [], lines_items: [], updated_at: AT, ...more },
});

let root: Root;
beforeEach(() => {
  [net.posts, net.refuse] = [[], ""];
  Element.prototype.scrollIntoView = () => undefined;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});
const clean = (text: string) => text.replaceAll("\u00a0", " ");
const page = () => clean(document.body.textContent!);
const line = () => document.querySelector(".ship-line");
const button = (label: string) =>
  [...document.querySelectorAll<HTMLButtonElement>("button")].find(
    (item) => item.textContent === label,
  );
const press = (label: string) => act(async () => button(label)!.click());
const open = async (more: object = {}) => {
  net.order = order(more);
  const me = { id: 1, menu: ["orders"], actions: [], role: "manager" } as unknown as Me;
  await act(async () =>
    root.render(createElement(OrderWindow, { me, orderId: 7, onClose: () => undefined })),
  );
};
const input = (type: string) =>
  document.querySelector<HTMLInputElement>(`form input[type="${type}"], form input[list]`);
const type = (item: HTMLInputElement, value: string) =>
  act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(item, value);
    item.dispatchEvent(new Event("input", { bubbles: true }));
  });
const save = () =>
  act(async () =>
    document
      .querySelector("form")!
      .dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })),
  );

describe("слова", () => {
  test("день виден, пока товар не уехал, просрочка — только после этого дня", () => {
    const day = s.on(formatDate(FUTURE));
    expect(shipDay(row({ ship_on: FUTURE }))).toBe(day);
    expect(shipDay(row({ ship_on: FUTURE, shipped: true }))).toBe("");
    for (const stage of ["closed", "cancelled"])
      expect([shipDay(row({ ship_on: PAST, stage })), shipLate(row({ ship_on: PAST, stage }))]) // prettier-ignore
        .toEqual(["", false]);
    expect(shipDay(row())).toBe("");
    expect(shipLate(row({ ship_on: PAST }))).toBe(true);
    expect(shipLate(row({ ship_on: PAST, shipped: true }))).toBe(false);
    expect(shipLate(row({ ship_on: today() }))).toBe(false);
    expect(shipLate(row())).toBe(false);
  });

  test("место: адрес, самовывоз или ничего", () => {
    expect(clean(shipPlace(row({ ship_way: "delivery", ship_to: "Абая 5" })))).toBe(
      "Доставка: Абая 5",
    );
    expect(shipPlace(row({ ship_way: "pickup" }))).toBe("Самовывоз");
    expect(shipPlace(row())).toBe("");
  });

  test("журнал называет день и способ словами", () => {
    expect(detailLabel("on", FUTURE)).toBe(t.auditFields.day);
    expect(detailText("orders.shipping_set", "way", "pickup")).toBe("Самовывоз");
    expect(detailLabel("way", "pickup")).toBe(t.auditFields.way);
  });
});

describe("карточка в списке склада", () => {
  const show = (more: object) =>
    act(async () =>
      root.render(createElement(OrderCard, { row: row(more), onOpen: () => undefined })),
    );

  test("день и место стоят на карточке, прошедший день — красный", async () => {
    await show({ ship_on: PAST, ship_way: "delivery", ship_to: "Абая 5" });
    expect(page()).toContain("Доставка: Абая 5");
    expect(document.querySelector(".badge.status-refused")!.textContent).toBe(
      s.mark(formatDate(PAST)),
    );
    await show({ ship_on: FUTURE });
    expect(page()).toContain(clean(s.mark(formatDate(FUTURE))));
    expect(document.querySelector(".status-refused")).toBeNull();
    await show({});
    expect(document.querySelector(".badge.num")).toBeNull();
    await show({ reasons: ["ship_late"] });
    expect(document.querySelector(".status-refused")!.textContent).toBe(t.orderAttention.ship_late);
  });
});

describe("окно заказа", () => {
  test("ничего не указано: менеджера CRM просит указать, складу не показывает пустую строку", async () => {
    await open();
    expect(clean(line()!.textContent!)).toBe(clean(s.none + s.set));
    await act(async () => root.render(null));
    await open({ actions: ["pack"] });
    expect(line()).toBeNull();
  });

  test("склад видит день и место без кнопки, прошедший день — красным", async () => {
    await open({ actions: ["pack"], ship_on: PAST, ship_way: "pickup" });
    expect(clean(line()!.textContent!)).toBe(clean(`${s.on(formatDate(PAST))} · Самовывоз`));
    expect(line()!.className).toContain("late");
    await act(async () => root.render(null));
    await open({ actions: ["pack"], ship_on: FUTURE });
    expect(clean(line()!.textContent!)).toBe(clean(`${s.on(formatDate(FUTURE))} · ${s.noPlace}`));
    expect(line()!.className).not.toContain("late");
    await act(async () => root.render(null));
    // Самовывоз выбрали после доставки: прежний адрес заказ помнит, а строка его не пишет.
    await open({ actions: ["pack"], ship_way: "pickup", ship_to: "Абая 5" });
    expect(line()!.textContent).toBe("Самовывоз"); // «день не назван» — дело менеджера
    expect(line()!.querySelector("a")).toBeNull();
  });

  test("форма берёт прежний адрес и отправляет день, способ и место", async () => {
    await open({ places: ["Рыскулова 12", "Абая 5"] });
    await press(s.set);
    expect(input("text")!.value).toBe("Рыскулова 12");
    expect([...document.querySelectorAll("datalist option")]).toHaveLength(2);
    expect(input("date")!.min).toBe(today());
    await type(document.querySelector<HTMLInputElement>('input[type="date"]')!, FUTURE);
    await save();
    expect(net.posts).toEqual([
      ["/api/v1/orders/7/shipping", { ship_on: FUTURE, way: "delivery", place: "Рыскулова 12" }],
    ]);
    expect(document.querySelector("form")).toBeNull(); // сохранено — форма закрылась
  });

  test("самовывоз не спрашивает адрес, пустой день — без дня", async () => {
    await open({ ship_way: "delivery", ship_to: "Абая 5" });
    expect(clean(line()!.textContent!)).toBe(clean(`${s.noDay} · Доставка: Абая 5${s.edit}`));
    // Адрес открывает карту: водителю его не переписывают (T62, круг 84).
    const map = line()!.querySelector("a")!;
    expect([map.textContent, decodeURIComponent(map.href)]).toEqual([
      "Абая 5",
      "https://www.google.com/maps/search/?api=1&query=Астана, Абая 5",
    ]);
    await press(s.edit);
    expect(document.querySelector("form input[list]")).not.toBeNull();
    await press(t.orderWays.pickup);
    expect(document.querySelector("form input[list]")).toBeNull();
    expect(button(t.orderWays.pickup)!.getAttribute("aria-pressed")).toBe("true");
    await save();
    expect(net.posts[0][1]).toEqual({ ship_on: null, way: "pickup", place: "Абая 5" });
  });

  test("указанное раньше важнее подсказки: свой адрес и свой способ", async () => {
    await open({ ship_way: "delivery", ship_to: "Абая 5", places: ["Рыскулова 12"] });
    await press(s.edit);
    expect(input("text")!.value).toBe("Абая 5");
    await act(async () => root.render(null));
    await open({ ship_way: "pickup" });
    await press(s.edit);
    expect(button(t.orderWays.pickup)!.getAttribute("aria-pressed")).toBe("true");
  });

  test("набранное в черновике уходит до формы: ответ об отгрузке его не сотрёт", async () => {
    const draft = { stage: "draft", actions: ["edit", "shipping"] };
    const note = async () => {
      const field = document.querySelector<HTMLTextAreaElement>("textarea")!;
      await act(async () => {
        const set = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!;
        set.call(field, "Звонить заранее");
        field.dispatchEvent(new Event("input", { bubbles: true }));
      });
    };
    await open(draft);
    await note();
    await press(s.set);
    expect(net.posts.map(([path]) => path)).toEqual(["/api/v1/orders/7"]);
    expect(net.posts[0][1]).toMatchObject({ note: "Звонить заранее" });
    expect(input("date")).not.toBeNull();
    // Черновик не сохранился: форма не открывается, ошибка видна у черновика.
    await act(async () => root.render(null));
    await open(draft);
    await note();
    net.refuse = "bad_quantity";
    await press(s.set);
    expect(input("date")).toBeNull();
  });

  test("отказ стоит в форме, набранное цело; прежний прошедший день форма принимает", async () => {
    await open({ ship_on: PAST, ship_way: "pickup" });
    await press(s.edit);
    const day = document.querySelector<HTMLInputElement>('input[type="date"]')!;
    expect([day.value, day.min]).toEqual([PAST, PAST]);
    net.refuse = "bad_ship_date";
    await save();
    expect(document.querySelector("form")!.textContent).toContain(t.errors.bad_ship_date);
  });
});
