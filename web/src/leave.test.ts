// Отпуск менеджера (T62, круг 88). Работу отдавали только насовсем: вернуть её после отпуска было
// нечем, а замещающий не знал, чьи сделки у него появились.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ApiError } from "./api";
import { today } from "./format";
import { t } from "./strings";
import type { Leave } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const NONE = { deals: 0, tasks: 0, rhythm: 0, orders: 0, waiting: 0, samples: 0 };
const net = vi.hoisted(() => ({
  posts: [] as [string, unknown][],
  refuse: "",
  work: {},
  moved: {},
}));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: () => Promise.resolve(net.work),
  postJson: (path: string, body: unknown) => {
    net.posts.push([path.replace("/api/v1/deals", ""), body]);
    if (net.refuse) return Promise.reject(new ApiError(422, net.refuse));
    return Promise.resolve(net.moved);
  },
}));

const people = [
  { id: 8, name: "Алия", deals: 3, away: false },
  { id: 9, name: "Ержан", deals: 0, away: true },
];
let root: Root;
const text = () => document.body.textContent ?? "";
const button = (label: string) =>
  [...document.querySelectorAll("button")].find((item) => item.textContent?.trim() === label);
const press = (label: string) => act(async () => button(label)!.click());
const radio = () => [...document.querySelectorAll<HTMLInputElement>("input[type=radio]")];
const dateField = () => document.querySelector<HTMLInputElement>("input[type=date]");

beforeEach(() => {
  Element.prototype.scrollIntoView = () => undefined;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  const work = { ...NONE, deals: 2, tasks: 1 };
  Object.assign(net, { posts: [], refuse: "", moved: { ...work, closed: 0, handover: 5 } });
  net.work = { user_id: 7, name: "Тимур", active: true, people, ...work };
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});

async function openWindow(from = 7) {
  const { TransferWindow } = await import("./sections/TransferWindow");
  const parts = { from, name: "Тимур", onClose: () => undefined };
  await act(async () => root.render(createElement(TransferWindow, parts)));
}
async function set(field: HTMLInputElement | HTMLSelectElement, value: string) {
  const type = field instanceof HTMLSelectElement ? HTMLSelectElement : HTMLInputElement;
  await act(async () => {
    Object.getOwnPropertyDescriptor(type.prototype, "value")!.set!.call(field, value);
    field.dispatchEvent(new Event("input", { bubbles: true }));
    field.dispatchEvent(new Event("change", { bubbles: true }));
  });
}

test("насовсем — как прежде, и сразу можно вернуть", async () => {
  await openWindow();
  const options = [...document.querySelectorAll("option")].slice(1);
  expect(options.map((one) => [one.textContent, one.disabled])).toEqual([
    [t.roleDay.taker("Алия", 3, false), false],
    [t.roleDay.taker("Ержан", 0, true), true],
  ]);
  expect(radio().map((one) => one.checked)).toEqual([true, false]);
  expect(dateField()).toBeNull();
  expect(text()).not.toContain(t.roleDay.leaveMoney);
  await set(document.querySelector("select")!, "8");
  await press(t.roleDay.transferDo);
  expect(net.posts).toEqual([["/work/7/transfer", { to_id: 8 }]]);
  await press(t.undo.back);
  expect(net.posts.at(-1)![0]).toBe("/handovers/5/return");
  expect(text()).toContain(t.roleDay.transferUndone);
});

test("на время: день возвращения можно не знать", async () => {
  await openWindow();
  await set(document.querySelector("select")!, "8");
  await act(async () => radio()[1].click());
  expect(dateField()!.min).toBe(today());
  expect(text()).toContain(t.roleDay.leaveMoney);
  await press(t.roleDay.transferDo);
  expect(net.posts).toEqual([["/work/7/transfer", { to_id: 8, on_leave: true, until: null }]]);
});

test("срок отпуска уходит на сервер, отказ стоит в окне", async () => {
  net.refuse = "owner_away";
  await openWindow();
  await set(document.querySelector("select")!, "8");
  await act(async () => radio()[1].click());
  await set(dateField()!, "2099-01-10");
  await press(t.roleDay.transferDo);
  expect(net.posts[0][1]).toEqual({ to_id: 8, on_leave: true, until: "2099-01-10" });
  expect(document.querySelector(".error")!.textContent).toContain(t.errors.owner_away);
  expect(button(t.roleDay.transferDo)).toBeTruthy();
});

