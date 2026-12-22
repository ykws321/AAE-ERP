// «Где вошёл сотрудник» (T62, круг 27): десятки входов отодвигали код и новый пароль на 3 экрана.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import { Sessions } from "./sections/Sessions";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let count = 0;
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: () =>
    Promise.resolve(
      Array.from({ length: count }, (_, place) => ({
        id: place + 1,
        device: `Chrome ${place + 1}`,
        ip: null,
        created_at: "2026-12-22T05:00:00Z",
        active_at: "2026-12-22T06:00:00Z",
        current: false,
        locked: false,
      })),
    ),
}));

let root: Root;
async function show(rows: number) {
  count = rows;
  const place = document.createElement("div");
  document.body.append(place);
  root = createRoot(place);
  await act(async () => root.render(createElement(Sessions, { userId: 3 })));
  const button = (text: string) =>
    [...place.querySelectorAll("button")].find((item) => item.textContent === text);
  return { rows: () => place.querySelectorAll("li").length, button };
}

afterEach(() => act(() => root.unmount()));

test("видны 5 свежих входов, остальные открывает кнопка с числом", async () => {
  const list = await show(12);
  expect(list.rows()).toBe(5);
  // Закрыть можно все входы сразу, и скрытые тоже: кнопка видна до раскрытия.
  expect(list.button(t.sessions.closeAll)).toBeDefined();
  await act(async () => list.button("Показать ещё\u00a07")?.click());
  expect(list.rows()).toBe(12);
  expect(list.button("Показать ещё\u00a07")).toBeUndefined();
});

test("5 входов видны все, лишней кнопки нет", async () => {
  const list = await show(5);
  expect(list.rows()).toBe(5);
  expect(list.button("Показать ещё\u00a00")).toBeUndefined();
});
