// Круг 77 (T62): чьи клиенты в списке, план на следующий месяц, итог первого касания, файл Excel.
import { act, createElement } from "react";
import type { ReactNode } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Me } from "./api";
import { setAsker } from "./ask";
import { planMonth, planView } from "./dayViews";
import { OpenDialog, OpenSection, StartView, ViewsSlot } from "./nav";
import type { SectionViews } from "./nav";
import { forgetPlace } from "./place";
import { planMonths } from "./reports";
import { t } from "./strings";
import type { Client, PlanView, Prospect, RoleDay } from "./types";
import { dropUndo, readUndo } from "./undo";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root;
let reads: Record<string, unknown>;
let gets: [string, URLSearchParams][];
let sent: [string, Record<string, unknown>][];
let slow: number;
let pickView: (key: string) => void;

const clean = (value: string) => value.replaceAll(/[\u00a0\u202f]/g, " ");
const page = () => clean(document.body.textContent ?? "");
const wait = (ms = 0) => act(async () => new Promise((done) => setTimeout(done, ms)));
const buttons = (name: string) =>
  [...document.querySelectorAll("button")].filter(
    (item) => clean(item.textContent!.trim()) === clean(name),
  );
const press = async (item: HTMLElement | null | undefined) => {
  expect(item).toBeTruthy();
  await act(async () => item!.click());
  await wait(5);
};
const select = (label: string) =>
  document.querySelector<HTMLSelectElement>(`select[aria-label="${label}"]`);
const choose = async (item: HTMLSelectElement, value: string) => {
  await act(async () => {
    item.value = value;
    item.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await wait(20);
};
const show = async (screen: ReactNode, view = "") => {
  const slot = (views: SectionViews | null) => {
    if (views) pickView = views.pick;
  };
  const inside = createElement(StartView, { value: view }, screen);
  await act(async () => root.render(createElement(ViewsSlot, { value: slot }, inside)));
  await wait(20);
};
// Экран открыли заново: отбор при этом помнит place.ts.
const again = async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  root = createRoot(document.body.appendChild(document.createElement("div")));
};
const words = (item: Element | null) =>
  [...(item?.querySelectorAll("option") ?? [])].map((option) => clean(option.textContent!));

beforeEach(() => {
  [reads, gets, sent, slow] = [{}, [], [], 0];
  forgetPlace();
  dropUndo();
  Element.prototype.scrollIntoView = () => undefined;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
    this.dispatchEvent(new Event("close"));
  };
  vi.stubGlobal("matchMedia", (query: string) => ({
    ...{ matches: false, media: query },
    ...{ addEventListener: () => undefined, removeEventListener: () => undefined },
  }));
  vi.stubGlobal("fetch", async (path: string, options?: RequestInit) => {
    const [url, query] = path.replace("/api/v1", "").split("?");
    if (options?.method === "POST")
      sent.push([url, JSON.parse(typeof options.body === "string" ? options.body : "{}")]);
    else {
      gets.push([url, new URLSearchParams(query)]);
      if (slow) await new Promise((done) => setTimeout(done, slow));
    }
    return new Response(JSON.stringify(reads[url] ?? {}), {
      headers: { "content-type": "application/json" },
    });
  });
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
  setAsker(null);
});

