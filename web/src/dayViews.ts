// Представления экрана дня (T62): колонка на компьютере и капсулы на телефоне показывают,
// сколько дел каждого вида ждёт. Раньше колонка стояла пустой, а день был 1 длинной лентой.
import type { ViewItem } from "./nav";
import { t } from "./strings";
import type { Day, RoleDay } from "./types";

export function dayViews(day: Day | null, orders: number): ViewItem[] {
  const count = (key: keyof typeof t.day.views, size: number, alarm = false): ViewItem[] =>
    size > 0 ? [{ key, label: t.day.views[key], count: size, alarm }] : [];
  return [
    { key: "all", label: t.day.views.all },
    ...count("orders", orders, true),
    ...(day
      ? [
          ...count("tasks", day.totals.overdue + day.totals.today, day.totals.overdue > 0),
          ...count("clients", day.totals.risk + day.totals.due),
          ...count(
            "deals",
            day.totals.free + day.totals.terms + day.totals.leads + day.totals.idle,
            day.totals.free + day.totals.terms > 0,
          ),
        ]
      : []),
  ];
}

// Куда ведёт плитка дня: раздел и представление, где лежит её число (T62). Раньше плитка
// открывала раздел с начала: «Претензии ждут решения» показывала «Принята».
const TILE_PLACES: Record<string, [section: string, view: string, action?: string]> = {
  shipped_sum: ["reports", "sales"],
  month_before: ["reports", "sales"],
  forecast: ["reports", "forecast"],
  debt: ["reports", "debts"],
  overdue: ["reports", "debts"],
  debt_orders: ["reports", "debts"],
  exchange: ["reports", "reconcile"],
  campaigns: ["campaigns", "approval"],
  claims: ["claims", "decision"],
  site: ["site", "main"],
  risk: ["clients", "risk"],
  risk_clients: ["clients", "risk"],
  sent: ["agent", "journal"],
  handoffs: ["agent", "journal"],
  drafts: ["agent", "journal"],
  agent_failed: ["agent", "journal"],
  agent_paused: ["agent", "launches"],
  agent_lessons: ["agent", "learning"],
  grids: ["reports", "grids"],
  // «Качество данных» (T62, круг 70): число проблем ведёт к самим записям. «pairs» и «buyers» —
  // окна «Клиентов», «no_…» — отбор «Товаров».
  pairs_open: ["clients", "pairs"],
  buyers_loose: ["clients", "buyers"],
  // «Рынок»: у кого нет сегмента, тому не хватает деятельности (T62, круг 115).
  segmented_share: ["clients", "unfilled", "clients.edit"],
  extra_codes: ["catalog_queue", "codes"],
  no_pack: ["products", "no_pack"],
  no_group: ["products", "no_group"],
  no_price: ["products", "no_price"],
  no_quality: ["products", "no_quality"],
};

// Окно плана открывается сразу на месяце, который ждёт шага: «plan_2027_01» (T62, круг 77).
export const planView = (month: string) => `plan_${month.slice(0, 7).replace("-", "_")}`;
export function planMonth(view: string | null): string | null {
  const found = /^plan_(\d{4})_(\d\d)$/.exec(view ?? "");
  return found && `${found[1]}-${found[2]}-01`;
}

// Раздела нет в меню сотрудника (S97) или нет права на шаг — плитка только показывает число.
export function tilePlace(
  key: string,
  menu: string[],
  actions: string[] = [],
): [string, string] | null {
  const [section, view, action] = TILE_PLACES[key] ?? [];
  if (!section || !view || !menu.includes(section)) return null;
  return action && !actions.includes(action) ? null : [section, view];
}

// Плитки, где ждут решения этого человека: на телефоне они стоят первыми (T62, круг 104).
// Ноль ждать не может: он остаётся среди чисел.
export function tilesThatWait(day: RoleDay): string[] {
  const { approvals: asked, agent } = day;
  const waits: [string, unknown][] = [
    ["campaigns", asked?.campaigns],
    ["claims", asked?.claims?.count],
    ["site", asked?.site],
    ["plan", asked?.plan],
    ["grids", asked?.grids],
    ["plan_missing", day.plan_missing],
    ["agent_failed", agent?.failed],
    ["agent_paused", agent?.paused],
    ["agent_lessons", agent?.lessons],
  ];
  return waits.filter(([, count]) => Boolean(count)).map(([key]) => key);
}

// Списки дня, где сейчас пусто: их имена стоят 1 строкой под делами (T62).
export function quietLists(day: Day): string[] {
  const lists: [string, unknown[]][] = [
    [t.day.overdue, day.overdue],
    [t.day.today, day.today],
    [t.day.leads, day.leads],
    [t.day.idle, day.idle],
  ];
  return lists.filter(([, rows]) => rows.length === 0).map(([name]) => name);
}

// День без дел у роли без списков: бухгалтер, директор (T62). Под числами экран молчал, и было
// непонятно, дел нет или они не пришли. У отдела продаж пустые списки называет quietLists.
export function nothingToday(role: RoleDay, orders: number): boolean {
  const blocks = [
    role.sales,
    role.load,
    role.funnel,
    role.missing,
    role.payments,
    role.acts?.length,
    role.papers?.length,
  ];
  // Блок закупа стоит и пустой: он сам говорит «Задач закупа нет».
  return orders === 0 && role.purchases == null && !blocks.some(Boolean);
}
