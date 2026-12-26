// Раздел «Сайт» (W05): типы ответа сервера и чистые функции экрана.

import { cleanNumber, formatPack, formatQty } from "./format";
import { t } from "./strings";
import type { PriceKind } from "./types";

export type SiteProduct = {
  id: string;
  cat: string;
  name: string;
  short: string;
  note: string;
  pack: string;
  kg: number | string | null;
  price: number | string | null;
  hex: string;
  mat: string;
  photo: string;
  hidden: boolean;
  crm: number | null;
};

export type SiteCat = { id: string; name: string; band: string; flow: string };

export type SiteGroup = { name: string; ids: string[] };

export type SiteTask = {
  id: string;
  title: string;
  short: string;
  cap: string;
  what: string;
  base: string;
  hex: string;
  scene: string;
  groups: SiteGroup[];
};

export type SiteContent = {
  layout: string;
  contacts: Record<string, string>;
  company: Record<string, string>;
  texts: Record<string, string>;
  cats: SiteCat[];
  products: SiteProduct[];
  tasks: SiteTask[];
  hits: string[];
};

export type SiteProblem = { path: string; code: string };

export type SiteField = { key: string; max: number; kind: string };

export type SiteTextField = { key: string; max: number; format: string; layouts: string[] };

export type SiteSchema = {
  layouts: string[];
  contacts: SiteField[];
  company: SiteField[];
  texts: SiteTextField[];
  materials: string[];
  flows: string[];
  scenes: string[];
  limits: Record<string, number>;
  product_text: Record<string, number>;
  cat_text: Record<string, number>;
  task_text: Record<string, number>;
  group_name: number;
};

export type SiteVersion = { id: number; number: number; note: string; at: string; by: string };

// Цена товара на сайте и цена, которая ушла бы сейчас.
export type SitePriceMove = { name: string; site: number | null; now: number | null };

export type SiteState = {
  url: string;
  key_set: boolean;
  price_type_id: number | null;
  price_types: { id: number; name: string }[];
  foreign_types?: PriceKind[]; // не в тенге: на сайт не идут (D-353)
  bare_types?: string[]; // без НДС: сайт о НДС не говорит (D-354)
  draft: SiteContent;
  problems: SiteProblem[];
  unpublished: string[];
  // Цены 1С, которые изменились после публикации: на сайте стоят прежние (T62, круг 81).
  prices_moved?: SitePriceMove[];
  draft_at: string | null;
  draft_by: string;
  draft_by_agent: boolean;
  version: SiteVersion | null;
  versions: SiteVersion[];
  pushed_at: string | null;
  push_error: string;
  leads_at: string | null;
  leads_error: string;
  can_publish: boolean;
  can_settings: boolean;
  photos: string[];
  // Товары 1С, с которыми связаны товары черновика: имя и цена по номеру.
  crm: Record<string, SiteCatalogItem>;
  schema: SiteSchema;
};

export type SiteChange = { path: string; old: unknown; new: unknown };

export type SiteAsk = {
  id: number;
  text: string;
  say: string;
  changes: SiteChange[];
  state: string;
  at: string;
  by: string;
};

export type SiteAskAnswer = { ask: SiteAsk; problems: SiteProblem[]; state: SiteState };

export type SiteLead = {
  id: number;
  at: string;
  name: string;
  phone: string;
  company: string;
  comment: string;
  items: { id: string; name: string; qty: number; pack?: string; kg?: number | null }[];
  client_id: number | null;
  client: string;
  deal_id: number | null;
  problem: string;
};

// Товар 1С: price — цена за кг для сайта, own — цена 1С за её единицу unit.
export type SiteCatalogItem = {
  id: number;
  name: string;
  unit: string;
  pack_size: string | null;
  pack_unit: string;
  price: string | null;
  own: string | null;
};

export type SitePreview = Record<string, string>;

const s = t.site;

// Ошибки по пути поля: форма показывает текст ошибки под полем.
export function problemMap(problems: SiteProblem[]): Map<string, string> {
  const found = new Map<string, string>();
  for (const row of problems) if (!found.has(row.path)) found.set(row.path, row.code);
  return found;
}

export function fieldProblemText(code: string | undefined): string {
  return code ? (s.problems[code] ?? code) : "";
}

