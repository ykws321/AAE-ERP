// Журнал действий: группы модулей для представлений и подпись объекта записи.
import { t } from "./strings";
import type { AuditRow } from "./types";

// Представление = группа модулей журнала. Пустая группа — все действия.
export const AUDIT_GROUPS: Record<string, string> = {
  all: "",
  // Выгрузка списков — право высокого риска: её видно рядом с входом и доступами.
  access: "auth,account,access,user,console,reports,telegram,summary",
  sales: "clients,deals,campaigns,samples,claims,plans,prospects,site",
  // Лист ожидания и упущенный спрос (S35), проверка оплат (T32) — рядом с заказами.
  orders: "orders,demand,payments",
  chat: "chat",
  agent: "agent",
  catalog: "prices,catalog,library,onec",
};

// Объект записи: «Заказ № 12». Вид без подписи остаётся кодом.
export function objectText(row: Pick<AuditRow, "object_type" | "object_id">): string {
  if (!row.object_type) return "";
  return t.audit.object(t.auditObjects[row.object_type] ?? row.object_type, row.object_id);
}
