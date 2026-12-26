// Порядок каркаса (S62, D-110, D-166): колонка разделов, колонка представлений, окно раздела.
import type { SectionViews } from "./nav";

// Группы колонки разделов. Группа — 1 пункт с меню вместо нескольких разделов.
// «Управление» сворачивается всегда, если в нём 2 раздела и больше. Остальные группы
// сворачиваются по порядку, пока колонка не уместится в RAIL_FIT пунктов (D-166).
export const RAIL_GROUPS: { key: string; codes: string[] }[] = [
  {
    key: "goods",
    codes: ["products", "prices", "stock", "samples", "claims", "documents", "catalog_queue"],
  },
  { key: "growth", codes: ["campaigns", "site"] },
  { key: "admin", codes: ["agent", "console", "access", "audit"] },
];

// Столько пунктов колонка показывает без прокрутки на экране 1280×720.
export const RAIL_FIT = 10;

// Порядок сворачивания групп, кроме «Управления»: сначала редкие разделы.
const FOLD_ORDER = ["growth", "goods"];

export type RailEntry =
  { kind: "section"; code: string } | { kind: "group"; key: string; codes: string[] };

function build(menu: string[], folded: Set<string>): RailEntry[] {
  const entries: RailEntry[] = [];
  let admin: RailEntry | null = null;
  const placed = new Set<string>();
  for (const code of menu) {
    const group = RAIL_GROUPS.find((item) => folded.has(item.key) && item.codes.includes(code));
    if (!group) {
      entries.push({ kind: "section", code });
      continue;
    }
    if (placed.has(group.key)) continue;
    placed.add(group.key);
    const entry: RailEntry = {
      kind: "group",
      key: group.key,
      codes: menu.filter((item) => group.codes.includes(item)),
    };
    // «Управление» стоит последним, где бы ни стоял его первый раздел в меню.
    if (group.key === "admin") admin = entry;
    else entries.push(entry);
  }
  if (admin) entries.push(admin);
  return entries;
}

// Пункты колонки разделов: разделы и группы. Группа из 1 раздела — обычный пункт.
export function railEntries(menu: string[]): RailEntry[] {
  const size = (key: string) =>
    menu.filter((code) => RAIL_GROUPS.find((item) => item.key === key)?.codes.includes(code))
      .length;
  const folded = new Set<string>();
  if (size("admin") >= 2) folded.add("admin");
  let entries = build(menu, folded);
  for (const key of FOLD_ORDER) {
    if (entries.length <= RAIL_FIT) break;
    if (size(key) < 2) continue;
    folded.add(key);
    entries = build(menu, folded);
  }
  return entries;
}

// Нижнее меню телефона, окно «Все разделы»: разделы по тем же группам, что и колонка.
// Разделы вне групп идут первыми, без заголовка.
export function moreGroups(codes: string[]): { key: string; codes: string[] }[] {
  const rest = codes.filter((code) => !RAIL_GROUPS.some((group) => group.codes.includes(code)));
  const groups = RAIL_GROUPS.map((group) => ({
    key: group.key,
    codes: codes.filter((code) => group.codes.includes(code)),
  })).filter((group) => group.codes.length > 0);
  return rest.length ? [{ key: "", codes: rest }, ...groups] : groups;
}

// Заголовок страницы: выбранное представление раздела, иначе имя раздела.
// Имя раздела уже стоит в колонке разделов и над представлениями: 3-й раз оно не нужно.
export function pageTitle(views: SectionViews | null, section: string): string {
  const current = views?.items.find((item) => item.key === views.current);
  return current?.label ?? section;
}

// Разделы — рабочие места: своя колонка списка вместо колонки представлений (S62, D-166).
export const WORKSPACE_SECTIONS = ["chat"];

// Окно раздела одно на все разделы: плотная поверхность справа от колонки представлений.
// Рабочее место держит свою колонку списка на месте колонки представлений.
export function pageClass(section: string): string {
  return WORKSPACE_SECTIONS.includes(section) ? "page workspace" : "page surface";
}

// Колонка представлений стоит у каждого раздела, кроме рабочего места (D-166).
// Раздел без представлений показывает в ней только своё имя: окно раздела не сдвигается,
// когда раздел загрузил данные и поставил представления.
export function hasViewsColumn(section: string): boolean {
  return Boolean(section) && !WORKSPACE_SECTIONS.includes(section);
}

// Колонка разделов развёрнута: значки с полными именами. Выбор помнит браузер.
export const RAIL_KEY = "aae.rail.open";

export function readRailOpen(store: Pick<Storage, "getItem"> | null): boolean {
  try {
    return store?.getItem(RAIL_KEY) === "1";
  } catch {
    return false;
  }
}

export function saveRailOpen(store: Pick<Storage, "setItem"> | null, open: boolean): void {
  try {
    store?.setItem(RAIL_KEY, open ? "1" : "0");
  } catch {
    // Браузер запретил хранилище: колонка просто не запомнит выбор.
  }
}
