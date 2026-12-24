// Техкарта клиента (S61): поля окна, тело для сервера и числа карточки.
import { cleanNumber } from "./format";
import type { CardDraft, PriceCard, PriceProduct } from "./types";

// Число с сервера для поля окна: без лишних нулей, дробь через запятую. «0.500» → «0,5».
export function plainNumber(value: string): string {
  const text = value.includes(".") ? value.replace(/0+$/, "").replace(/\.$/, "") : value;
  return text.replace(".", ",");
}

export function emptyDraft(): CardDraft {
  return {
    name: "",
    industry_id: null,
    sale_price: "",
    units_per_day: "",
    other_share: "0",
    extra_cost: "0",
    price_type_id: null,
    lines: [],
  };
}

export function cardDraft(card: PriceCard): CardDraft {
  return {
    name: card.name,
    industry_id: card.industry_id,
    sale_price: plainNumber(card.sale_price),
    units_per_day: plainNumber(card.units_per_day),
    other_share: plainNumber(card.other_share),
    extra_cost: plainNumber(card.extra_cost),
    price_type_id: card.price_type_id,
    lines: card.lines.map((line) => ({
      product_id: line.product_id,
      name: line.name,
      unit: line.unit,
      qty: plainNumber(line.qty),
    })),
  };
}

// Товар из поиска: новая строка в конце. Товар уже в техкарте — техкарта без изменений.
export function addLine(draft: CardDraft, product: PriceProduct): CardDraft {
  if (draft.lines.some((line) => line.product_id === product.id)) return draft;
  const line = { product_id: product.id, name: product.name, unit: product.measure, qty: "" };
  return { ...draft, lines: [...draft.lines, line] };
}

// Тело для сервера: числа без пробелов, у строки только товар и расход.
export function cardBody(draft: CardDraft) {
  return {
    name: draft.name.trim(),
    industry_id: draft.industry_id,
    sale_price: cleanNumber(draft.sale_price),
    units_per_day: cleanNumber(draft.units_per_day),
    other_share: cleanNumber(draft.other_share) || "0",
    extra_cost: cleanNumber(draft.extra_cost) || "0",
    price_type_id: draft.price_type_id,
    lines: draft.lines.map((line) => ({ product_id: line.product_id, qty: cleanNumber(line.qty) })),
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
