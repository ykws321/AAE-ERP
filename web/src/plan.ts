// План месяца: что стоит рядом с целью — итог прошлого месяца и утверждённая цель (T62, круг 119).
import { monthWord } from "./format";
import { formatMetric } from "./reports";
import { t } from "./strings";
import type { PlanLine, PlanView } from "./types";

const p = t.plans;

export interface Goal {
  sum: number;
  clients: number;
}

// Утверждённые цели: у правки, которая ждёт директора, они лежат отдельно (D-346).
export function approvedLines(view: PlanView): PlanLine[] | null {
  return view.approved_lines ?? (view.status === "approved" ? view.lines : null);
}

export function planStatus(view: PlanView): string {
  const status = view.approved_lines ? "changed" : view.status;
  return t.reports.planStatus[status] ?? status;
}

// Сумма в тиынах: 0,7 + 0,1 двоичными дробями — 0,7999…, и на экране пропадал тиын (T62, круг 131).
const total = (values: string[]) =>
  values.reduce((all, value) => all + Math.round(Number(value) * 100), 0) / 100;

// Цель человека, группы или всех людей плана вместе.
export function goalOf(lines: PlanLine[], owner: number | null, group = ""): Goal {
  const sum = (metric: string) =>
    total(
      lines
        .filter((line) => line.metric === metric && line.group === group)
        .filter((line) => owner === null || line.owner_id === owner)
        .map((line) => line.target),
    );
  return { sum: sum("shipped_sum"), clients: sum("new_clients") };
}

const said = (goal: Goal, group: boolean) =>
  group
    ? formatMetric("money", goal.sum)
    : p.goal(formatMetric("money", goal.sum), formatMetric("count", goal.clients));

// Итог прошлого месяца. Месяц ещё не начался — сказать нечего.
function lastFact(view: PlanView, today: string, owner: number | null, group: string): string {
  const last = view.last;
  if (!last || last.month > today) return "";
  const rows = last.rows.filter((row) =>
    group ? row.group === group : !row.group && (owner === null || row.owner_id === owner),
  );
  const word = monthWord(last.month);
  const label = last.month.slice(0, 7) === today.slice(0, 7) ? p.monthSoFar(word) : word;
  if (rows.length === 0) return p.fact(label, p.noShipments);
  const goal = {
    sum: total(rows.map((row) => row.shipped_sum)),
    clients: rows.reduce((all, row) => all + row.new_clients, 0),
  };
  return p.fact(label, said(goal, Boolean(group)));
}

// Строки под целью: итог прошлого месяца, а у изменённой цели — ещё и утверждённая.
export function goalFacts(
  view: PlanView,
  today: string,
  typed: PlanLine[],
  owner: number | null,
  group = "",
): { last: string; was: string } {
  const approved = approvedLines(view);
  const [now, was] = [goalOf(typed, owner, group), goalOf(approved ?? [], owner, group)];
  const moved = approved !== null && (now.sum !== was.sum || now.clients !== was.clients);
  const before = was.sum || was.clients ? said(was, Boolean(group)) : p.noGoal;
  return {
    last: lastFact(view, today, owner, group),
    was: moved ? p.fact(p.approvedGoal, before) : "",
  };
}
