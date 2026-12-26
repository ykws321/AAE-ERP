// @vitest-environment jsdom
// Сбой рисования держится в своём месте (T62, круг 109). Раньше 1 неполная запись в ответе сервера
// снимала с экрана всю CRM: белая страница без меню, и обновление её не лечило.
import { act, createElement, useState } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import App from "./App";
import { forgetFaults } from "./faults";
import { useStartView, useViews } from "./nav";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

// bad — что падает: представление раздела, окно, его содержимое или каркас.
const given = vi.hoisted(() => ({ bad: "", rise: (() => undefined) as (place: string) => void }));
const fall = (place: string) => {
  if (given.bad === place) throw new Error(`сбой: ${place}`);
};
const VIEWS = ["list", "leads", "risk"].map((key) => ({ key, label: `Вид ${key}` }));
vi.mock("./sections/Clients", () => ({
  default: function Fake() {
    const [view, setView] = useStartView("list");
    const [, again] = useState("");
    given.rise = again; // данные пришли: раздел рисует себя ещё раз
    useViews(VIEWS, view, setView);
    fall(view);
    return createElement("p", null, `Показан ${view}`);
  },
}));
vi.mock("./sections/ClientWindow", async () => {
  const { Modal } = await import("./ui");
  const Inside = () => {
    fall("inside");
    return "Карточка цела";
  };
  return {
    default: function Fake(props: { onClose: () => void }) {
      fall("window");
      const own = { title: "Клиент", onClose: props.onClose, children: undefined };
      return createElement(Modal, own, createElement(Inside));
    },
  };
});
vi.mock("./sections/Payments", () => ({
  default: function Fake() {
    fall("payments");
    return "Оплаты целы";
  },
}));
vi.mock("./sections/PayReminder", () => ({
  default: function Fake() {
    fall("shell");
    return null;
  },
}));

let root: Root;
let assign: ReturnType<typeof vi.fn>;
// Что CRM сообщила серверу о сбоях (T92).
let told: string[] = [];
const answer = (body: unknown) =>
  Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(body) });
const wait = () => act(() => vi.advanceTimersByTimeAsync(20));
const text = (place: string) =>
  (document.querySelector(place)?.textContent ?? "").replaceAll("\u00a0", " ");
