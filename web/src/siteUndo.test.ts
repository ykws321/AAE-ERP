// Круг 121 (T62): «Сайт». Корзина убирала товар, группу и подборку 1 нажатием, вернуть их было
// нечем: уход из раздела записывал черновик уже без них. Убранный товар оставался в хитах и
// подборках, сайт не публиковался, а снять отметку было нечем.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { setAsker } from "./ask";
import { StartView, ViewsSlot } from "./nav";
import type { SectionViews } from "./nav";
import { withProduct, withoutProduct } from "./site";
import type { SiteContent } from "./site";
import { t } from "./strings";
import { UndoBar } from "./UndoBar";
import Site from "./sections/Site";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const s = t.site;
const product = (id: string) => ({
  ...{ id, cat: "c1", name: `Товар ${id}`, short: "", note: "", pack: "", kg: null, price: null },
  ...{ hex: "#aabbcc", mat: "", photo: "", hidden: false, crm: null },
});
const task = (id: string, ...ids: string[][]) => ({
  ...{ id, title: `Подборка ${id}`, short: "", cap: "", what: "", base: "", hex: "#aabbcc" },
  ...{ scene: "", groups: ids.map((row, at) => ({ name: `Часть ${id}${at + 1}`, ids: row })) },
});
const draft = (): SiteContent => ({
  ...{ layout: "palette", contacts: { phone: "есть" }, company: {}, texts: {} },
  cats: ["c1", "c2"].map((id) => ({ id, name: `Группа ${id}`, band: "a", flow: "" })),
  products: ["a", "b", "c"].map(product),
  tasks: [task("t1", ["a", "b"], ["c"]), task("t2", ["b", "c"])],
  hits: ["c", "b", "a"],
});

it("товар уходит вместе с отметками и возвращается на место, правки после этого целы", () => {
  const was = draft();
  const cut = withoutProduct(was, 1);
  expect(cut.products.map((row) => row.id)).toEqual(["a", "c"]);
  expect(cut.hits).toEqual(["c", "a"]);
  expect(cut.tasks.map((row) => row.groups.map((group) => group.ids))).toEqual([
    [["a"], ["c"]],
    [["c"]],
  ]);
  expect(withProduct(cut, was, 1)).toEqual(was);
  // После удаления дописали хит, подборку и группу: они остаются.
  const later = { ...cut, hits: ["c"], tasks: [...cut.tasks, task("t3", ["a"])], layout: "task" };
  const back = withProduct(later, was, 1);
  expect([back.layout, back.hits, back.tasks[2].groups[0].ids]).toEqual([
    "task",
    ["c", "b"],
    ["a"],
  ]);
  // Отметку уже поставили заново: второй не будет.
  expect(withProduct({ ...cut, hits: ["b"] }, was, 1).hits).toEqual(["b"]);
});

const net = vi.hoisted(() => ({ posts: [] as [string, unknown][], draft: {} as unknown }));
const site = () => ({
  ...{ url: "", key_set: true, price_type_id: null, price_types: [], problems: [], crm: {} },
  draft: net.draft,
  ...{ unpublished: [], draft_at: null, draft_by: "", draft_by_agent: false, version: null },
  ...{ pushed_at: null, push_error: "", leads_at: null, leads_error: "" },
  versions: [{ id: 7, number: 1, note: "", at: "2026-12-26T01:00:00Z", by: "" }],
  ...{ can_publish: true, can_settings: false, photos: [] },
  schema: {
    ...{ layouts: ["palette"], contacts: [], company: [], texts: [], materials: [], flows: [] },
    ...{ scenes: [], product_text: {}, cat_text: {}, task_text: {}, group_name: 40 },
    limits: { cats: 9, products: 9, tasks: 9, groups: 9, hits: 9 },
  },
});
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) =>
    path === "/api/v1/site" ? Promise.resolve(site()) : new Promise(() => undefined),
  postJson: (path: string, body: { draft?: unknown }) => {
    net.posts.push([path, body]);
    if (body?.draft) net.draft = body.draft;
    if (path.endsWith("/ask"))
      return Promise.resolve({ ask: { state: "done" }, problems: [], state: site() });
    return Promise.resolve(site());
  },
}));

