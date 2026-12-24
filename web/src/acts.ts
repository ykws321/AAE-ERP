// Акт сверки клиента (A-031): строка состояния и период по умолчанию.
import { formatDate } from "./format";
import { t } from "./strings";
import type { ClientAct } from "./types";

const a = t.clients.acts;

export function actStatus(act: Pick<ClientAct, "status" | "number" | "error">): string {
  if (act.status === "done") return a.status.done(act.number);
  if (act.status === "failed") return a.status.failed(a.reasons[act.error] ?? act.error);
  return a.status[act.status];
}

export function actPeriod(act: ClientAct): string {
  return a.period(formatDate(act.start), formatDate(act.end));
}

// Акт ещё в работе: экран спрашивает сервер снова.
export function actWaiting(acts: ClientAct[]): boolean {
  return acts.some((act) => act.status === "queued" || act.status === "taken");
}

// По умолчанию: с начала года по сегодня. today — день в виде YYYY-MM-DD. В январе сверяют прошлый
// год: акт за 4 дня января пустой (T62, круг 66).
export function defaultPeriod(today: string): { start: string; end: string } {
  const [year, month] = today.split("-").map(Number);
  if (month === 1) return { start: `${year - 1}-01-01`, end: `${year - 1}-12-31` };
  return { start: `${year}-01-01`, end: today };
}
