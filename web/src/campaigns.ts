// Раздел «Кампании» (S40): этапы кампании, сегмент и вид метрик.
import { formatMetric } from "./reports";
import { t } from "./strings";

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

// Сегмент для списка: «Регион: Шымкент», «Должники».
export function segmentText(segment: string, city: string): string {
  const label = t.campaigns.segments[segment] ?? segment;
  return segment === "city" && city ? t.campaigns.segmentCity(label, city) : label;
}