let root: Root;
beforeEach(() => {
  Element.prototype.scrollIntoView = () => undefined;
  Object.assign(net, { posts: [], draft: draft() });
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});
const views = { pick: (key: string): unknown => key };
const slot = (next: SectionViews | null) => {
  if (next) views.pick = next.pick;
};
const show = (view: string) =>
  act(async () =>
    root.render([
      createElement(
        StartView,
        { value: view, key: view },
        createElement(ViewsSlot, { value: slot }, createElement(Site)),
      ),
      createElement(UndoBar, { place: "site", key: "undo" }),
    ]),
  );
const button = (name: string, at = 0) =>
  [...document.querySelectorAll<HTMLButtonElement>("button")].filter(
    (one) => (one.getAttribute("aria-label") ?? one.textContent!.trim()) === name,
  )[at];
const press = (name: string, at = 0) => act(async () => button(name, at).click());
const line = () => document.querySelector(".undo-bar")?.textContent ?? "";
const saved = async () => {
  await press(s.save);
  return (net.posts.at(-1)![1] as { draft: SiteContent }).draft;
};
const openRow = (at: number) =>
  act(async () => document.querySelectorAll<HTMLElement>("button.site-product")[at].click());

it("группа товаров, товар, подборка и её часть возвращаются кнопкой «Вернуть»", async () => {
  await show("products");
  await press(s.removeCat);
  expect(line()).toContain(t.undo.fact("Группа c1"));
  expect((await saved()).cats.map((row) => row.id)).toEqual(["c2"]);
  await press(t.undo.back);
  expect(await saved()).toEqual(draft());

  await openRow(1);
  await press(s.removeProduct);
  expect(line()).toContain(t.undo.fact("Товар b"));
  expect((await saved()).hits).toEqual(["c", "a"]);
  await press(t.undo.back);
  expect(await saved()).toEqual(draft());

  await show("tasks");
  await openRow(0);
  await press(s.removeGroup, 1);
  expect(line()).toContain(t.undo.fact("Часть t12"));
  expect((await saved()).tasks[0].groups).toHaveLength(1);
  await press(t.undo.back);
  expect(await saved()).toEqual(draft());
  await press(s.removeTask);
  expect((await saved()).tasks.map((row) => row.id)).toEqual(["t2"]);
  await press(t.undo.back);
  expect(await saved()).toEqual(draft());
});

it("вернули прошлую версию — «Вернуть» от прежнего черновика уходит", async () => {
  await show("products");
  await press(s.removeCat);
  expect(line()).not.toBe("");
  setAsker(() => Promise.resolve(true));
  await act(async () => views.pick("versions"));
  // Другое представление того же раздела: вернуть ещё можно.
  expect(line()).not.toBe("");
  await press(s.restore);
  expect(net.posts.at(-1)![0]).toBe("/api/v1/site/versions/7/restore");
  expect(line()).toBe("");
  setAsker(null);
});

it("черновик правил агент — «Вернуть» от прежнего черновика уходит", async () => {
  await show("products");
  await press(s.removeCat);
  await press(s.save);
  await act(async () => views.pick("agent"));
  expect(line()).not.toBe("");
  const area = document.querySelector("textarea")!;
  const set = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!;
  await act(async () => {
    set.call(area, "Поменяй группы местами");
    area.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await press(s.agentSend);
  expect(net.posts.at(-1)![0]).toBe("/api/v1/site/ask");
  expect(line()).toBe("");
});

it("отметка товара, которого уже нет, уходит с первой правкой хитов", async () => {
  net.draft = { ...draft(), hits: ["нет", "c"] };
  await show("tasks");
  const boxes = document.querySelectorAll<HTMLInputElement>(".site-picks input");
  await act(async () => boxes[0].click());
  expect((await saved()).hits).toEqual(["c", "a"]);
  await act(async () => boxes[2].click());
  expect((await saved()).hits).toEqual(["a"]);
});
