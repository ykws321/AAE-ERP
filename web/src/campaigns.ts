// Раздел «Кампании» (S40): этапы кампании, сегмент и вид метрик.
import { formatDate, toLocalInput } from "./format";
import { money } from "./orders";
import { formatMetric } from "./reports";
import { t } from "./strings";
import type { ChainStep } from "./types";

export const STATUSES = ["draft", "approval", "running", "done", "stopped"] as const;

// Метрика результата → вид числа. Чистый эффект — разница конверсий в процентных пунктах.
export const METRICS: [string, string][] = [
  ["sent", "count"],
  ["pending", "count"],
  ["delivered", "percent"],
  ["read", "percent"],
  ["replied", "percent"],
  ["conversion", "percent"],
  ["revenue", "money"],
  ["revenue_per_message", "money"],
  ["unsubscribed", "percent"],
  ["control_conversion", "percent"],
  ["effect", "points"],
  ["skipped", "count"],
];

// Метрики варианта текста: сравнение А и Б.
export const VARIANT_METRICS = METRICS.filter(([key]) =>
  ["sent", "delivered", "read", "replied", "conversion", "revenue", "revenue_per_message"].includes(
    key,
  ),
);

// Число метрики кампании. Нет числа — прочерк. Эффект со знаком: «+5 п. п.», «−2,5 п. п.».
export function campaignMetric(kind: string, value: unknown): string {
  if (kind !== "points") return formatMetric(kind, value);
  if (value === null || value === undefined || value === "") return "—";
  const number = Number(value);
  const plain = formatMetric("percent", String(Math.abs(number))).replace(/\s%$/, "");
  const sign = number > 0 ? "+" : number < 0 ? "−" : "";
  return t.campaigns.points(`${sign}${plain}`);
}

// Двоеточие ведёт к образцу сообщения ниже. Текста ещё нет — образца нет, фраза кончается точкой.
export function stopNote(...texts: string[]): string {
  const c = t.campaigns;
  return texts.some((text) => text.trim()) ? c.stopNoteSample : c.stopNote;
}

// Сегмент для списка: «Регион: Шымкент», «Должники», «Покупатели товара за 90 дней: Глазурь».
export type SegmentPart = {
  segment: string;
  city: string;
  product: string;
  group: string;
  group_without: string;
};

export function segmentText(row: SegmentPart): string {
  const c = t.campaigns;
  const label = c.segments[row.segment] ?? row.segment;
  if (row.segment === "city" && row.city) return c.segmentCity(label, row.city);
  if (["product", "waitlist"].includes(row.segment) && row.product) {
    return c.segmentProduct(label, row.product);
  }
  if (row.segment === "white_spot" && row.group)
    return c.segmentWhite(row.group, row.group_without);
  return label;
}

// Текст автосообщения с данными заказа: «{номер}» → «128». Неизвестное поле остаётся как есть.
// Цепочки шагов (S103). Новый шаг идёт на следующий день после последнего: шаги — по дням.
export function nextStep(steps: ChainStep[]): ChainStep {
  const last = steps.length ? steps[steps.length - 1].day : -1;
  return { day: Math.min(last + 1, 90), if: "always", do: "task", to: "owner", text: "" };
}

// Шаг «всегда» не имеет ветки «иначе»: смена условия на «всегда» её убирает.
export function withCondition(step: ChainStep, condition: string): ChainStep {
  if (condition !== "always") return { ...step, if: condition };
  const { else: _dropped, ...rest } = step;
  return { ...rest, if: condition };
}

export function fillText(text: string, values: Record<string, string>): string {
  return text.replace(/\{([^{}]*)\}/g, (whole, name: string) => values[name] ?? whole);
}

// Пример данных для текста автосообщения: заказ № 128, сумма, срок оплаты — завтра;
// товар листа ожидания — для «Снова в наличии» (S43).
// Примеры полей товара: товар листа ожидания, новинки дня и личный прайс (S43, S102).
export type SampleGoods = { product: string; products: string; prices: string };

export function sampleValues(today: Date, goods: SampleGoods): Record<string, string> {
  const tomorrow = new Date(today.getFullYear(), today.getMonth(), today.getDate() + 1);
  return {
    номер: "128",
    сумма: money("120000.00"),
    срок: formatDate(toLocalInput(tomorrow).slice(0, 10)),
    товар: goods.product,
    товары: goods.products,
    прайс: goods.prices,
  };
}
