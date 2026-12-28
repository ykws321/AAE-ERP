// Сотрудника отключили, а запись его помнит (T62, круг 59). Его не было видно, убрать было нечем,
// и сервер отказывал в любой правке: номер WhatsApp и сетка бонусов.
import { act, createElement } from "react";
import type { ReactElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { Me } from "./api";
import PlanWindow from "./sections/PlanWindow";
import { Choice, SettingsPart } from "./sections/Site";
import { t } from "./strings";
import type { SiteState } from "./site";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root;
let posts: { path: string; body: Record<string, unknown> }[];
let reads: Record<string, unknown>;
const text = () => document.body.textContent ?? "";
const button = (name: string) =>
  [...document.querySelectorAll("button")].find((item) => item.textContent?.trim() === name);
const wait = (ms = 0) => act(async () => new Promise((done) => setTimeout(done, ms)));
const click = async (item?: HTMLElement | null) => {
  expect(item).toBeTruthy();
  act(() => item?.click());
  await wait();
};
const show = async (element: ReactElement) => {
  act(() => root.render(element));
  await wait(20);
};

beforeEach(() => {
  posts = [];
  reads = {};
  document.cookie = "csrftoken=probe";
  HTMLDialogElement.prototype.showModal = function open() {
    this.setAttribute("open", "");
  };
  HTMLDialogElement.prototype.close = function close() {
    this.removeAttribute("open");
    this.dispatchEvent(new Event("close"));
  };
  Element.prototype.scrollIntoView = () => undefined;
  vi.stubGlobal("fetch", async (path: string, options?: RequestInit) => {
    if (options?.method === "POST") posts.push({ path, body: JSON.parse(String(options.body)) });
    return new Response(JSON.stringify(reads[path] ?? {}), {
      headers: { "content-type": "application/json" },
    });
  });
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(() => {
  act(() => root.unmount());
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

const ANNA = { id: 1, name: "Анна", role: "manager", works: true };
const TIMUR = { id: 2, name: "Тимур", role: "manager", works: false };
const channel = {
  id: 5,
  kind: "whatsapp",
  title: "Офис",
  phone: "",
  state: "working",
  mode: "send",
  lead_rule: "owner",
  owner_id: 2,
  members: [TIMUR, ANNA],
  dialogs: 1,
  send_days: "12345",
  hours_from: "10:00",
  hours_to: "18:00",
  history_progress: null,
  paused: false,
};

async function openNumber() {
  const { default: Numbers } = await import("./sections/Numbers");
  await show(
    createElement(Numbers, {
      me: { menu: ["chat"], actions: ["chat.numbers"] } as unknown as Me,
      data: { items: [channel], people: [ANNA], rules: ["owner", "turn", "manual"] },
      loading: false,
      onChange: () => undefined,
    } as never),
  );
}

it("marks the employee who lost the access on the number card", async () => {
  await openNumber();
  const facts = [...document.querySelectorAll(".number-card dd")].map((item) => item.textContent);
  expect(facts[0]).toBe(`${t.chat.memberOff("Тимур")}, Анна`);
  expect(facts[1]).toBe(t.chat.memberOff("Тимур")); // лиды идут отключённому
});

it("saves the number without the employee who is gone", async () => {
  await openNumber();
  await click(button(t.chat.edit));
  expect(text()).toContain(t.chat.goneHint(["Тимур"]));
  await click(document.querySelector<HTMLElement>("dialog button[type=submit]"));
  expect(posts).toHaveLength(1);
  expect(posts[0].body).toMatchObject({ owner_id: null, member_ids: [1] });
  // Отключённый был в списке при открытии: сервер уберёт его, а добавленного коллегой — нет.
  expect(posts[0].body.members_was).toEqual(expect.arrayContaining([1]));
  expect(posts[0].body.members_was).toHaveLength(2);
});

it("explains the manual rule for new leads (T62, round 74)", async () => {
  await openNumber();
  await click(button(t.chat.edit));
  expect(text()).not.toContain(t.chat.ruleManual);
  const rule = [...document.querySelectorAll("select")].find((item) =>
    [...item.options].some((option) => option.value === "manual"),
  )!;
  await act(async () => {
    rule.value = "manual";
    rule.dispatchEvent(new Event("change", { bubbles: true }));
  });
  expect(text()).toContain(t.chat.ruleManual);
});

async function openGrid() {
  reads["/api/v1/plans/grids"] = {
    grids: [
      {
        id: 3,
        name: "Сетка",
        status: "draft",
        rules: [
          { name: "", kind: "percent", base: "shipped", who: "people", people: [2], gate: "0", cap: "0", scope: "own", rate: "3", rates: { 2: "5" }, threshold: "0" }, // prettier-ignore
        ],
        since: null,
        until: null,
      },
    ],
    people: [
      { id: 1, name: "Анна", active: true },
      { id: 2, name: "Тимур", active: false },
    ],
    can_edit: true,
    can_activate: false,
  };
  const { default: BonusGrids } = await import("./sections/BonusGrids");
  await show(createElement(BonusGrids, { today: "2026-12-23", onClose: () => undefined }));
  await click(button(t.bonus.open));
}

it("shows the gone employee in the rule and lets the head remove them", async () => {
  await openGrid();
  const off = t.bonus.personOff("Тимур");
  const row = () => [...document.querySelectorAll(".bonus-people label")];
  expect(row().map((item) => item.textContent)).toEqual(["Анна", off]);
  expect(document.querySelector(".bonus-rates")?.textContent).toContain(off);
  await click(row()[1].querySelector("input"));
  expect(row().map((item) => item.textContent)).toEqual(["Анна"]);
  // Ставку убрали: заново её отключённому не поставить.
  await click(button(t.bonus.removeRate));
  const offers = [...document.querySelectorAll(".plan-add option")].map((item) => item.textContent);
  expect(offers).toEqual([t.bonus.addRate, "Анна"]);
});

// Список без сохранённого значения показывал первую строку: у сделки уволенного стоял чужой человек.
it("keeps the saved choice in the list when it is no longer offered", async () => {
  const { KeptOption } = await import("./ui");
  const list = (value: number | null, name?: string) =>
    createElement(
      "select",
      { value: value ?? "", onChange: () => undefined },
      createElement(KeptOption, { value, among: [ANNA], name }),
      createElement("option", { value: 1 }, "Анна"),
    );
  const shown = () => {
    const select = document.querySelector("select")!;
    return [select.options.length, select.selectedOptions[0]?.textContent];
  };
  await show(list(2, "Тимур"));
  expect(shown()).toEqual([2, t.keptOption("Тимур")]);
  await show(list(2));
  expect(shown()).toEqual([2, t.keptUnknown]);
  await show(list(1, "Анна"));
  expect(shown()).toEqual([1, "Анна"]);
  await show(list(null));
  expect(shown()[0]).toBe(1);
});

// Строки списка — записи сервера, а сохранённого выбора за списком нет: новая запись, отбор на
// экране, шаг окна. Файл и число таких списков. «Номера» и заказ претензии держат выбор сами.
const FRESH: Record<string, number> = {
  "ActPart.tsx": 1,
  "BonusGrids.tsx": 1,
  "Claims.tsx": 2,
  "FreeLeads.tsx": 1,
  "HandWindow.tsx": 1,
  "LeadForm.tsx": 1,
  "Numbers.tsx": 1,
  "OrderWindow.tsx": 1,
  "PriceListWindow.tsx": 1,
  "Prices.tsx": 1,
  "Prospects.tsx": 2,
  "RecipientField.tsx": 2,
  "SummaryBlock.tsx": 1,
  "TransferWindow.tsx": 1,
  "WriteButton.tsx": 1,
};

// Раньше сторож узнавал список по имени переменной, и список консоли прошёл мимо (T62, круг 121).
it("every list of records keeps its choice or is named here", () => {
  const files = import.meta.glob<string>("./sections/*.tsx", {
    query: "?raw",
    import: "default",
    eager: true,
  });
  const selects = Object.entries(files).flatMap(([file, body]) =>
    [...body.matchAll(/<select\b[\s\S]*?<\/select>/g)].map((match) => ({ file, body: match[0] })),
  );
  expect(selects.length).toBeGreaterThan(70);
  const records = selects.filter(({ body }) => /value=\{\w+\.id\}|<PeopleOptions/.test(body));
  const bare = records.filter(({ body }) => !/<KeptOption|keptUnknown|keptOption/.test(body));
  expect(records.length - bare.length).toBeGreaterThan(8);
  const found: Record<string, number> = {};
  for (const { file } of bare) {
    const name = file.split("/").at(-1)!;
    found[name] = (found[name] ?? 0) + 1;
  }
  expect(found).toEqual(FRESH);
});

it("month plan marks the employee and the product group that are gone", async () => {
  reads["/api/v1/plans/2026-12-01"] = {
    month: "2026-12-01",
    status: "approval",
    lines: [
      { owner_id: null, group: "Глазурь", metric: "shipped_sum", target: "500" },
      { owner_id: null, group: "Какао", metric: "shipped_sum", target: "300" },
    ],
    people: [
      { id: 1, name: "Анна", active: true },
      { id: 2, name: "Тимур", active: false },
    ],
    groups: ["Какао"],
    before: [],
    updated_by: "",
    approved_by: "",
    can_edit: true,
    can_approve: false,
  };
  await show(
    createElement(PlanWindow, {
      month: "2026-12-01",
      today: "2026-12-24",
      onClose: () => undefined,
    }),
  );
  const names = [...document.querySelectorAll(".plan-row:not(.plan-head) > span")];
  expect(names.map((item) => item.textContent)).toEqual(["Анна", t.chat.memberOff("Тимур")]);
  const groups = [...document.querySelectorAll(".plan-group > span")];
  expect(groups.map((item) => item.textContent)).toEqual([`Глазурь${t.plans.groupGone}`, "Какао"]);
});

it("site settings say that the saved price type is gone instead of showing another", async () => {
  const state = { url: "", key_set: false, price_types: [{ id: 1, name: "Оптовая" }] };
  const settings = (price_type_id: number | null) =>
    createElement(SettingsPart, {
      state: { ...state, price_type_id } as unknown as SiteState,
      onSaved: () => undefined,
    });
  const shown = () => document.querySelector("select")?.selectedOptions[0]?.textContent;
  await show(settings(9));
  expect(shown()).toBe(t.keptUnknown);
  act(() => root.render(createElement("div")));
  await show(settings(1));
  expect(shown()).toBe("Оптовая");
  expect(text()).not.toContain(t.keptUnknown);
  act(() => root.render(createElement("div")));
  await show(settings(null));
  expect(text()).not.toContain(t.keptUnknown);
});

it("a site choice never shows the first line for an empty or a removed value", async () => {
  const choice = (value: string) =>
    createElement(Choice, {
      label: "Группа",
      value,
      options: [{ value: "jam", label: "Повидло" }],
      onChange: () => undefined,
    });
  const shown = async (value: string) => {
    act(() => root.render(createElement("div")));
    await show(choice(value));
    return document.querySelector("select")?.selectedOptions[0]?.textContent;
  };
  expect(await shown("")).toBe(t.notChosen);
  expect(await shown("gone")).toBe(t.keptUnknown);
  expect(await shown("jam")).toBe("Повидло");
  expect(document.querySelectorAll("option").length).toBe(1);
});

it("a closed deal without an owner says so instead of an empty heading", async () => {
  const deal = { id: 5, client: "Проба", client_id: 3, funnel: "new_client", stage: "new", result: "lost", owner: "", owner_id: null, facts: {}, tasks: [], events: [], next_stages: [], needs_terms: "", closed_chat: null, missing: [] }; // prettier-ignore
  reads["/api/v1/deals/5"] = deal;
  reads["/api/v1/deals/meta"] = { funnels: [], system_funnels: [], facts: [], reasons: [], sources: [], people: [] }; // prettier-ignore
  const { default: DealWindow } = await import("./sections/DealWindow");
  const me = { id: 1, menu: [], actions: [] } as unknown as Me;
  await show(createElement(DealWindow, { me, dealId: 5, onClose: () => undefined }));
  const part = [...document.querySelectorAll(".card-part")].find(
    (item) => item.querySelector("h3")?.textContent === t.deals.owner,
  );
  expect(part?.querySelector("p")?.textContent).toBe(t.deals.noOwner);
});

it("an owner who cannot read the chat is named in the deal, to the head and to himself", async () => {
  const deal = { id: 5, client: "Проба", client_id: 3, funnel: "new_client", stage: "new", result: "open", owner: "Алия", owner_id: 1, facts: {}, tasks: [], events: [], next_stages: [], needs_terms: "", missing: [] }; // prettier-ignore
  reads["/api/v1/deals/meta"] = { funnels: [], system_funnels: [], facts: [], reasons: [], sources: [], people: [] }; // prettier-ignore
  const { default: DealWindow } = await import("./sections/DealWindow");
  const line = async (actions: string[], closed: string | null) => {
    act(() => root.render(createElement("div")));
    reads["/api/v1/deals/5"] = { ...deal, closed_chat: closed };
    const me = { id: 1, menu: [], actions } as unknown as Me;
    await show(createElement(DealWindow, { me, dealId: 5, onClose: () => undefined }));
    return document.querySelector(".alert-line")?.textContent?.trim();
  };
  expect(await line(["deals.all"], "Офис")).toBe(t.deals.closedChat("Алия", "Офис"));
  expect(await line([], "")).toBe(t.deals.closedChatMine);
  expect(await line(["deals.all"], null)).toBeUndefined();
});
