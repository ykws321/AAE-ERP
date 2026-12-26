// Раздел «Прайс» (S34): чистые функции экрана. Сервер собирает прайс, экран показывает его.
import { cleanNumber, formatDate, formatMoney, quoted } from "./format";
import { t } from "./strings";
import type {
  PriceKind,
  PricePreview,
  PriceRow,
  PriceSetup,
  PriceSpec,
  PriceTemplate,
} from "./types";

export const PRICE_COLUMNS = ["code", "article", "pack", "unit", "period"];
export const MAX_PRICE_TYPES = 3;
const MARKS: Record<string, string> = { KZT: "₸", RUB: "₽", USD: "$", EUR: "€" };
// Документ 1С называет валюту кодом классификатора, тип цен — буквами.
const CODES: Record<string, string> = { "": "KZT", 398: "KZT", 643: "RUB", 840: "USD", 978: "EUR" };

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

// Шаблон из базы может не иметь новых полей: поля по умолчанию закрывают пропуски. Индустрия ушла
// в архив, тип цены или группа — из 1С: на экране у них нет кнопки, и снять их было нечем, а
// сервер отказывал в просмотре. Такой шаблон не открывался (T62, круг 60).
export function specFrom(
  saved: Partial<PriceSpec>,
  setup: PriceSetup | null,
  gone: number[] = [],
): PriceSpec {
  const empty = emptySpec(setup);
  const spec = { ...empty, ...saved };
  if (!setup) return spec;
  const types = spec.price_types.filter((id) => setup.price_types.some((kind) => kind.id === id));
  return {
    ...spec,
    industries: spec.industries.filter((id) => setup.industries.some((row) => row.id === id)),
    groups: spec.groups.filter((name) => setup.groups.some((group) => group.name === name)),
    added: spec.added.filter((id) => !gone.includes(id)),
    price_types: types.length > 0 ? types : empty.price_types,
  };
}

// Сборка прайса, которую человек ещё не сохранил: другой раздел её не стирает (D-345).
type PriceBuild = {
  title: string;
  spec: PriceSpec;
  // Скидка так, как её ввели.
  discount: string;
};
export type PriceDraft = PriceBuild & {
  listId: number | null;
  // Версия шаблона, с которой началась сборка (D-236).
  seen?: string;
  // Что из этой сборки уже ушло клиенту.
  sent?: PriceBuild;
};

// Сборка с начала: шаблон или пустой прайс.
export function freshDraft(setup: PriceSetup, template: PriceTemplate | null): PriceDraft {
  const spec = template ? specFrom(template.spec, setup, template.gone_products) : emptySpec(setup);
  return {
    listId: template?.id ?? null,
    title: template?.title ?? t.prices.defaultTitle,
    spec,
    discount: Number(spec.discount) === 0 ? "" : spec.discount,
    seen: template?.updated_at,
  };
}

// Человек что-то поменял. Сервер пишет скидку «0.00» и обрезает примечание: это не правка.
export function isTouched(draft: PriceBuild, fresh: PriceBuild): boolean {
  const key = ({ title, spec, discount }: PriceBuild) =>
    JSON.stringify([
      title.trim(),
      Number(discountValue(discount)),
      { ...emptySpec(null), ...spec, note: spec.note.trim(), discount: "" },
    ]);
  return key(draft) !== key(fresh);
}

// Сколько частей шаблона экран убрал: человек проверяет прайс до отправки. Нечего сказать — "".
export function droppedText(
  saved: Partial<PriceSpec>,
  setup: PriceSetup,
  gone: number[] = [],
): string {
  const lost = <Item>(items: Item[] | undefined, known: Item[]) =>
    (items ?? []).filter((item) => !known.includes(item)).length;
  const industries = lost(saved.industries, setup.industries.map((row) => row.id)); // prettier-ignore
  const types = lost(saved.price_types, setup.price_types.map((kind) => kind.id)); // prettier-ignore
  const groups = lost(saved.groups, setup.groups.map((group) => group.name)); // prettier-ignore
  const total = industries + types + groups + gone.length;
  return total > 0 ? t.priceDropped(industries, types, groups, gone.length) : "";
}

// Сумма со знаком валюты: «12 500 ₸». 1С отдаёт код валюты, человек читает знак.
export function moneyIn(value: string, currency: string): string {
  const mark = MARKS[currency] ?? currency;
  return mark ? `${formatMoney(value)}\u00a0${mark}` : formatMoney(value);
}

// Сумма оплаты 1С: 90 $ окно заказа показывало как 90 ₸ (D-353).
export function moneyOf(value: string, code: string): string {
  return moneyIn(value, CODES[code] ?? code);
}

export function inTenge(kind: PriceKind): boolean {
  return kind.currency === "KZT" || kind.currency === "";
}

// Типы цен не в тенге: заказ, сайт, техкарта и агент их не берут (D-353). «Импорт» ($).
export function foreignText(rows: PriceKind[] | undefined): string {
  if (!rows || rows.length === 0) return "";
  const names = rows.map((row) => `${quoted(row.name)} (${MARKS[row.currency] ?? row.currency})`);
  return t.foreignTypes(names.join(", "));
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

// Галочку типа цен сейчас не сменить: выбран единственный тип или уже 3. Клик по ней молчал (T62).
export function typeLocked(ids: number[], id: number): boolean {
  return ids.includes(id) ? ids.length === 1 : ids.length >= MAX_PRICE_TYPES;
}

// Что уйдёт клиенту: «Товаров: 7 · без цены скрыто: 12 · Цены на 20.12.2026».
export function previewFacts(doc: PricePreview): string[] {
  return [
    t.prices.summary(doc.total, doc.hidden),
    doc.price_date ? t.prices.priceDate(formatDate(doc.price_date)) : "",
  ].filter(Boolean);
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
  return cleanNumber(text) || "0";
}

// Цвет значка отправки: прочитан и доставлен — зелёный, ошибка — красный.
export function stateBadge(state: string): string {
  if (state === "read" || state === "delivered") return "state-working";
  if (state === "failed" || state === "deleted" || state === "gone") return "state-failed";
  return "";
}

// Подсказка раздела по правам: «Отправьте» видит тот, у кого есть кнопка «Отправить клиенту».
// Права ещё не пришли — подсказки нет, чтобы текст не менялся на глазах.
export function pricesHint(setup: Pick<PriceSetup, "can_send"> | null): string | undefined {
  if (!setup) return undefined;
  return `${t.prices.hint} ${setup.can_send ? t.prices.hintSend : t.prices.hintRead}`;
}
