// Порядок каркаса (S62, D-110): колонка разделов и заголовок страницы.
import type { SectionViews } from "./nav";

// Разделы управления: на компьютере они уходят в 1 пункт «Управление», если их 2 и больше.
// Так колонка разделов помещается в экран 1280×720 без прокрутки.
export const ADMIN_SECTIONS = ["agent", "console", "access", "audit"];

export function railGroups(menu: string[]): { main: string[]; admin: string[] } {
  const admin = menu.filter((code) => ADMIN_SECTIONS.includes(code));
  if (admin.length < 2) return { main: menu, admin: [] };
  return { main: menu.filter((code) => !admin.includes(code)), admin };
}

// Заголовок страницы: выбранное представление раздела, иначе имя раздела.
// Имя раздела уже стоит в колонке разделов и над представлениями: 3-й раз оно не нужно.
export function pageTitle(views: SectionViews | null, section: string): string {
  const current = views?.items.find((item) => item.key === views.current);
  return current?.label ?? section;
}

// Разделы — рабочие места: страница во всю высоту, без карточки в карточке (S62).
export const WORKSPACE_SECTIONS = ["chat"];

export function pageClass(section: string): string {
  return WORKSPACE_SECTIONS.includes(section) ? "page workspace" : "page surface";
}
