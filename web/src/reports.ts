// Раздел «Отчёты» (S39): период панели и вид числа метрики.
import { formatCount, formatMoney, formatStamp } from "./format";
import { money } from "./orders";
import { t } from "./strings";
import type { ReportPanel } from "./types";

export type Kind =
  | "money"
  | "count"
  | "percent"
  | "days"
  | "minutes"
  | "hours"
  | "date"
  | "datetime"
  | "state"
  | "plan"
  | "qty"
  | "reason"
  | "text";
// Столбцы со словами, а не числами: выравнивание влево.
export const TEXT_KINDS = new Set(["text", "reason"]);
// На телефоне строка таблицы — карточка: от 4 колонок или от 2 колонок со словами. Слова не
// сжимаются, и на 360 px последняя колонка уходила за край (T62, круг 28).
export function asCards(columns: { kind: string }[]): boolean {
  return columns.length > 3 || columns.filter((one) => TEXT_KINDS.has(one.kind)).length > 1;
}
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
// Доля на экране — до десятых: сотые доли процента ничего не решают.
function oneDigit(text: string): string {
  return String(Math.round(Number(text) * 10) / 10);
}

export function formatMetric(kind: string, value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  const text = String(value);
  if (kind === "money") return money(text);
  if (kind === "count") return formatCount(Number(text));
  if (kind === "percent") return `${formatMoney(oneDigit(text)).replace(/,(\d)0$/, ",$1")} %`;
  if (kind === "days") return t.reports.days(formatMoney(text).replace(/,(\d)0$/, ",$1"));
  if (kind === "minutes") return t.reports.minutes(formatMoney(text).replace(/,(\d)0$/, ",$1"));
  if (kind === "hours") return t.reports.hours(formatMoney(text).replace(/,(\d)0$/, ",$1"));
  if (kind === "date") return text.split("-").reverse().join(".");
  if (kind === "datetime") return formatStamp(text) || text;
  if (kind === "state") return t.exchangeStates[text] ?? text;
  if (kind === "plan") return t.reports.planStatus[text] ?? text;
  if (kind === "reason") return t.reports.lostReasons[text] ?? text;
  if (kind === "qty") return quantity(text);
  return text;
}

// Число плитки: деньги без тиынов — плитку читают взглядом. Точная сумма стоит в таблице и в Excel.
export function formatTile(kind: string, value: unknown): string {
  if (kind !== "money" || value === null || value === undefined || value === "")
    return formatMetric(kind, value);
  return money(String(Math.round(Number(value))));
}

// Показать нечего: в плитках нули и прочерки, в полосах нули, строк в таблицах нет. «0» приходит и
// числом, и строкой. Слово в плитке («Плана нет») данными не считаем (T62).
export function nothingIn(panel: ReportPanel): boolean {
  const idle = (value: unknown) => !Number(value);
  return (
    panel.tiles.every((tile) => idle(tile.value)) &&
    panel.bars.every((bar) => bar.items.every((item) => idle(item.value) && !item.count)) &&
    panel.tables.every((table) => table.rows.length === 0)
  );
}

// Количество товара: «18.250» → «18,25», «20.000» → «20». Разряды — как у счёта.
function quantity(text: string): string {
  const [whole, part = ""] = text.split(".");
  const tail = part.replace(/0+$/, "");
  const grouped = formatCount(Number(whole));
  return tail ? `${grouped},${tail}` : grouped;
}

// Подпись столбца или плитки: сначала подпись столбца, затем подпись метрики каталога.
export function headLabel(key: string): string {
  return t.reports.columns[key] ?? t.reportMetrics[key] ?? key;
}

// Подпись строки полосы: срок долга, класс ABC, статус ритма, источник лида, группа товара.
export function itemLabel(bar: string, key: string): string {
  if (bar === "debt_ages") return t.debtAges[key] ?? key;
  if (bar === "rhythm") return t.rhythmStatus[key] ?? key;
  if (bar === "sources") return t.dealSources[key] ?? key;
  if (bar === "groups") return groupLabel(key);
  return key;
}

function groupLabel(key: string): string {
  if (key === "") return t.reports.noGroup;
  if (key === "_other") return t.reports.otherGroups;
  return key;
}

