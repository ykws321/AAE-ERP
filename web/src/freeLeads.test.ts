// Новый клиент из WhatsApp оставался без менеджера, и РОП его не видел: список стоял только под
// «Все» (T62, круг 74). Теперь такие сделки — первым блоком дня, менеджера назначают в строке.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ApiError } from "./api";
import { DOT, formatMoment } from "./format";
import { t } from "./strings";
import type { Day, Deal } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const AT = "2026-12-24T01:37:00Z";
const net = vi.hoisted(() => ({
  posts: [] as [string, unknown][],
  refuse: false,
  day: {},
  closed: null as string | null,
}));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) => {
    if (path.endsWith("/today")) return Promise.resolve({ sales: true });
    if (path.endsWith("/my-day")) return Promise.resolve(net.day);
    if (path.endsWith("/deals/meta"))
      return Promise.resolve({ people: [{ id: 22, name: "Алия" }], funnels: {} });
    const work = { deals: 7, tasks: 7, rhythm: 0, orders: 0, waiting: 0, samples: 0 };
    return Promise.resolve({ user_id: 0, name: "", ...work });
  },
  postJson: (path: string, body: unknown) => {
    net.posts.push([path.replace("/api/v1", ""), body]);
    if (net.refuse) return Promise.reject(new ApiError(422, "bad_owner"));
    const given = { client: "Лид 2", owner: "Алия", closed_chat: net.closed };
    const moved = { deals: 7, tasks: 7, rhythm: 0, orders: 0, waiting: 0, samples: 0, closed: 3 };
    return Promise.resolve(path.endsWith("/transfer") ? moved : given);
  },
}));

const lead = (id: number) => ({
  id,
  client: `Лид ${id}`,
  source: "whatsapp",
  ...{ funnel: "new_client", stage: "new", stage_at: AT },
});
const day = (count: number, total = count) =>
  ({
    free: Array.from({ length: count }, (_, at) => lead(at + 1)),
    totals: { free: total },
  }) as unknown as Day;

let root: Root;
const seen = { more: 0, open: [] as number[], changed: 0, blind: [] as string[] };

beforeEach(() => {
  Element.prototype.scrollIntoView = () => undefined;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  Object.assign(net, { posts: [], refuse: false, closed: null });
  Object.assign(seen, { more: 0, open: [], changed: 0, blind: [] });
});

afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});

async function show(data: Day, size = 50) {
  const { FreeLeads } = await import("./sections/FreeLeads");
  root = createRoot(document.body.appendChild(document.createElement("div")));
  await act(async () =>
    root.render(
      createElement(FreeLeads, {
        ...{ day: data, size, onMore: () => seen.more++ },
        ...{ onOpen: (id: number) => seen.open.push(id), onChanged: () => seen.changed++ },
        ...{ blind: "", onBlind: (note: string) => seen.blind.push(note) },
      }),
    ),
  );
}

const rows = () => [...document.querySelectorAll<HTMLElement>(".free-leads li")];
const button = (label: string) =>
  [...document.querySelectorAll("button")].find((item) => item.textContent?.trim() === label);
const press = (label: string) => act(async () => button(label)!.click());

async function pick(field: HTMLSelectElement, value: string) {
  await act(async () => {
    field.value = value;
    field.dispatchEvent(new Event("change", { bubbles: true }));
  });
}

test("на экране дня блок стоит первым, а без таких сделок его нет", async () => {
  const none = { overdue: 0, today: 0, terms: 0, leads: 0, idle: 0, due: 0, risk: 0 };
  const lists = { overdue: [], today: [], terms: [], leads: [], idle: [], due: [], risk: [] };
  const me = { actions: ["deals.all"], menu: [], role: "sales_head" };
  const { default: MyDay } = await import("./sections/MyDay");
  for (const count of [2, 0]) {
    const { free, totals } = day(count);
    net.day = { ...lists, free, open: 0, later: 0, totals: { ...none, ...totals } };
    root = createRoot(document.body.appendChild(document.createElement("div")));
    await act(async () => root.render(createElement(MyDay as never, { me })));
    const blocks = [...document.querySelectorAll(".day-grid > *")];
    expect(blocks.findIndex((item) => item.matches(".free-leads"))).toBe(count ? 0 : -1);
    if (count) await act(async () => root.unmount());
  }
});

// Текст зовёт в «Номера» за правилом раздачи: рядом кнопка туда (T62, круг 78).
test("из блока открывается правило, которое раздаёт лиды само", async () => {
  const { MenuCodes, OpenSection } = await import("./nav");
  const { FreeLeads } = await import("./sections/FreeLeads");
  const went = vi.fn();
  const block = createElement(FreeLeads, {
    ...{ day: day(2), size: 50, onMore: () => undefined, onOpen: () => undefined },
    ...{ onChanged: () => undefined, blind: "", onBlind: () => undefined },
  });
  root = createRoot(document.body.appendChild(document.createElement("div")));
  await act(async () =>
    root.render(
      createElement(
        MenuCodes,
        { value: ["chat"] },
        createElement(OpenSection, { value: went }, block),
      ),
    ),
  );
  await press(t.shell.openPlace(t.chat.numbers));
  expect(went).toHaveBeenCalledWith("chat", "numbers");
});

