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
    return `${state}\u00a0· ${p.methods[row.method] ?? row.method}`;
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

// Напоминание раз в час (T32): «Скрыть» убирает полосу на час. Время скрытия помнит браузер.
export const REMIND_KEY = "aae.payments.hidden";
export const REMIND_MS = 3_600_000;

// «Скрыть» — решение 1 человека: на общем компьютере кассы другой видит своё напоминание (T62).
const remindKey = (who: number) => `${REMIND_KEY}.${who}`;

export function readHiddenAt(store: Pick<Storage, "getItem"> | null, who: number): number {
  try {
    const value = Number(store?.getItem(remindKey(who)));
    return Number.isFinite(value) && value > 0 ? value : 0;
  } catch {
    return 0;
  }
}

export function saveHiddenAt(
  store: Pick<Storage, "setItem"> | null,
  at: number,
  who: number,
): void {
  try {
    store?.setItem(remindKey(who), String(at));
  } catch {
    // Браузер запретил хранилище: полоса вернётся при следующем открытии CRM.
  }
}

// Пора напомнить: полосу не скрывали или с «Скрыть» прошёл час. Время из будущего
// (часы устройства перевели назад) полосу не держит.
export function remindDue(hiddenAt: number, now: number): boolean {
  return hiddenAt <= 0 || hiddenAt > now || now - hiddenAt >= REMIND_MS;
}
