// @vitest-environment jsdom
// «Настройки воронок» (T62, круг 79). На 1 неверное число из 30 окно отвечало «Проверьте поле» и не
// говорило какое, а новый порог ритма начинал действовать только через 6 часов.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import FunnelSettings from "./sections/FunnelSettings";
import { stageName } from "./deals";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const s = t.funnelSettings;
const net = vi.hoisted(() => ({ posts: [] as unknown[], data: {} as object }));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: () => Promise.resolve(net.data),
  postJson: (_: string, body: unknown) => {
    net.posts.push(body);
    return Promise.resolve(net.data);
  },
}));

const rhythm = { factor: "1.5", min_days: 7, max_days: 90 };
const limits = { factor: [1, 3], min_days: [1, 60], max_days: [7, 365] };
let root: Root;
beforeEach(async () => {
  HTMLDialogElement.prototype.showModal = () => undefined;
  Element.prototype.scrollIntoView = () => undefined;
  net.posts = [];
  net.data = {
    stages: [{ funnel: "new_client", stage: "new", default: 15, minutes: 15 }],
    ...{ rhythm, rhythm_default: rhythm, limits, can_edit: true },
  };
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});

const open = () =>
  act(async () => root.render(createElement(FunnelSettings, { onClose: () => undefined })));
const fields = () => document.querySelectorAll<HTMLInputElement>(".settings-row input");
const put = (at: number, value: string) =>
  act(async () => {
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
    set.call(fields()[at], value);
    fields()[at].dispatchEvent(new Event("input", { bubbles: true }));
  });
const save = () =>
  act(async () => document.querySelector<HTMLButtonElement>(".actions .primary")!.click());
const text = (css: string) => document.querySelector(css)?.textContent ?? "";

const name = (key: string) => t.rhythmFields[key];
test.each([
  [0, "0", s.badStage(t.dealFunnels.new_client, stageName("new_client", "new"))],
  [0, "129601", s.badStage(t.dealFunnels.new_client, stageName("new_client", "new"))],
  [0, ",", s.badStage(t.dealFunnels.new_client, stageName("new_client", "new"))],
  [1, "3,1", s.badRhythm(name("factor"), "1", "3")],
  [1, "1,55", s.badRhythm(name("factor"), "1", "3")],
  [2, "0", s.badRhythm(name("min_days"), "1", "60")],
  [2, "", s.badRhythm(name("min_days"), "1", "60")],
  [2, "7,5", s.badRhythm(name("min_days"), "1", "60")],
  [3, "366", s.badRhythm(name("max_days"), "7", "365")],
])(
  "поле %i, «%s»: отказ называет поле и пределы, на сервер ничего не ушло",
  async (at, value, say) => {
    await open();
    await put(at, value);
    await save();
    expect(text(".error")).toContain(say);
    expect(net.posts).toEqual([]);
  },
);

test("наименьший порог больше наибольшего: отказ называет оба", async () => {
  await open();
  await put(2, "50");
  await put(3, "40");
  await save();
  expect(text(".error")).toContain(s.badOrder(name("min_days"), name("max_days")));
  await put(3, "50");
  await save();
  expect(document.querySelector(".error")).toBeNull();
  expect(net.posts).toHaveLength(1);
});

// Круг 121: «потерян через 30 дней» при пороге 90 — «под риском» не наступало никогда.
test("«потерян» не раньше порога риска: отказ называет оба поля", async () => {
  const wide = { ...rhythm, new_days: 30, lost_days: 180 };
  net.data = { ...net.data, rhythm: wide, rhythm_default: wide };
  await open();
  for (const [at, value, other] of [
    [5, "90", "max_days"],
    [4, "91", "new_days"],
  ] as const) {
    await put(5, "91");
    await put(at, value);
    await save();
    expect(text(".error")).toContain(s.badLost(name("lost_days"), name(other)));
    await put(4, "30");
  }
  expect(net.posts).toEqual([]);
  await save();
  expect(text(".error")).toBe("");
  expect(net.posts).toMatchObject([{ rhythm: { lost_days: 91 } }]);
});

test("края пределов проходят, «без срока» — тоже", async () => {
  await open();
  for (const [at, value] of [
    [0, "129600"],
    [1, "3"],
    [2, "60"],
    [3, "365"],
  ] as const)
    await put(at, value);
  await save();
  await put(0, "");
  await save();
  expect(text(".error")).toBe("");
  expect(net.posts).toMatchObject([
    { stages: [{ minutes: 129_600 }], rhythm: { factor: "3", min_days: 60, max_days: 365 } },
    { stages: [{ minutes: null }], rhythm: {} },
  ]);
});

test("ритм пересчитает сразу — об этом говорит итог; у срока этапа итог обычный", async () => {
  await open();
  await put(0, "30");
  await save();
  expect(text(".ok-line")).toBe(s.saved);
  await put(1, "2");
  await save();
  expect(text(".ok-line")).toBe(s.savedRhythm);
  await put(1, "9");
  await save();
  expect(text(".ok-line")).toBe("");
});

test("под полем стоят обычное значение и пределы; прежний сервер их не отдаёт", async () => {
  await open();
  const hint = () => [...document.querySelectorAll(".rhythm-row small")].map((x) => x.textContent);
  expect(hint()).toEqual([
    s.defaultRange("1,5", "1", "3"),
    s.defaultRange("7", "1", "60"),
    s.defaultRange("90", "7", "365"),
  ]);
  await act(async () => root.render(null));
  net.data = { ...net.data, limits: undefined };
  await open();
  expect(hint()[0]).toBe(s.defaultValue("1,5"));
  await put(1, "2");
  await save();
  expect(net.posts).toHaveLength(1);
});

test("этап «Предложение» есть в 3 воронках: поле, единица и отказ называют свою", async () => {
  const offer = (funnel: string) => ({ funnel, stage: "offer", default: 15, minutes: 15 });
  net.data = { ...net.data, stages: ["new_client", "growth", "export"].map(offer) };
  await open();
  const names = [...document.querySelectorAll(".settings-funnel [aria-label]")].map((x) =>
    x.getAttribute("aria-label"),
  );
  expect(names).toHaveLength(6);
  expect(new Set(names).size).toBe(6);
  await put(1, "0");
  await save();
  expect(text(".error")).toContain("«Развитие клиента», срок этапа «Предложение»");
});

// Менеджер видел форму из 40 серых полей (T62, круг 129): кто не меняет, тот читает.
test("кто не меняет настройки, видит текст, а не серые поля", async () => {
  const stages = [
    { funnel: "new_client", stage: "new", default: 15, minutes: 30 },
    { funnel: "new_client", stage: "offer", default: null, minutes: null },
  ];
  net.data = { ...net.data, stages, can_edit: false };
  await open();
  expect(document.querySelectorAll("input, select, .actions")).toHaveLength(0);
  const rows = [...document.querySelectorAll(".settings-row")].map((row) => [
    row.querySelector("b")?.textContent,
    row.querySelector("small")?.textContent ?? "",
  ]);
  // «По умолчанию» стоит, только когда число другое.
  expect(rows).toEqual([
    ["30\u00a0мин", s.defaultValue("15 мин")],
    [s.noDeadline, ""],
    ["1,5", ""],
    ["7", ""],
    ["90", ""],
  ]);
  expect(document.body.textContent).toContain(s.readOnly);
  expect(document.body.textContent).not.toContain(s.hint);
});