// Путь ошибки словами: «Товары: Повидло: Цена». Список ошибок над формой.
export function pathLabel(path: string, draft: SiteContent): string {
  const [part, ...rest] = path.split(".");
  const head = s.parts[part] ?? part;
  if (part === "contacts") return `${head}: ${t.siteContacts[rest.join(".")] ?? rest.join(".")}`;
  if (part === "company") return `${head}: ${t.siteCompany[rest.join(".")] ?? rest.join(".")}`;
  if (part === "texts") return `${head}: ${t.siteTexts[rest.join(".")] ?? rest.join(".")}`;
  if (part === "products" || part === "cats" || part === "tasks") {
    const index = Number(rest[0]);
    const rows: { id: string; name?: string; title?: string }[] = draft[part];
    const row = Number.isInteger(index) ? rows[index] : undefined;
    const name = row ? row.name || row.title || row.id : "";
    const field = rest.slice(1);
    const label = field[0] === "groups" ? s.groupName : (s.fields[field[0]] ?? field[0]);
    return [head, name, field.length ? label : ""].filter(Boolean).join(": ");
  }
  return head;
}

// Тексты страниц по макетам: оба макета, только «Палитра», только «По задаче».
export function textGroups(fields: SiteTextField[]): { key: string; fields: SiteTextField[] }[] {
  const both = fields.filter((field) => field.layouts.length > 1);
  const palette = fields.filter((f) => f.layouts.length === 1 && f.layouts[0] === "palette");
  const task = fields.filter((f) => f.layouts.length === 1 && f.layouts[0] === "task");
  return [
    { key: "both", fields: both },
    { key: "palette", fields: palette },
    { key: "task", fields: task },
  ].filter((group) => group.fields.length > 0);
}

// Тексту длиннее 40 знаков поле в 1 строку показывает только начало: он правится в 2 строки.
const LINE_MAX = 40;
export function textRows(field: Pick<SiteTextField, "format" | "max">): number | undefined {
  if (field.format === "br" || field.format === "lines") return 3;
  return field.max > LINE_MAX ? 2 : undefined;
}

// Текст, который сайт ставит в 1 строку: Enter и вставка с переносом дают пробел.
export const oneLine = (text: string) => text.replace(/\s*[\r\n]+\s*/g, " ");

// Код новой записи: основа и номер, которого ещё нет.
export function uniqueId(base: string, taken: string[]): string {
  const used = new Set(taken);
  for (let number = 1; ; number += 1) {
    const id = `${base}-${number}`;
    if (!used.has(id)) return id;
  }
}

export function newProduct(draft: SiteContent): SiteProduct {
  return {
    id: uniqueId(
      "item",
      draft.products.map((row) => row.id),
    ),
    cat: draft.cats[0]?.id ?? "",
    name: "",
    short: "",
    note: "",
    pack: "",
    kg: null,
    price: null,
    hex: "#8a6a4a",
    mat: "paste",
    photo: "",
    hidden: true,
    crm: null,
  };
}

export function newCat(draft: SiteContent): SiteCat {
  return {
    id: uniqueId(
      "group",
      draft.cats.map((row) => row.id),
    ),
    name: "",
    band: draft.products[0]?.id ?? "",
    flow: "dust",
  };
}

export function newTask(draft: SiteContent): SiteTask {
  return {
    id: uniqueId(
      "task",
      draft.tasks.map((row) => row.id),
    ),
    title: "",
    short: "",
    cap: "",
    what: "",
    base: "",
    hex: "#8a6a4a",
    scene: "",
    groups: [{ name: "", ids: [] }],
  };
}

// Картинка товара для экрана CRM: малая копия фото из CRM. Фото сайта — образец цвета.
export function photoSrc(photo: string): string | null {
  const found = /^\/m\/([a-f0-9]{32})$/.exec(photo);
  return found ? `/api/v1/site/photos/${found[1]}` : null;
}

export function priceText(price: number | string | null): string {
  if (price === null || price === "") return s.noPrice;
  const value = Number(price);
  return Number.isFinite(value) ? `${value.toLocaleString("ru-RU")} ₸` : String(price);
}

// «Мак: на сайте 1 390 ₸, теперь 1 500 ₸». Первые 3 товара, остальные — числом.
const MOVES_SHOWN = 3;
export function movesText(rows: SitePriceMove[]): string {
  const shown = rows
    .slice(0, MOVES_SHOWN)
    .map((row) => s.priceMove(row.name, priceText(row.site), priceText(row.now)));
  const rest = rows.length - MOVES_SHOWN;
  return `${[...shown, ...(rest > 0 ? [s.priceMovesMore(rest)] : [])].join("; ")}.`;
}

// Цена товара 1С в списке поиска: за кг, как на сайте. Веса тары нет — цена 1С за её единицу.
export function goodsPrice(item: SiteCatalogItem): string {
  if (item.price) return s.perKg(priceText(item.price));
  return item.own ? s.perUnit(priceText(item.own), item.unit) : s.noCost;
}

