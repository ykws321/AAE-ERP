// @vitest-environment jsdom
// Клиент написал, а CRM закрыта (T67, D-314): уведомление на устройство по согласию сотрудника.
import { act, createElement } from "react";
import type { ReactElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import worker from "../public/sw.js?raw";
import App from "./App";
import { alertsState, keepAlerts } from "./alerts";
import { ApiError } from "./api";
import type { Me } from "./api";
import { useAlertsHere } from "./hooks";
import AlertsPart, { AlertsHint } from "./sections/AlertsPart";
import Profile from "./sections/Profile";
import { errorText, t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const KEY = "BPv_-w"; // в ключе есть знаки «-» и «_» вместо «+» и «/»
const RAW = [4, 251, 255, 251];
const API = "/api/v1/alerts/push";
const net = vi.hoisted(() => ({
  posts: [] as [string, unknown][],
  fail: null as unknown,
  me: {} as object,
}));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  fetchMe: () => Promise.resolve(net.me),
  getJson: (path: string) =>
    path === API ? Promise.resolve({ key: KEY }) : new Promise(() => undefined),
  postJson: (path: string, body: unknown) => {
    net.posts.push([path, body]);
    return net.fail ? Promise.reject(net.fail) : Promise.resolve({ ok: true });
  },
}));

type Sub = {
  endpoint: string;
  options: { applicationServerKey: ArrayBuffer | null };
  unsubscribe: () => Promise<boolean>;
};
const phone = {
  permission: "default" as NotificationPermission,
  answer: "granted" as NotificationPermission,
  sub: null as Sub | null,
  asked: 0,
  made: 0,
  refuse: false,
  shown: [] as { close: () => void }[],
  heard: null as ((event: { data: unknown }) => void) | null,
  badge: [] as number[],
};
const bytes = (...codes: number[]) => new Uint8Array(codes).buffer;
const sub = (endpoint: string, key: ArrayBuffer | null = bytes(...RAW)): Sub => ({
  endpoint,
  options: { applicationServerKey: key },
  unsubscribe: () => {
    phone.sub = null;
    return Promise.resolve(true);
  },
});
const place = {
  pushManager: {
    getSubscription: () => Promise.resolve(phone.sub),
    subscribe: (options: { userVisibleOnly: boolean; applicationServerKey: Uint8Array }) => {
      if (phone.refuse) return Promise.reject(new DOMException("нет связи", "AbortError"));
      // Браузер не меняет ключ живого адреса: сначала адрес отпускают.
      if (phone.sub) return Promise.reject(new DOMException("другой ключ", "InvalidStateError"));
      expect(options.userVisibleOnly).toBe(true);
      expect([...options.applicationServerKey]).toEqual(RAW);
      phone.made += 1;
      phone.sub = sub(`https://push.example/${phone.made}`);
      return Promise.resolve(phone.sub);
    },
  },
  getNotifications: ({ tag }: { tag: string }) =>
    Promise.resolve(tag === "chat" ? phone.shown : []),
};
function browser(able = true, agent = "Chrome") {
  vi.stubGlobal("navigator", {
    userAgent: agent,
    setAppBadge: (count: number) => Promise.resolve(void phone.badge.push(count)),
    ...(able && {
      serviceWorker: {
        getRegistration: () => Promise.resolve(place),
        addEventListener: (_: string, act: typeof phone.heard) => (phone.heard = act),
        removeEventListener: () => (phone.heard = null),
      },
    }),
  });
  if (!able) return;
  vi.stubGlobal("PushManager", class {});
  vi.stubGlobal("Notification", {
    get permission() {
      return phone.permission;
    },
    requestPermission: () => {
      phone.asked += 1;
      phone.permission = phone.answer;
      return Promise.resolve(phone.permission);
    },
  });
}

let root: Root;
const show = (item: ReactElement) => act(async () => root.render(item));
const text = () => document.body.textContent ?? "";
const button = (name: string) =>
  [...document.querySelectorAll<HTMLButtonElement>("button")].find(
    (item) => item.textContent === name || item.ariaLabel === name,
  );
const press = (name: string) => act(async () => button(name)!.click());
const a = t.alerts;