test("работы нет: в отпуск уходят и так, а у отключённого выбора нет", async () => {
  net.work = { ...net.work, ...NONE };
  await openWindow();
  expect(text()).toContain(t.roleDay.leaveOnly);
  expect(radio()).toEqual([]);
  await set(document.querySelector("select")!, "8");
  await press(t.roleDay.transferDo);
  expect(net.posts[0][1]).toEqual({ to_id: 8, on_leave: true, until: null });
  await act(async () => root.unmount());
  root = createRoot(document.body.appendChild(document.createElement("div")));
  net.work = { ...net.work, active: false };
  await openWindow();
  expect(text()).toContain(t.roleDay.transferNothing);
  expect(document.querySelector("select")).toBeNull();
  expect(button(t.roleDay.transferDo)).toBeUndefined();
});

test("лиды уже раздал другой руководитель: окно говорит об этом", async () => {
  net.work = { ...net.work, ...NONE };
  await openWindow(0);
  expect(text()).toContain(t.roleDay.spreadNothing);
  expect(document.querySelector("form button, form input, form select")).toBeNull();
});

test("отключённому выбирать «на время» нечего", async () => {
  net.work = { ...net.work, active: false };
  await openWindow();
  expect(radio()).toEqual([]);
  expect(button(t.roleDay.transferDo)).toBeTruthy();
});

const leave = (over: Partial<Leave> = {}): Leave => ({
  ...{ id: 5, source: "Тимур", target: "Алия", role: "", since: "2026-12-20T05:00:00Z" },
  ...{ until: "2027-01-10", over: false },
  ...over,
});
async function showDay(handovers: Leave[], boss: boolean, changed = () => undefined) {
  const { DayBlocks } = await import("./sections/RoleDay");
  const day = { handovers, load: boss ? [] : null };
  await act(async () =>
    root.render(createElement(DayBlocks as never, { day, onChanged: changed })),
  );
}

test("руководитель возвращает работу 1 кнопкой, итог остаётся на экране", async () => {
  const changed = vi.fn();
  await showDay([leave(), leave({ id: 6, source: "Ержан", until: null })], true, changed);
  const rows = [...document.querySelectorAll(".leaves li")];
  expect(rows[0].textContent).toContain(t.roleDay.leaveRow("Алия", "20.12.2026", "10.01.2027"));
  expect(rows[1].textContent).toContain(t.roleDay.leaveRow("Алия", "20.12.2026", null));
  expect(document.querySelector(".leaves .late")).toBeNull();
  await press(t.roleDay.leaveBack);
  expect(net.posts.map(([path]) => path)).toEqual(["/handovers/5/return"]);
  expect(changed).toHaveBeenCalledTimes(1);
  await showDay([], true, changed);
  const work = { ...NONE, deals: 2, tasks: 1 };
  expect(document.querySelector(".ok-line")!.textContent).toBe(
    t.roleDay.leaveBackDone("Тимур", work),
  );
});

test("отпуск закончился — строка красная, кнопка главная; отказ стоит в строке", async () => {
  net.refuse = "handover_closed";
  await showDay([leave({ over: true })], true);
  const row = document.querySelector(".leaves li")!;
  expect(row.querySelector(".late")!.textContent).toBe(t.roleDay.leaveOver("10.01.2027"));
  expect(row.querySelector("button")!.className).toContain("primary");
  await press(t.roleDay.leaveBack);
  expect(row.textContent).toContain(t.errors.handover_closed);
  expect(document.querySelector(".ok-line")).toBeNull();
});

test("сотрудник видит, кого замещает и кто ведёт его работу, без кнопок", async () => {
  await showDay([leave({ role: "target" }), leave({ id: 6, role: "source", until: null })], false);
  expect(text()).toContain(t.roleDay.leaveTarget("Тимур", "10.01.2027"));
  expect(text()).toContain(t.roleDay.leaveSource("Алия", null));
  expect(document.querySelector(".day-block button")).toBeNull();
  await showDay([], false);
  expect(document.querySelector(".day-block")).toBeNull();
});

test("нагрузка: отпуск и работа отключённого видны в строке", async () => {
  const { DayBlocks } = await import("./sections/RoleDay");
  const row = { open: 0, overdue: 0, today: 0 };
  const load = [
    { user_id: 7, name: "Тимур", active: true, away: true, rest: 0, ...row },
    { user_id: 8, name: "Дамир", active: false, away: false, rest: 4, ...row },
  ];
  await act(async () =>
    root.render(createElement(DayBlocks as never, { day: { load }, onChanged: () => undefined })),
  );
  const cells = [...document.querySelectorAll(".day-load-name")].map((cell) => cell.textContent);
  expect(cells[0]).toContain(t.roleDay.loadAway);
  expect(cells[0]).not.toContain(t.roleDay.loadRest(0));
  expect(cells[1]).toContain(t.roleDay.loadOff);
  expect(cells[1]).toContain(t.roleDay.loadRest(4));
});
