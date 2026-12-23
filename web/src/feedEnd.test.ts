// @vitest-environment jsdom
// Лента диалога остаётся у последнего сообщения (T62, круг 49): черновик агента вставал под лентой
// после прокрутки и закрывал вопрос клиента, на который отвечал.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { useStaysAtEnd } from "./hooks";
import chat from "./sections/Chat.tsx?raw";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let resize: () => void = () => undefined;
let watched: Element[] = [];
let root: Root;
// Место ленты и высота её строк: jsdom размеров не считает.
let room = 300;
let height = 1000;

beforeEach(() => {
  [room, height, watched] = [300, 1000, []];
  vi.stubGlobal(
    "ResizeObserver",
    class {
      done: () => void;
      constructor(done: () => void) {
        this.done = done;
      }
      observe(row: Element) {
        watched.push(row);
        resize = this.done;
      }
      disconnect() {
        watched = [];
        resize = () => undefined;
      }
    },
  );
  vi.spyOn(Element.prototype, "clientHeight", "get").mockImplementation(() => room);
  vi.spyOn(Element.prototype, "scrollHeight", "get").mockImplementation(() => height);
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function Feed({ rows }: { rows: string[] }) {
  const list = useStaysAtEnd<HTMLOListElement>(rows.length);
  return createElement("ol", { ref: list }, ...rows.map((row) => createElement("li", null, row)));
}
// Наблюдатель браузера сам сообщает о размере сразу после начала.
const show = async (...rows: string[]) => {
  await act(async () => root.render(createElement(Feed, { rows })));
  resize();
};
const list = () => document.querySelector("ol")!;
const scroll = (top: number) => {
  list().scrollTop = top;
  list().dispatchEvent(new Event("scroll"));
};

test("черновик сжал ленту — последнее сообщение остаётся на виду", async () => {
  await show("а", "б");
  scroll(700);
  room = 100;
  resize();
  expect(list().scrollTop).toBe(1000);
});

test("человек читает выше — лента стоит на месте", async () => {
  await show("а", "б");
  scroll(200);
  room = 100;
  resize();
  expect(list().scrollTop).toBe(200);
  // Вернулся вниз, 30 px до конца — лента снова держится конца.
  scroll(870);
  height = 1200;
  resize();
  expect(list().scrollTop).toBe(1200);
});

test("прокрутка пришла вместе с черновиком — это не человек, лента держится конца", async () => {
  await show("а", "б");
  scroll(700);
  room = 100;
  list().dispatchEvent(new Event("scroll"));
  resize();
  expect(list().scrollTop).toBe(1000);
});

test("размер смотрим у ленты и у каждого сообщения, новое тоже", async () => {
  await show("а", "б");
  expect(watched).toEqual([list(), ...list().children]);
  await show("а", "б", "в");
  expect(watched).toHaveLength(4);
  expect(watched).toEqual([list(), ...list().children]);
});

test("«Сообщения» ведут ленту этим правилом", () => {
  expect(chat).toMatch(
    /const lines = useStaysAtEnd<HTMLOListElement>\(`\$\{items\.length\}:\$\{tail\}`\);/,
  );
  expect(chat).toMatch(
    /<ol\s+className=\{selecting \? "chat-msgs selecting" : "chat-msgs"\}\s+ref=\{lines\}/,
  );
});
