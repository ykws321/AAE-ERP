// @vitest-environment jsdom
// Номер терял связь молча (T62, круг 79): клиенты писали в WhatsApp, а «Сообщения» показывали
// тихий список, «Мой день» — ничего. Теперь об этом говорят 3 экрана.
import { act, createElement } from "react";
import type { ComponentType } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { formatMoment } from "./format";
import { MenuCodes, OpenSection } from "./nav";
import Chat from "./sections/Chat";
import MyDay from "./sections/MyDay";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const AT = "2026-12-24T05:10:00Z";
const net = vi.hoisted(() => ({
  lost: null as string | null,
  alerts: {} as object,
  others: [] as object[],
  asked: 0,
  down: false,
}));
const channel = () => ({
  ...{ id: 1, title: "Отдел продаж", kind: "whatsapp", state: "stopped", mode: "send", label: 1 },
  ...{ members: [], lead_rule: "manual", dialogs: 0, first_today: 0, first_week: 0 },
  ...{ phone: "", link_error: "", paused: false, send_days: "12345", lost_at: net.lost },
});
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) => {
    if (path.endsWith("/chat/alerts")) return Promise.resolve(net.alerts);
    if (path.endsWith("/chat/channels")) {
      net.asked += 1;
      return net.down
        ? Promise.reject(new Error("down"))
        : Promise.resolve({ items: [...net.others, channel()], people: [], rules: [] });
    }
    if (path.endsWith("/chat/dialogs")) {
      return Promise.resolve({ items: [], total: 0, waiting: 0 });
    }
    return new Promise(() => undefined);
  },
}));

const opened = vi.fn();
let root: Root;
beforeEach(() => {
  vi.useFakeTimers();
  Object.assign(net, { lost: AT, alerts: { items: [] }, others: [], asked: 0, down: false });
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.useRealTimers();
});

const show = (screen: unknown, actions: string[], more: object = {}) =>
  act(async () => {
    const me = { menu: ["my_day", "chat"], actions, permissions: [] };
    const page = createElement(screen as ComponentType<{ me: object }>, { me, ...more });
    const menu = createElement(MenuCodes.Provider, { value: me.menu }, page);
    root.render(createElement(OpenSection.Provider, { value: opened }, menu));
  });
const lines = () =>
  [...document.querySelectorAll(".alert-line")].map((one) => one.textContent!.trim());
const wait = (minutes: number) =>
  act(async () => void (await vi.advanceTimersByTimeAsync(minutes * 60_000)));

test("«Мой день» говорит, что номер без связи, и ведёт в «Номера»", async () => {
  net.alerts = {
    items: [{ channel_id: 2, title: "Второй", reason: "complaint", paused_at: AT }],
    lost: [{ channel_id: 1, title: "Отдел продаж", kind: "whatsapp", lost_at: AT }],
  };
  await show(MyDay, ["chat.numbers"]);
  const [first, second] = lines();
  expect(first).toContain(t.day.numberLost("Отдел продаж", "whatsapp", formatMoment(AT)));
  document.querySelector<HTMLButtonElement>(".alert-line button")!.click();
  expect(opened).toHaveBeenLastCalledWith("chat", "numbers");
  expect(second).toContain("Второй");
  expect(lines()).toHaveLength(2);
});

test("сервер прежней версии не отдаёт потерянные номера: экран дня открывается", async () => {
  net.alerts = { items: [{ channel_id: 2, title: "Второй", reason: "complaint", paused_at: AT }] };
  await show(MyDay, ["chat.numbers"]);
  expect(lines()).toHaveLength(1);
});

