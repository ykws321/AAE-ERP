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

// Разделы, где рождаются записи группы. Черновики агента менеджер решает в «Сообщениях».
const AUDIT_HOMES: Record<string, string[]> = {
  sales: ["clients", "campaigns", "samples", "claims", "site"],
  orders: ["orders", "payments", "stock"],
  chat: ["chat"],
  agent: ["agent", "chat"],
  catalog: ["products", "prices", "documents", "catalog_queue"],
};

// Представления журнала по меню роли (T62): кассир не видит «Агента» и «Сообщения» — своих
// записей там у него не бывает. Раздел «Доступы» есть у тех, кто читает чужие записи: им — все.
export function auditViews(menu: string[]): string[] {
  return Object.keys(AUDIT_GROUPS).filter((key) => {
    const homes = AUDIT_HOMES[key];
    return !homes || menu.includes("access") || homes.some((code) => menu.includes(code));
  });
}

// Объект записи: «Заказ № 12». Вид без подписи остаётся кодом.
export function objectText(row: Pick<AuditRow, "object_type" | "object_id">): string {
  if (!row.object_type) return "";
  return t.audit.object(t.auditObjects[row.object_type] ?? row.object_type, row.object_id);
}

// Что открыть из записи: заказ, клиент или диалог (T62). Право проверяет сервер.
const TARGETS: Record<string, "order" | "client" | "dialog"> = {
  "orders.order": "order",
  "clients.client": "client",
  "channels.dialog": "dialog",
};

export function objectTarget(
  row: Pick<AuditRow, "object_type" | "object_id">,
): ["order" | "client" | "dialog", number] | null {
  const kind = TARGETS[row.object_type];
  const id = Number(row.object_id);
  return kind && Number.isInteger(id) && id > 0 ? [kind, id] : null;
}

// Поля, где журнал хранит код из списка, а не текст человека.
const CODED = new Set(
  "role stage from to before after state status kind funnel source reason outcome decision result method function circle segment trigger".split(
    " ",
  ),
);
// Код читается по модулю записи: «return» — воронка у сделок и событие запуска у цепочек.
const WORDS: Record<string, Record<string, string>[]> = {
  account: [t.roles],
  access: [t.roles],
  user: [t.roles],
  agent: [
    t.draftReasons,
    t.agentFunctions,
    t.agentCircles,
    t.agentStates,
    t.lessonStates,
    t.factStates,
  ],
  campaigns: [
    t.campaigns.chainTriggers,
    t.campaigns.status,
    t.campaigns.segments,
    t.campaigns.autoKinds,
  ],
  chat: [t.chatStates, t.chatKinds],
  claims: [t.claims.status, t.claims.decisions],
  clients: [t.clientStatus],
  deals: [t.dealStages, t.dealFunnels, t.dealSources, t.dealReasons, t.dealOutcomes],
  demand: [t.demand.reasons, t.demand.pairKinds],
  library: [t.libraryKinds],
  orders: [t.orderStages, t.orderFileKinds],
  payments: [t.payments.states, t.payments.methods],
  prospects: [t.prospects.states, t.prospects.reasons],
  samples: [t.samples.status, t.samples.results],
};

// Подробность записи: код — словом из списков CRM. Незнакомый код остаётся кодом.
export function detailText(action: string, key: string, item: unknown): string {
  if (typeof item === "string" && CODED.has(key)) {
    const lists = WORDS[action.split(".")[0]] ?? [];
    const found = lists.find((list) => Object.hasOwn(list, item));
    if (found) return found[item];
  }
  return fieldValue(item);
}

// Значение подробностей словами (T62): «да» и «нет», список через запятую, пустое — «—».
// Вложенные данные остаются записью как есть: журнал ничего не прячет.
export function fieldValue(item: unknown): string {
  if (item === null || item === undefined || item === "") return "—";
  if (typeof item === "boolean") return item ? t.audit.yes : t.audit.no;
  if (Array.isArray(item) && item.every((part) => typeof part !== "object")) {
    return item.length ? item.map(fieldValue).join(", ") : "—";
  }
  return typeof item === "object" ? JSON.stringify(item) : String(item);
}

// Почему записей нет. Начало позже конца — это не «событий не было» (T62).
export function emptyHint(from: string, to: string, filtered: boolean): string | undefined {
  if (to && from > to) return t.audit.reversed;
  return filtered ? t.audit.emptyHint : undefined;
}
