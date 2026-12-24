import { formatDate } from "./format";
import { t } from "./strings";
import type { Claim, Deal, SampleRequest } from "./types";

// Строка карточки клиента: образцы или претензия.
export type CareRow = { id: number; title: string; facts: string[]; late?: boolean };

// Претензия — тоже сделка. У кого есть раздел «Претензии», видит её в своей части карточки:
// в «Сделках» та же запись стояла бы второй раз.
export function cardDeals(deals: Deal[], seesClaims: boolean): Deal[] {
  return seesClaims ? deals.filter((deal) => deal.funnel !== "complaint") : deals;
}

// «Претензии» открываются там, где претензия ждёт шага сотрудника. Решение важнее ответа клиенту,
// ответ — важнее приёма: РОП и принимает претензию, и решает её. Работы нет — с «Принята» (T62).
const CLAIM_ORDER = ["execution", "decision", "check", "tell", "accepted"];
export const claimStart = (waits: Record<string, number>): string =>
  CLAIM_ORDER.find((view) => waits[view]) ?? "accepted";

// Отзыв важнее состояния: «Подошло» вместо «Есть отзыв».
export function sampleRows(items: SampleRequest[]): CareRow[] {
  return items.map((row) => ({
    id: row.id,
    title: t.shortList(row.lines.map((line) => line.name)),
    facts: [
      row.status === "done" ? t.samples.results[row.result] : t.samples.status[row.status],
      formatDate(row.done_at ?? row.issued_at ?? row.created_at),
    ],
  }));
}

export function claimRows(items: Claim[]): CareRow[] {
  return items.map((row) => ({
    id: row.id,
    title: row.product?.name || row.problem,
    facts: [
      row.decision ? t.claims.decisions[row.decision] : "",
      t.claims.status[row.status],
      formatDate(row.created_at),
    ].filter(Boolean),
    late: row.late,
  }));
}
