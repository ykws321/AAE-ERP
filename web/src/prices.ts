// Раздел «Прайс» (S34): чистые функции экрана. Сервер собирает прайс, экран показывает его.
import { formatMoney } from "./format";
import { t } from "./strings";
import type { PriceKind, PriceRow, PriceSetup, PriceSpec } from "./types";

export const PRICE_COLUMNS = ["code", "article", "pack", "unit", "period"];
export const MAX_PRICE_TYPES = 3;
const MARKS: Record<string, string> = { KZT: "₸", RUB: "₽", USD: "$", EUR: "€" };

// Состав прайса по умолчанию: первый тип цен 1С, фасовка и единица, товары без цены скрыты.
export function emptySpec(setup: PriceSetup | null): PriceSpec {
  return {
    industries: [],
    with_related: true,
    groups: [],
    added: [],
    removed: [],
    price_types: setup?.price_types.length ? [setup.price_types[0].id] : [],
    columns: ["pack", "unit"],
    hide_empty: true,
    sort: "group",
    note: "",
    discount: "0",
  };
}

// Шаблон из базы может не иметь новых полей: поля по умолчанию закрывают пропуски.
export function specFrom(saved: Partial<PriceSpec>, setup: PriceSetup | null): PriceSpec {
  return { ...emptySpec(setup), ...saved };
}

// Сумма со знаком валюты: «12 500 ₸». 1С отдаёт код валюты, человек читает знак.
export function moneyIn(value: string, currency: string): string {
  const mark = MARKS[currency] ?? currency;
  return mark ? `${formatMoney(value)}\u00a0${mark}` : formatMoney(value);
}

// Цена строки: «12 500 ₸» или «по запросу».
export function priceText(value: string | null, kind: PriceKind): string {
  return value === null ? t.prices.noPrice : moneyIn(value, kind.currency);
}

// Почему товар в прайсе: «рубрика: Кондитерское производство».
export function reasonText(row: PriceRow): string {
  const why = t.priceReasons[row.why] ?? row.why;
  return row.industries.length > 0 && row.why !== "added"
    ? `${why}: ${row.industries.join(", ")}`
    : why;
}

// Строки по рубрикам, как в файле. Порядок «по алфавиту» — 1 раздел без заголовка.
export function sections(rows: PriceRow[], sort: string): { name: string; rows: PriceRow[] }[] {
  if (sort === "name") return [{ name: "", rows }];
  const result: { name: string; rows: PriceRow[] }[] = [];
  for (const row of rows) {
    const name = row.group || t.prices.noGroup;
    const last = result[result.length - 1];
    if (last && last.name === name) last.rows.push(row);
    else result.push({ name, rows: [row] });
  }
  return result;
}

// Тип цены включается и выключается. Больше 3 типов прайс не берёт, последний тип не снимается.
export function toggleType(ids: number[], id: number): number[] {
  if (ids.includes(id)) return ids.length > 1 ? ids.filter((item) => item !== id) : ids;
  return ids.length >= MAX_PRICE_TYPES ? ids : [...ids, id];
}

// Колонки в порядке файла.
export function toggleColumn(columns: string[], name: string): string[] {
  const next = columns.includes(name)
    ? columns.filter((item) => item !== name)
    : [...columns, name];
  return PRICE_COLUMNS.filter((item) => next.includes(item));
}

// Товар убран из прайса: он уходит из «добавлен вручную» и попадает в «убран».
export function removeProduct(spec: PriceSpec, id: number): PriceSpec {
  return {
    ...spec,
    added: spec.added.filter((item) => item !== id),
    removed: spec.removed.includes(id) ? spec.removed : [...spec.removed, id],
  };
}

export function addProduct(spec: PriceSpec, id: number): PriceSpec {
  return {
    ...spec,
    added: spec.added.includes(id) ? spec.added : [...spec.added, id],
    removed: spec.removed.filter((item) => item !== id),
  };
}

// Скидка из поля ввода: «7,5» → «7.5». Пустое поле — 0.
export function discountValue(text: string): string {
  const clean = text.trim().replace(",", ".");
  return clean === "" ? "0" : clean;
}

// Цвет значка отправки: прочитан и доставлен — зелёный, ошибка — красный.
export function stateBadge(state: string): string {
  if (state === "read" || state === "delivered") return "state-working";
  if (state === "failed" || state === "deleted" || state === "gone") return "state-failed";
  return "";
}

// Файл с сервера уходит в загрузки браузера под своим именем.
export function saveFile(blob: Blob, name: string): void {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = name;
  document.body.append(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

// Подсказка раздела по правам: «Отправьте» видит тот, у кого есть кнопка «Отправить клиенту».
// Права ещё не пришли — подсказки нет, чтобы текст не менялся на глазах.
export function pricesHint(setup: Pick<PriceSetup, "can_send"> | null): string | undefined {
  if (!setup) return undefined;
  return `${t.prices.hint} ${setup.can_send ? t.prices.hintSend : t.prices.hintRead}`;
}