describe("чьи клиенты в списке", () => {
  const client = (more: Partial<Client> = {}) => ({
    ...{ id: 1, name: "Кафе", city: "", bin: "", status: "", activity: "", contact_person: "" },
    ...{ last_contact_on: null, manager_name: "", owner_name: "", contacts: [], lead: false },
    ...more,
  });
  const open = async (actions: string[], view = "clients", items = [client()]) => {
    const { default: Clients } = await import("./sections/Clients");
    reads["/clients"] = {
      ...{ total: items.length, cities: [], items },
      managers: [
        { id: 4, name: "Дана Ким" },
        { id: 7, name: "Тимур Ли" },
      ],
    };
    const me = { id: 4, menu: ["clients"], actions } as unknown as Me;
    await show(createElement(Clients, { me }), view);
  };
  const manager = () => select(t.clients.columns.manager);
  const asked = () =>
    gets
      .filter(([url]) => url === "/clients")
      .at(-1)![1]
      .get("owner");

  it("РОП выбирает продавца или клиентов без менеджера", async () => {
    await open(["deals.work", "deals.all"]);
    expect(words(manager())).toEqual(["Все менеджеры", "Дана Ким", "Тимур Ли", "Без менеджера"]);
    expect(asked()).toBeFalsy();
    await choose(manager()!, "7");
    expect(asked()).toBe("7");
    await choose(manager()!, "none");
    expect(asked()).toBe("none");
  });

  it("менеджер выбирает только своих и чужих имён не видит", async () => {
    await open(["deals.work"]);
    expect(words(manager())).toEqual(["Все менеджеры", "Только мои"]);
    await choose(manager()!, "4");
    expect(asked()).toBe("4");
  });

  it("пусто из-за отбора — «не найдено», а не «клиентов нет»", async () => {
    await open(["deals.work", "deals.all"], "clients", []);
    expect(page()).toContain(clean(t.clients.empty));
    await choose(manager()!, "none");
    expect(page()).toContain(clean(t.clients.nothingFound));
    expect(page()).not.toContain(clean(t.clients.empty));
  });

  it("«Под риском» у менеджера и так его: выбора нет, запрос без отбора", async () => {
    for (const actions of [["deals.work"], ["deals.work", "deals.all"]]) {
      const all = actions.length > 1;
      await open(actions);
      await choose(manager()!, all ? "7" : "4");
      await act(async () => pickView("risk"));
      await wait(20);
      expect(gets.at(-1)![1].get("kind")).toBe("risk");
      expect(manager() !== null).toBe(all);
      expect(asked() || "").toBe(all ? "7" : "");
      await again();
    }
  });

  it("роль без сделок выбора не видит", async () => {
    await open([]);
    expect(manager()).toBeNull();
  });

  it("карточку зовут именем контакта — имя стоит 1 раз", async () => {
    await open([], "clients", [client({ name: "Асель", contact_person: "Асель" })]);
    expect(document.querySelector(".cell-name small")!.textContent).toBe("");
    await again();
    await open([], "leads", [client({ name: "Кафе", contact_person: "Асель" })]);
    expect(document.querySelector(".cell-name small")!.textContent).toBe("Асель");
  });
});