beforeEach(() => {
  Element.prototype.scrollIntoView = () => undefined;
  localStorage.clear();
  Object.assign(net, { posts: [], fail: null });
  Object.assign(phone, { permission: "default", answer: "granted", sub: null, asked: 0, made: 0 });
  Object.assign(phone, { refuse: false, shown: [], heard: null, badge: [] });
  browser();
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

test("профиль: браузер спрашивает разрешение по кнопке, адрес уходит серверу", async () => {
  await show(createElement(AlertsPart, { who: 7 }));
  expect(text()).toContain(a.states.off);
  expect(phone.asked).toBe(0); // открыли окно — вопроса ещё нет
  await press(a.turnOn);
  expect(phone.asked).toBe(1);
  expect(net.posts).toEqual([[API, { endpoint: "https://push.example/1" }]]);
  expect(text()).toContain(a.states.on);
  expect(text()).toContain(a.turnedOn);
  await press(a.check);
  expect(net.posts.at(-1)).toEqual([`${API}/check`, { endpoint: "https://push.example/1" }]);
  expect(text()).toContain(a.checked);
  await press(a.turnOff);
  expect(net.posts.at(-1)).toEqual([`${API}/off`, { endpoint: "https://push.example/1" }]);
  expect(phone.sub).toBeNull();
  expect(text()).toContain(a.states.off);
  expect(await alertsState(7)).toBe("off");
  expect(localStorage).toHaveLength(0); // следующее открытие CRM само их не включит
});

test("человек запретил: окно говорит, где разрешить, и кнопки нет", async () => {
  phone.answer = "denied";
  await show(createElement(AlertsPart, { who: 7 }));
  await press(a.turnOn);
  expect(text()).toContain(a.states.blocked);
  expect(button(a.turnOn)).toBeUndefined();
  expect(net.posts).toEqual([]);
});

test("отказы: CRM, браузер и служба называют причину, уведомления остаются выключены", async () => {
  await show(createElement(AlertsPart, { who: 7 }));
  net.fail = new ApiError(422, "bad_push_address");
  await press(a.turnOn);
  expect(text()).toContain(errorText("bad_push_address"));
  expect(await alertsState(7)).toBe("off");
  net.fail = null;
  phone.sub = null;
  phone.refuse = true;
  await press(a.turnOn);
  expect(text()).toContain(a.failed);
  phone.refuse = false;
  await press(a.turnOn);
  net.fail = new ApiError(502, "push_down");
  await press(a.check);
  expect(text()).toContain(errorText("push_down"));
});

test("браузер без уведомлений и iPhone вне экрана «Домой» получают разные слова", async () => {
  vi.unstubAllGlobals();
  browser(false);
  expect(await alertsState(7)).toBe("none");
  vi.stubGlobal("PushManager", class {}); // CRM открыли по числам: служебного файла у неё нет
  vi.stubGlobal("Notification", { permission: "granted" });
  expect(await alertsState(7)).toBe("none");
  vi.unstubAllGlobals();
  browser(false, "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X)");
  await show(createElement(AlertsPart, { who: 7 }));
  expect(text()).toContain(a.states.install);
  expect(document.querySelector("button")).toBeNull();
});

test("открытие CRM обновляет адрес своего сотрудника, чужого не трогает", async () => {
  phone.permission = "granted";
  phone.sub = sub("https://push.example/old");
  await keepAlerts(7); // уведомлений здесь никто не включал
  expect(net.posts).toEqual([]);
  localStorage.setItem("aae.alerts.owner", "7");
  await keepAlerts(8);
  expect(net.posts).toEqual([]);
  expect(await alertsState(8)).toBe("off");
  await keepAlerts(7);
  expect(net.posts).toEqual([[API, { endpoint: "https://push.example/old" }]]);
  expect(await alertsState(7)).toBe("on");
  // Браузер забыл разрешение или адрес: «включены» было бы неправдой.
  phone.permission = "default";
  expect(await alertsState(7)).toBe("off");
  phone.permission = "granted";
  phone.sub = null;
  expect(await alertsState(7)).toBe("off");
  // Ключ CRM сменился: старый адрес молчал бы.
  phone.sub = sub("https://push.example/old", bytes(4, 9, 9, 9));
  await keepAlerts(7);
  expect(net.posts.at(-1)).toEqual([API, { endpoint: "https://push.example/1" }]);
  // Разрешение забрали в настройках браузера: CRM не спрашивает снова.
  phone.permission = "denied";
  net.posts = [];
  await keepAlerts(7);
  expect([net.posts, phone.asked]).toEqual([[], 0]);
});

test("подсказка в «Сообщениях»: включить, закрыть навсегда, не показывать включившим", async () => {
  await show(createElement(AlertsHint, { who: 7 }));
  expect(text()).toContain(a.hint);
  await press(a.hintClose);
  expect(text()).toBe("");
  await show(createElement(AlertsHint, { who: 7, key: "снова" }));
  expect(text()).toBe("");
  localStorage.clear();
  await show(createElement(AlertsHint, { who: 7, key: "ещё" }));
  await press(a.hintTurnOn);
  expect(text()).toContain(a.hintOn);
  await show(createElement(AlertsHint, { who: 7, key: "включены" }));
  expect(text()).toBe("");
});

test("подсказка: браузер отказал — причина и кнопка «Включить» стоят рядом", async () => {
  phone.refuse = true;
  await show(createElement(AlertsHint, { who: 7 }));
  await press(a.hintTurnOn);
  expect(text()).toContain(a.failed);
  phone.refuse = false;
  await press(a.hintTurnOn);
  expect(text()).toContain(a.hintOn);
});

test("подсказка: запрет браузера объяснён на месте", async () => {
  phone.answer = "denied";
  await show(createElement(AlertsHint, { who: 7 }));
  await press(a.hintTurnOn);
  expect(text()).toContain(a.states.blocked);
});

const chat = vi.fn<() => void>();
function Here(props: { inChat?: boolean; unread?: number; viewed?: boolean; has?: boolean }) {
  const me = { id: 7, viewed: props.viewed ?? false } as Me;
  useAlertsHere(me, props.has ?? true, props.inChat ?? false, props.unread ?? 0, chat);
  return null;
}

test("нажали на уведомление — открываются «Сообщения»; число стоит на значке", async () => {
  chat.mockReset();
  await show(createElement(Here, { unread: 3 }));
  expect(phone.badge).toEqual([3]);
  phone.heard!({ data: { open: "другое" } });
  expect(chat).not.toHaveBeenCalled();
  phone.heard!({ data: { open: "chat" } });
  expect(chat).toHaveBeenCalledTimes(1);
  await show(createElement(Here, { unread: 0, inChat: true }));
  expect(phone.badge).toEqual([3, 0]);
  expect(phone.heard).toBeNull(); // «Сообщения» уже открыты: диалог под рукой не меняется
});

test("«Сообщения» на экране убирают уведомление, другой раздел — нет", async () => {
  const close = vi.fn<() => void>();
  phone.shown = [{ close }];
  await show(createElement(Here, {}));
  expect(close).not.toHaveBeenCalled();
  await show(createElement(Here, { inChat: true }));
  expect(close).toHaveBeenCalledTimes(1);
  await act(async () => void window.dispatchEvent(new Event("focus")));
  expect(close).toHaveBeenCalledTimes(2);
  await act(async () => void document.dispatchEvent(new Event("visibilitychange")));
  expect(close).toHaveBeenCalledTimes(3);
  // Вкладку спрятали: уведомление, которое придёт следом, должно остаться.
  Object.defineProperty(document, "hidden", { configurable: true, value: true });
  await act(async () => void document.dispatchEvent(new Event("visibilitychange")));
  Reflect.deleteProperty(document, "hidden");
  expect(close).toHaveBeenCalledTimes(3);
});

test("в чужом экране и без «Сообщений» CRM устройство не трогает", async () => {
  phone.permission = "granted";
  localStorage.setItem("aae.alerts.owner", "7");
  await show(createElement(Here, { viewed: true, unread: 2, inChat: true }));
  await show(createElement(Here, { has: false, unread: 2, inChat: true }));
  expect([net.posts, phone.badge, phone.heard]).toEqual([[], [], null]);
  await show(createElement(Here, {}));
  expect(net.posts).toHaveLength(1);
});

const person = (more: object) => ({
  ...{ id: 7, email: "a@example.kz", first_name: "Асель", last_name: "Проба", role: "manager" },
  ...{ menu: ["orders", "chat"], actions: ["chat.work"], viewed: false, ...more },
});

test("профиль: блок видит тот, кто работает в «Сообщениях», и не в чужом экране", async () => {
  HTMLDialogElement.prototype.showModal = () => undefined;
  const quiet = () => undefined;
  const open = async (more: object) => {
    const me = person(more) as unknown as Me;
    const props = { me, onClose: quiet, onEmail: quiet, onMe: quiet, onGuide: quiet };
    await show(createElement(Profile, { ...props, key: JSON.stringify(more) }));
    return text().includes(a.states.off);
  };
  expect(await open({})).toBe(true);
  expect(await open({ actions: [] })).toBe(false);
  expect(await open({ viewed: true })).toBe(false);
});

test("CRM: нажатие на уведомление ведёт из «Заказов» в «Сообщения», там стоит подсказка", async () => {
  net.me = person({});
  await show(createElement(App));
  expect(text()).not.toContain(a.hint);
  await act(async () => phone.heard!({ data: { open: "chat" } }));
  expect(text()).toContain(a.hint);
  const close = vi.fn<() => void>();
  phone.shown = [{ close }];
  await act(async () => void window.dispatchEvent(new Event("focus")));
  expect(close).toHaveBeenCalledTimes(1);
});

test("CRM: чужой экран подсказку не показывает", async () => {
  net.me = person({ viewed: true, menu: ["chat"] });
  await show(createElement(App));
  expect(document.querySelector(".chat-list")).not.toBeNull();
  expect(text()).not.toContain(a.hint);
});

// Служебный файл браузера: выполняем его с подставным self.
function service(pages: { focused: boolean; url: string }[]) {
  const on: Record<string, (event: unknown) => void> = {};
  const seen = { notes: [] as [string, Record<string, unknown>][], log: [] as string[] };
  const wins = pages.map((page) => ({
    ...page,
    postMessage: (data: unknown) => seen.log.push(`${page.url} ${JSON.stringify(data)}`),
    focus: () => seen.log.push(`${page.url} вперёд`),
  }));
  const self = {
    addEventListener: (name: string, heard: (event: unknown) => void) => (on[name] = heard),
    skipWaiting: () => {},
    registration: {
      showNotification: (title: string, more: Record<string, unknown>) =>
        Promise.resolve(void seen.notes.push([title, more])),
    },
    clients: {
      claim: () => {},
      matchAll: ({ type }: { type: string }) => Promise.resolve(type === "window" ? wins : []),
      openWindow: (url: string) => seen.log.push(`открыть ${url}`),
    },
  };
  new Function("self", "fetch", worker)(self, () => undefined);
  const tell = async (name: string, more = {}) => {
    let done: unknown;
    on[name]({ ...more, waitUntil: (step: unknown) => (done = step) });
    await done;
  };
  return { seen, tell };
}

test("сигнал сервера пуст: уведомление без имени и текста, одно на устройстве", async () => {
  const { seen, tell } = service([]);
  await tell("push");
  const [title, more] = seen.notes[0];
  expect([title, more.body]).toEqual(["Новое сообщение", "Клиент ждёт ответа в CRM"]);
  expect([more.tag, more.renotify]).toEqual(["chat", true]);
});

test("нажатие открывает CRM на «Сообщениях» или выводит открытую вперёд", async () => {
  const close = vi.fn<() => void>();
  const closed = service([]);
  await closed.tell("notificationclick", { notification: { close } });
  expect(closed.seen.log).toEqual(["открыть /#/chat"]);
  expect(close).toHaveBeenCalledTimes(1);
  const two = service([
    { focused: false, url: "1" },
    { focused: true, url: "2" },
  ]);
  await two.tell("notificationclick", { notification: { close } });
  expect(two.seen.log).toEqual(['2 {"open":"chat"}', "2 вперёд"]);
  const one = service([{ focused: false, url: "1" }]);
  await one.tell("notificationclick", { notification: { close } });
  expect(one.seen.log).toEqual(['1 {"open":"chat"}', "1 вперёд"]);
});
