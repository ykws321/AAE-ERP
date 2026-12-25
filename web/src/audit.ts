// Журнал действий: группы модулей для представлений и подпись объекта записи.
import {
  DOT,
  fold,
  formatDate,
  formatDecimal,
  formatMoney,
  plainNumber,
  formatPhone,
  monthName,
} from "./format";
import { stageName, stageWords, termText } from "./deals";
import { t } from "./strings";
import type { AuditPerson, AuditRow } from "./types";

// Представление = группа модулей журнала. Пустая группа — все действия.
export const AUDIT_GROUPS: Record<string, string> = {
  all: "",
  // Выгрузка списков — право высокого риска: её видно рядом с входом и доступами.
  access: "auth,account,access,user,console,reports,telegram,summary,alerts",
  sales: "clients,deals,campaigns,samples,claims,plans,prospects,site",
  // Лист ожидания и упущенный спрос (S35), проверка оплат (T32) — рядом с заказами.
  orders: "orders,demand,payments",
  chat: "chat",
  agent: "agent",
  catalog: "prices,catalog,library",
  // Обмен идёт каждые 5 минут: среди действий людей он закрывал всё (T62).
  onec: "onec",
};

// Разделы, где рождаются записи группы. Черновики агента менеджер решает в «Сообщениях».
const AUDIT_HOMES: Record<string, string[]> = {
  sales: ["clients", "campaigns", "samples", "claims", "site"],
  orders: ["orders", "payments", "stock"],
  chat: ["chat"],
  agent: ["agent", "chat"],
  catalog: ["products", "prices", "documents", "catalog_queue"],
  // Обмен — запись системы. Чужие записи читают директор и владелец.
  onec: [],
};

// Представления журнала по меню роли (T62): кассир не видит «Агента» и «Сообщения» — своих
// записей там у него не бывает. Раздел «Доступы» есть у тех, кто читает чужие записи: им — все.
export function auditViews(menu: string[]): string[] {
  return Object.keys(AUDIT_GROUPS).filter((key) => {
    const homes = AUDIT_HOMES[key];
    return !homes || menu.includes("access") || homes.some((code) => menu.includes(code));
  });
}

// Номера этих записей человек видит на экранах. Номер клиента или сделки ему ничего не говорит.
const NUMBERED = new Set(["orders.order", "claims.claim", "samples.samplerequest"]);

// Задание коннектору: его номер похож на номер документа 1С, а это не он. Запись называет заказ
// или клиента, для которого документ.
const ONEC = new Set(["onec.writetask", "onec.acttask"]);
type Asked = Pick<AuditRow, "object_type" | "object_id" | "object_name"> &
  Partial<Pick<AuditRow, "data" | "names">>;

function askedFor(row: Asked): string {
  const order = row.data?.order;
  if (order) return t.audit.object(t.auditObjects["orders.order"], String(order));
  return row.names?.client ?? "";
}

// Объект записи: «Заказ № 12 · Кафе «Арай»», «Клиент · Кафе «Арай»» (D-238). Имени нет — номер.
// Вид без подписи остаётся кодом.
export function objectText(row: Asked): string {
  if (!row.object_type) return "";
  const kind = t.auditObjects[row.object_type] ?? row.object_type;
  if (ONEC.has(row.object_type)) return [kind, askedFor(row)].filter(Boolean).join(DOT);
  const own = row.object_name ?? "";
  // Диалог без имени назван номером: пишем его так же, как в «Сообщениях». Столбец узкий, а
  // последние цифры номера не уходят на новую строку.
  const name = /^\+7\d{10}$/.test(own) ? formatPhone(own).replaceAll(" ", "\u00a0") : own;
  if (name && !NUMBERED.has(row.object_type)) return `${kind}${DOT}${name}`;
  return [t.audit.object(kind, row.object_id), name].filter(Boolean).join(DOT);
}

// Коды действий, чьи подписи содержат все слова запроса: «вход» → auth.login (D-238). Подписи
// знает только экран, поэтому коды уходят в запрос. 1 буква подходит почти всем — не ищем.
export function actionCodes(text: string, group: string): string {
  const words = fold(text).split(/\s+/).filter(Boolean);
  if (words.join("").length < 2) return "";
  const modules = AUDIT_GROUPS[group] ? AUDIT_GROUPS[group].split(",") : null;
  return Object.entries(t.auditActions)
    .filter(([code]) => !modules || modules.includes(code.split(".")[0]))
    .filter(([, label]) => words.every((word) => fold(label).includes(word)))
    .map(([code]) => code)
    .join(",");
}