test("строка говорит, откуда лид и с какого времени, и открывает сделку", async () => {
  await show(day(1));
  expect(rows()[0].querySelector("small")!.textContent).toBe(
    `WhatsApp${DOT}Новый лид с\u00a0${formatMoment(AT)}`,
  );
  await act(async () => rows()[0].querySelector("button")!.click());
  expect(seen.open).toEqual([1]);
  expect(button(t.day.freeAll)).toBeUndefined(); // 1 сделку назначают в строке
});

// Компания написала первой (D-259): дело за клиентом, и красного у сделки нет.
test("ждём ответа клиента: строка и карточка воронки говорят это, а не «нет задачи»", async () => {
  await show({ ...day(1), free: [{ ...lead(1), waits: true }] } as unknown as Day);
  expect(document.body.textContent).toContain(`${t.deals.waits} с\u00a0${formatMoment(AT)}`);
  const { DealCard } = await import("./sections/Funnel");
  const card = async (waits: boolean) => {
    const deal = { ...lead(1), waits, has_task: false, due_at: AT, overdue: !waits };
    const parts = { deal: deal as unknown as Deal, showOwner: false, onOpen: () => undefined };
    await act(async () => root.render(createElement(DealCard, parts)));
    return [...document.querySelectorAll(".badge")].map((badge) => [
      badge.textContent,
      badge.classList.contains("status-refused"),
    ]);
  };
  expect(await card(true)).toEqual([[t.deals.waits, false]]);
  expect(await card(false)).toEqual([
    [t.deals.overdue, true],
    [t.deals.noTask, true],
  ]);
});

test("менеджера назначают в строке, отказ стоит в ней же", async () => {
  await show(day(2));
  const second = rows()[1].querySelector("select")!;
  expect(second.getAttribute("aria-label")).toBe(t.day.freeWho("Лид 2"));
  await pick(second, "22");
  expect(net.posts).toEqual([["/deals/2/owner", { owner_id: 22 }]]);
  expect(seen.changed).toBe(1);
  net.refuse = true;
  await pick(rows()[0].querySelector("select")!, "22");
  expect(seen.changed).toBe(1);
  expect(rows()[0].textContent).toContain(t.errors.bad_owner);
  expect(rows()[1].textContent).not.toContain(t.errors.bad_owner);
});

test("видно 5 сделок, остальные — по кнопке, а дальше список читает страницу", async () => {
  await show(day(7, 88), 7);
  expect(document.querySelector(".free-leads h2 .num")!.textContent).toBe("88");
  expect(rows()).toHaveLength(5);
  await press(t.day.freeMore(83));
  expect(rows()).toHaveLength(7);
  expect(button(t.day.freeMore(83))).toBeUndefined();
  await press(t.more);
  expect(seen.more).toBe(1);
});

test("все сразу уходят 1 менеджеру: окно говорит о сделках, а не о работе сотрудника", async () => {
  await show(day(5, 7));
  await press(t.day.freeAll);
  const dialog = document.querySelector("dialog")!;
  expect(dialog.textContent).toContain(t.roleDay.transferFree);
  expect(dialog.textContent).toContain(t.roleDay.transferFreeHint);
  expect(dialog.textContent).not.toContain(t.roleDay.transferHint);
  await pick(dialog.querySelector("select")!, "22");
  await press(t.roleDay.transferDo);
  expect(net.posts).toEqual([["/deals/work/0/transfer", { to_id: 22 }]]);
  expect(document.querySelector("dialog .alert-line")!.textContent).toContain(
    t.roleDay.transferClosed(3),
  );
});

test("в нагрузке менеджеров сделки без менеджера названы, а не пустая строка", async () => {
  const { DayBlocks } = await import("./sections/RoleDay");
  const load = [{ user_id: 0, name: "", active: true, open: 7, overdue: 0, today: 0 }];
  root = createRoot(document.body.appendChild(document.createElement("div")));
  const parts = { day: { load }, onChanged: () => undefined };
  await act(async () => root.render(createElement(DayBlocks as never, parts)));
  expect(document.querySelector(".day-load-name span")!.textContent).toBe(t.day.free);
});

test("менеджера нет на номере — РОП узнаёт это сразу, и после последней сделки тоже", async () => {
  await show(day(2));
  await pick(rows()[1].querySelector("select")!, "22");
  net.closed = "Офис";
  await pick(rows()[1].querySelector("select")!, "22");
  const note = t.day.freeBlind("Лид 2", "Алия", "Офис");
  expect(seen.blind).toEqual(["", note]);
  await act(async () => root.unmount());
  // На экране дня последняя сделка ушла: блок остаётся со строкой о переписке.
  const { free, totals } = day(1);
  const none = { overdue: 0, today: 0, terms: 0, leads: 0, idle: 0, due: 0, risk: 0 };
  const lists = { overdue: [], today: [], terms: [], leads: [], idle: [], due: [], risk: [] };
  const whole = { ...lists, open: 0, later: 0 };
  net.day = { ...whole, free, totals: { ...none, ...totals } };
  const me = { actions: ["deals.all"], menu: ["chat"], role: "sales_head" };
  const { default: MyDay } = await import("./sections/MyDay");
  root = createRoot(document.body.appendChild(document.createElement("div")));
  await act(async () => root.render(createElement(MyDay as never, { me })));
  net.day = { ...whole, free: [], totals: { ...none, free: 0 } };
  await pick(rows()[0].querySelector("select")!, "22");
  expect(rows()).toHaveLength(0);
  expect(document.querySelector(".free-leads .alert-line")!.textContent).toContain(note);
});
