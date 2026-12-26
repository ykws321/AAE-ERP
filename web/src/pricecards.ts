// Техкарта клиента (S61): поля окна, тело для сервера и числа карточки.
import { cleanMoney, cleanNumber, formatQty, plainNumber } from "./format";
import type { CardDraft, PriceCard, PriceProduct } from "./types";

// Число с сервера для поля окна: без лишних нулей, дробь через запятую. «0.500» → «0,5».
const field = (value: string) => plainNumber(value, false);

export function emptyDraft(): CardDraft {
  return {
    name: "",
    industry_id: null,
    sale_price: "",
    units_per_day: "",
    other_share: "0",
    batch: "1",
    extra_cost: "0",
    price_type_id: null,
    lines: [],
  };
}

export function cardDraft(card: PriceCard): CardDraft {
  return {
    name: card.name,
    industry_id: card.industry_id,
    sale_price: field(card.sale_price),
    units_per_day: field(card.units_per_day),
    other_share: field(card.other_share),
    batch: String(card.batch ?? 1),
    extra_cost: field(card.extra_cost),
    price_type_id: card.price_type_id,
    lines: card.lines.map((line) => ({
      product_id: line.product_id,
      name: line.name,
      // Единица 1С уже другая: прежнее число в новой единице — чужой расход. Поле ждёт ввода.
      unit: line.unit_now ?? line.unit,
      qty: line.unit_now ? "" : field(line.qty),
      was: line.unit_now ? formatQty(line.qty, line.unit) : undefined,
    })),
  };
}

// Малый расход пишут граммами: «0,0014 кг» на булочку не читается, а «12 кг» вместо 12 г в глаза не
// бросается (T62, круг 116).
const SMALL: Record<string, string> = { кг: "г", л: "мл" };
export function smallQty(value: string, unit: string): string {
  const small = SMALL[unit.replace(/\.$/, "").toLowerCase()];
  const amount = Number(value);
  if (!small || !(amount > 0 && amount < 1)) return formatQty(value, unit);
  return formatQty((amount * 1000).toFixed(3), small);
}

// Сколько выходит на 1 изделие: подсказка под строкой рецепта. То же число второй раз не пишем.
export function perItem(line: CardDraft["lines"][number], batch: string): string {
  const qty = cleanNumber(line.qty);
  const share = Number(qty) / Number(batch);
  if (!(share > 0) || share === Infinity) return "";
  const shown = smallQty(share.toFixed(6), line.unit);
  return shown === formatQty(Number(qty).toFixed(6), line.unit) ? "" : shown;
}

// Товар из поиска: новая строка в конце. Товар уже в техкарте — техкарта без изменений.
export function addLine(draft: CardDraft, product: PriceProduct): CardDraft {
  if (draft.lines.some((line) => line.product_id === product.id)) return draft;
  const line = { product_id: product.id, name: product.name, unit: product.measure, qty: "" };
  return { ...draft, lines: [...draft.lines, line] };
}

// Тело для сервера: числа без пробелов, у строки товар, расход и единица, в которой его ввели.
export function cardBody(draft: CardDraft) {
  return {
    name: draft.name.trim(),
    industry_id: draft.industry_id,
    sale_price: cleanMoney(draft.sale_price),
    units_per_day: cleanNumber(draft.units_per_day),
    other_share: cleanNumber(draft.other_share) || "0",
    batch: Number(draft.batch),
    extra_cost: cleanMoney(draft.extra_cost) || "0",
    price_type_id: draft.price_type_id,
    lines: draft.lines.map((line) => ({
      product_id: line.product_id,
      qty: cleanNumber(line.qty),
      unit: line.unit,
    })),
  };
}

// Числа карточки: вид числа и значение. Ёмкость сегмента — у техкарты с индустрией, где есть
// клиенты: «0 ₸» читался как «рынка нет».
export function cardFigures(card: PriceCard): { key: string; kind: string; value: string }[] {
  const keys: [string, string][] = [
    ["unit_cost", "money"],
    ["unit_margin", "money"],
    ["margin_share", "percent"],
    ["month_revenue", "money"],
    ["month_profit", "money"],
    ["month_ours", "money"],
  ];
  if (card.industry_id !== null && card.clients > 0) keys.push(["segment_month", "money"]);
  return keys.map(([key, kind]) => ({
    key,
    kind,
    value: String(card[key as keyof PriceCard]),
  }));
}