// Сотрудник в фильтре: имя, как в строке журнала. 2 тёзки или смена почты — ещё и почта.
export function personText(person: AuditPerson, all: AuditPerson[]): string {
  const twins = all.filter((other) => other.name === person.name).length > 1;
  return twins && person.name !== person.email
    ? `${person.name}${DOT}${person.email}`
    : person.name;
}

// Что открыть из записи: заказ, клиент или диалог (T62). Право проверяет сервер.
const TARGETS: Record<string, "order" | "client" | "dialog"> = {
  "orders.order": "order",
  "clients.client": "client",
  "channels.dialog": "dialog",
};

// Подпись ссылки: из записи о документе 1С открывается заказ или клиент, а не документ.
export function targetText(row: Asked): string {
  return (ONEC.has(row.object_type) && askedFor(row)) || objectText(row);
}

export function objectTarget(
  row: Pick<AuditRow, "object_type" | "object_id"> & Partial<Pick<AuditRow, "data">>,
): ["order" | "client" | "dialog", number] | null {
  const onec = ONEC.has(row.object_type);
  const kind = onec ? (row.data?.order ? "order" : "client") : TARGETS[row.object_type];
  const id = Number(onec ? (row.data?.order ?? row.data?.client) : row.object_id);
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
  auth: [t.auditLogin],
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
    t.auditDrafts,
  ],
  campaigns: [
    t.campaigns.chainTriggers,
    t.campaigns.status,
    t.campaigns.segments,
    t.campaigns.autoKinds,
  ],
  chat: [t.chatStates, t.chatKinds],
  claims: [t.claims.status, t.claims.decisions, t.claims.sources],
  clients: [t.clientStatus],
  deals: [t.dealStages, t.dealFunnels, t.dealSources, t.dealReasons, t.dealOutcomes, stageWords],
  demand: [t.demand.reasons, t.demand.pairKinds, t.waits.ends],
  library: [t.libraryKinds],
  orders: [t.orderStages, t.orderFileKinds, t.orderCancel, t.auditPaid],
  payments: [t.payments.states, t.payments.methods],
  prospects: [t.prospects.states, t.prospects.reasons],
  samples: [t.samples.status, t.samples.results],
};

// Поля, где код значит 1 и то же в любом модуле.
const KEY_WORDS: Record<string, Record<string, string>[]> = {
  fields: [t.auditFieldNames, t.dealFacts],
  checks: [t.auditChecks],
  signals: [t.auditSignals],
  reasons: [t.pairReasons],
  by: [t.auditBy],
  metrics: [t.summary.metrics],
  panel: [t.reportPanels],
  parts: [t.site.parts],
  error: [t.errors],
  problem: [t.errors],
  lead_rule: [t.chatRules],
  docs: [t.orderDocs, t.termsDocs],
  way: [t.orderWays],
  topic: [t.lessonTopics],
  effort: [t.agent.efforts],
  factor: [t.auditLogin],
  format: [t.auditFormats],
  base: [t.console.onec.bases],
  skill: [t.agentSkills],
  review: [t.agentReviews],
  mode: [t.auditModes],
  provider: [t.auditProviders],
  supply: [t.demand.supplyAnswers, t.waits.answerOff],
  // Задача этапа не имеет своих слов: сервер называет её кодом «воронка_этап».
  task: [t.dealTasks],
};
// Поля, где слово зависит от модуля: «name» — ключ консоли, а у клиента это его имя.
const PLACE_WORDS: Record<string, Record<string, string>[]> = {
  "console.name": [t.secretNames],
  "access.code": [t.menu, t.rightNames],
  "chat.mode": [t.chatModes],
  "site.layout": [
    Object.fromEntries(Object.entries(t.site.layouts).map(([code, item]) => [code, item.name])),
  ],
  "agent.status": [t.agentRuns],
};
const MONEY = new Set(["total", "sum", "credit_limit"]);
const SPANS = new Set(["hours", "mailing_pause"]); // «от» и «до» 1 настройки
const WEEK = new Set(["send_days", "work_days"]); // дни недели цифрами: «12345»
const AMOUNTS = new Set(["free", "quantity", "left"]);
const QUANTITY = /^-?\d+\.\d{3}$/; // «50.000» — это 50: количество хранит 3 знака
const DAY = /^\d{4}-\d{2}-\d{2}$/;

