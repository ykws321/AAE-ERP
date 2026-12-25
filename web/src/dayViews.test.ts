import { expect, test } from "vitest";
import { dayViews, nothingToday, quietLists, tilePlace, tilesThatWait } from "./dayViews";
import { t } from "./strings";
import type { Day, RoleDay } from "./types";

const empty = { free: [], overdue: [], today: [], risk: [], due: [], leads: [], idle: [], terms: [], open: 0, later: 0 }; // prettier-ignore
// Число вида — из «totals»: строк приходит не больше 50 (T62, круг 51).
const day = (part: Record<string, unknown[]>, totals: object = {}) => {
  const lists = { ...empty, ...part };
  const { free, overdue, today, risk, due, leads, idle, terms } = lists;
  const sizes = Object.entries({ free, overdue, today, risk, due, leads, idle, terms });
  const own = Object.fromEntries(sizes.map(([name, rows]) => [name, rows.length]));
  return { ...lists, totals: { ...own, ...totals } } as unknown as Day;
};

test("дел нет или день ещё грузится: 1 представление", () => {
  expect(dayViews(null, 0).map((item) => item.key)).toEqual(["all"]);
  expect(dayViews(day({}), 0).map((item) => item.key)).toEqual(["all"]);
});

test("число складывает оба блока вида, пустой вид не стоит", () => {
  const views = dayViews(day({ overdue: [1], today: [2, 3], due: [4], idle: [5, 6] }), 7);
  expect(views.map((item) => [item.key, item.count])).toEqual([
    ["all", undefined],
    ["orders", 7],
    ["tasks", 3],
    ["clients", 1],
    ["deals", 2],
  ]);
});

test("список урезан — число вида полное", () => {
  const views = dayViews(day({ overdue: [1], leads: [2] }, { overdue: 70, leads: 86 }), 0);
  expect(views.map((item) => item.count)).toEqual([undefined, 70, 86]);
});

test("задачи тревожны, когда есть просрочка", () => {
  expect(dayViews(day({ today: [1] }), 0)[1].alarm).toBe(false);
  expect(dayViews(day({ overdue: [1] }), 0)[1].alarm).toBe(true);
  // Сделка ждёт условий от РОП: это дело, а новый лид — нет.
  expect(dayViews(day({ idle: [1] }), 0)[1].alarm).toBe(false);
  const terms = dayViews(day({ terms: [1], leads: [2] }), 0)[1];
  expect([terms.key, terms.count, terms.alarm]).toEqual(["deals", 2, true]);
  // Клиент без менеджера ждёт решения РОП так же.
  const free = dayViews(day({ free: [1, 3], leads: [2] }), 0)[1];
  expect([free.key, free.count, free.alarm]).toEqual(["deals", 3, true]);
});

test("пустые списки дня названы 1 строкой, список с делами в неё не входит", () => {
  expect(quietLists(day({ today: [1], idle: [2] }))).toEqual(["Просрочено", "Новые лиды"]);
  expect(t.day.quiet(quietLists(day({ today: [1], idle: [2] })))).toBe(
    "Пусто: просрочено, новые лиды.",
  );
});

test("плитка дня ведёт в представление, где лежит её число", () => {
  const names: Record<string, Record<string, string>> = {
    reports: t.reportPanels,
    campaigns: t.campaigns.views,
    claims: t.claims.views,
    clients: t.clients.views,
    agent: t.agentPage.tabs,
  };
  const menu = Object.keys(names);
  const name = (key: string) => {
    const place = tilePlace(key, menu);
    return place && names[place[0]][place[1]];
  };
  expect(name("claims")).toBe("Ждёт решения");
  expect(name("campaigns")).toBe("Ждут РОП");
  expect(name("risk")).toBe("Под риском");
  // Плитка «Прогноза компании» в «Отчётах» ведёт туда же.
  expect(name("risk_clients")).toBe("Под риском");
  expect(name("overdue")).toBe("Долги");
  expect(name("shipped_sum")).toBe("Отдел продаж");
  expect(name("exchange")).toBe("Сверка с\u00a01С");
  expect(name("drafts")).toBe("Журнал");
});

test("«Качество данных»: число проблем ведёт к самим записям", () => {
  const menu = ["clients", "catalog_queue", "products"];
  expect(tilePlace("pairs_open", menu)).toEqual(["clients", "pairs"]);
  expect(tilePlace("buyers_loose", menu)).toEqual(["clients", "buyers"]);
  const [section, view] = tilePlace("extra_codes", menu) ?? [];
  expect(section).toBe("catalog_queue");
  expect(t.queue.views[view ?? ""]).toBe("Лишние коды");
  for (const lack of Object.keys(t.products.lacks))
    expect(tilePlace(lack, menu)).toEqual(["products", lack]);
});

test("раздела нет в меню — плитка никуда не ведёт", () => {
  expect(tilePlace("exchange", ["my_day", "orders"])).toBeNull();
  expect(tilePlace("неизвестная", ["reports"])).toBeNull();
});

const role = (part: object) => ({ sales: false, load: null, ...part }) as unknown as RoleDay;

test("день без дел: у роли нет ни блоков, ни заказов", () => {
  expect(nothingToday(role({ payments: 0, approvals: { campaigns: 0 } }), 0)).toBe(true);
  expect(nothingToday(role({}), 1)).toBe(false);
  expect(nothingToday(role({ payments: 2 }), 0)).toBe(false);
  // Эти блоки стоят и пустыми: о пустоте они говорят сами.
  for (const block of [
    { sales: true },
    { load: [] },
    { funnel: { stages: [] } },
    { missing: [] },
    { purchases: 0 },
  ])
    expect(nothingToday(role(block), 0)).toBe(false);
});

test("ждут решения только плитки, где есть что решать", () => {
  const none = { campaigns: 0, claims: { count: 0, late: 0 }, site: 0, plan: null, grids: 0 };
  const quiet = { sent: 5, handoffs: 2, drafts: 3, paused: 0, lessons: 0 };
  expect(tilesThatWait(role({ approvals: none, agent: quiet, plan_missing: null }))).toEqual([]);
  expect(tilesThatWait(role({ approvals: null, agent: null }))).toEqual([]);
  const asked = { campaigns: 1, claims: { count: 2, late: 0 }, site: 1, plan: "2027-01", grids: 1 };
  const all = role({
    ...{ approvals: asked, plan_missing: "2027-01-01" },
    agent: { ...quiet, failed: 2, failed_reason: "agent_limit", paused: 1, lessons: 4 },
  });
  expect(tilesThatWait(all)).toEqual([
    ...["campaigns", "claims", "site", "plan", "grids", "plan_missing"],
    ...["agent_failed", "agent_paused", "agent_lessons"],
  ]);
});

test("нажимаемая плитка отличается от простого числа и в «Моём дне», и в «Отчётах»", () => {
  const read = import.meta.glob<string>(["./sections.css", "./sections/*.tsx"], {
    query: "?raw",
    import: "default",
    eager: true,
  });
  expect(read["./sections.css"]).toMatch(
    /button\.stat-tile > span:first-child::after \{\s+content:/,
  );
  // Подпись — первый элемент плитки-кнопки: знак стоит после неё.
  for (const file of ["./sections/RoleDay.tsx", "./sections/Reports.tsx"])
    expect(read[file]).toMatch(/<button\s+className="stat-tile/);
});
