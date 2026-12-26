// Круг 119 (T62): план месяца — что РОП и директор видят рядом с целью и когда план меняется.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Me } from "./api";
import { detailLabel, detailRows, detailText } from "./audit";
import { forgetPlace } from "./place";
import { approvedLines, goalFacts, goalOf, planStatus } from "./plan";
import { t } from "./strings";
import type { PlanLine, PlanView } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const p = t.plans;
const TODAY = "2026-12-24";
const clean = (value: string) => value.replaceAll(/[\u00a0\u202f]/g, " ");
const line = (owner_id: number | null, group: string, metric: string, target: string) =>
  ({ owner_id, group, metric, target }) as PlanLine;
const goals = [
  line(4, "", "shipped_sum", "5000000.00"),
  line(4, "", "new_clients", "3.00"),
  line(7, "", "shipped_sum", "3000000.00"),
  line(null, "Глазурь", "shipped_sum", "900.00"),
];
const row = (owner_id: number | null, group: string, shipped_sum: string, new_clients = 0) => ({
  ...{ owner_id, group, shipped_sum, new_clients },
});
const last = {
  month: "2026-11-01",
  rows: [row(4, "", "4200000.50", 2), row(9, "", "100.00", 1), row(null, "Глазурь", "700.00")],
};
const view = (more: Partial<PlanView> = {}): PlanView => ({
  ...{ month: "2026-12-01", status: "approved", lines: goals, before: [], groups: ["Глазурь"] },
  people: [
    { id: 4, name: "Дана" },
    { id: 7, name: "Тимур" },
  ],
  ...{ updated_by: "Пётр", updated_at: "2026-12-01T05:00:00Z", approved_by: "Анна" },
  ...{ approved_at: "2026-12-02T05:00:00Z", can_edit: true, can_approve: false },
  ...{ approved_lines: null, last },
  ...more,
});
const facts = (
  plan: PlanView,
  typed: PlanLine[],
  owner: number | null,
  group = "",
  day = TODAY,
) => {
  const { last, was } = goalFacts(plan, day, typed, owner, group);
  return clean([last, was].filter(Boolean).join(" · "));
};

describe("строка под целью", () => {
  it("итог прошлого месяца: свой у человека, группы и всех вместе", () => {
    expect(facts(view(), goals, 4)).toBe("Ноябрь: 4 200 000,50 ₸, новых клиентов: 2");
    expect(facts(view(), goals, 7)).toBe("Ноябрь: отгрузок нет");
    expect(facts(view(), goals, null, "Глазурь")).toBe("Ноябрь: 700 ₸");
    expect(facts(view(), goals, null)).toBe("Ноябрь: 4 200 100,50 ₸, новых клиентов: 3");
  });

  it("идущий месяц — «по сегодня», не начавшийся — без строки", () => {
    expect(facts(view(), goals, null, "Глазурь", "2026-11-01")).toBe("Ноябрь по сегодня: 700 ₸");
    expect(facts(view(), goals, 4, "", "2026-10-31")).toBe("");
    expect(facts(view({ last: undefined }), goals, 4)).toBe("");
  });

  it("цель изменили: рядом стоит утверждённая", () => {
    const less = [line(4, "", "shipped_sum", "4000000"), ...goals.slice(1)];
    const was = "Утверждено: 5 000 000 ₸, новых клиентов: 3";
    expect(facts(view(), less, 4)).toContain(` · ${was}`);
    expect(facts(view(), less, 7)).not.toContain("Утверждено");
    // Правка уже записана и ждёт директора: сравнивают с утверждёнными целями, а не с записью.
    const edit = view({ status: "approval", lines: less, approved_lines: goals });
    expect(facts(edit, less, 4)).toContain(was);
    // Утверждена была только цель по новым клиентам.
    const few = view({ lines: [goals[1]] });
    expect(facts(few, [], 4)).toContain("Утверждено: 0 ₸, новых клиентов: 3");
    // Меняются только новые клиенты, только группа, цели раньше не было.
    expect(facts(view(), [goals[0], ...goals.slice(2)], 4)).toContain(was);
    expect(facts(view(), goals.slice(0, 3), null, "Глазурь")).toBe(
      "Ноябрь: 700 ₸ · Утверждено: 900 ₸",
    );
    const added = [...goals, line(7, "", "new_clients", "1")];
    expect(facts(view({ lines: goals.slice(0, 2) }), added, 7)).toContain("Утверждено: цели нет");
  });

  it("плана ещё никто не утверждал — сравнивать не с чем", () => {
    const draft = view({ status: "approval" });
    expect(approvedLines(draft)).toBeNull();
    expect(facts(draft, [], 4)).toBe("Ноябрь: 4 200 000,50 ₸, новых клиентов: 2");
    expect(planStatus(draft)).toBe(t.reports.planStatus.approval);
    expect(planStatus(view({ status: "approval", approved_lines: goals }))).toBe(
      t.reports.planStatus.changed,
    );
  });
});