test("«Мой день» называет менеджера, который не видит переписку своих клиентов", async () => {
  net.alerts = { items: [], blind: [{ owner: "Айгуль", title: "Отдел продаж", clients: 3 }] };
  await show(MyDay, ["chat.numbers"]);
  const [line] = lines();
  expect(line).toContain(
    "Менеджер Айгуль не видит переписку с клиентами своих сделок: 3. Добавьте его на номер «Отдел продаж».",
  );
  document.querySelector<HTMLButtonElement>(".alert-line button")!.click();
  expect(opened).toHaveBeenLastCalledWith("chat", "numbers");
});

test("«Сообщения» объясняют тихий список: РОП подключает, менеджер знает, что РОП это видит", async () => {
  await show(Chat, ["chat.work"]);
  const said = (can: boolean) => t.chat.lost("Отдел продаж", "whatsapp", formatMoment(AT), can);
  expect(lines()).toEqual([said(false)]);
  expect(said(false)).toContain("РОП видит это на «Моём дне»");
  await show(Chat, ["chat.work", "chat.numbers"]);
  expect(lines()).toEqual([said(true)]);
  expect(said(true)).toContain("«Номерах»");
});

test("вкладка открыта весь день: строка появляется и уходит сама", async () => {
  net.lost = null;
  await show(Chat, ["chat.work"]);
  expect(lines()).toEqual([]);
  net.lost = AT;
  await wait(4);
  expect(lines()).toEqual([]);
  await wait(2);
  expect(lines()).toHaveLength(1);
  // Сервер не ответил: последняя правда остаётся на месте.
  net.down = true;
  await wait(5);
  expect(lines()).toHaveLength(1);
  net.down = false;
  net.lost = null;
  await wait(5);
  expect(lines()).toEqual([]);
  // Экран закрыт — запросов больше нет.
  await act(async () => root.render(createElement("i")));
  const asked = net.asked;
  await wait(20);
  expect(net.asked).toBe(asked);
});

test("карточка номера называет время потери связи и стоит первой", async () => {
  net.others = ["Алматы", "Астана"].map((title, id) => ({
    ...channel(),
    ...{ id: id + 5, title, lost_at: null, state: "working" },
  }));
  await show(Chat, ["chat.work", "chat.numbers"], {
    start: { id: null, text: "", kind: "numbers" },
  });
  const notes = [...document.querySelectorAll(".pause-note")].map((one) => one.textContent);
  expect(notes).toEqual([t.chat.lostNote(formatMoment(AT))]);
  const names = [...document.querySelectorAll(".number-card header b")];
  expect(names.map((one) => one.textContent)).toEqual(["Отдел продаж", "Алматы", "Астана"]);
});

test("ящик теряет письма, номер и Instagram — сообщения", () => {
  const line = (kind: string) => t.day.numberLost("Имя", kind, "24.12 10:10");
  expect(line("whatsapp")).toMatch(/^Номер «Имя» без связи с\u00a024\.12 10:10: сообщения/);
  expect(line("email")).toMatch(/^Ящик «Имя» .*: письма клиентов/);
  expect(line("instagram")).toMatch(/^Instagram «Имя» .*: сообщения/);
});

test("отбор по номеру, которого больше нет: список говорит об этом, а не «Все номера»", async () => {
  net.others = [{ ...channel(), id: 2, title: "Второй", lost_at: null }];
  await show(Chat, ["chat.work"]);
  const list = () => document.querySelector<HTMLSelectElement>(`select[aria-label="${t.chat.numbers}"]`)!; // prettier-ignore
  const chosen = () => list().selectedOptions[0].textContent;
  expect(chosen()).toBe(t.chat.allNumbers);
  await act(async () => {
    list().value = "2";
    list().dispatchEvent(new Event("change", { bubbles: true }));
  });
  expect(chosen()).toBe("Второй");
  net.others = [];
  await wait(6);
  expect(chosen()).toBe(t.keptUnknown);
  await act(async () => {
    list().value = "";
    list().dispatchEvent(new Event("change", { bubbles: true }));
  });
  expect([...list().options].map((item) => item.text)).toEqual([t.chat.allNumbers, "Отдел продаж"]);
});