function word(action: string, key: string, code: string): string | undefined {
  const module = action.split(".")[0];
  const lists = [
    ...(PLACE_WORDS[`${module}.${key}`] ?? []),
    ...(KEY_WORDS[key] ?? []),
    ...(CODED.has(key) ? (WORDS[module] ?? []) : []),
  ];
  return lists.find((list) => Object.hasOwn(list, code))?.[code];
}

// Поля записи по порядку чтения. База отдаёт их по длине имени: «Стало» шло раньше «Было».
const FIRST = new Set(["before", "was", "old", "from", "start"]);
export function detailRows(data: object | null): [string, unknown][] {
  const rows = Object.entries(data ?? {});
  return [...rows.filter(([key]) => FIRST.has(key)), ...rows.filter(([key]) => !FIRST.has(key))];
}

// Подпись поля. «on» у ритма клиента — день, у остальных — «да» и «нет». «skipped» у обмена
// с 1С — «данные те же», у повтора заказа — сколько строк не вошло.
export function detailLabel(key: string, item: unknown, action = ""): string {
  if (key === "skipped" && item === true) return t.audit.unchanged;
  const place = t.auditPlaces[`${action.split(".")[0]}.${key}`];
  if (place) return place;
  // «Настройки воронок»: ключ несёт воронку и этап — «stage:growth:offer», — или параметр ритма.
  const [kind, first, stage] = key.split(":");
  if (kind === "stage" && stage)
    return t.funnelSettings.termOf(t.dealFunnels[first] ?? first, stageName(first, stage));
  if (kind === "rhythm" && first) return t.rhythmFields[first] ?? first;
  const name = key === "on" && typeof item === "string" ? "day" : key;
  return t.auditFields[name] ?? name;
}

// Подробность записи словами (D-238): код — из списков CRM, день и сумма — как на экранах.
// Незнакомый код остаётся кодом: журнал ничего не прячет.
export function detailText(
  action: string,
  key: string,
  item: unknown,
  names: Record<string, string> = {},
  path = key,
): string {
  if (Object.hasOwn(names, path)) return word(action, key, names[path]) ?? names[path];
  // Срок этапа журнал хранит в минутах: 7200 — это «5 дн.», пусто — «без срока».
  if (path.startsWith("stage:") && (item === null || typeof item === "number"))
    return termText(item);
  if (SPANS.has(key) && Array.isArray(item) && item.length === 2) return item.join("–");
  // Ссылки оплат 1С человеку не говорят ничего: важно, сколько оплат.
  if (key === "payments" && Array.isArray(item)) return String(item.length);
  if (Array.isArray(item) && item.length > 0) {
    return item.map((part) => detailText(action, key, part)).join(", ");
  }
  if (typeof item === "object" && item !== null && !Array.isArray(item)) {
    const parts = detailRows(item).map(([inner, value]) =>
      t.audit.part(
        detailLabel(inner, value, action),
        detailText(action, inner, value, names, `${path}.${inner}`),
      ),
    );
    return parts.join("; ") || "—";
  }
  if (typeof item === "string") {
    const known = word(action, key, item);
    if (known) return known;
    if (WEEK.has(key) && /^[1-7]+$/.test(item))
      return [...item].map((day) => t.chat.weekDays[Number(day) - 1]).join(", ");
    if (path.startsWith("rhythm:") && Number(item)) return formatDecimal(Number(item), 1);
    if (DAY.test(item)) return key === "month" ? monthName(item) : formatDate(item);
    if (MONEY.has(key) && /^-?\d+(\.\d+)?$/.test(item)) return `${formatMoney(item)}\u00a0₸`;
    if (QUANTITY.test(item) || AMOUNTS.has(key)) return plainNumber(item);
  }
  if (typeof item === "number") {
    if (key === "size" && !action.startsWith("campaigns.")) return t.chat.size(item);
    if (!Number.isInteger(item)) return formatDecimal(item, 2);
  }
  return fieldValue(item);
}

// Простое значение словами (T62): «да» и «нет», пустое — «—».
export function fieldValue(item: unknown): string {
  if (item === null || item === undefined || item === "") return "—";
  if (typeof item === "boolean") return item ? t.audit.yes : t.audit.no;
  return Array.isArray(item) ? "—" : String(item);
}

// Почему записей нет. Начало позже конца — это не «событий не было» (T62).
export function emptyHint(from: string, to: string, filtered: boolean): string | undefined {
  if (to && from > to) return t.audit.reversed;
  return filtered ? t.audit.emptyHint : undefined;
}
