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
