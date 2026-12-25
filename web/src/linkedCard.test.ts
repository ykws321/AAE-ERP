// @vitest-environment jsdom
// Запись по ссылке поверх раздела (T73, D-315): её шаги ведут дальше, а список под ней после
// закрытия свежий. Окно заказа и раздел здесь — заглушки с теми же просьбами, что у настоящих.
import { act, createElement, useContext } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Me } from "./api";
import App from "./App";
import { usePulse } from "./hooks";
import { OpenDialog, OpenOrder, OpenSection } from "./nav";
import { useLayer } from "./place";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const list = vi.hoisted(() => ({ reads: 0, menu: [""], actions: [""] }));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  fetchMe: () =>
    Promise.resolve({
      ...{ id: 1, email: "a@example.kz", role: "manager" },
      ...{ actions: list.actions, menu: list.menu },
    } as unknown as Me),
  getJson: () => new Promise(() => undefined),
}));
type Asks = { orderId: number; onOpen?: (id: number) => void; onClose: () => void };
vi.mock("./sections/OrderWindow", () => ({
  default: function Fake(props: Asks) {
    const write = useContext(OpenDialog);
    const section = useContext(OpenSection);
    useLayer(true, props.onClose, 0, { kind: "order", id: props.orderId });
    const step = (name: string, onClick: () => void) =>
      createElement("button", { key: name, onClick }, name);
    return createElement("section", { className: "fake" }, `Заказ ${props.orderId}`, [
      step("повторить", () => props.onOpen?.(9)),
      step("закрыть", props.onClose),
      ...(write ? [step("написать", () => write(4))] : []),
      step("задачи дня", () => section("my_day", "tasks")),
    ]);
  },
}));
vi.mock("./sections/MyDay", () => ({
  default: function Fake() {
    const open = useContext(OpenOrder);
    usePulse(() => void (list.reads += 1));
    return createElement("button", { className: "to-order", onClick: () => open?.(8) }, "заказ 8");
  },
}));

let root: Root;
const settle = (ms = 40) => act(() => new Promise((done) => setTimeout(done, ms)));
const windows = () =>
  [...document.querySelectorAll(".fake")].map((item) => item.firstChild!.textContent);
const press = (name: string, at = 0) =>
  act(async () =>
    [...document.querySelectorAll<HTMLElement>(".fake button")]
      .filter((item) => item.textContent === name)
      .at(at)!
      .click(),
  );

const start = async () => {
  window.history.pushState(null, "", "/#/my_day/order-325");
  root = createRoot(document.body.appendChild(document.createElement("div")));
  await act(async () => root.render(createElement(App)));
  await settle();
  expect(windows()).toEqual(["Заказ 325"]);
};
beforeEach(async () => {
  Object.assign(list, { reads: 0, menu: ["my_day", "orders", "chat"], actions: ["chat.work"] });
  Element.prototype.scrollIntoView = () => undefined;
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
  await start();
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

test("«Повторить заказ» показывает новый заказ на месте прошлого", async () => {
  await press("повторить");
  expect(windows()).toEqual(["Заказ 9"]);
});

test("«Написать» ведёт в «Сообщения», заказ закрывается", async () => {
  await press("написать");
  await settle();
  expect(windows()).toEqual([]);
  expect(window.location.hash).toMatch(/^#\/chat/);
  // Клиенту написали: «Назад» возвращает к заказу, из которого ушли (T62, круг 101).
  await act(async () => window.history.back());
  await settle(120);
  expect([windows(), window.location.hash]).toEqual([["Заказ 325"], "#/my_day/order-325"]);
});

test("писать клиентам нельзя — перехода в диалог нет ни у одной кнопки", async () => {
  const named = () => document.querySelector(".fake")!.textContent;
  expect(named()).toContain("написать");
  for (const change of [{ menu: ["my_day", "orders"] }, { actions: [] }]) {
    await act(async () => root.unmount());
    document.body.innerHTML = "";
    Object.assign(list, { menu: ["my_day", "orders", "chat"], actions: ["chat.work"] }, change);
    await start();
    expect(named()).toContain("закрыть");
    expect(named()).not.toContain("написать");
  }
});

test("из заказа открыли другую часть этого же раздела: заказ закрыт, в адресе его нет", async () => {
  await press("задачи дня");
  await settle();
  expect([windows(), window.location.hash]).toEqual([[], "#/my_day"]);
});

test("заказ закрыли: список под ним читает себя заново", async () => {
  expect(list.reads).toBe(0);
  await press("закрыть");
  await settle();
  expect([windows(), list.reads]).toEqual([[], 1]);
  // Заказ, открытый нажатием в разделе, — так же.
  await act(async () => document.querySelector<HTMLElement>(".to-order")!.click());
  expect(windows()).toEqual(["Заказ 8"]);
  await press("закрыть");
  await settle();
  expect([windows(), list.reads]).toEqual([[], 2]);
});

test("под окном заказа осталось другое окно: список под рукой не меняется", async () => {
  document.body.append(Object.assign(document.createElement("dialog"), { open: true }));
  await press("закрыть");
  await settle();
  expect(list.reads).toBe(0);
});