describe("загрузка клиентов из Excel", () => {
  const data = (more: object = {}) => ({
    ...{ id: 5, file_name: "a.xlsx", status: "preview", sheets: [{ name: "Алматы" }] },
    ...{ options: {}, fields: ["name"], columns: [], mapping: { name: 0 } },
    stats: {
      ...{ rows: 3, new: 1, merge_existing: 2, merge_file: 0, skip: 0, phones: 3 },
      problems: { unknown_manager: 1, bad_date: 1 },
    },
    rows: [
      {
        ...{ position: 0, sheet: "Алматы", number: 2, action: "new", matched_by: "" },
        problems: ["unknown_manager", "bad_date"],
        parsed: { name: "Кафе", city: "", contact: "", manager: "Асхат", phones: [] },
      },
      {
        ...{ position: 1, sheet: "Алматы", number: 3, action: "merge_existing", problems: [] },
        matched_by: "phone",
        parsed: { name: "Пекарня", city: "", contact: "", manager: "", phones: [] },
      },
    ],
    ...more,
  });
  const closed = vi.fn();
  const check = async (canCompare: boolean, result: object) => {
    const { default: ImportWizard } = await import("./sections/ImportWizard");
    closed.mockClear();
    reads["/clients/imports"] = data();
    reads["/clients/imports/5/mapping"] = data();
    reads["/clients/imports/5/commit"] = data({
      status: "committed",
      stats: {
        ...data().stats,
        result: { created: 1, updated: 2, unchanged: 0, skipped: 0, ...result },
      },
    });
    await show(createElement(ImportWizard, { canCompare, onClose: closed }));
    const file = document.querySelector<HTMLInputElement>('input[type="file"]')!;
    Object.defineProperty(file, "files", { value: [new File(["x"], "a.xlsx")] });
    await act(async () => file.dispatchEvent(new Event("change", { bubbles: true })));
    await wait(5);
    await press(buttons(t.imports.check)[0]);
  };

  it("до загрузки видно менеджера и что с ним и с датой не так", async () => {
    await check(true, {});
    expect(page()).toContain("менеджер Асхат");
    expect(page()).toContain(clean(t.importProblems.unknown_manager));
    expect(page()).toContain(clean(t.importProblems.bad_date));
    // Чем строка совпала с клиентом, сказано у неё, а у нового клиента — нет (T62, круг 84).
    const marks = [...document.querySelectorAll(".preview .marks")].map((row) => row.textContent);
    expect(marks[0]).not.toContain("Совпал");
    expect(marks[1]).toContain(t.importMatches.phone);
    // 1 новый и 2, которых файл дополнит: кнопка говорит о 3.
    await press(buttons(t.imports.commit(3))[0]);
    expect(sent.at(-1)![0]).toBe("/clients/imports/5/commit");
  });

  it("после загрузки — слитые и похожие, к вопросам ведёт кнопка", async () => {
    await check(true, { merged: 2, pairs: 4 });
    await press(buttons(t.imports.commit(3))[0]);
    expect(page()).toContain(clean(t.imports.merged(2)));
    expect(page()).toContain(clean(t.imports.pairs(4)));
    await press(buttons(t.imports.comparePairs)[0]);
    expect(closed).toHaveBeenCalledWith(true, true);
  });

  it("похожих нет или отвечать не поручено — лишних строк нет", async () => {
    await check(true, { merged: 0, pairs: 0 });
    await press(buttons(t.imports.commit(3))[0]);
    expect(page()).not.toContain("CRM слила");
    expect(buttons(t.imports.comparePairs)).toHaveLength(0);
    await press(buttons(t.imports.finish)[0]);
    expect(closed).toHaveBeenCalledWith(true);
  });

  it("отвечать о похожих человеку не поручено", async () => {
    await check(false, { merged: 0, pairs: 4 });
    await press(buttons(t.imports.commit(3))[0]);
    expect(page()).not.toContain("Похожих клиентов");
    expect(buttons(t.imports.comparePairs)).toHaveLength(0);
  });
});

