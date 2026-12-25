// @vitest-environment jsdom
// «Назад» и всё, что человек успел сделать на прошлом месте (D-252, T62, круг 72): раскрытые
// страницы, прокрутка, свой период отчёта, диалог из другого раздела.
import { act, createElement, useContext } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import App from "./App";
import { SESSION_END } from "./api";
import type { Me } from "./api";
import { OpenDialog } from "./nav";
import { seenTop, seenValue, useKept } from "./place";
import { sectionName, t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const asked: { url: string; params: Record<string, unknown> }[] = [];
const MENU = ["products", "chat", "audit", "reports"];
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  fetchMe: () =>
    Promise.resolve({
      id: 1,
      email: "",
      role: "",
      menu: MENU,
      actions: ["chat.work"],
    } as unknown as Me),
  getJson: (url: string, params: Record<string, unknown> = {}) => {
    asked.push({ url, params });
    if (url.endsWith("/chat/dialogs")) {
      const items = Array.from({ length: Number(params.limit) }, (_, id) => ({
        ...{ id, title: `Диалог ${id}`, phone: "", client: "", channel: "Номер", unread: 0 },
        ...{ channel_kind: "green", last_at: "2026-12-01T08:00:00Z", last_text: "", last_kind: "" },
      }));
      return Promise.resolve({ items, total: 120, waiting: 0 });
    }
    if (url.endsWith("/audit")) {
      const last = Number(params.before ?? 121);
      const items = Array.from({ length: Math.min(50, last - 1) }, (_, i) => ({
        ...{ id: last - 1 - i, action: "auth.login", at: "2026-12-01T08:00:00Z", actor: "Асель" },
        ...{ object_type: "", object_id: "", object_name: "", details: {}, ip: "" },
      }));
      return Promise.resolve(items);
    }
    if (url.endsWith("/reports/setup"))
      return Promise.resolve({
        ...{ panels: ["sales"], docs_panels: ["sales"], undated_panels: [], export: false },
        today: "2026-12-24",
      });
    return new Promise(() => undefined);
  },
}));
// Любой раздел, откуда пишут клиенту.
vi.mock("./sections/Products", () => ({
  default: function Probe() {
    const write = useContext(OpenDialog);
    const [word, setWord] = useKept("probe.word", "");
    return createElement(
      "p",
      null,
      createElement("button", { onClick: () => setWord("перец") }, "отбор"),
      createElement("button", { onClick: () => write!(7) }, "написать"),
      createElement("i", { id: "word" }, word),
    );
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
const menu = (code: string) => press(sectionName(code, ""), ".rail .nav button");
const back = async () => {
  await act(async () => window.history.back());
  await settle(80);
};
const shell = () => document.querySelector<HTMLElement>(".shell")!;
const calls = (end: string) => asked.filter(({ url }) => url.endsWith(end));

beforeEach(async () => {
  Element.prototype.scrollIntoView = () => undefined;
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
  window.history.pushState(null, "", "/#/products");
  root = createRoot(document.body.appendChild(document.createElement("div")));
  await act(async () => root.render(createElement(App)));
  await settle();
  asked.length = 0;
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

test("написали клиенту из раздела: «Назад» возвращает отбор и прокрутку", async () => {
  await press("отбор");
  shell().scrollTop = 640;
  await press("написать");
  expect(window.location.hash).toMatch(/^#\/chat/);
  expect(shell().scrollTop).toBe(0);
  await back();
  expect(document.querySelector("#word")?.textContent).toBe("перец");
  expect(shell().scrollTop).toBe(640);
});

test("список, который рос по кнопке «Показать ещё», такой же длины", async () => {
  await menu("chat");
  await press(t.more);
  expect(calls("/dialogs").at(-1)?.params.limit).toBe(100);
  await menu("products");
  asked.length = 0;
  await back();
  expect(calls("/dialogs").map(({ params }) => params.limit)).toEqual([100]);
});

test("журнал: раскрытые страницы и прокрутка представления", async () => {
  await menu("audit");
  await press(t.more);
  expect(calls("/audit").at(-1)?.params.before).toBe(71);
  shell().scrollTop = 900;
  const views = document.querySelectorAll<HTMLButtonElement>(".view-list button");
  await press(views[1].textContent, ".view-list button");
  expect(shell().scrollTop).toBe(0);
  asked.length = 0;
  await back();
  expect(calls("/audit").map(({ params }) => params.before)).toEqual([undefined, 71]);
  expect(shell().scrollTop).toBe(900);
});

test("отчёт за свой период: «Назад» не меняет его на «Этот месяц»", async () => {
  const set = async (field: Element, value: string) => {
    const kind = field instanceof HTMLSelectElement ? HTMLSelectElement : HTMLInputElement;
    await act(async () => {
      Object.getOwnPropertyDescriptor(kind.prototype, "value")!.set!.call(field, value);
      field.dispatchEvent(new Event("change", { bubbles: true }));
      field.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await settle();
  };
  await menu("reports");
  await set(document.querySelector("main select")!, "custom");
  await set(document.querySelectorAll("main input[type=date]")[0], "2026-03-01");
  await set(document.querySelectorAll("main input[type=date]")[1], "2026-03-31");
  const wanted = { day_from: "2026-03-01", day_to: "2026-03-31" };
  expect(calls("/reports/sales").at(-1)?.params).toMatchObject(wanted);
  await menu("products");
  asked.length = 0;
  await back();
  expect(calls("/reports/sales").at(-1)?.params).toMatchObject(wanted);
  expect(document.querySelector<HTMLSelectElement>("main select")!.value).toBe("custom");
});

// Сессия закрылась сама, за тем же компьютером входит другой человек: чужих слов поиска нет.
// Экран блокировки оставляет их хозяину, а чужому вкладка грузится заново (reopen).
test("сессия закончилась: память прошлых мест пуста", async () => {
  await press("отбор");
  shell().scrollTop = 640;
  await menu("chat");
  await back();
  expect([seenTop(), seenValue("probe.word", "")]).toEqual([640, "перец"]);
  await act(async () => {
    window.dispatchEvent(new CustomEvent(SESSION_END, { detail: "anonymous" }));
  });
  await settle();
  expect(document.querySelector(".shell")).toBeNull();
  expect([seenTop(), seenValue("probe.word", "")]).toEqual([0, ""]);
});

test("CRM открыли по адресу раздела и сразу набрали другой адрес: «Назад» помнит первый", async () => {
  await press("отбор");
  await act(async () => void (window.location.hash = "#/chat/dialogs"));
  await settle(80);
  expect(document.querySelector("#word")).toBeNull();
  await back();
  expect(document.querySelector("#word")?.textContent).toBe("перец");
});
