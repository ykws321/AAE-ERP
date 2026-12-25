// Общие вещи экранов сделок: справочник воронок и тексты.
import { useEffect, useState } from "react";
import { getJson } from "./api";
import { formatDate, today } from "./format";
import { t } from "./strings";
import type { Agreed, DealEvent, DealsMeta, TaskItem, WorkOf } from "./types";

let cache: { at: number; ask: Promise<DealsMeta> } | null = null;
let known: DealsMeta | null = null;
// Старше минуты — читаем заново. CRM на телефоне открыта днями: новый сотрудник в списке не
// появлялся, уволенный и ушедший в отпуск стояли до перезагрузки страницы (T62, круг 121).
const META_FRESH = 60_000;
// Справочник не пришёл: следующая попытка через 3 с.
const META_AGAIN = 3000;

// Воронки, причины, источники и сотрудники: 1 чтение в минуту на все экраны. round — экран
// обновился: список, который стоит на нём весь день, тоже читается заново.
export function useDealsMeta(round?: unknown): DealsMeta | null {
  const [meta, setMeta] = useState(known);
  const [turn, setTurn] = useState(0);
  useEffect(() => {
    let active = true;
    let timer = 0;
    if (!cache || Date.now() - cache.at >= META_FRESH)
      cache = { at: Date.now(), ask: getJson<DealsMeta>("/api/v1/deals/meta") };
    const asked = cache;
    asked.ask
      .then((data) => {
        known = data;
        if (active) setMeta(data);
      })
      .catch(() => {
        // Связь пропала: этапы и причины отказа читаем снова сами, иначе окно сделки без них.
        if (cache === asked) cache = null;
        if (active) timer = window.setTimeout(() => setTurn((value) => value + 1), META_AGAIN);
      });
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [turn, round]);
  return meta;
}

export function stageName(funnel: string, stage: string): string {
  return t.dealStages[`${funnel}_${stage}`] ?? stage;
}

// Этап без воронки: журнал хранит код «offer», а не «growth_offer». «Тест» и «Тест у клиента» —
// 1 этап разных воронок: берём короткое имя, оно верно для обеих.
export const stageWords: Record<string, string> = {};
for (const funnel of Object.keys(t.dealFunnels))
  for (const [code, name] of Object.entries(t.dealStages)) {
    if (!code.startsWith(`${funnel}_`)) continue;
    const stage = code.slice(funnel.length + 1);
    if (!stageWords[stage] || name.length < stageWords[stage].length) stageWords[stage] = name;
  }

// Срок этапа в минутах → число и единица: 1440 → 1 дн., 90 → 90 мин.
export function splitTerm(minutes: number | null): { value: string; unit: string } {
  if (minutes === null) return { value: "", unit: "days" };
  if (minutes % 1440 === 0) return { value: String(minutes / 1440), unit: "days" };
  if (minutes % 60 === 0) return { value: String(minutes / 60), unit: "hours" };
  return { value: String(minutes), unit: "minutes" };
}

export function termText(minutes: number | null): string {
  if (minutes === null) return t.funnelSettings.noDeadline;
  const { value, unit } = splitTerm(minutes);
  return `${value}\u00a0${t.funnelSettings.units[unit]}`;
}

// Открытая воронка пуста, а сделки лежат в других: коды этих воронок и число сделок.
export function filledFunnels(
  current: string,
  totals: Record<string, number>,
  order: string[],
): { code: string; total: number }[] {
  if ((totals[current] ?? 0) > 0) return [];
  return order
    .filter((code) => code !== current && (totals[code] ?? 0) > 0)
    .map((code) => ({ code, total: totals[code] }));
}

// День заказа по ритму клиента: впереди и сегодня — «ждём», позади — «ждали».
export const expectedText = (day: string, now = today()) =>
  t.rhythm.expected(formatDate(day), day < now);

// О чём договорились с клиентом под риском. День прошёл — пора спросить снова.
export const agreedText = ({ outcome, on }: Agreed, now = today()) =>
  t.rhythm.agreed[outcome]?.(formatDate(on), on !== null && on < now) ?? outcome;

// Метка клиента под риском, с которым дело уже идёт.
export const talkedText = (agreed: Agreed) =>
  agreed.outcome === "ordered" ? agreedText(agreed) : t.rhythm.talked;

// Сигнал «Возврат клиента» закрывает результат, а не «Готово» (D-262).
export const needsOutcome = (task: TaskItem) => task.funnel === "return" && task.kind !== "";

// Задачу об образцах закрывает заявка: записанный отзыв, выдача или отмена (D-309).
export const needsSample = (task: Pick<TaskItem, "kind">) =>
  ["sample_feedback", "sample_missing"].includes(task.kind);

// Текст задачи: задача человека хранит свой текст, задача этапа — код этапа своей воронки.
export function taskText(task: Pick<TaskItem, "title" | "funnel" | "kind">): string {
  return task.title || t.dealTasks[`${task.funnel}_${task.kind}`] || task.kind;
}

// Строка истории сделки: что сделали и с чем — этап, причина, кому передали, какая задача.
export function eventText(funnel: string, event: DealEvent): string {
  const code = event.action.split(".")[1] ?? event.action;
  const { to, reason, outcome, on } = event.data;
  // Журнал говорит, о чём договорились тогда: «Спросите снова» — дело сигнала, а не истории.
  const deal = { outcome: String(outcome), on: typeof on === "string" ? on : null };
  return [
    t.dealEvents[code] ?? code,
    typeof to === "string" ? stageName(funnel, to) : "",
    typeof reason === "string" ? (t.dealReasons[reason] ?? "") : "",
    code === "reassigned" && event.whom !== undefined ? event.whom || t.deals.toNobody : "",
    event.task ? taskText({ funnel, ...event.task }) : "",
    code === "outcome" && deal.on ? agreedText(deal, "") : "",
  ]
    .filter(Boolean)
    .join(": ");
}

// Роли, которые ведут сделки: OWNER_ROLES сервера. В другой роли сотрудник их не видит.
export const DEAL_ROLES = ["manager", "team_lead", "sales_head"];

// Сколько всего открытой работы у сотрудника: 0 — передавать нечего (S48).
export function workSum(work: WorkOf): number {
  return work.deals + work.tasks + work.rhythm + work.orders + work.waiting + work.samples;
}