describe("поиск компаний", () => {
  const p = t.prospects;
  const row = (id: number, more: Partial<Prospect> = {}) => ({
    ...{ id, name: `Кафе ${id}`, city: "", rubric: "", phone: "", whatsapp: "", instagram: "" },
    ...{ rating: null, reviews: null, followers: null, branches: null, score: 50, fit: true },
    ...{ reasons: [], state: "new", client_id: null, client: "", dialog_id: null },
    ...{ touched_by: "", touched_at: null, outcome: "", ...more },
  });
  const open = async (items: object[], can_touch = true) => {
    const { default: Prospects } = await import("./sections/Prospects");
    reads["/prospects/setup"] = {
      criteria: [{ id: 1, name: "К", version: 1, rules: null, count: 3 }],
      channels: [{ id: 9, title: "Номер", limit: 20, used: 0 }],
      ...{ can_manage: true, can_touch, reasons: [], name_mark: "{название}" },
    };
    reads["/prospects/criteria/1/items"] = { items, total: items.length };
    await show(createElement(Prospects));
    await wait(20);
  };
  const bar = () => document.querySelector(".pick-bar");
  const box = (index: number) =>
    document.querySelectorAll<HTMLInputElement>(".prospect-pick input")[index];

  it("серой кнопки нет: подсказка, а после выбора — полоса с числом", async () => {
    await open([row(1), row(2), row(3)]);
    expect(bar()).toBeNull();
    expect(page()).not.toContain("Написать первым");
    expect(page()).toContain(p.pickHint);
    await press(box(0));
    await press(box(1));
    expect(page()).not.toContain(p.pickHint);
    expect(clean(bar()!.textContent!)).toContain("Написать первым: 2");
    // Другую компанию убрали — выбор цел; убрали выбранную — её в выборе нет.
    await press(buttons(p.reject)[2]);
    expect(clean(bar()!.textContent!)).toContain("Написать первым: 2");
    await press(buttons(p.reject)[0]);
    expect(clean(bar()!.textContent!)).toContain("Написать первым: 1");
    await press(buttons(p.unpick)[0]);
    expect(bar()).toBeNull();
  });

  it("выбирать некого или нельзя — подсказки нет", async () => {
    await open([row(1, { fit: false }), row(2, { state: "sent" })]);
    expect(page()).not.toContain(p.pickHint);
    await again();
    await open([row(1)], false);
    expect(page()).not.toContain(p.pickHint);
  });

  it("окно говорит, скольким уйдёт сообщение, и закрывается той же кнопкой", async () => {
    await open([row(1), row(2)]);
    await press(box(0));
    await press(box(1));
    await press(buttons(p.touch(2))[0]);
    reads["/prospects/touch"] = { sent: 1, skipped: { new_limit: 1 } };
    await press(buttons(p.send(2))[0]);
    expect(sent.at(-1)![1]).toMatchObject({ ids: [1, 2], channel_id: 9 });
    expect(page()).toContain(clean(p.sent(1)));
    await press(buttons(t.close).at(-1));
    expect(document.querySelector("dialog")).toBeNull();
    expect(bar()).toBeNull();
  });

  it("«Не подходит» — 1 нажатие с путём назад", async () => {
    await open([row(1), row(2, { state: "rejected" })]);
    await press(buttons(p.reject)[0]);
    expect(sent.at(-1)![0]).toBe("/prospects/1/reject");
    expect(readUndo()!.text).toBe(t.undo.prospect("Кафе 1"));
    await act(async () => void (await readUndo()!.back()));
    expect(sent.at(-1)![0]).toBe("/prospects/1/restore");
    dropUndo();
    await press(buttons(p.restore)[0]);
    expect(sent.at(-1)![0]).toBe("/prospects/2/restore");
    expect(readUndo()).toBeNull();
  });

  it("пока список перечитывается после шага, карточки стоят на месте", async () => {
    await open([row(1), row(2)]);
    const before = gets.length;
    slow = 60;
    await press(buttons(p.reject)[1]);
    expect(gets.length).toBeGreaterThan(before);
    expect(document.querySelectorAll(".prospect-card")).toHaveLength(2);
    await wait(80);
    expect(document.querySelectorAll(".prospect-card")).toHaveLength(2);
  });

  it("карточка говорит, чем кончилось первое касание", async () => {
    const touched = { state: "sent", touched_by: "Дана", touched_at: "2026-12-20T05:00:00Z" };
    await open([
      row(1, { ...touched, outcome: "silent" } as Partial<Prospect>),
      row(2, {
        ...touched,
        outcome: "answered",
        client_id: 5,
        client: "Кафе 2",
      } as Partial<Prospect>),
      row(3, { ...touched, outcome: "ordered" } as Partial<Prospect>),
      row(4),
    ]);
    const badges = [...document.querySelectorAll(".prospect-card")].map((card) =>
      [...card.querySelectorAll(".badge")].slice(2).map((item) => item.textContent),
    );
    expect(badges).toEqual([["Ответа нет"], ["Ответила"], ["Заказала"], []]);
    expect(page().match(/Карточка:/g)).toHaveLength(1);
  });
});

