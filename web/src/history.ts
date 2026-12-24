// Продажи 1С клиента в карточке (S06): строка товаров и итог года.
import { formatCount, formatMoney, formatQty } from "./format";
import { t } from "./strings";
import type { HistoryLine, HistoryYear } from "./types";

const h = t.orders.sales1c;

// Товары документа в 1 строку: «Глазурь 2 кг, Сахар 10 кг». Товар не связан с 1С — «товар 1С».
export function linesText(lines: HistoryLine[]): string {
  return lines
    .map((line) => `${line.product || h.unknownProduct} ${formatQty(line.quantity, line.unit)}`)
    .join(", ");
}

export function yearText(year: HistoryYear): string {
  const returns = year.returns ? formatCount(year.returns) : "";
  return h.year(year.year, formatCount(year.sales), returns, formatMoney(year.sum));
}
