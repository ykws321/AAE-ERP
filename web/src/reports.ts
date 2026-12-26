// Раздел «Отчёты» (S39): период панели и вид числа метрики.
import { formatCount, formatMoney, formatStamp, plainNumber } from "./format";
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
export const PERIODS = ["month", "last_month", "days30", "year", "last_year", "custom"] as const;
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
  if (preset === "last_year") return { from: `${year - 1}-01-01`, to: `${year - 1}-12-31` };
  return { from: iso(new Date(year, month - 1, 1)), to: iso(now) };
}

// Месяцы для окна плана: прошлый, этот и следующий, и тот, с которого окно открыли (T62, круг 77).
export function planMonths(today: string, open: string): string[] {
  const [year, month] = today.split("-").map(Number);
  const near = [-1, 0, 1].map((shift) => iso(new Date(year, month - 1 + shift, 1)));
  return [...new Set([...near, open])].sort();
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
  if (kind === "hours") {
    // «160,3 ч» в уме делят на 24: от 2 суток срок стоит в днях (круг 98).
    const days = Math.floor(Number(text) / 24);
    if (days >= 2) return t.reports.days(formatCount(days));
    return t.reports.hours(formatMoney(text).replace(/,(\d)0$/, ",$1"));
  }
  if (kind === "date") return text.split("-").reverse().join(".");
  if (kind === "datetime") return formatStamp(text) || text;
  if (kind === "state") return t.exchangeStates[text] ?? text;
  if (kind === "plan") return t.reports.planStatus[text] ?? text;
  if (kind === "reason") return t.reports.lostReasons[text] ?? t.dealReasons[text] ?? text;
  if (kind === "qty") return plainNumber(text);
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
  return t.reports.classes[`${bar}_${key}`] ?? key;
}

function groupLabel(key: string): string {
  if (key === "") return t.reports.noGroup;
  if (key === "_other") return t.reports.otherGroups;
  return key;
}

// Колонки, где сервер пишет код, а человек читает слово.
const WORDS: Record<string, Record<string, string>> = {
  source: t.dealSources,
  field: t.reports.fields,
  part: t.reports.bonusParts,
  skill: t.agentSkills,
  signal: t.reports.signals,
  issue: t.reports.issues,
  docs_mode: t.orderDocs,
  pay_kind: t.reports.payKinds,
  match: t.reports.payMatches,
  pay_state: t.reports.payStates,
};
// Колонки со словами, где пустая ячейка названа.
const BLANKS: Record<string, string> = {
  owner: t.reports.noOwner,
  product: t.reports.noProduct,
  supplier: "—",
  segment: t.reports.noSegment,
  xyz: "—",
  orders: "—",
  pay_number: "—",
  purpose: "—",
  pay_doc: "—",
};

// Текст ячейки с кодом: менеджер, источник, группа, поле карточки. Иначе — null.
function codeText(column: string, value: unknown): string | null {
  if (WORDS[column]) return WORDS[column][String(value ?? "")] ?? String(value);
  if (BLANKS[column]) return String(value || BLANKS[column]);
  if (column === "group") return groupLabel(String(value ?? ""));
  if (column === "cohort") return String(value).split("-").reverse().join(".");
  // Ставка бонуса — точная: «0,25 %» читалось как «0,3 %», и сумма с ней не сходилась (круг 117).
  if (column === "rate") return value === null ? "—" : `${plainNumber(String(value))} %`;
  if (column === "bonus_note") return value ? (t.reports.bonusNotes[String(value)] ?? "") : "";
  if (column === "onec_sum") return value === null ? "—" : null;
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
  // Обмен с 1С стоит с этого времени. Файл пересылают без экрана: оговорка идёт с ним (T62).
  onecSince: string | null = null,
): Record<string, string> {
  const labels: Record<string, string> = {
    title,
    period: dated ? t.reports.period : t.reports.onDay,
  };
  if (docs) labels.docs = `${t.reports.docs}: ${t.orderDocs[docs] ?? docs}`;
  if (onecSince) {
    const { since, now } = t.onecLate;
    labels["sheet:onec"] = `${since(formatStamp(onecSince))} ${now.reports}`;
  }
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
      // В файл уходят и строки, которых нет на экране: слова нужны всем кодам колонки, а не только
      // показанным (T62).
      const words = WORDS[column.key];
      const values = table.rows.map((row) => row[column.key]);
      for (const value of [...values, ...(words ? Object.keys(words) : [null])]) {
        // Подпись нужна, только если текст экрана отличается от значения.
        const raw = String(value ?? "");
        const text = codeText(column.key, value);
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

// Пустая ячейка: у итога бонуса нет ни базы, ни ставки, у строки нет пометки. На телефоне, где
// строка — карточка, такие подписи не пишем (T62, круг 116). Прочерк в других отчётах значит «нет
// данных» и остаётся.
export function blankCell(table: string, value: unknown): boolean {
  return value === "" || (value === null && table === "bonus");
}