describe("план на следующий месяц", () => {
  const p = t.plans;
  const line = (owner_id: number | null, group: string, metric: string, target: string) => ({
    ...{ owner_id, group, metric, target },
  });
  const goals = [
    line(4, "", "shipped_sum", "5000000.00"),
    line(7, "", "shipped_sum", "3000000.00"),
    line(4, "", "new_clients", "3.00"),
    line(null, "Глазурь", "shipped_sum", "900.00"),
  ];
  const plan = (month: string, more: Partial<PlanView> = {}): PlanView => ({
    ...{ month, status: "none", lines: [], before: [], groups: ["Глазурь"] },
    people: [
      { id: 4, name: "Дана" },
      { id: 7, name: "Тимур" },
    ],
    ...{ updated_by: "", updated_at: null, approved_by: "", approved_at: null },
    ...{ can_edit: true, can_approve: false, ...more },
  });
  const field = (label: string) =>
    document.querySelector<HTMLInputElement>(`input[aria-label="${clean(label)}"]`) ??
    [...document.querySelectorAll("input")].find(
      (item) => clean(item.getAttribute("aria-label") ?? "") === clean(label),
    )!;
  const month = () => document.querySelector<HTMLSelectElement>(".compact-field select")!;
  const open = async (at = "2026-12-01") => {
    const { default: PlanWindow } = await import("./sections/PlanWindow");
    await show(createElement(PlanWindow, { month: at, today: "2026-12-24", onClose: vi.fn() }));
  };

  it("месяцы: прошлый, этот, следующий и тот, что открыли", () => {
    expect(planMonths("2026-12-24", "2026-12-01")).toEqual([
      ...["2026-11-01", "2026-12-01", "2027-01-01"],
    ]);
    expect(planMonths("2026-01-31", "2025-08-01")).toEqual([
      ...["2025-08-01", "2025-12-01", "2026-01-01", "2026-02-01"],
    ]);
    expect(planMonth(planView("2027-01-01"))).toBe("2027-01-01");
    expect([planMonth("plan"), planMonth(null), planMonth("plan_27_1")]).toEqual([
      null,
      null,
      null,
    ]);
  });

  it("директор утверждает план: окно не говорит ему «можно только посмотреть»", async () => {
    const rights = { can_edit: false, can_approve: true };
    reads["/plans/2026-12-01"] = plan("2026-12-01", { lines: goals, status: "waiting", ...rights });
    await open();
    expect(buttons(p.approve)).toHaveLength(1);
    expect(page()).not.toContain(clean(p.readOnly));
    // План утверждён: решать нечего, осталось смотреть.
    reads["/plans/2027-01-01"] = plan("2027-01-01", { status: "approved", can_edit: false });
    await choose(month(), "2027-01-01");
    expect(page()).toContain(clean(p.readOnly));
  });

  it("в декабре составляют план на январь, начиная с целей декабря", async () => {
    reads["/plans/2026-12-01"] = plan("2026-12-01", { lines: goals, status: "approved" });
    reads["/plans/2027-01-01"] = plan("2027-01-01", { before: goals });
    await open();
    expect(page()).toContain("Всего: 8 000 000 ₸, новых клиентов: 3");
    expect(buttons(p.takeBefore)).toHaveLength(0);
    await choose(month(), "2027-01-01");
    expect(page()).toContain("План на январь 2027 г.");
    expect(page()).not.toContain("Всего:");
    await press(buttons(p.takeBefore)[0]);
    expect(page()).toContain("Всего: 8 000 000 ₸, новых клиентов: 3");
    expect(page()).toContain(clean(p.tookBefore));
    expect(buttons(p.takeBefore)).toHaveLength(0);
    await press(buttons(p.save)[0]);
    expect(sent.at(-1)![0]).toBe("/plans/2027-01-01");
    expect(sent.at(-1)![1].lines).toHaveLength(4);
  });

  it("набранное не пропадает молча при смене месяца", async () => {
    reads["/plans/2026-12-01"] = plan("2026-12-01", { lines: goals });
    reads["/plans/2027-01-01"] = plan("2027-01-01");
    reads["/plans/2026-11-01"] = plan("2026-11-01");
    await open();
    const input = field(`${p.newClients}: Дана`);
    await act(async () => {
      input.focus();
      input.dispatchEvent(new FocusEvent("focusin", { bubbles: true }));
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, "9");
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    const asked: string[] = [];
    let yes = false;
    setAsker(async (question) => {
      asked.push(question.title);
      return yes;
    });
    await choose(month(), "2027-01-01");
    expect(asked).toEqual([p.leaveMonth.title]);
    expect(month().value).toBe("2026-12-01");
    expect(field(`${p.newClients}: Дана`).value).toBe("9");
    yes = true;
    await choose(month(), "2027-01-01");
    expect(month().value).toBe("2027-01-01");
    // Форма нового месяца чистая: второй переход не спрашивает.
    await choose(month(), "2026-11-01");
    expect(month().value).toBe("2026-11-01");
    expect(asked).toHaveLength(2);
  });

  it("итог плана стоит у кнопок, а без кнопок — под списком", async () => {
    reads["/plans/2026-12-01"] = plan("2026-12-01", { lines: goals });
    await open();
    expect(document.querySelector(".actions > .plan-total")).not.toBeNull();
    expect(document.querySelectorAll(".plan-total")).toHaveLength(1);
    await again();
    reads["/plans/2026-12-01"] = plan("2026-12-01", { lines: goals, can_edit: false });
    await open();
    expect(document.querySelector(".actions")).toBeNull();
    expect(document.querySelectorAll(".plan-total")).toHaveLength(1);
  });

  it("прошлого плана нет — переносить нечего", async () => {
    reads["/plans/2027-01-01"] = plan("2027-01-01");
    await open("2027-01-01");
    expect(buttons(p.save)).toHaveLength(1);
    expect(buttons(p.takeBefore)).toHaveLength(0);
  });

  it("кто план только смотрит, цели не переносит", async () => {
    reads["/plans/2027-01-01"] = plan("2027-01-01", { before: goals, can_edit: false });
    await open("2027-01-01");
    expect(buttons(p.takeBefore)).toHaveLength(0);
  });

  it("экран дня: план ждёт директора, РОП видит месяц без плана", async () => {
    const { DayTiles } = await import("./sections/RoleDay");
    const r = t.roleDay;
    const went = vi.fn();
    const day = (more: object) => ({ sales: false, ...more }) as unknown as RoleDay;
    const tiles = (more: object, menu = ["reports"]) =>
      show(
        createElement(
          OpenSection,
          { value: went },
          createElement(DayTiles, { day: day(more), menu }),
        ),
      );
    await tiles({ approvals: { plan: "2027-01-01" }, plan_missing: null });
    expect(page()).toContain(`${r.plan}январь 2027 г.`);
    await press(document.querySelector("button.day-tile") as HTMLElement);
    expect(went).toHaveBeenCalledWith("reports", "plan_2027_01");
    await tiles({ plan_missing: "2099-01-01" });
    expect(page()).toContain(`${r.planMissing}январь 2099 г.${r.planSoon}`);
    expect(document.querySelector(".late")).toBeNull();
    await tiles({ plan_missing: "2026-01-01" });
    expect(document.querySelector(".late")!.textContent).toBe(r.planLate);
    // Раздел «Отчёты» закрыт: плитка есть, перехода нет.
    await tiles({ plan_missing: "2026-01-01" }, []);
    expect(document.querySelector("button.day-tile")).toBeNull();
  });

  // Круг 78: РОП сохранил черновик сетки бонусов, в работу её вводит директор.
  it("сетка бонусов ждёт ввода: плитка открывает окно сеток", async () => {
    const { DayTiles } = await import("./sections/RoleDay");
    const r = t.roleDay;
    const went = vi.fn();
    const tiles = (grids: number | null) =>
      show(
        createElement(
          OpenSection,
          { value: went },
          createElement(DayTiles, {
            ...{ day: { sales: false, approvals: { grids } } as unknown as RoleDay },
            ...{ menu: ["reports"] },
          }),
        ),
      );
    for (const nothing of [0, null]) {
      await tiles(nothing);
      expect(page()).not.toContain(r.grids);
    }
    await tiles(2);
    expect(page()).toContain(clean(`${r.grids}2${r.gridsNote}`));
    await press(document.querySelector("button.day-tile") as HTMLElement);
    expect(went).toHaveBeenCalledWith("reports", "grids");

    const { default: Reports } = await import("./sections/Reports");
    reads["/reports/setup"] = {
      ...{ today: "2026-12-24", panels: ["sales", "plan"], docs_panels: [], undated_panels: [] },
      export: false,
    };
    reads["/reports/plan"] = {
      ...{ panel: "plan", start: "2026-12-01", end: "2026-12-24", docs: "" },
      ...{ tiles: [], tables: [], bars: [] },
    };
    reads["/plans/grids"] = { grids: [], people: [], can_edit: true, can_activate: true };
    const me = { id: 4, menu: ["reports"], actions: [] } as unknown as Me;
    await show(createElement(Reports, { me }), "grids");
    await wait(20);
    expect(document.querySelector("dialog h2")!.textContent).toBe(t.bonus.title);
    expect(gets.map(([url]) => url)).toContain("/reports/plan"); // за окном — отчёт плана
    await again();
    await show(createElement(Reports, { me }), "sales");
    await wait(20);
    expect(document.querySelector("dialog")).toBeNull();
  });

  it("окно сетки: главная кнопка — шаг того, кто открыл черновик", async () => {
    const { default: BonusGrids } = await import("./sections/BonusGrids");
    const b = t.bonus;
    const grid = {
      ...{ id: 3, name: "Сетка", status: "draft", rules: [], since: null, until: null },
      ...{ updated_by: "", updated_at: "v1", activated_by: "", activated_at: null },
    };
    const open = async (can_activate: boolean, name: string, can_edit = true) => {
      await again();
      reads["/plans/grids"] = { grids: [grid], people: [], can_edit, can_activate };
      await show(createElement(BonusGrids, { today: "2026-12-24", onClose: () => undefined }));
      await press(buttons(name)[0]);
      return [...document.querySelectorAll("dialog button.primary")].map((item) =>
        clean(item.textContent!),
      );
    };
    const [save, start] = [clean(b.save), clean(b.activate)];
    expect(await open(true, b.open)).toEqual([start]);
    expect(buttons(b.save)[0].className).toContain("ghost");
    expect(await open(true, b.create)).toEqual([save]); // новую сетку сначала сохраняют
    expect(buttons(b.activate)).toHaveLength(0);
    // Право ввести без права править: кнопка всё равно на месте.
    expect(await open(true, b.open, false)).toEqual([start]);
    expect(buttons(b.save)).toHaveLength(0);
    // РОП сохраняет и узнаёт, кто сделает следующий шаг.
    expect(await open(false, b.open)).toEqual([save]);
    expect(buttons(b.activate)).toHaveLength(0);
    expect(page()).not.toContain(b.since);
    reads["/plans/grids/3"] = grid;
    await press(buttons(b.save)[0]);
    expect(page()).toContain(clean(b.savedWaits));
    await open(true, b.open);
    await press(buttons(b.save)[0]);
    expect(page()).toContain(b.saved);
    expect(page()).not.toContain(clean(b.savedWaits));
  });

  it("плитка открывает окно плана сразу на его месяце", async () => {
    const { default: Reports } = await import("./sections/Reports");
    reads["/reports/setup"] = {
      ...{ today: "2026-12-24", panels: ["sales", "plan"], docs_panels: [], undated_panels: [] },
      export: false,
    };
    reads["/reports/plan"] = {
      ...{ panel: "plan", start: "2026-12-01", end: "2026-12-24", docs: "" },
      ...{ tiles: [], tables: [], bars: [] },
    };
    reads["/plans/2027-01-01"] = plan("2027-01-01", { before: goals });
    reads["/plans/2026-12-01"] = plan("2026-12-01");
    const me = { id: 4, menu: ["reports"], actions: [] } as unknown as Me;
    await show(createElement(Reports, { me }), "plan_2027_01");
    await wait(20);
    expect(page()).toContain("План на январь 2027 г.");
    // Окно закрыли: дальше кнопка открывает месяц отчёта.
    await act(async () => document.querySelector("dialog")!.dispatchEvent(new Event("close")));
    await wait(20);
    expect(document.querySelector("dialog")).toBeNull();
    await press(buttons(t.reports.planOpen)[0]);
    expect(page()).toContain("План на декабрь 2026 г.");
  });
});

describe("агент замолчал сам", () => {
  const p = t.agentPage;
  const card = (more: object) => ({
    ...{ id: 3, name: "Проба", skill: "price", skills: [], probe: null, function: "auto" },
    ...{ circle: "all", channel_ids: [], channels: [], hours: "always", max_messages: null },
    ...{ volume: null, daily_dialogs: 30, intro: "", model: "", effort: "" },
    ...{ stop_on_complaint: true, state: "paused", reason: "complaint", created_by: "" },
    ...{ paused_at: "2026-12-24T04:20:00Z", pause_dialog_id: 99, pause_who: "Кафе «Айна»" },
    stats: {
      ...{ dialogs: 1, dialogs_today: 0, answers: 1, handoffs: 0 },
      ...{ drafts_used: 0, drafts_clean: 0 },
    },
    ...more,
  });
  const went = vi.fn();
  const open = async (more: object, can_edit = false, menu = ["agent", "chat"]) => {
    const { default: Agent } = await import("./sections/Agent");
    reads["/agent/state"] = {
      ...{ stopped: false, stopped_at: null, stopped_by: "", learn: 0, draft: 0, auto: 0 },
      ...{ paused: 1, can_stop: true, can_resume: false, can_review: true, can_edit },
    };
    reads["/agent/launches"] = {
      items: [card(more)],
      ...{ readiness: [], cross: [], channels: [], own: [], can_edit },
    };
    const value = menu.includes("chat") ? went : null;
    await show(createElement(OpenDialog, { value }, createElement(Agent)), "launches");
  };
  const note = () => clean(document.querySelector(".pause-note")!.textContent!);

  it("карточка говорит, когда, чей диалог и кто продолжает запуск", async () => {
    await open({});
    expect(note()).toContain(clean(t.agentPauses.complaint));
    expect(note()).toContain("24.12");
    expect(note()).toContain(`${p.pauseWho} Кафе «Айна».`);
    expect(note()).toContain(p.pauseOwner);
    await press(document.querySelector<HTMLElement>(".pause-note button"));
    expect(went).toHaveBeenCalledWith(99);
  });

  it("владельцу подсказка не нужна, без «Сообщений» имя — текст", async () => {
    await open({}, true, ["agent"]);
    expect(note()).not.toContain(p.pauseOwner);
    expect(note()).toContain("Кафе «Айна»");
    expect(document.querySelector(".pause-note button")).toBeNull();
    await again();
    await open({ pause_who: "+77000000099" }, true);
    expect(note()).toContain("+7 700 000 00 99");
    await again();
    await open({ reason: "volume", pause_dialog_id: null, pause_who: "" }, true);
    expect(note()).not.toContain(p.pauseWho);
  });

  it("экран дня зовёт к запуску на паузе и к урокам", async () => {
    const { DayTiles } = await import("./sections/RoleDay");
    const r = t.roleDay;
    const counts = { sent: 0, handoffs: 0, drafts: 0, paused: 1, lessons: 2 };
    const tiles = (agent: object) => {
      const day = { sales: false, plan_missing: null, agent } as unknown as RoleDay;
      const inside = createElement(DayTiles, { day, menu: ["agent"] });
      return show(createElement(OpenSection, { value: went }, inside));
    };
    await tiles(counts);
    expect(document.querySelector(".late")!.textContent).toBe(r.agentPausedNote);
    const at = (label: string) =>
      [...document.querySelectorAll<HTMLElement>("button.day-tile")].find((item) =>
        item.textContent!.includes(label),
      );
    await press(at(r.agentPaused));
    expect(went).toHaveBeenLastCalledWith("agent", "launches");
    await press(at(r.agentLessons));
    expect(went).toHaveBeenLastCalledWith("agent", "learning");
    await tiles({ ...counts, paused: 0, lessons: 0 });
    expect(at(r.agentPaused)).toBeUndefined();
    expect(at(r.agentLessons)).toBeUndefined();
    // Круг 120: запуск «работает», а клиенты без ответа. Плитка называет причину.
    expect(at(r.agentFailed)).toBeUndefined();
    const quiet = { ...counts, paused: 0, lessons: 0, failed: 3 };
    await tiles({ ...quiet, failed_reason: "agent_limit" });
    expect(at(r.agentFailed)!.textContent).toContain(`3${r.agentFailedNotes.agent_limit}`);
    await press(at(r.agentFailed));
    expect(went).toHaveBeenLastCalledWith("agent", "journal");
    for (const failed_reason of ["ai_down", undefined]) {
      await tiles({ ...quiet, failed_reason });
      expect(document.querySelector(".late")!.textContent).toBe(r.agentFailedNote);
    }
  });
});
