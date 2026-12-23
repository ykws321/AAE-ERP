// Продажи 1С клиента в карточке (S06): строка товаров и итог года.
import { formatCount, formatMoney } from "./format";
import { t } from "./strings";
import type { HistoryLine, HistoryYear } from "./types";

const h = t.orders.sales1c;

// «2.000» → «2», «0.500» → «0,5».
export function quantityText(value: string): string {
  const text = value.includes(".") ? value.replace(/0+$/, "").replace(/\.$/, "") : value;
  return text.replace(".", ",");
}

// Товары документа в 1 строку: «Глазурь 2 кг, Сахар 10 кг». Товар не связан с 1С — «товар 1С».
export function linesText(lines: HistoryLine[]): string {
  return lines
    .map((line) => {
      const name = line.product || h.unknownProduct;
      return `${name} ${quantityText(line.quantity)}${line.unit ? ` ${line.unit}` : ""}`;
    })
    .join(", ");
}

export function yearText(year: HistoryYear): string {
  const returns = year.returns ? formatCount(year.returns) : "";
  return h.year(year.year, formatCount(year.sales), returns, formatMoney(year.sum));
}
