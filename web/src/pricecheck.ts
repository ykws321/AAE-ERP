import { formatMoney } from "./format";
import { t } from "./strings";
import type { CheckRow } from "./types";

const c = t.priceCheck;

// Цена строки прайса (T16): 1 цена, 2 цены через дробь (без документов / с документами) или
// нет цены.
export function priceText(row: Pick<CheckRow, "price" | "price_docs">): string {
  if (row.price === null) return c.noPrice;
  if (row.price_docs !== null && row.price_docs !== row.price) {
    return c.twoPrices(formatMoney(row.price), formatMoney(row.price_docs));
  }
  return c.price(formatMoney(row.price));
}

// Число плитки: нет числа — «—», доля — с запятой.
export function countText(value: number | null | undefined): string {
  return value === null || value === undefined ? "—" : String(value).replace(".", ",");
}