// Товар заявки: «Глазурь × 2 (мешок 25 кг)». Без тары не видно, 2 чего просит клиент.
export function leadItem(item: SiteLead["items"][number]): string {
  const tare = [item.pack, item.kg && formatQty(String(item.kg), "кг")].filter(Boolean).join(" ");
  return `${item.name}\u00a0×\u00a0${item.qty}${tare && ` (${tare})`}`;
}

// Откуда цена связанного товара и что уйдёт на сайт: пояснение под полем цены.
export function linkNote(item: SiteCatalogItem): string {
  if (!item.own) return s.crmNoPrice;
  const own = s.perUnit(priceText(item.own), item.unit);
  if (!item.price) return s.crmNotKg(own);
  return item.price === item.own
    ? s.crmPrice
    : s.crmPerKg(own, formatPack(item.pack_size, item.pack_unit));
}

// Значение правки агента словами: текст, число или запись товара.
export function changeValue(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "string") return value || "—";
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  if (Array.isArray(value)) return value.map(changeValue).join(", ");
  if (typeof value === "object") {
    const row = value as { name?: string; title?: string; id?: string };
    return row.name || row.title || row.id || "…";
  }
  return "…";
}

// Путь правки агента словами: «Контакты: Телефон», «Товары: apple: Описание».
export function changeLabel(path: string): string {
  const [part, ...rest] = path.split(".");
  const head = s.parts[part] ?? part;
  if (!rest.length) return head;
  if (part === "contacts") return `${head}: ${t.siteContacts[rest.join(".")] ?? rest.join(".")}`;
  if (part === "company") return `${head}: ${t.siteCompany[rest.join(".")] ?? rest.join(".")}`;
  if (part === "texts") return `${head}: ${t.siteTexts[rest.join(".")] ?? rest.join(".")}`;
  const field = rest[1] ? (s.fields[rest[1]] ?? rest[1]) : "";
  return [head, rest[0], field].filter(Boolean).join(": ");
}

// Число из поля формы: пустое поле — null, остальное проверяет сервер.
export function numberField(value: string, clean = cleanNumber): number | string | null {
  const text = value.trim();
  if (!text) return null;
  const found = Number(clean(text));
  return Number.isFinite(found) ? found : text;
}

// Подписи галочек товаров: короткое имя. 2 товара с 1 коротким именем названы полностью (T62).
export function pickLabels(
  products: readonly { id: string; name: string; short: string }[],
): Map<string, string> {
  const times = new Map<string, number>();
  for (const { short } of products) times.set(short, (times.get(short) ?? 0) + 1);
  return new Map(
    products.map(({ id, name, short }) => [
      id,
      short && times.get(short) === 1 ? short : name || short || id,
    ]),
  );
}

// Убрать строку черновика и вернуть её на прежнее место (T62, круг 121).
export const cutAt = <Row>(rows: Row[], at: number) => rows.filter((_, place) => place !== at);
export const putAt = <Row>(rows: Row[], at: number, row: Row) => [
  ...rows.slice(0, at),
  row,
  ...rows.slice(at),
];

const eachGroup = (
  tasks: SiteTask[],
  turn: (ids: string[], task: number, group: number) => string[],
) =>
  tasks.map((task, at) => ({
    ...task,
    groups: task.groups.map((group, place) => ({ ...group, ids: turn(group.ids, at, place) })),
  }));

// Товар уходит с сайта вместе с отметками в хитах и подборках. Без товара галочки нет: отметка
// оставалась, сайт не публиковался, и снять её было нечем.
export function withoutProduct(draft: SiteContent, at: number): SiteContent {
  const { id } = draft.products[at];
  const drop = (ids: string[]) => ids.filter((one) => one !== id);
  return {
    ...draft,
    products: cutAt(draft.products, at),
    hits: drop(draft.hits),
    tasks: eachGroup(draft.tasks, drop),
  };
}

// Возврат товара: was — черновик до удаления, now — черновик со всеми правками после него.
export function withProduct(now: SiteContent, was: SiteContent, at: number): SiteContent {
  const product = was.products[at];
  const mark = (ids: string[], before: string[]) => {
    const place = before.indexOf(product.id);
    return place < 0 || ids.includes(product.id) ? ids : putAt(ids, place, product.id);
  };
  return {
    ...now,
    products: putAt(now.products, at, product),
    hits: mark(now.hits, was.hits),
    tasks: eachGroup(now.tasks, (ids, task, group) =>
      mark(ids, was.tasks[task]?.groups[group]?.ids ?? []),
    ),
  };
}
