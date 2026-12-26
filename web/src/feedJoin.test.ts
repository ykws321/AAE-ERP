// @vitest-environment jsdom
// Стык ленты диалога (T62, круг 143). Сервер шлёт последние 50 сообщений. Человек раскрыл старые,
// клиент написал новое — и сообщение между ними пропадало с экрана.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Me } from "./api";
import { heldAbove, meets } from "./messages";
import Chat from "./sections/Chat";
import { t } from "./strings";
import type { ChatMessage } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const PAGE = 50;
const AT = Date.parse("2026-12-01T08:00:00Z");
const row = (id: number) => ({
  ...{ id, direction: "in", origin: "client", kind: "text", subject: "", text: `Строка ${id}.` },
  ...{ status: "received", author: "", sent_at: new Date(AT + id * 60_000).toISOString() },
  ...{ media: null, media_error: false, transcript: "", transcript_error: "", fail: "" },
  ...{ transcribing: false, due_at: null, held: false, call_state: "", call_video: false },
  ...{ quote: null, reactions: {}, edited: false, original_text: "", deleted: "", pinned: false },
  ...{ starred: false, forwarded: false, contacts: [], library_id: null },
});
const dialog = {
  ...{ id: 1, title: "Проба", phone: "", client: "", channel: "Проба", channel_id: 1, unread: 0 },
  ...{ last_text: "", last_kind: "text", last_at: new Date(AT).toISOString(), client_id: null },
  ...{ channel_kind: "whatsapp", is_personal: false },
};
const net = vi.hoisted(() => ({
  last: 0, // номер последнего сообщения
  hold: null as Promise<void> | null, // страница старых сообщений ещё идёт
}));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: async (path: string, query?: { before?: number }) => {
    if (path.endsWith("/channels"))
      return { items: [{ id: 1, title: "Проба", mode: "send" }], people: [] };
    if (path.endsWith("/dialogs")) return { items: [dialog], total: 1, waiting: 0 };
    if (path.endsWith("/messages")) {
      const top = query?.before ? query.before - 1 : net.last;
      const from = Math.max(top - PAGE + 1, 1);
      if (query?.before) await net.hold;
      return {
        ...{ dialog, can_send: true, stopped: false, can_transcribe: false, pinned: [] },
        ...{ compose: { blocked: "" }, starred: [] },
        items: Array.from({ length: Math.max(top - from + 1, 0) }, (_, at) => row(from + at)),
      };
    }
    return new Promise(() => undefined);
  },
}));

let root: Root;
const wait = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));
const shown = () =>
  [...document.body.innerHTML.matchAll(/Строка (\d+)\./g)].map((found) => Number(found[1]));
const span = (from: number, to: number) =>
  Array.from({ length: to - from + 1 }, (_, at) => from + at);
const older = () =>
  [...document.querySelectorAll("button")].find((item) => item.textContent === t.chat.older);

beforeEach(async () => {
  vi.useFakeTimers();
  Element.prototype.scrollIntoView = () => undefined;
  [net.last, net.hold] = [120, null];
  root = createRoot(document.body.appendChild(document.createElement("div")));
  const me = { menu: ["chat"], actions: ["chat.work"] } as unknown as Me;
  await act(async () => root.render(createElement(Chat, { me })));
  await wait(50);
  await act(async () => document.querySelector<HTMLElement>(".chat-row")!.click());
  await wait(50);
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.useRealTimers();
});

test("новое сообщение не прячет сообщение на стыке со старыми", async () => {
  expect(shown()).toEqual(span(71, 120));
  await act(async () => older()!.click());
  await wait(10);
  expect(shown()).toEqual(span(21, 120));
  net.last = 123;
  await wait(5000);
  expect(shown()).toEqual(span(21, 123));
});

test("старые не раскрыты — прочитанное сверху тоже остаётся", async () => {
  net.last = 122;
  await wait(5000);
  expect(shown()).toEqual(span(71, 122));
});

test("после сна компьютера лента начинается заново: дыры нет, старые открываются", async () => {
  await act(async () => older()!.click());
  await wait(10);
  await act(async () => older()!.click());
  await wait(10);
  await act(async () => older()?.click()); // старше ничего нет: кнопка уходит
  await wait(10);
  expect([shown()[0], older()]).toEqual([1, undefined]);
  net.last = 200;
  await wait(5000);
  expect(shown()).toEqual(span(151, 200));
  await act(async () => older()!.click());
  await wait(10);
  expect(shown()).toEqual(span(101, 200));
});

test("страница старых пришла после пропуска — на чужое место не встаёт", async () => {
  let free = () => undefined as void;
  net.hold = new Promise((done) => (free = done));
  await act(async () => older()!.click());
  net.last = 200;
  await wait(5000);
  free();
  await wait(10);
  expect(shown()).toEqual(span(151, 200));
});

test("что держится над свежей страницей", () => {
  const rows = (...ids: number[]) => ids.map(row) as unknown as ChatMessage[];
  const kept = (shownIds: number[], fresh: number[]) =>
    heldAbove(rows(...shownIds), rows(...fresh)).map((item) => item.id);
  expect(kept([1, 2, 3, 4], [3, 4, 5])).toEqual([1, 2]);
  expect(kept([3, 4], [3, 4])).toEqual([]);
  expect(kept([1, 2], [8, 9])).toEqual([]); // пропуск
  expect(kept([1, 2, 3], [])).toEqual([]); // диалог стал личным: ленты нет
  // Среднее сообщение удалено: свежая страница начинается со следующего.
  expect(kept([1, 2, 3, 4], [4, 5])).toEqual([1, 2, 3]);
  expect(meets(rows(1, 2), rows(2, 3))).toBe(true);
  expect(meets(rows(1, 2), rows(3))).toBe(false);
});
