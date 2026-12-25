// @vitest-environment jsdom
// Список диалогов (T62, круг 50). Он показывал 50 последних и молчал об остальных, а «Мой день»
// звал «Ещё 15 — в разделе «Сообщения»» туда, где не видно, кто ждёт ответа.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { whyEmpty } from "./messages";
import { OpenDialog, OpenSection } from "./nav";
import Chat from "./sections/Chat";
import { DayBlocks } from "./sections/RoleDay";
import { t } from "./strings";
import type { ChatStart } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

type Query = { kind: string; limit: number; q: string; channel_id: string };
const net = vi.hoisted(() => ({
  total: 0,
  asked: [] as unknown[],
  hold: false,
  release: (() => undefined) as () => void,
}));
const blank = {
  phone: "",
  client: "",
  channel: "Проба",
  channel_id: 1,
  last_text: "",
  last_kind: "text",
  last_at: "2026-12-01T08:05:00Z",
  unread: 0,
};
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string, query?: Query) => {
    if (path.endsWith("/channels")) {
      return Promise.resolve({ items: [{ id: 1, title: "Проба", mode: "send" }], people: [] });
    }
    if (!path.endsWith("/dialogs")) return new Promise(() => undefined);
    net.asked.push(query);
    const count = Math.min(net.total, query!.limit);
    const items = Array.from({ length: count }, (_, id) => ({
      ...blank,
      id,
      title: `Проба ${id}`,
    }));
    const page = { items, total: net.total, waiting: 0 };
    if (!net.hold) return Promise.resolve(page);
    return new Promise((done) => {
      net.release = () => done(page);
    });
  },
}));

const ROW = 80;
let root: Root;
beforeEach(() => {
  net.total = 120;
  net.asked = [];
  net.hold = false;
  Element.prototype.scrollIntoView = () => undefined;
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.restoreAllMocks();
});

const me = { menu: ["chat"], actions: ["chat.work"] };
const open = (start?: ChatStart) =>
  act(async () => root.render(createElement(Chat, { me: me as never, start })));
const rows = () => document.querySelectorAll(".chat-row").length;
const last = () => net.asked.at(-1) as Query;
const more = () => document.querySelector<HTMLButtonElement>(".chat-rest button");
const pick = (label: string, value: string) =>
  act(async () => {
    const field = document.querySelector<HTMLSelectElement>(`select[aria-label="${label}"]`)!;
    field.value = value;
    field.dispatchEvent(new Event("change", { bubbles: true }));
  });

test("«Показать ещё» добавляет по 50 диалогов, пока не покажет все", async () => {
  await open();
  expect([rows(), last().limit]).toEqual([50, 50]);
  net.hold = true;
  await act(async () => more()!.click());
  expect(last().limit).toBe(100);
  // Ответ в пути: второе нажатие не просит ещё 50, строки на месте.
  expect([more()!.disabled, more()!.textContent, rows()]).toEqual([true, t.loading, 50]);
  net.hold = false;
  await act(async () => net.release());
  expect([rows(), more()!.textContent]).toEqual([100, t.more]);
  await act(async () => more()!.click());
  expect([rows(), more()]).toEqual([120, null]);
});

test("все диалоги вошли — кнопки нет", async () => {
  net.total = 50;
  await open();
  expect([rows(), more()]).toEqual([50, null]);
});

test("после 500 строк список зовёт в поиск, а не молчит", async () => {
  net.total = 700;
  await open();
  for (let step = 0; step < 9; step += 1) await act(async () => more()!.click());
  expect([rows(), last().limit, more()]).toEqual([500, 500, null]);
  expect(document.querySelector(".chat-rest")!.textContent).toBe(t.listEnd(500, 700));
});

test("другой вид списка начинает с 50 строк", async () => {
  await open();
  await act(async () => more()!.click());
  await pick(t.chat.kindLabel, "waiting");
  expect([last().kind, last().limit]).toEqual(["waiting", 50]);
  await act(async () => more()!.click());
  await pick(t.chat.numbers, "1");
  expect([last().channel_id, last().limit]).toEqual(["1", 50]);
});

test("«Сообщения» открываются с названного списка, чужое слово — не список", async () => {
  await open({ id: null, text: "", kind: "waiting" });
  expect(last().kind).toBe("waiting");
  // «toString» есть у каждого объекта: сервер ответил бы отказом.
  for (const kind of ["board", "toString"]) {
    await act(async () => root.render(null));
    await open({ id: null, text: "", kind });
    expect(last().kind).toBe("");
  }
});

test("открытый диалог виден в списке, спрятанный на телефоне список стоит на месте", async () => {
  let height = 400;
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
    const list = this.closest(".chat-rows");
    if (!list || !height) return new DOMRect();
    if (this === list) return new DOMRect(0, 0, 264, height);
    const at = [...list.querySelectorAll(".chat-row")].indexOf(this);
    return new DOMRect(0, at * ROW - list.scrollTop, 264, ROW);
  });
  await open({ id: 20, text: "", kind: "" });
  const list = document.querySelector(".chat-rows")!;
  // Низ 21-й строки 1680 px, место 400, запас 24.
  expect(list.scrollTop).toBe(1304);
  height = 0;
  await act(async () => document.querySelectorAll<HTMLButtonElement>(".chat-row")[3].click());
  expect(list.scrollTop).toBe(1304);
});

test("пустой список говорит, почему он пуст", () => {
  expect(whyEmpty("", false)).toEqual({ title: t.chat.noDialogs, hint: t.chat.noDialogsHint });
  expect(whyEmpty("waiting", false)).toEqual({ title: t.roleDay.dialogsNone });
  expect(whyEmpty("leads", false)).toEqual({ title: t.chat.nothingFound });
  expect(whyEmpty("waiting", true)).toEqual({ title: t.chat.nothingFound });
  expect(whyEmpty("", true)).toEqual({ title: t.chat.nothingFound });
});

test("«Мой день» ведёт в «Ждут ответа»: и строка, и «Ещё …», и черновики", async () => {
  const [toDialog, toSection] = [vi.fn(), vi.fn()];
  const items = [{ dialog_id: 7, name: "Проба", since: "2026-12-01T08:05:00Z", late: true }];
  const dialogs = { count: 3, late: 1, norm_minutes: 120, items };
  const day = { sales: true, dialogs, drafts: 2, load: null } as never;
  const blocks = createElement(DayBlocks, { day, onChanged: () => undefined });
  const inner = createElement(OpenSection.Provider, { value: toSection }, blocks);
  await act(async () =>
    root.render(createElement(OpenDialog.Provider, { value: toDialog }, inner)),
  );
  const press = (label: string) =>
    act(async () =>
      [...document.querySelectorAll("button")]
        .find((button) => button.textContent!.includes(label))!
        .click(),
    );
  await press("Проба");
  expect(toDialog).toHaveBeenCalledExactlyOnceWith(7, "", "waiting");
  await press(t.roleDay.more(2));
  await press(t.roleDay.openChat);
  expect(toSection.mock.calls).toEqual([
    ["chat", "waiting"],
    ["chat", "waiting"],
  ]);
});