describe("окно и отчёт", () => {
  let root: Root;
  let answers: Record<string, unknown>;
  let sent: [string, { lines?: PlanLine[] }][];
  const page = () => clean(document.body.textContent ?? "");
  const wait = (ms = 0) => act(async () => new Promise((done) => setTimeout(done, ms)));
  const button = (name: string) =>
    [...document.querySelectorAll("button")].find((item) => item.textContent!.trim() === name);
  const press = async (name: string) => {
    expect(button(name)).toBeTruthy();
    await act(async () => button(name)!.click());
    await wait(10);
  };
  const type = async (label: string, value: string) => {
    const input = [...document.querySelectorAll("input")].find(
      (item) => clean(item.getAttribute("aria-label")!) === clean(label),
    )!;
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, value);
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    return input;
  };
  const open = async (plan: PlanView) => {
    answers["GET /plans/2026-12-01"] = plan;
    const { default: PlanWindow } = await import("./sections/PlanWindow");
    const props = { month: "2026-12-01", today: TODAY, onClose: vi.fn() };
    await act(async () => root.render(createElement(PlanWindow, props)));
    await wait(10);
  };

  beforeEach(() => {
    [answers, sent] = [{}, []];
    forgetPlace();
    Element.prototype.scrollIntoView = () => undefined;
    HTMLDialogElement.prototype.showModal = function () {
      this.open = true;
    };
    HTMLDialogElement.prototype.close = function () {
      this.open = false;
      this.dispatchEvent(new Event("close"));
    };
    vi.stubGlobal("matchMedia", (media: string) => ({
      ...{ matches: false, media, addEventListener: () => undefined },
      removeEventListener: () => undefined,
    }));
    vi.stubGlobal("fetch", async (path: string, options?: RequestInit) => {
      const [url] = path.replace("/api/v1", "").split("?");
      const method = options?.method ?? "GET";
      if (method === "POST") sent.push([url, JSON.parse((options!.body as string) || "{}")]);
      return new Response(JSON.stringify(answers[`${method} ${url}`] ?? {}), {
        headers: { "content-type": "application/json" },
      });
    });
    root = createRoot(document.body.appendChild(document.createElement("div")));
  });
  afterEach(async () => {
    await act(async () => root.unmount());
    document.body.innerHTML = "";
    vi.unstubAllGlobals();
  });

  it("«Сохранить план» без правок план не трогает", async () => {
    await open(view());
    await press(p.save);
    expect(sent).toEqual([]);
    expect(page()).toContain(p.same);
    // Правка уходит на сервер, и окно говорит, что будет дальше.
    await type(`${p.newClients}: Дана`, "4");
    answers["POST /plans/2026-12-01"] = view({ status: "approval", approved_lines: goals });
    await press(p.save);
    expect(sent).toHaveLength(1);
    expect(page()).toContain(p.saved);
    expect(page()).not.toContain(p.same);
    expect(page()).toContain(clean(p.status(t.reports.planStatus.changed)));
    expect(page()).toContain(clean(p.changedHint));
  });

  it("вернул утверждённые цели или убрал все — окно говорит, чем кончилось", async () => {
    const less = goals.slice(1);
    await open(view({ status: "approval", lines: less, approved_lines: goals }));
    await type(`${p.sum}: Дана`, "5000000");
    answers["POST /plans/2026-12-01"] = view();
    await press(p.save);
    expect(page()).toContain(clean(p.restored));
    expect(page()).not.toContain(clean(p.changedHint));
    await act(async () => root.unmount());
    root = createRoot(document.body.appendChild(document.createElement("div")));
    await open(view({ status: "approval", lines: [goals[0]] }));
    await type(`${p.sum}: Дана`, "");
    answers["POST /plans/2026-12-01"] = view({ status: "none", lines: [], updated_at: null });
    await press(p.save);
    expect(sent.at(-1)![1].lines).toEqual([]);
    expect(page()).toContain(p.removed);
  });

  it("пустой план уходит на проверку сервера, а не «не изменился»", async () => {
    const empty = view({ status: "none", lines: [], updated_at: null, approved_by: "" });
    await open(empty);
    answers["POST /plans/2026-12-01"] = empty;
    await press(p.save);
    expect(sent).toHaveLength(1);
    expect(page()).not.toContain(p.same);
  });

  it("владелец утверждает сразу: возвращённый план второй раз не утверждают", async () => {
    const rights = { can_edit: true, can_approve: true };
    const less = goals.slice(1);
    await open(view({ status: "approval", lines: less, approved_lines: goals, ...rights }));
    await type(`${p.sum}: Дана`, "5000000");
    answers["POST /plans/2026-12-01"] = view();
    await press(p.approve);
    expect(sent.map(([url]) => url)).toEqual(["/plans/2026-12-01"]);
    expect(page()).toContain(p.approvedDone);
    await act(async () => root.unmount());
    root = createRoot(document.body.appendChild(document.createElement("div")));
    // Правок нет — запись не нужна, нужен только шаг «Утвердить».
    sent = [];
    await open(view({ status: "approval", ...rights }));
    answers["POST /plans/2026-12-01/approve"] = view();
    await press(p.approve);
    expect(sent.map(([url]) => url)).toEqual(["/plans/2026-12-01/approve"]);
    await act(async () => root.unmount());
    root = createRoot(document.body.appendChild(document.createElement("div")));
    // Стёр все цели и нажал «Утвердить»: утверждать нечего, план убирается.
    sent = [];
    await open(view({ status: "approval", lines: [goals[0]], ...rights }));
    await type(`${p.sum}: Дана`, "");
    answers["POST /plans/2026-12-01"] = view({ status: "none", lines: [], updated_at: null });
    await press(p.approve);
    expect(sent.map(([url]) => url)).toEqual(["/plans/2026-12-01"]);
    expect(page()).toContain(p.removed);
  });

  it("директор видит группу, цель которой убрали", async () => {
    const edit = { status: "approval", lines: goals.slice(0, 3), approved_lines: goals };
    await open(view({ ...edit, can_edit: false, can_approve: true }));
    const dana = document.querySelector(".plan-row:not(.plan-head)")!;
    expect(clean(dana.textContent!)).toBe("ДанаНоябрь: 4 200 000,50 ₸, новых клиентов: 2");
    const group = document.querySelector(".plan-group")!;
    expect(clean(group.textContent!)).toBe("ГлазурьУтверждено: 900 ₸Ноябрь: 700 ₸");
    expect(group.querySelector("input")!.value).toBe("");
    // Сумма людей не менялась, и у итога прежней цели нет.
    expect(clean(document.querySelector(".plan-total")!.textContent!)).toBe(
      "Всего: 8 000 000 ₸, новых клиентов: 3Ноябрь: 4 200 100,50 ₸, новых клиентов: 3",
    );
  });

  it("отчёт говорит, по каким целям считает; менеджер видит, утверждён ли план", async () => {
    const { default: Reports } = await import("./sections/Reports");
    const tile = (key: string, value: unknown, kind = "plan") => ({ key, kind, value });
    const usual = (status: string) => [
      tile("plan_status", status),
      tile("plan_sum", "5000000.00", "money"),
    ];
    const show = async (panel: string, status: string, tiles = usual(status)) => {
      answers["GET /reports/setup"] = {
        ...{ panels: [panel], export: false, today: TODAY, docs_panels: [], undated_panels: [] },
      };
      answers[`GET /reports/${panel}`] = {
        ...{ panel, start: "2026-12-01", end: TODAY, bars: [], tables: [] },
        tiles,
      };
      const me = { id: 4, menu: ["reports"], actions: [], role: "manager" } as unknown as Me;
      await act(async () => root.render(createElement(Reports, { me, key: `${panel}${status}` })));
      await wait(20);
    };
    await show("plan", "changed");
    expect(page()).toContain(clean(p.changedHint));
    expect(page()).toContain(t.reports.planStatus.changed);
    await show("plan", "approval");
    expect(page()).not.toContain(clean(p.changedHint));
    await show("mine", "approval");
    const month = () => clean(document.querySelector(".report-part")!.textContent!);
    expect(month()).toContain(t.reports.planStatus.approval);
    // Цель только по новым клиентам: плитки месяца стоят вместе, «плана нет» не стоит.
    const tiles = [tile("plan_status", "approved"), tile("plan_sum", null, "money")];
    const count = [tile("plan_new", "3.00", "count"), tile("new_clients", 1, "count")];
    await show("mine", "few", [...tiles, ...count]);
    expect(month()).toContain(clean(t.reportMetrics.plan_new));
    expect(month()).toContain(clean(t.reportMetrics.new_clients));
    expect(page()).not.toContain(clean(t.reports.mineNone.plan_sum));
    await show("mine", "none", [tiles[1]]);
    expect(page()).toContain(clean(t.reports.mineNone.plan_sum));
  });

  it("журнал: была сумма раньше новой, обе — деньгами", () => {
    const data = { month: "2026-12-01", total: "400.00", total_was: "1000.00" };
    const rows = detailRows(data).map(([key, item]) =>
      clean(`${detailLabel(key, item)} ${detailText("plans.saved", key, item)}`),
    );
    expect(rows).toEqual(["Была сумма 1 000 ₸", "Месяц декабрь 2026 г.", "Сумма 400 ₸"]);
  });
});

// Дроби складывались двоичными: 0,7 + 0,1 = 0,7999…, и сумма плана теряла тиын (T62, круг 131).
it("сумма целей и отгрузок нескольких людей сходится до тиына", () => {
  const cents = [line(4, "", "shipped_sum", "0.70"), line(7, "", "shipped_sum", "0.10")];
  expect(goalOf(cents, null).sum).toBe(0.8);
  const rows = [row(4, "", "0.70"), row(7, "", "0.10")];
  const shown = goalFacts(view({ last: { month: "2026-11-01", rows } }), TODAY, goals, null, "");
  expect(clean(shown.last)).toContain("0,80 ₸");
});
