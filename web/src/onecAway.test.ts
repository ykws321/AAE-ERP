// @vitest-environment jsdom
// Число, которое уходит с экрана, несёт его оговорку (design.md п.112, T62, круг 122): файл отчёта
// говорит, что обмен с 1С стоит. Консоль говорит, кому сводка откроет закрытые в CRM числа.
import { act, createElement } from "react";
import type { ReactNode } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Me } from "./api";
import { OnecSince, StartView } from "./nav";
import Reports from "./sections/Reports";
import { SummaryBlock } from "./sections/SummaryBlock";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const DAY = "2026-12-25";
const net = vi.hoisted(() => ({ labels: [] as Record<string, string>[], old: false }));
const person = (id: number, name: string, sees: boolean) => ({
  ...{ id, name },
  ...(net.old ? {} : { sees }),
});
const recipient = (id: number, name: string, sees: boolean, active = true) => ({
  ...person(id, name, sees),
  ...{ user_id: id, active, phone: "+77000000000", metrics: ["leads"] },
  ...{ sent_on: null, status: "", error: "" },
});
const answer = (path: string): unknown => {
  if (path === "/reports/setup")
    return { panels: ["sales"], docs_panels: [], undated_panels: [], today: DAY, export: true };
  if (path === "/reports/sales")
    return {
      ...{ panel: "sales", start: DAY, end: DAY, docs: "", bars: [], tables: [] },
      tiles: [{ key: "shipped_orders", kind: "count", value: 1 }],
    };
  if (path === "/summary/state")
    return {
      ...{ on: false, channel_id: null, channels: [], metrics: ["leads"], max: 5 },
      people: [person(1, "Анна", true), person(2, "Тимур", false)],
      recipients: [
        recipient(1, "Анна", true),
        recipient(2, "Тимур", false),
        recipient(3, "Марат", false, false),
      ],
    };
  return { on: false, token_set: false, bot_name: "", links: [] };
};
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) => Promise.resolve(answer(path.replace("/api/v1", ""))),
  postFile: (_path: string, body: { labels: Record<string, string> }) => {
    net.labels.push(body.labels);
    return Promise.reject(new Error("файл здесь не нужен"));
  },
}));

let root: Root;
beforeEach(() => {
  Object.assign(net, { labels: [], old: false });
  Element.prototype.scrollIntoView = () => undefined;
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});
const show = (view: ReactNode) => act(async () => root.render(view));

test("файл отчёта несёт строку об обмене, пока он стоит", async () => {
  const me = { role: "director", menu: ["reports"], actions: [] } as unknown as Me;
  const page = createElement(StartView, { value: "sales" }, createElement(Reports, { me }));
  const file = async (since: string | null) => {
    await show(createElement(OnecSince.Provider, { value: since }, page));
    const save = [...document.querySelectorAll("button")].find(
      (one) => one.textContent === t.reports.export,
    )!;
    await act(async () => save.click());
    return net.labels.at(-1)!["sheet:onec"];
  };
  expect(await file("2026-12-25T05:25:00+05:00")).toMatch(/^Обмен с 1С стоит с 25\.12\.2026 /);
  expect(await file(null)).toBeUndefined();
  expect(net.labels).toHaveLength(2);
});

test("консоль называет получателя, которому числа компании в CRM закрыты", async () => {
  await show(createElement(SummaryBlock, { turn: 0 }));
  const rows = () =>
    [...document.querySelectorAll("li.summary-row")].map((row) =>
      row.textContent!.includes(t.summary.unseen),
    );
  // Марат отключён: сводка ему не идёт, и говорить о ней нечего.
  expect(rows()).toEqual([false, true, false]);
  const form = () => document.querySelector(".summary-add")!;
  const pick = (id: string) =>
    act(async () => {
      const list = form().querySelector("select")!;
      list.value = id;
      list.dispatchEvent(new Event("change", { bubbles: true }));
    });
  const said = () => form().textContent!.includes(t.summary.unseen);
  expect(said()).toBe(false);
  await pick("2");
  expect(said()).toBe(true);
  await pick("1");
  expect(said()).toBe(false);
});

test("прежний сервер поля не отдаёт: консоль молчит, а не пугает", async () => {
  net.old = true;
  await show(createElement(SummaryBlock, { turn: 0 }));
  expect(document.querySelectorAll("li.summary-row")).toHaveLength(3);
  expect(document.body.textContent).not.toContain(t.summary.unseen);
});
