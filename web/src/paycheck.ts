// Проверка оплат (T32, D-168): подписи строки и даты для экрана «Проверка оплат».
import { formatDate, formatMoment } from "./format";
import { money } from "./orders";
import { t } from "./strings";
import type { OnecPay, PayCheck } from "./types";
import { moneyOf } from "./prices";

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
  if (row.nothing_due) return p.goodsBack;
  const state = p.states[row.state] ?? row.state;
  if (row.state === "paid" && row.method)
    return `${state}\u00a0· ${p.methods[row.method] ?? row.method}`;
  if (row.state === "waiting" && row.wait_until)
    return `${state} ${p.waitUntil(formatDate(row.wait_until))}`;
  return state;
}

// Цвет строки и метки: возвращённый товар не зовёт отмечать, даже если оплату обещали.
export const stateTone = (row: PayCheck): string => (row.nothing_due ? "back" : row.state);

// Кто поставил отметку: CRM сама — по источнику, человек — имя и время.
export function whoText(row: PayCheck): string {
  if (row.nothing_due) return p.nothingDue;
  if (row.state === "new") return "";
  if (row.source && row.source !== "person") return p.sources[row.source] ?? "";
  if (!row.checked_by) return "";
  return p.checked(row.checked_by, formatMoment(row.checked_at));
}

// Что знает 1С (T78): часть оплаты, возврат товара, остаток. У оплаченной строки — переплата.
export function onecText(row: PayCheck): string {
  const [paid, back] = [Number(row.onec_paid), Number(row.returned ?? 0)];
  const left = Number(row.total) - back - paid;
  const sum = (value: number) => money(String(value));
  if (row.state === "paid")
    return left < 0 ? p.onecParts([p.onecPaid(sum(paid)), p.onecOver(sum(-left))]) : "";
  const parts = [
    paid > 0 ? p.onecPaid(sum(paid)) : "",
    back > 0 ? p.onecBack(sum(back)) : "",
  ].filter(Boolean);
  if (parts.length === 0) return "";
  return p.onecParts([
    ...parts,
    ...(left >= 0 ? [p.onecLeft(sum(left))] : [p.onecOver(sum(-left))]),
  ]);
}

// Оплата 1С в окне заказа (T35): «№ 00000000001 от 07.12.2026 · 62 000 ₸ · Банк».
export function onecPayText(pay: OnecPay): string {
  const kind = t.reports.payKinds[pay.kind] ?? pay.kind;
  return p.onecPay(pay.number, formatDate(pay.day), moneyOf(pay.total, pay.currency), kind);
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
