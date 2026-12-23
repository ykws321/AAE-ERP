// @vitest-environment jsdom
// «Назад» возвращает к той же строке (D-252, T62, круг 72): раскрыли список, поставили отбор,
// ушли в другой раздел — и список снова начинался с начала, без отбора.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import App from "./App";
import type { Me } from "./api";
import { sectionName, t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const asked: Record<string, unknown>[] = [];
const TOTAL = 120;
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  fetchMe: () =>
    Promise.resolve({
      id: 1,
      email: "a@example.kz",
      role: "",
      menu: ["documents", "chat"],
      actions: [],
    } as unknown as Me),
  getJson: (url: string, params: Record<string, unknown> = {}) => {
    if (url.endsWith("/dialogs")) {
      asked.push(params);
      const items = [1, 2, 3].map((id) => ({
        id,
        title: `Диалог ${id}`,
        phone: "",
        client: "",
        channel: "Номер",
        channel_kind: "green",
        unread: 0,
        last_at: "2026-12-01T08:00:00Z",
        last_text: "",
        last_kind: "text",
      }));
      return Promise.resolve({ items, total: 3, waiting: 0 });
    }
    if (!url.endsWith("/library")) return new Promise(() => undefined);
    asked.push(params);
    const from = Number(params.offset);
    const items = Array.from({ length: Math.min(50, TOTAL - from) }, (_, i) => ({
      id: from + i + 1,
      title: `Файл ${from + i + 1}`,
      kind: "other",
      note: "",
      name: "a.pdf",
      products: [],
      valid_until: null,
      created_at: "2026-12-01T08:00:00Z",
    }));
    return Promise.resolve({ total: TOTAL, items });
  },
}));

let root: Root;
const settle = (ms = 30) => act(() => new Promise((done) => setTimeout(done, ms)));
const press = async (name: string, where = "button") => {
  const button = [...document.querySelectorAll<HTMLButtonElement>(where)].find(
    (item) => item.textContent === name || item.title === name,
  )!;
  await act(async () => button.click());
  await settle();
};
const back = async () => {
  await act(async () => window.history.back());
  await settle(80);
};
const search = () => document.querySelector<HTMLInputElement>("main input[type=search]")!;
const type = async (text: string) => {
  const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
  await act(async () => {
    set.call(search(), text);
    search().dispatchEvent(new Event("input", { bubbles: true }));
  });
  await settle(400);
};

beforeEach(async () => {
  Element.prototype.scrollIntoView = () => undefined;
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
  asked.length = 0;
  window.history.pushState(null, "", "/#/documents/active");
  root = createRoot(document.body.appendChild(document.createElement("div")));
  await act(async () => root.render(createElement(App)));
  await settle();
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

test("«Назад» возвращает отбор и раскрытые строки, новый заход в раздел — нет", async () => {
  await type("паспорт");
  await press(t.more);
  expect(asked.at(-1)).toMatchObject({ q: "паспорт", offset: 50 });

  await press(sectionName("chat", ""), ".rail .nav button");
  expect(search()?.value ?? "").not.toBe("паспорт");
  asked.length = 0;
  await back();
  expect(window.location.hash).toBe("#/documents/active");
  expect(search().value).toBe("паспорт");
  expect(asked.map(({ q, offset }) => [q, offset])).toEqual([
    ["паспорт", 0],
    ["паспорт", 50],
  ]);

  // Раздел из меню открывается с начала.
  await press(sectionName("chat", ""), ".rail .nav button");
  asked.length = 0;
  await press(sectionName("documents", ""), ".rail .nav button");
  expect(search().value).toBe("");
  expect(asked.map(({ q, offset }) => [q, offset])).toEqual([["", 0]]);
});

test("«Назад» в «Сообщения» открывает тот же диалог и тот же вид списка", async () => {
  await press(sectionName("chat", ""), ".rail .nav button");
  const kinds = () => document.querySelectorAll<HTMLSelectElement>("main select")[1];
  const open = () => document.querySelector(".chat-row[aria-current=true] b")?.textContent;
  expect([kinds().value, open()]).toEqual(["", undefined]);
  await act(async () => {
    kinds().value = "waiting";
    kinds().dispatchEvent(new Event("change", { bubbles: true }));
  });
  await settle();
  await act(async () => document.querySelectorAll<HTMLButtonElement>(".chat-row")[1].click());
  await settle();
  await press(sectionName("documents", ""), ".rail .nav button");
  expect(open()).toBeUndefined();
  asked.length = 0;
  await back();
  expect([kinds().value, open()]).toEqual(["waiting", "Диалог 2"]);
  expect(asked[0]).toMatchObject({ kind: "waiting" });

  // «Вперёд» после «Назад» помнит последнее, а не то, что было при первом уходе.
  await act(async () => document.querySelectorAll<HTMLButtonElement>(".chat-row")[2].click());
  await back();
  expect(window.location.hash).toBe("#/documents/active");
  await act(async () => window.history.forward());
  await settle(80);
  expect([kinds().value, open()]).toEqual(["waiting", "Диалог 3"]);
});

// Новый раздел с поиском не забудет про «Назад». В окне поиск свой: окно закрылось — он не нужен.
test("поиск и отборы каждого раздела переживают «Назад», имена не повторяются", () => {
  const files = Object.entries(
    import.meta.glob("./sections/*.tsx", { eager: true, query: "?raw", import: "default" }),
  ) as [string, string][];
  const inWindow = /(Library|Price)Window|PriceIndustries|Campaigns/;
  const search = files.filter(([, code]) => /className="toolbar[^]*type="search"/.test(code));
  expect(search.length).toBeGreaterThan(10);
  const forgets = search.filter(([name, code]) => !inWindow.test(name) && !/useKept\(/.test(code));
  expect(forgets.map(([name]) => name)).toEqual([]);
  const names = files.flatMap(([, code]) =>
    [...code.matchAll(/use(?:Kept(?:<[^(]*>)?|Seen)\(\s*"([^"]+)"/g)].map((found) => found[1]),
  );
  expect(names.length).toBeGreaterThan(30);
  expect(names.filter((name, at) => names.indexOf(name) !== at)).toEqual([]);
});
