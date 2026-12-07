// Проверка оплат (T32, D-168): подписи строки и даты для экрана «Проверка оплат».
import { formatDate, formatMoment } from "./format";
import { money } from "./orders";
import { t } from "./strings";
import type { OnecPay, PayCheck } from "./types";

const p = t.payments;

// Способы оплаты в порядке кнопок: касса чаще всего отмечает наличные и Kaspi.
export const METHODS = [
  "cash",
  "kaspi_qr",
  "kaspi_invoice",
  "kaspi_pay",
  "kaspi_gold",
  "bank",
  "card",
];

// Отметка строки: «Оплачено · Kaspi QR», «Ждём до 08.12.2026», «Не проверено».
export function stateText(row: PayCheck): string {
  const state = p.states[row.state] ?? row.state;
  if (row.state === "paid" && row.method)
    return `${state} · ${p.methods[row.method] ?? row.method}`;
  if (row.state === "waiting" && row.wait_until)
    return `${state} ${p.waitUntil(formatDate(row.wait_until))}`;
  return state;
}

// Кто поставил отметку: CRM сама — по источнику, человек — имя и время.
export function whoText(row: PayCheck): string {
  if (row.state === "new") return "";
  if (row.source && row.source !== "person") return p.sources[row.source] ?? "";
  if (!row.checked_by) return "";
  return p.checked(row.checked_by, formatMoment(row.checked_at));
}

// Документ строки: заказ CRM, иначе накладная 1С.
export function docText(row: PayCheck): string {
  const parts = [];
  if (row.order_id !== null) parts.push(p.order(row.order_id));
  if (row.number) parts.push(p.waybill(row.number));
  return parts.join(" · ");
}

// Оплата 1С: сколько оплачено в 1С, если не вся сумма отмечена.
export function onecText(row: PayCheck): string {
  if (Number(row.onec_paid) <= 0 || row.state === "paid") return "";
  return p.onecPaid(money(row.onec_paid));
}

// Оплата 1С в окне заказа (T35): «№ 00000000001 от 07.12.2026 · 62 000 ₸ · Банк».
export function onecPayText(pay: OnecPay): string {
  const kind = t.reports.payKinds[pay.kind] ?? pay.kind;
  return p.onecPay(pay.number, formatDate(pay.day), money(pay.total), kind);
}

// День YYYY-MM-DD через days дней от day.
export function shiftDay(day: string, days: number): string {
  const [year, month, date] = day.split("-").map(Number);
  const moved = new Date(Date.UTC(year, month - 1, date + days));
  return moved.toISOString().slice(0, 10);
}

// Напоминание раз в час (T32): «Скрыть» убирает плашку на час. Время скрытия помнит браузер.
export const REMIND_KEY = "aae.payments.hidden";
export const REMIND_MS = 3_600_000;

export function readHiddenAt(store: Pick<Storage, "getItem"> | null): number {
  try {
    const value = Number(store?.getItem(REMIND_KEY));
    return Number.isFinite(value) && value > 0 ? value : 0;
  } catch {
    return 0;
  }
}

export function saveHiddenAt(store: Pick<Storage, "setItem"> | null, at: number): void {
  try {
    store?.setItem(REMIND_KEY, String(at));
  } catch {
    // Браузер запретил хранилище: плашка вернётся при следующем открытии CRM.
  }
}

// Пора напомнить: плашку не скрывали или с «Скрыть» прошёл час. Время из будущего
// (часы устройства перевели назад) плашку не держит.
export function remindDue(hiddenAt: number, now: number): boolean {
  return hiddenAt <= 0 || hiddenAt > now || now - hiddenAt >= REMIND_MS;
}

// Сегодня по часам устройства: YYYY-MM-DD.
export function localToday(now: Date = new Date()): string {
  const shift = now.getTimezoneOffset() * 60000;
  return new Date(now.getTime() - shift).toISOString().slice(0, 10);
}
