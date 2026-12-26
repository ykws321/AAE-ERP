import { formatMoment, formatQty } from "./format";
import { t } from "./strings";
import type { ProductPage } from "./types";

type StockPage = Pick<ProductPage, "stock_state" | "two_bases" | "stock_at">;

// Колонки остатка в «Товарах» (S04). 2 базы 1С (D-169): «без документов» — весь товар на складе,
// поэтому колонка зовётся «На складе». 1 база — склады по режиму документов. Остатки не готовы —
// колонок нет: пустая колонка с прочерками читается как «товара нет».
export function stockColumns(page: StockPage): string[] {
  if (page.stock_state !== "ready") return [];
  const columns = t.products.columns;
  return [page.two_bases ? columns.onShelf : columns.withoutDocs, columns.withDocs];
}

// 5-й столбец цен уходил за край экрана (T62, круг 126): типов больше 4 — цены списком в 1 столбце.
const PRICE_COLUMNS = 4;

export function pricesInList(types: string[]): boolean {
  return types.length > PRICE_COLUMNS;
}

// Число в ячейке остатка: меньше нуля (резерв больше остатка) — 0, числа нет — прочерк.
export function freeText(value: string | null, unit: string): string {
  if (value === null) return t.products.noPrice;
  const shown = value.startsWith("-") ? "0" : value;
  return formatQty(shown, unit);
}

// Строка под поиском: время среза или причина, почему остатка нет.
export function stockNote(page: StockPage): string | null {
  if (page.stock_state === "none") return t.products.stockNone;
  if (page.stock_state === "no_modes") return t.products.stockNoModes;
  return page.stock_at ? t.products.stockAt(formatMoment(page.stock_at)) : null;
}