// Текст ячейки с кодом: менеджер, источник, группа, поле карточки. Иначе — null.
function codeText(column: string, value: unknown): string | null {
  if (column === "owner") return String(value || t.reports.noOwner);
  if (column === "product") return String(value || t.reports.noProduct);
  if (column === "supplier") return String(value || "—");
  if (column === "source") return t.dealSources[String(value)] ?? String(value);
  if (column === "group") return groupLabel(String(value ?? ""));
  if (column === "segment") return String(value || t.reports.noSegment);
  if (column === "field") return t.reports.fields[String(value)] ?? String(value);
  if (column === "cohort") return String(value).split("-").reverse().join(".");
  if (column === "part") return t.reports.bonusParts[String(value)] ?? String(value);
  if (column === "bonus_note") return value ? (t.reports.bonusNotes[String(value)] ?? "") : "";
  if (column === "skill") return t.agentSkills[String(value)] ?? String(value);
  if (column === "xyz") return value ? String(value) : "—";
  if (column === "signal") return t.reports.signals[String(value)] ?? String(value);
  if (column === "issue") return t.reports.issues[String(value)] ?? String(value);
  if (column === "docs_mode") return t.orderDocs[String(value)] ?? String(value);
  if (column === "onec_sum") return value === null ? "—" : null;
  if (column === "pay_kind") return t.reports.payKinds[String(value)] ?? String(value);
  if (column === "match") return t.reports.payMatches[String(value ?? "")] ?? String(value);
  if (column === "pay_state") return t.reports.payStates[String(value ?? "")] ?? String(value);
  if (
    column === "orders" ||
    column === "pay_number" ||
    column === "purpose" ||
    column === "pay_doc"
  )
    return value ? String(value) : "—";
  return null;
}

export function cellText(column: string, kind: string, value: unknown): string {
  return codeText(column, value) ?? formatMetric(kind, value);
}

// Подписи файла Excel: те же тексты, что на экране. Сервер пишет числа сам.
export function fileLabels(
  data: ReportPanel,
  title: string,
  dated: boolean,
  docs: string,
): Record<string, string> {
  const labels: Record<string, string> = {
    title,
    period: dated ? t.reports.period : t.reports.onDay,
  };
  if (docs) labels.docs = `${t.reports.docs}: ${t.orderDocs[docs] ?? docs}`;
  for (const tile of data.tiles) {
    labels[tile.key] = headLabel(tile.key);
    if ((tile.kind === "state" || tile.kind === "plan") && tile.value !== null) {
      labels[`value:${tile.key}:${tile.value}`] = formatMetric(tile.kind, tile.value);
    }
  }
  for (const bar of data.bars) {
    labels[`bar:${bar.key}`] = t.reports.bars[bar.key] ?? bar.key;
    for (const item of bar.items) {
      const text = itemLabel(bar.key, item.key);
      if (text !== item.key) labels[`item:${bar.key}:${item.key}`] = text;
    }
  }
  for (const table of data.tables) {
    labels[`table:${table.key}`] = t.reports.tables[table.key] ?? table.key;
    for (const column of table.columns) {
      labels[column.key] = headLabel(column.key);
      for (const row of table.rows) {
        // Подпись нужна, только если текст экрана отличается от значения.
        const raw = String(row[column.key] ?? "");
        const text = codeText(column.key, row[column.key]);
        if (text !== null && text !== raw) labels[`value:${column.key}:${raw}`] = text;
      }
    }
  }
  // Неразрывный пробел нужен экрану. В Excel он мешает: поиск «С документами» такую ячейку не найдёт.
  for (const key in labels) labels[key] = labels[key].replace(/\u00a0/g, " ");
  return labels;
}

// Клиент в ячейке: строка с номером карточки даёт ссылку. Без карточки (контрагент 1С) — null.
export type ReportRow = Record<string, unknown>;
export function clientOf(key: string, row: ReportRow): { id: number; name: string } | null {
  if (key !== "client" && key !== "client_name") return null;
  const { client_id: id } = row;
  const name = String(row[key] ?? "").trim();
  return typeof id === "number" && name ? { id, name } : null;
}

// Номера заказов в ячейке: «325» и «325, 326» — ссылки на заказы. Другая ячейка — null.
export function orderIds(key: string, value: unknown): number[] | null {
  if (key !== "order" && key !== "orders") return null;
  const ids = String(value ?? "")
    .split(",")
    .map((part) => Number(part.trim()));
  return ids.every((id) => Number.isInteger(id) && id > 0) ? ids : null;
}
