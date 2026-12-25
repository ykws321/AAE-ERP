// Права ролей (T37, D-172): умолчание роли и поправка руководителя.
import type { Me } from "./api";
import { t } from "./strings";

export type Right = {
  kind: "section" | "action";
  code: string;
  allowed: boolean;
  default: boolean;
  editable: boolean;
  locked: boolean;
};
export type RoleRights = { role: string; items: Right[] };

// Написать клиенту может тот, кто ведёт диалоги.
export function canWrite(me: Pick<Me, "menu" | "actions">): boolean {
  return me.menu.includes("chat") && me.actions.includes("chat.work");
}

// Права сменили, пока CRM открыта: что в меню закрыли и открыли. less — что-то убрали, и экран
// под рукой читается заново. null — права те же.
export type RightsNews = { closed: string[]; opened: string[]; less: boolean };
type Rights = Pick<Me, "menu" | "actions" | "role">;
export function rightsNews(was: Rights, now: Rights): RightsNews | null {
  const gone = (before: string[], after: string[]) =>
    before.filter((code) => !after.includes(code));
  const closed = gone(was.menu, now.menu);
  const opened = gone(now.menu, was.menu);
  const fewer = gone(was.actions, now.actions).length > 0;
  const more = gone(now.actions, was.actions).length > 0;
  if (!closed.length && !opened.length && !fewer && !more && was.role === now.role) return null;
  return { closed, opened, less: closed.length > 0 || fewer };
}

// Действия по группам: группа — начало кода до точки, в порядке первого действия группы.
export function actionGroups(items: Right[]): { group: string; items: Right[] }[] {
  const groups = new Map<string, Right[]>();
  for (const item of items) {
    if (item.kind !== "action") continue;
    const group = item.code.split(".")[0];
    groups.set(group, [...(groups.get(group) ?? []), item]);
  }
  return [...groups].map(([group, rows]) => ({ group, items: rows }));
}

// Пометки строки права: изменено руководителем; почему флажок не меняется.
export function rightNotes(item: Right): string[] {
  const notes = item.allowed !== item.default ? [t.access.rightsChanged] : [];
  if (!item.editable) notes.push(item.locked ? t.access.rightsLocked : t.access.rightsNotYours);
  return notes;
}
