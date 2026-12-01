// Раздел «Отчёты» (S39): период панели и вид числа метрики.
import { formatCount, formatMoney } from "./format";
import { money } from "./orders";
import { t } from "./strings";

export type Kind = "money" | "count" | "percent" | "days" | "minutes" | "text";
export const PERIODS = ["month", "last_month", "days30", "year", "custom"] as const;
export type Preset = (typeof PERIODS)[number];

function iso(day: Date): string {
  const two = (value: number) => String(value).padStart(2, "0");
  return `${day.getFullYear()}-${two(day.getMonth() + 1)}-${two(day.getDate())}`;
}

// Период по заготовке от дня сервера «today» (ГГГГ-ММ-ДД). Обе даты входят в период.
export function periodOf(preset: Preset, today: string): { from: string; to: string } {
  const [year, month, day] = today.split("-").map(Number);
  const now = new Date(year, month - 1, day);
  if (preset === "last_month") {
    return {
      from: iso(new Date(year, month - 2, 1)),
      to: iso(new Date(year, month - 1, 0)),
    };
  }
  if (preset === "days30") return { from: iso(new Date(year, month - 1, day - 29)), to: today };
  if (preset === "year") return { from: `${year}-01-01`, to: today };
  return { from: iso(new Date(year, month - 1, 1)), to: iso(now) };
}

// Число метрики на экране. Нет числа — прочерк.
export function formatMetric(kind: string, value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  const text = String(value);
  if (kind === "money") return money(text);
  if (kind === "count") return formatCount(Number(text));
  if (kind === "percent") return `${formatMoney(text).replace(/,(\d)0$/, ",$1")} %`;
  if (kind === "days") return t.reports.days(formatMoney(text).replace(/,(\d)0$/, ",$1"));
  if (kind === "minutes") return t.reports.minutes(formatMoney(text).replace(/,(\d)0$/, ",$1"));
  return text;
}