const press = async (name: string, place = "button") => {
  const all = [...document.querySelectorAll<HTMLButtonElement>(place)];
  const button = all.find((item) => (item.textContent || item.ariaLabel) === name);
  expect(button, name).toBeDefined();
  await act(async () => button!.click());
  await wait();
};
const view = (key: string) => press(`Вид ${key}`, ".views button");
const break_ = async (place: string) => {
  given.bad = place;
  await act(async () => given.rise(place));
  await wait();
};
const chosen = () => text('.views [aria-pressed="true"]');
async function start(hash: string, bad = "") {
  given.bad = bad;
  window.history.replaceState(null, "", `/${hash}`);
  root = createRoot(document.body.appendChild(document.createElement("div")));
  await act(async () => root.render(createElement(App)));
  await wait();
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.spyOn(console, "error").mockImplementation(() => undefined);
  window.localStorage.clear();
  document.cookie = "csrftoken=проба";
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
  assign = vi.fn();
  told = [];
  forgetFaults();
  vi.stubGlobal("fetch", (url: string, init?: RequestInit) => {
    if (url === "/api/v1/account/faults") {
      const { place, cause } = JSON.parse(String(init!.body)) as Record<string, string>;
      told.push(`${place}: ${cause}`);
      return answer({ ok: true });
    }
    return url === "/api/v1/me"
      ? answer({
          ...{ id: 1, email: "a@example.kz", first_name: "Проба", last_name: "", viewed: false },
          ...{ role: "manager", menu: ["clients", "payments"], actions: ["payments.check"] },
        })
      : new Promise(() => undefined);
  });
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

test("раздел упал: ошибка на его месте, меню и список представлений работают", async () => {
  await start("#/clients/list");
  expect(text("main")).toBe("Показан list");
  await break_("list");
  expect(text("main [role=alert]")).toBe(`${t.fell.section} ${t.retry}`);
  expect(text("main")).toContain(t.fell.cause("сбой: list"));
  expect(text(".rail")).toContain(t.menuShort.payments);
  expect(chosen()).toBe("Вид list");
  expect(window.location.hash).toBe("#/clients/list");
  expect(told).toEqual(["clients/list: сбой: list"]);
  await view("leads");
  expect(text("main")).toBe("Показан leads");
  expect(window.location.hash).toBe("#/clients/leads");
});

test("упало представление, на которое перешли: список и адрес называют его", async () => {
  await start("#/clients/list", "risk");
  await view("risk");
  expect(text("main")).toContain(t.fell.section);
  expect(chosen()).toBe("Вид risk");
  await press(t.retry); // причина на месте: ошибка та же
  expect(text("main")).toContain(t.fell.section);
  expect(told).toEqual(["clients/risk: сбой: risk"]); // «Повторить» — тот же сбой
  given.bad = "";
  await press(t.retry);
  expect(text("main")).toBe("Показан risk");
  expect(window.location.hash).toBe("#/clients/risk");
});

test("другой раздел не получает чужой список", async () => {
  await start("#/clients/list");
  await break_("list");
  await press(t.menuShort.payments, ".rail .nav button");
  expect(text("main")).toBe("Оплаты целы");
  await press(t.menuShort.clients, ".rail .nav button");
  given.bad = "payments"; // падает сразу: своего списка раздел назвать не успел
  await press(t.menuShort.payments, ".rail .nav button");
  expect(text("main")).toContain(t.fell.section);
  expect(text(".views")).not.toContain("Вид list");
  // Раздел упал сразу и представление не назвал: место — сам раздел, а не прошлое представление.
  expect(told).toEqual([
    "clients/list: сбой: list",
    "clients: сбой: list",
    "payments: сбой: payments",
  ]);
});

test.each(["window", "inside"])(
  "окно упало (%s): раздел под ним цел, крестик закрывает",
  async (bad) => {
    await start("#/clients/list/client-7", bad);
    expect(text("dialog")).toContain(t.fell.window);
    expect(text("dialog")).toContain(t.fell.cause(`сбой: ${bad}`));
    expect(text("main")).toBe("Показан list");
    await press(t.retry, "dialog button"); // причина на месте: окно то же, страница цела
    expect(text("dialog")).toContain(t.fell.window);
    expect(text("main")).toBe("Показан list");
    expect(told).toEqual([`${bad === "inside" ? "clients/window" : "client"}: сбой: ${bad}`]);
    given.bad = "";
    await press(t.retry, "dialog button");
    expect(text("dialog")).toContain("Карточка цела");
    expect(text("dialog")).not.toContain(t.fell.window);
  },
);

test("упавшее окно закрывается", async () => {
  await start("#/clients/list/client-7", "window");
  await press(t.close, "dialog button");
  expect(document.querySelector("dialog")).toBeNull();
  expect(text("main")).toBe("Показан list");
});

test("упала и замена окна: ошибку показывает страница, а не круг без конца", async () => {
  HTMLDialogElement.prototype.showModal = () => {
    throw new Error("сбой: окно браузера");
  };
  await start("#/clients/list/client-7", "window");
  expect(text("body")).toContain(t.fell.page);
  expect(text("body")).toContain("сбой: окно браузера");
  expect(told).toEqual([
    "client: сбой: window",
    "client: сбой: окно браузера",
    "page: сбой: окно браузера",
  ]);
});

test("упал каркас: страница говорит об этом и открывает CRM заново без адреса", async () => {
  const place = Object.create(window.location, { assign: { value: assign } });
  await start("#/clients/list", "shell");
  expect(text("body")).toContain(t.fell.page);
  expect(told).toEqual(["page: сбой: shell"]);
  vi.stubGlobal("location", place);
  await press(t.fell.restart);
  expect(assign).toHaveBeenCalledWith("/");
});
